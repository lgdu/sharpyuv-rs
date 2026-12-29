// SPDX-License-Identifier: BSD-3-Clause
// Adapted from sharpyuv.c, copyright 2022 Google Inc. See NOTICE.
//!
//! A band is two padded luma scanlines and one chroma scanline. SharpYUV
//! updates chroma in place, top to bottom. Thus the upper neighbour has
//! ALREADY been refined, while the lower neighbour has not. At tick t,
//! stage i processes band t-i-1. Its updated predecessor lives in stage
//! i+1, and the incoming band is its unrefined successor. This preserves
//! the exact vertical dependency without a single full-frame workspace.
use crate::{
    Backend, Error, Rgb, Sample, Stats, Transfer, Yuv420,
    gamma::{self, Tables},
    kernels::Kernels,
    matrix::Scaled,
};
use std::mem::swap;

fn zeros<T: Default + Clone>(len: usize) -> Result<Vec<T>, Error> {
    let mut v = Vec::new();
    v.try_reserve_exact(len).map_err(|_| Error::Allocation)?;
    v.resize(len, T::default());
    Ok(v)
}

#[derive(Default)]
struct Band {
    y: Vec<u16>,
    target_y: Vec<u16>,
    uv: Vec<i16>,
    target_uv: Vec<i16>,
}
impl Band {
    fn new(w: usize) -> Result<Self, Error> {
        Ok(Self {
            y: zeros(2 * w)?,
            target_y: zeros(2 * w)?,
            uv: zeros(3 * w / 2)?,
            target_uv: zeros(3 * w / 2)?,
        })
    }
}

#[derive(Clone, Copy)]
enum Mapping {
    Dense(&'static Tables),
    Knots(u8),
}

/// All internal samples have either ten, twelve or fourteen significant bits.
struct Work {
    w: usize,
    max: i32,
    kernels: Kernels,
    tables: Mapping,
    rgb: Vec<u16>,
    y: Vec<u16>,
    uv: Vec<i16>,
}

// Equivalent to the Q16 dot product with weights (13933,46871,4732).
// Centering at green keeps the intermediate in i32 even for SMPTE 428.
#[inline(always)]
fn gray(r: i32, g: i32, b: i32) -> i32 {
    g + ((13933 * (r - g) + 4732 * (b - g) + 32768) >> 16)
}

// Decode each sample once for both the linear luma and the 2x2 mean.
fn measure(rgb: &[u16], y: &mut [u16], uv: &mut [i16], tables: Mapping) {
    match tables {
        Mapping::Dense(t) => measure_with(
            rgb,
            y,
            uv,
            |v| t.linear[v as usize],
            |v| t.gamma[v as usize],
        ),
        // With 8-bit RGB the working precision equals the forward knot
        // precision. A constant bit count eliminates interpolation there.
        Mapping::Knots(10) => measure_with(
            rgb,
            y,
            uv,
            |v| gamma::srgb_linear(v as usize, 10),
            |v| gamma::srgb_gamma(v as usize, 10),
        ),
        Mapping::Knots(bits) => measure_with(
            rgb,
            y,
            uv,
            |v| gamma::srgb_linear(v as usize, bits),
            |v| gamma::srgb_gamma(v as usize, bits),
        ),
    }
}

#[inline(always)]
fn measure_with(
    rgb: &[u16],
    y: &mut [u16],
    uv: &mut [i16],
    linear: impl Fn(u16) -> i32,
    gamma: impl Fn(i32) -> u16,
) {
    let w = y.len() / 2;
    let half = w / 2;
    let (top, bottom) = rgb.split_at(3 * w);
    let (top_y, bottom_y) = y.split_at_mut(w);
    let (r_uv, gb_uv) = uv.split_at_mut(half);
    let (g_uv, b_uv) = gb_uv.split_at_mut(half);
    for i in 0..half {
        let x = i * 2;
        let block = |p: usize| {
            let x = x + p;
            [
                linear(top[x]),
                linear(top[x + 1]),
                linear(bottom[x]),
                linear(bottom[x + 1]),
            ]
        };
        let r = block(0);
        let g = block(w);
        let b = block(2 * w);
        let luma = |j: usize| gamma(gray(r[j], g[j], b[j]));
        top_y[x] = luma(0);
        top_y[x + 1] = luma(1);
        bottom_y[x] = luma(2);
        bottom_y[x + 1] = luma(3);
        let mean = |v: [i32; 4]| gamma((v[0] + v[1] + v[2] + v[3] + 2) >> 2) as i32;
        let (r, g, b) = (mean(r), mean(g), mean(b));
        let m = gray(r, g, b);
        r_uv[i] = (r - m) as i16;
        g_uv[i] = (g - m) as i16;
        b_uv[i] = (b - m) as i16;
    }
}

impl Work {
    fn import<I: Sample>(&mut self, src: Rgb<'_, I>, row: usize, band: &mut Band) {
        let w = self.w;
        for dy in 0..2 {
            let offset = (row * 2 + dy).min(src.height - 1) * src.stride;
            let dst = &mut self.rgb[dy * 3 * w..][..3 * w];
            for (channel, plane) in src.channels.iter().zip(dst.chunks_exact_mut(w)) {
                let from = &channel[offset..];
                for (x, v) in plane[..src.width].iter_mut().enumerate() {
                    let code = from[x * src.step].into();
                    *v = if src.depth == 16 {
                        code >> 2
                    } else {
                        code << 2
                    };
                }
                if src.width != w {
                    plane[w - 1] = plane[w - 2];
                }
            }
            let (r, gb) = dst.split_at(w);
            let (g, b) = gb.split_at(w);
            let y = &mut band.y[dy * w..][..w];
            for i in 0..w {
                y[i] = gray(r[i] as i32, g[i] as i32, b[i] as i32) as u16;
            }
        }
        measure(
            &self.rgb,
            &mut band.target_y,
            &mut band.target_uv,
            self.tables,
        );
        band.uv.copy_from_slice(&band.target_uv);
    }

    fn refine(&mut self, band: &mut Band, prev: Option<&Band>, next: Option<&Band>) -> u64 {
        let w = self.w;
        for (dy, adj) in [prev, next].into_iter().enumerate() {
            let neighbor = &adj.unwrap_or(band).uv;
            let gray = &band.y[dy * w..][..w];
            let dst = &mut self.rgb[dy * 3 * w..][..3 * w];
            for ((cur, nearby), dest) in band
                .uv
                .chunks_exact(w / 2)
                .zip(neighbor.chunks_exact(w / 2))
                .zip(dst.chunks_exact_mut(w))
            {
                self.kernels.interpolate(cur, nearby, gray, dest, self.max);
            }
        }
        measure(&self.rgb, &mut self.y, &mut self.uv, self.tables);
        self.kernels
            .update_uv(&mut band.uv, &band.target_uv, &self.uv);
        self.kernels
            .update_y(&mut band.y, &band.target_y, &self.y, self.max)
    }
}

fn write<O: Sample>(
    dst: &mut Yuv420<'_, O>,
    band: &Band,
    row: usize,
    width: usize,
    height: usize,
    m: &Scaled,
) {
    let half = width.div_ceil(2);
    let (r, gb) = band.uv.split_at(half);
    let (g, b) = gb.split_at(half);
    let u = &mut dst.u.data[row * dst.u.stride..][..half];
    let v = &mut dst.v.data[row * dst.v.stride..][..half];
    let gain = m.rows[0][0]
        .wrapping_add(m.rows[0][1])
        .wrapping_add(m.rows[0][2]);
    let (y0, y1) = band.y.split_at(2 * half);
    let first = 2 * row * dst.y.stride;
    let out = &mut dst.y.data[first..];
    let second = 2 * row + 1 < height;
    for i in 0..half {
        let rgb = [r[i] as i32, g[i] as i32, b[i] as i32];
        u[i] = O::from_code(m.clip(m.project(1, rgb)));
        v[i] = O::from_code(m.clip(m.project(2, rgb)));
        // The same chroma and matrix offset apply to all four Y samples.
        let base = m.project(0, rgb);
        let project =
            |v: u16| O::from_code(m.clip(base.wrapping_add(gain.wrapping_mul(i32::from(v)))));
        let x = 2 * i;
        out[x] = project(y0[x]);
        if x + 1 < width {
            out[x + 1] = project(y0[x + 1]);
        }
        if second {
            out[dst.y.stride + x] = project(y1[x]);
            if x + 1 < width {
                out[dst.y.stride + x + 1] = project(y1[x + 1]);
            }
        }
    }
}

// The stop test is global, never applied independently to strips. If a
// provisional depth produced the wrong candidate, replay at the correct
// depth. A two-round pass cannot distinguish three from four, so in that
// case run all four and only replay again if the third was needed.
fn choose(sums: [u64; 4], limit: u64, rounds: usize) -> usize {
    for i in 1..rounds.min(3) {
        if sums[i] < limit || sums[i] > sums[i - 1] {
            return i + 1;
        }
    }
    4
}

struct Pipeline {
    work: Work,
    stages: [Band; 5],
    incoming: Band,
}

impl Pipeline {
    fn new(
        w: usize,
        tables: Mapping,
        backend: Backend,
        arithmetic: crate::Arithmetic,
    ) -> Result<Self, Error> {
        let mut stages: [Band; 5] = Default::default();
        for slot in &mut stages {
            *slot = Band::new(w)?;
        }
        Ok(Self {
            work: Work {
                w,
                max: match tables {
                    Mapping::Dense(t) => t.linear.len() as i32 - 1,
                    Mapping::Knots(bits) => (1 << bits) - 1,
                },
                kernels: Kernels::new(backend, arithmetic),
                tables,
                rgb: zeros(6 * w)?,
                y: zeros(2 * w)?,
                uv: zeros(3 * w / 2)?,
            },
            stages,
            incoming: Band::new(w)?,
        })
    }

    fn sweep<I: Sample>(
        &mut self,
        src: Rgb<'_, I>,
        rounds: usize,
        trim: usize,
        mut emit: impl FnMut(usize, &Band),
    ) -> [u64; 4] {
        let Self {
            work,
            stages,
            incoming,
        } = self;
        let rows = src.height.div_ceil(2);
        let mut sums = [0_u64; 4];
        // Flush one row per stage after the last input row.
        for tick in 0..rows + rounds {
            if tick < rows {
                work.import(src, tick, incoming);
            }
            for i in tick.saturating_sub(rows)..rounds.min(tick + 1) {
                let (head, tail) = stages.split_at_mut(i + 1);
                let slot = &mut head[i];
                if tick > i {
                    let row = tick - i - 1;
                    let above = (row > 0).then_some(&tail[0]);
                    let below = (row + 1 < rows).then_some(&*incoming);
                    let residual = work.refine(slot, above, below);
                    if row >= trim && row + trim < rows {
                        sums[i] += residual;
                    }
                }
                swap(slot, incoming);
            }
            if tick >= rounds {
                emit(tick - rounds, incoming);
                swap(&mut stages[rounds], incoming);
            }
        }
        sums
    }
}

// Use small spatially distributed windows to choose which candidate to
// materialize first. They influence cost only. The complete image always
// makes the final decision with the exact original convergence test.
fn predict<I: Sample>(
    src: Rgb<'_, I>,
    tables: Mapping,
    backend: Backend,
    arithmetic: crate::Arithmetic,
) -> Result<usize, Error> {
    let area = src.width.saturating_mul(src.height);
    if area < 1024 {
        return Ok(if src.depth == 8 { 2 } else { 4 });
    }
    // Bound prediction work on small inputs. A single centered window is
    // enough for icons, then widen the sample as the image grows.
    let windows = match area {
        0..4096 => (16, 8, 1),
        4096..16384 => (24, 12, 3),
        16384..65536 => (32, 12, 5),
        _ => (96, 16, 5),
    };
    let (sums, limit) = sample(src, tables, backend, arithmetic, windows)?;
    // Near the threshold a few boundary pixels can change the estimate.
    // Spend a little more work on wider windows to avoid a full replay.
    let marginal = |n: u64| n.abs_diff(limit) <= limit / 8;
    if area >= 512 * 1024 && (marginal(sums[1]) || (sums[1] >= limit && marginal(sums[2]))) {
        let width = src.width.min(4096);
        let height = (src.height / 128).clamp(12, 32);
        let (sums, limit) = sample(src, tables, backend, arithmetic, (width, height, 5))?;
        return Ok(choose(sums, limit, 4));
    }
    Ok(choose(sums, limit, 4))
}

fn sample<I: Sample>(
    src: Rgb<'_, I>,
    tables: Mapping,
    backend: Backend,
    arithmetic: crate::Arithmetic,
    (max_width, max_height, count): (usize, usize, usize),
) -> Result<([u64; 4], u64), Error> {
    let width = src.width.min(max_width);
    let height = src.height.min(max_height);
    let w = width.next_multiple_of(2);
    // Do not count the artificial top and bottom boundaries of tall previews.
    let trim = if height >= 12 { 2 } else { 0 };
    let mut preview = Pipeline::new(w, tables, backend, arithmetic)?;
    let mut sums = [0; 4];
    let positions = if count == 5 {
        [(0, 2), (1, 4), (2, 0), (3, 3), (4, 1)]
    } else {
        [(2, 2), (4, 4), (0, 0), (0, 4), (4, 0)]
    };
    for (i, j) in positions.into_iter().take(count) {
        let top = (((src.height - height) as u64 * (2 * i + 1) as u64 / 10) as usize) & !1;
        let left = (((src.width - width) as u64 * (2 * j + 1) as u64 / 10) as usize) & !1;
        let offset = top * src.stride + left * src.step;
        let window = Rgb {
            width,
            height,
            channels: src.channels.map(|c| &c[offset..]),
            ..src
        };
        let result = preview.sweep(window, 4, trim, |_, _| {});
        for (v, n) in sums.iter_mut().zip(result) {
            *v += n;
        }
    }
    Ok((
        sums,
        6 * count as u64 * w as u64 * (height.div_ceil(2) - 2 * trim) as u64,
    ))
}

pub(crate) fn run<I: Sample, O: Sample>(
    src: Rgb<'_, I>,
    mut dst: Yuv420<'_, O>,
    matrix: Scaled,
    transfer: Transfer,
    backend: Backend,
    arithmetic: crate::Arithmetic,
) -> Result<Stats, Error> {
    let w = src.width.next_multiple_of(2);
    let rows = src.height.div_ceil(2);
    let bits = (src.depth + 2).min(14);
    let tables = if transfer == Transfer::Srgb && src.width.saturating_mul(src.height) < 16 * 1024 {
        Mapping::Knots(bits)
    } else {
        Mapping::Dense(gamma::tables(transfer, bits)?)
    };
    let mut rounds = predict(src, tables, backend, arithmetic)?;
    let mut pipeline = Pipeline::new(w, tables, backend, arithmetic)?;
    let threshold = 6 * w as u64 * rows as u64;
    let mut passes = 0;
    loop {
        passes += 1;
        let sums = pipeline.sweep(src, rounds, 0, |row, band| {
            write(&mut dst, band, row, src.width, src.height, &matrix)
        });
        let selected = choose(sums, threshold, rounds);
        if selected == rounds {
            return Ok(Stats {
                backend,
                iterations: rounds as u8,
                passes,
            });
        }
        rounds = selected;
    }
}
