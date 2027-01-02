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
    kernels::{Kernels, OutputRows, Projector},
    matrix::Scaled,
};
use std::{mem::swap, sync::OnceLock};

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
    Srgb8(&'static [u8; gamma::LEVELS]),
    Srgb10(&'static [u16; gamma::LEVELS / 4]),
    SrgbHigh(&'static [u16; gamma::LEVELS]),
    Knots(u8),
    #[cfg(any(target_arch = "x86", target_arch = "x86_64"))]
    Vector(crate::kernels::Measure),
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

// Build only the inverse domain actually used by the selected backend.
// A concurrent cold call can finish first. Either immutable copy is exact.
fn inverse<T: Copy + Default, const N: usize>(
    cache: &'static OnceLock<Vec<T>>,
    fill: impl FnOnce(&mut [T]),
) -> Result<&'static [T; N], Error> {
    let values = if let Some(values) = cache.get() {
        values
    } else {
        let mut values = zeros(N)?;
        fill(&mut values);
        cache.get_or_init(|| values)
    };
    Ok(values.as_slice().try_into().unwrap())
}

// At ten working bits the exact sRGB inverse exceeds the linear
// ramp by 0..=247. Store that difference in one byte per code. The
// scalar and NEON loops recover each sample with a shifted add.
fn srgb_bias() -> Result<&'static [u8; gamma::LEVELS], Error> {
    static CACHE: OnceLock<Vec<u8>> = OnceLock::new();
    inverse(&CACHE, |values| {
        for (i, (row, &pair)) in values
            .chunks_exact_mut(128)
            .zip(&gamma::SEGMENTS[0])
            .enumerate()
        {
            let base = (pair >> 16) * 64;
            let slope = pair & 65535;
            for (x, dst) in row.iter_mut().enumerate() {
                let sample = (base + x as i32 * slope) >> 7;
                let ramp = 2 * i + (x >> 6);
                let diff = sample - ramp as i32;
                debug_assert!((0..=255).contains(&diff));
                *dst = diff as u8;
            }
        }
    })
}

// At twelve working bits a segment rises by at most 36 over 128
// positions. Each aligned group of four therefore contains only A
// followed by zero to three copies of A+1. If k values are A+1, the
// sum is 4*A+k. Adding the in-group position and shifting right by
// two reproduces the entire group. Fold the group origin into the
// stored sum so the hot path can add the input code directly.
fn srgb_steps() -> Result<&'static [u16; gamma::LEVELS / 4], Error> {
    static CACHE: OnceLock<Vec<u16>> = OnceLock::new();
    inverse(&CACHE, |values| {
        for (i, (row, &pair)) in values
            .chunks_exact_mut(32)
            .zip(&gamma::SEGMENTS[1])
            .enumerate()
        {
            let base = (pair >> 16) * 64;
            let slope = pair & 65535;
            debug_assert!(slope * 3 < 128);
            for (j, dst) in row.iter_mut().enumerate() {
                let first = base + (4 * j) as i32 * slope;
                let value = |x| ((first + x * slope) >> 7) as u16;
                let sum = value(0) + value(1) + value(2) + value(3);
                *dst = sum.wrapping_sub((128 * i + 4 * j) as u16);
            }
        }
    })
}

// Fourteen working bits need the full inverse resolution. Reuse
// the common forward table without a second heap-allocated copy.
fn srgb_high() -> Result<&'static [u16; gamma::LEVELS], Error> {
    static CACHE: OnceLock<Vec<u16>> = OnceLock::new();
    inverse(&CACHE, |values| gamma::fill_srgb(14, values))
}

// One load supplies both the linear value (low word) and its contribution
// to the Q16 luma dot product (high word). At 8-bit sRGB input precision
// this costs 24 KiB of read-only data, independent of the image size.
static SRGB8: [[u64; 1024]; 3] = {
    let mut lut = [[0; 1024]; 3];
    let mut i = 0;
    while i < 1024 {
        let x = gamma::srgb_linear(i, 10) as u64;
        lut[0][i] = x | ((x * 13933) << 32);
        lut[1][i] = x | ((x * 46871) << 32);
        lut[2][i] = x | ((x * 4732 + 32768) << 32);
        i += 1;
    }
    lut
};

#[inline(always)]
fn measure_srgb8(rgb: &[u16], y: &mut [u16], uv: &mut [i16], gamma: impl Fn(u16) -> u16) {
    let cells = y.len() / 4;
    let w = 2 * cells;
    assert_eq!(Some(rgb.len()), w.checked_mul(6));
    assert_eq!(uv.len(), 3 * cells);
    let (top, bottom) = rgb.split_at(3 * w);
    let planes = |row: &[u16]| {
        [
            row.as_ptr(),
            row.as_ptr().wrapping_add(w),
            row.as_ptr().wrapping_add(2 * w),
        ]
    };
    let (top, bottom) = (planes(top), planes(bottom));
    let (top_y, bottom_y) = y.split_at_mut(w);
    let bottom_y = &mut bottom_y[..w];
    let (red, gb) = uv.split_at_mut(cells);
    let (green, blue) = gb.split_at_mut(cells);
    let blue = &mut blue[..cells];
    for i in 0..cells {
        let x = 2 * i;
        let row = |channels: [*const u16; 3]| {
            let pair = |c: usize| {
                // SAFETY: each row has three planes of w initialized u16s.
                // x+1 < w, even in the final padded cell. Read both samples
                // at once without requiring four-byte alignment.
                let word = unsafe { channels[c].add(x).cast::<u32>().read_unaligned() };
                let word = if cfg!(target_endian = "big") {
                    word.rotate_left(16)
                } else {
                    word
                };
                (
                    SRGB8[c][word as usize & 1023],
                    SRGB8[c][(word >> 16) as usize & 1023],
                )
            };
            let r = pair(0);
            let g = pair(1);
            let b = pair(2);
            // The low words sum to at most 3*65535. The weights sum to
            // 65536, so the rounded dot product fits in the high word.
            let left = gamma(((r.0 + g.0 + b.0) >> 48) as u16);
            let right = gamma(((r.1 + g.1 + b.1) >> 48) as u16);
            // Only the linear samples in the low word enter the 2x2 mean.
            let half = |v: (u64, u64)| v.0.wrapping_add(v.1) as u32;
            (left, right, [half(r), half(g), half(b)])
        };
        let (a, b, upper) = row(top);
        let (c, d, lower) = row(bottom);
        let average = |j: usize| gamma(((upper[j] + lower[j] + 2) >> 2) as u16) as i32;
        let (r, g, b_mean) = (average(0), average(1), average(2));
        let m = (13933 * r + 46871 * g + 4732 * b_mean + 32768) >> 16;
        let store = |dst: &mut [u16], first, second| {
            let word = if cfg!(target_endian = "big") {
                u32::from(second) | (u32::from(first) << 16)
            } else {
                u32::from(first) | (u32::from(second) << 16)
            };
            let dst = &mut dst[x..x + 2];
            // SAFETY: the destination is exactly two writable u16s.
            // The word has native sample order and may be unaligned.
            unsafe { dst.as_mut_ptr().cast::<u32>().write_unaligned(word) };
        };
        store(top_y, a, b);
        store(bottom_y, c, d);
        red[i] = (r - m) as i16;
        green[i] = (g - m) as i16;
        blue[i] = (b_mean - m) as i16;
    }
}

// Decode each sample once for both the linear luma and the 2x2 mean.
fn measure(rgb: &[u16], y: &mut [u16], uv: &mut [i16], tables: Mapping) {
    match tables {
        #[cfg(any(target_arch = "x86", target_arch = "x86_64"))]
        Mapping::Vector(v) => v.run(rgb, y, uv),
        Mapping::Srgb8(bias) => {
            measure_srgb8(rgb, y, uv, |v| u16::from(bias[usize::from(v)]) + (v >> 6))
        }
        Mapping::Srgb10(steps) => measure_u16(
            rgb,
            y,
            uv,
            |v| gamma::srgb_linear(usize::from(v & 4095), 12) as u32,
            |v| steps[usize::from(v >> 2)].wrapping_add(v) >> 2,
        ),
        Mapping::SrgbHigh(inverse) => measure_u16(
            rgb,
            y,
            uv,
            |v| gamma::srgb_linear(usize::from(v & 16383), 14) as u32,
            |v| inverse[usize::from(v)],
        ),
        Mapping::Dense(t) if t.gamma.len() == gamma::LEVELS => {
            let inverse = t.gamma.as_slice().try_into().unwrap();
            match t.linear.len() {
                1024 => measure_dense::<1024>(rgb, y, uv, &t.linear, inverse),
                4096 => measure_dense::<4096>(rgb, y, uv, &t.linear, inverse),
                16384 => measure_dense::<16384>(rgb, y, uv, &t.linear, inverse),
                _ => unreachable!("unsupported working precision"),
            }
        }
        Mapping::Dense(t) => measure_with(
            rgb,
            y,
            uv,
            |v| t.linear[v as usize],
            |v| t.gamma[v as usize],
        ),
        Mapping::Knots(10) => measure_srgb8(rgb, y, uv, gamma::srgb_gamma10),
        Mapping::Knots(12) => measure_u16(
            rgb,
            y,
            uv,
            |v| gamma::srgb_linear(usize::from(v & 4095), 12) as u32,
            |v| gamma::srgb_gamma(v, 12),
        ),
        Mapping::Knots(14) => measure_u16(
            rgb,
            y,
            uv,
            |v| gamma::srgb_linear(usize::from(v & 16383), 14) as u32,
            |v| gamma::srgb_gamma(v, 14),
        ),
        Mapping::Knots(_) => unreachable!("unsupported working precision"),
    }
}

// Imported samples and interpolated samples are both clipped to N-1.
// Encoding this range in the slice types avoids a branch at every lookup.
#[inline(always)]
fn measure_dense<const N: usize>(
    rgb: &[u16],
    y: &mut [u16],
    uv: &mut [i16],
    linear: &[i32],
    gamma: &[u16; gamma::LEVELS],
) {
    let linear: &[i32; N] = linear.try_into().unwrap();
    measure_u16(
        rgb,
        y,
        uv,
        |v| linear[v as usize & (N - 1)] as u32,
        |v| gamma[usize::from(v)],
    );
}

// The fixed-point luma sum is at most 65535*65536+32768. With the
// ordinary u16 linear domain the direct unsigned expression lets
// AArch64 use multiply-adds. Wider transfer domains keep gray().
#[inline(always)]
fn measure_u16(
    rgb: &[u16],
    y: &mut [u16],
    uv: &mut [i16],
    linear: impl Fn(u16) -> u32,
    gamma: impl Fn(u16) -> u16,
) {
    measure_blocks(
        rgb,
        y,
        uv,
        |_, v| linear(v),
        |r, g, b| gamma(((13933 * r + 46871 * g + 4732 * b + 32768) >> 16) as u16),
        |[a, b, c, d]| gamma(((a + b + c + d + 2) >> 2) as u16) as i32,
    )
}

#[inline(always)]
fn measure_with(
    rgb: &[u16],
    y: &mut [u16],
    uv: &mut [i16],
    linear: impl Fn(u16) -> i32,
    gamma: impl Fn(i32) -> u16,
) {
    measure_blocks(
        rgb,
        y,
        uv,
        |_, v| linear(v),
        |r, g, b| gamma(gray(r, g, b)),
        |[a, b, c, d]| gamma((a + b + c + d + 2) >> 2) as i32,
    );
}

#[inline(always)]
fn measure_blocks<T: Copy>(
    rgb: &[u16],
    y: &mut [u16],
    uv: &mut [i16],
    decode: impl Fn(usize, u16) -> T,
    luma: impl Fn(T, T, T) -> u16,
    mean: impl Fn([T; 4]) -> i32,
) {
    let half = y.len() / 4;
    let w = 2 * half;
    let (top, bottom) = rgb.split_at(3 * w);
    let (tr, top) = top.split_at(w);
    let (tg, tb) = top.split_at(w);
    let (br, bottom) = bottom.split_at(w);
    let (bg, bb) = bottom.split_at(w);
    let bb = &bb[..w];
    let (top_y, bottom_y) = y.split_at_mut(w);
    let bottom_y = &mut bottom_y[..w];
    let (r_uv, gb_uv) = uv.split_at_mut(half);
    let (g_uv, b_uv) = gb_uv.split_at_mut(half);
    let b_uv = &mut b_uv[..half];
    for i in 0..half {
        let x = i * 2;
        // Finish each luma sample as soon as its three lookups are
        // ready. Keep the same values for the three 2x2 means.
        let pixel = |r, g, b, dst: &mut u16| {
            let rgb = [decode(0, r), decode(1, g), decode(2, b)];
            *dst = luma(rgb[0], rgb[1], rgb[2]);
            rgb
        };
        let a = pixel(tr[x], tg[x], tb[x], &mut top_y[x]);
        let b = pixel(tr[x + 1], tg[x + 1], tb[x + 1], &mut top_y[x + 1]);
        let c = pixel(br[x], bg[x], bb[x], &mut bottom_y[x]);
        let d = pixel(br[x + 1], bg[x + 1], bb[x + 1], &mut bottom_y[x + 1]);
        let average = |j: usize| mean([a[j], b[j], c[j], d[j]]);
        let (r, g, b) = (average(0), average(1), average(2));
        // Gamma-coded sample means have at most 14 significant bits.
        let m = (13933 * r + 46871 * g + 4732 * b + 32768) >> 16;
        r_uv[i] = (r - m) as i16;
        g_uv[i] = (g - m) as i16;
        b_uv[i] = (b - m) as i16;
    }
}

// Unit stride, RGB and RGBA are common enough to let the compiler
// specialize their deinterleaving loops. The final sample can be the
// last element of the slice, even when STEP is greater than one.
#[inline]
fn unpack<I: Sample>(dst: &mut [u16], src: &[I], step: usize, depth: u8) {
    #[inline(always)]
    fn fixed<const STEP: usize, I: Sample>(dst: &mut [u16], src: &[I], depth: u8) {
        let (last, body) = dst.split_last_mut().unwrap();
        let (pixels, tail) = src.split_at(body.len() * STEP);
        let expand = |v: I| {
            if depth == 16 {
                v.into() >> 2
            } else {
                v.into() << 2
            }
        };
        for (out, pixel) in body.iter_mut().zip(pixels.chunks_exact(STEP)) {
            *out = expand(pixel[0]);
        }
        *last = expand(tail[0]);
    }
    match step {
        1 => fixed::<1, _>(dst, src, depth),
        3 => fixed::<3, _>(dst, src, depth),
        4 => fixed::<4, _>(dst, src, depth),
        _ => {
            for (x, out) in dst.iter_mut().enumerate() {
                let code = src[x * step].into();
                *out = if depth == 16 { code >> 2 } else { code << 2 };
            }
        }
    }
}

// A contiguous 8-bit row can supply the expanded channels and the
// starting gray values in one pass. A channel view need only contain
// its last sample, so require that the red slice covers all RGB bytes.
#[inline]
fn unpack_rgb8<I: Sample>(
    src: Rgb<'_, I>,
    offset: usize,
    dst: &mut [u16],
    gray: &mut [u16],
) -> bool {
    if src.depth != 8 || src.width != gray.len() {
        return false;
    }
    let Some(data) = src.packed_row(offset) else {
        return false;
    };
    let (r, gb) = dst.split_at_mut(src.width);
    let (g, b) = gb.split_at_mut(src.width);
    let b = &mut b[..src.width];
    for (i, pixel) in data.chunks_exact(3).enumerate() {
        let x = pixel[0].into();
        let y = pixel[1].into();
        let z = pixel[2].into();
        r[i] = x << 2;
        g[i] = y << 2;
        b[i] = z << 2;
        // Moving the two-bit input expansion into the Q16 shift is exact.
        gray[i] = ((13933 * u32::from(x) + 46871 * u32::from(y) + 4732 * u32::from(z) + 8192) >> 14)
            as u16;
    }
    true
}

// Only the visible part of a row is requested from the source. Every
// prediction window and every pass use the same absolute pixel coordinates.
trait Rows {
    fn load(&self, left: usize, row: usize, width: usize, dst: &mut [u16], y: &mut [u16]);
}

#[derive(Clone, Copy)]
struct Window<'a> {
    rows: &'a dyn Rows,
    width: usize,
    height: usize,
    depth: u8,
    left: usize,
    top: usize,
}

impl<'a> Window<'a> {
    fn new(rows: &'a dyn Rows, width: usize, height: usize, depth: u8) -> Self {
        Self {
            rows,
            width,
            height,
            depth,
            left: 0,
            top: 0,
        }
    }
}

impl<I: Sample> Rows for Rgb<'_, I> {
    fn load(&self, left: usize, row: usize, width: usize, dst: &mut [u16], y: &mut [u16]) {
        let offset = row * self.stride + left * self.step;
        if unpack_rgb8(Rgb { width, ..*self }, offset, dst, y) {
            return;
        }
        let w = y.len();
        for (channel, plane) in self.channels.iter().zip(dst.chunks_exact_mut(w)) {
            unpack(
                &mut plane[..width],
                &channel[offset..],
                self.step,
                self.depth,
            );
            if width != w {
                plane[w - 1] = plane[w - 2];
            }
        }
        let (r, gb) = dst.split_at(w);
        let (g, b) = gb.split_at(w);
        for i in 0..w {
            y[i] = gray(r[i] as i32, g[i] as i32, b[i] as i32) as u16;
        }
    }
}

// The pixel closure is monomorphized inside this loop. There is a single
// dynamic dispatch per row, never one per channel or pixel.
struct Pixels<F>(F);

impl<F: Fn(usize, usize) -> [u8; 3]> Rows for Pixels<F> {
    fn load(&self, left: usize, row: usize, width: usize, dst: &mut [u16], y: &mut [u16]) {
        let w = y.len();
        let (r, gb) = dst.split_at_mut(w);
        let (g, b) = gb.split_at_mut(w);
        for i in 0..width {
            let rgb = (self.0)(left + i, row);
            r[i] = u16::from(rgb[0]) << 2;
            g[i] = u16::from(rgb[1]) << 2;
            b[i] = u16::from(rgb[2]) << 2;
            y[i] = gray(r[i] as i32, g[i] as i32, b[i] as i32) as u16;
        }
        if w != width {
            for plane in [r, g, b, y] {
                plane[width] = plane[width - 1];
            }
        }
    }
}

impl Work {
    fn import(&mut self, src: Window<'_>, row: usize, band: &mut Band) {
        let w = self.w;
        for dy in 0..2 {
            let line = src.top + (row * 2 + dy).min(src.height - 1);
            let dst = &mut self.rgb[dy * 3 * w..][..3 * w];
            let y = &mut band.y[dy * w..][..w];
            src.rows.load(src.left, line, src.width, dst, y);
        }
        measure(
            &self.rgb,
            &mut band.target_y,
            &mut band.target_uv,
            self.tables,
        );
        band.uv.copy_from_slice(&band.target_uv);
    }

    fn refine(&mut self, band: &mut Band, prev: Option<&[i16]>, next: Option<&[i16]>) -> u64 {
        let w = self.w;
        for (dy, adj) in [prev, next].into_iter().enumerate() {
            let neighbor = adj.unwrap_or(&band.uv);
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
    projector: &Projector<O>,
) {
    let half = width.div_ceil(2);
    let u = &mut dst.u.data[row * dst.u.stride..][..half];
    let v = &mut dst.v.data[row * dst.v.stride..][..half];
    let stride = dst.y.stride;
    let out = &mut dst.y.data[2 * row * stride..];
    let (top, bottom) = if 2 * row + 1 < height {
        let (top, bottom) = out.split_at_mut(stride);
        (&mut top[..width], &mut bottom[..width])
    } else {
        (&mut out[..width], &mut [][..])
    };
    write_rows([top, bottom, u, v], band, m, projector);
}

fn write_rows<O: Sample>(
    [top, bottom, u, v]: [&mut [O]; 4],
    band: &Band,
    m: &Scaled,
    projector: &Projector<O>,
) {
    let width = top.len();
    let half = width.div_ceil(2);
    let (r, gb) = band.uv.split_at(half);
    let (g, b) = gb.split_at(half);
    let gain = m.luma_gain();
    let (y0, y1) = band.y.split_at(2 * half);
    let second = !bottom.is_empty();
    // Keep the full 2x2 blocks free of all edge tests. The right and
    // bottom edges still write only visible samples, including for 1x1.
    let full = if second { width / 2 } else { 0 };
    let project = |base: i32, value: u16| {
        O::from_code(m.clip(base.wrapping_add(gain.wrapping_mul(i32::from(value)))))
    };
    if second {
        let top = &mut top[..2 * full];
        let bottom = &mut bottom[..2 * full];
        let y0 = &y0[..2 * full];
        let y1 = &y1[..2 * full];
        let (r, g, b) = (&r[..full], &g[..full], &b[..full]);
        let (u, v) = (&mut u[..full], &mut v[..full]);
        let written = projector.write(
            OutputRows {
                residuals: [r, g, b],
                gray: [y0, y1],
                luma: [top, bottom],
                chroma: [u, v],
            },
            m,
        );
        for i in written..full {
            let rgb = [r[i] as i32, g[i] as i32, b[i] as i32];
            u[i] = O::from_code(m.clip(m.project(1, rgb)));
            v[i] = O::from_code(m.clip(m.project(2, rgb)));
            let base = m.project(0, rgb);
            let x = 2 * i;
            top[x] = project(base, y0[x]);
            top[x + 1] = project(base, y0[x + 1]);
            bottom[x] = project(base, y1[x]);
            bottom[x + 1] = project(base, y1[x + 1]);
        }
    }
    for i in full..half {
        let rgb = [r[i] as i32, g[i] as i32, b[i] as i32];
        u[i] = O::from_code(m.clip(m.project(1, rgb)));
        v[i] = O::from_code(m.clip(m.project(2, rgb)));
        let base = m.project(0, rgb);
        let x = 2 * i;
        top[x] = project(base, y0[x]);
        if x + 1 < width {
            top[x + 1] = project(base, y0[x + 1]);
        }
        if second {
            // Only the single unpaired column can reach here with two rows.
            bottom[x] = project(base, y1[x]);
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
    stages: [Band; 4],
    incoming: Band,
    previous_uv: Vec<i16>,
}

impl Pipeline {
    fn new(
        w: usize,
        tables: Mapping,
        backend: Backend,
        arithmetic: crate::Arithmetic,
    ) -> Result<Self, Error> {
        Ok(Self {
            work: Work {
                w,
                max: match tables {
                    Mapping::Dense(t) => t.linear.len() as i32 - 1,
                    Mapping::Srgb8(_) => 1023,
                    Mapping::Srgb10(_) => 4095,
                    Mapping::SrgbHigh(_) => 16383,
                    #[cfg(any(target_arch = "x86", target_arch = "x86_64"))]
                    Mapping::Vector(v) => v.max(),
                    Mapping::Knots(bits) => (1 << bits) - 1,
                },
                kernels: Kernels::new(backend, arithmetic),
                tables,
                rgb: zeros(6 * w)?,
                y: zeros(2 * w)?,
                uv: zeros(3 * w / 2)?,
            },
            stages: Default::default(),
            incoming: Band::new(w)?,
            previous_uv: zeros(3 * w / 2)?,
        })
    }

    // Allocate only active stages. A convergence replay may require more
    // stages, but the final stage's upper neighbor only ever needs chroma.
    fn prepare(&mut self, rounds: usize) -> Result<(), Error> {
        for stage in &mut self.stages[..rounds] {
            if stage.y.is_empty() {
                *stage = Band::new(self.work.w)?;
            }
        }
        Ok(())
    }

    fn sweep(
        &mut self,
        src: Window<'_>,
        rounds: usize,
        trim: usize,
        mut emit: impl FnMut(usize, &Band),
    ) -> [u64; 4] {
        let Self {
            work,
            stages,
            incoming,
            previous_uv,
        } = self;
        let stages = &mut stages[..rounds];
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
                    let prev = tail
                        .first()
                        .map_or(previous_uv.as_slice(), |band| band.uv.as_slice());
                    let above = (row > 0).then_some(prev);
                    let below = (row + 1 < rows).then_some(incoming.uv.as_slice());
                    let residual = work.refine(slot, above, below);
                    if row >= trim && row + trim < rows {
                        sums[i] += residual;
                    }
                }
                swap(slot, incoming);
            }
            if tick >= rounds {
                emit(tick - rounds, incoming);
                swap(previous_uv, &mut incoming.uv);
            }
        }
        sums
    }
}

// Use small spatially distributed windows to choose which candidate to
// materialize first. They influence cost only. The complete image always
// makes the final decision with the exact original convergence test.
fn predict(
    src: Window<'_>,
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

fn sample(
    src: Window<'_>,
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
    preview.prepare(4)?;
    let mut sums = [0; 4];
    let positions = if count == 5 {
        [(0, 2), (1, 4), (2, 0), (3, 3), (4, 1)]
    } else {
        [(2, 2), (4, 4), (0, 0), (0, 4), (4, 0)]
    };
    for (i, j) in positions.into_iter().take(count) {
        let top = (((src.height - height) as u64 * (2 * i + 1) as u64 / 10) as usize) & !1;
        let left = (((src.width - width) as u64 * (2 * j + 1) as u64 / 10) as usize) & !1;
        let window = Window {
            width,
            height,
            left: src.left + left,
            top: src.top + top,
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

fn mapping(
    transfer: Transfer,
    bits: u8,
    backend: Backend,
    width: usize,
    area: usize,
) -> Result<Mapping, Error> {
    let dense = if transfer == Transfer::Srgb {
        None
    } else {
        Some(gamma::tables(transfer, bits)?)
    };
    // Prediction windows are at least 16 columns wide for such inputs.
    #[cfg(any(target_arch = "x86", target_arch = "x86_64"))]
    if width >= 16 {
        if let Some(v) = crate::kernels::Measure::new(backend, bits, dense) {
            return Ok(Mapping::Vector(v));
        }
    }
    #[cfg(not(any(target_arch = "x86", target_arch = "x86_64")))]
    let _ = (backend, width);
    if let Some(t) = dense {
        return Ok(Mapping::Dense(t));
    }
    if area < 16 * 1024 {
        return Ok(Mapping::Knots(bits));
    }
    match bits {
        10 => Ok(Mapping::Srgb8(srgb_bias()?)),
        12 => Ok(Mapping::Srgb10(srgb_steps()?)),
        14 => Ok(Mapping::SrgbHigh(srgb_high()?)),
        _ => unreachable!("unsupported working precision"),
    }
}

pub(crate) fn run<I: Sample, O: Sample>(
    src: Rgb<'_, I>,
    mut dst: Yuv420<'_, O>,
    matrix: Scaled,
    transfer: Transfer,
    backend: Backend,
    arithmetic: crate::Arithmetic,
) -> Result<Stats, Error> {
    let projector = Projector::new(backend);
    process(
        Window::new(&src, src.width, src.height, src.depth),
        transfer,
        backend,
        arithmetic,
        |row, band| {
            write(
                &mut dst, band, row, src.width, src.height, &matrix, &projector,
            )
        },
    )
}

// Private bridge between workspace crates. Each output borrow is confined
// to a single band, so a replay can overwrite it without overlapping views.
#[doc(hidden)]
pub fn convert_rgb8_rows(
    width: usize,
    height: usize,
    pixel: impl Fn(usize, usize) -> [u8; 3],
    mut output: impl FnMut(usize, &dyn Fn([&mut [u8]; 4])),
    opts: crate::Options,
) -> Result<Stats, Error> {
    crate::check_dimensions(width, height)?;
    let backend = opts.resolve_backend()?;
    let matrix = opts.matrix.scaled(8, 8)?;
    let projector = Projector::new(backend);
    let pixels = Pixels(pixel);
    let src = Window::new(&pixels, width, height, 8);
    process(src, opts.transfer, backend, opts.arithmetic, |row, band| {
        let bottom = if row * 2 + 1 < height { width } else { 0 };
        let half = width.div_ceil(2);
        output(row, &|rows| {
            assert_eq!(
                rows.each_ref().map(|p| p.len()),
                [width, bottom, half, half]
            );
            write_rows(rows, band, &matrix, &projector)
        })
    })
}

fn process(
    src: Window<'_>,
    transfer: Transfer,
    backend: Backend,
    arithmetic: crate::Arithmetic,
    mut emit: impl FnMut(usize, &Band),
) -> Result<Stats, Error> {
    let w = src.width.next_multiple_of(2);
    let rows = src.height.div_ceil(2);
    let bits = (src.depth + 2).min(14);
    let tables = mapping(
        transfer,
        bits,
        backend,
        w,
        src.width.saturating_mul(src.height),
    )?;
    let mut rounds = predict(src, tables, backend, arithmetic)?;
    let mut pipeline = Pipeline::new(w, tables, backend, arithmetic)?;
    let threshold = 6 * w as u64 * rows as u64;
    let mut passes = 0;
    loop {
        pipeline.prepare(rounds)?;
        passes += 1;
        let sums = pipeline.sweep(src, rounds, 0, &mut emit);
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

#[cfg(test)]
mod tests {
    use super::*;

    // Hit every vector tail with both output types and arbitrary matrix
    // coefficients. The residuals include both extrema of the signed type.
    #[test]
    fn projected_rows_match_wrapping_scalar_math_and_leave_padding_alone() {
        fn check<O: Sample + Eq + std::fmt::Debug>(depth: u8) {
            let mut state = 0x2468_ace1_u32;
            let mut next = || {
                state = state.wrapping_mul(1664525).wrapping_add(1013904223);
                state
            };
            for width in 1_usize..=65 {
                let w = width.next_multiple_of(2);
                let mut band = Band::new(w).unwrap();
                for y in &mut band.y {
                    *y = (next() >> 18) as u16;
                }
                for (i, c) in band.uv.iter_mut().enumerate() {
                    *c = match i % 7 {
                        0 => i16::MIN,
                        2 => i16::MAX,
                        _ => (next() >> 16) as i16,
                    };
                }
                for shift in [14, 18] {
                    let matrix = Scaled {
                        rows: std::array::from_fn(|_| std::array::from_fn(|_| next() as i32)),
                        shift,
                        max: (1 << depth) - 1,
                    };
                    let emit = |backend| {
                        let pad = O::from_code(0x55);
                        let mut y = vec![pad; 2 * (w + 3)];
                        let mut u = vec![pad; w / 2 + 2];
                        let mut v = u.clone();
                        let mut dst =
                            Yuv420::planar(&mut y[1..], &mut u[1..], &mut v[1..], w + 3, depth);
                        write(
                            &mut dst,
                            &band,
                            0,
                            width,
                            2,
                            &matrix,
                            &Projector::new(backend),
                        );
                        assert_eq!(y[0], pad);
                        assert!(y[1 + width..1 + w + 3].iter().all(|&x| x == pad));
                        assert!(y[1 + w + 3 + width..].iter().all(|&x| x == pad));
                        for plane in [&u, &v] {
                            assert_eq!((plane[0], plane[1 + w / 2]), (pad, pad));
                        }
                        (y, u, v)
                    };
                    assert_eq!(emit(Backend::detect()), emit(Backend::Scalar));
                }
            }
        }
        check::<u8>(8);
        check::<u16>(10);
        check::<u16>(12);
    }

    // Exercise every internal code and non-identical 2x2 neighborhoods.
    // The compact interpolation path is independent of both dense loops.
    #[test]
    fn dense_srgb_matches_knot_interpolation() {
        for bits in [10, 12, 14] {
            let w = 1usize << bits;
            let rgb: Vec<_> = (0..6 * w)
                .map(|i| ((i * 719 + (i / w) * 431) % w) as u16)
                .collect();
            let convert = |mapping| {
                let mut y = vec![0; 2 * w];
                let mut uv = vec![0; 3 * w / 2];
                measure(&rgb, &mut y, &mut uv, mapping);
                (y, uv)
            };
            let reference = convert(Mapping::Knots(bits));
            let t = gamma::tables(Transfer::Srgb, bits).unwrap();
            assert_eq!(convert(Mapping::Dense(t)), reference);
            for backend in [Backend::Scalar, Backend::detect()] {
                let path = mapping(Transfer::Srgb, bits, backend, w, 65536).unwrap();
                assert_eq!(convert(path), reference);
            }
            if bits == 12 {
                let steps = srgb_steps().unwrap();
                for (i, &v) in t.gamma.iter().enumerate() {
                    assert_eq!(steps[i / 4].wrapping_add(i as u16) >> 2, v, "code {i}");
                }
            }
            if bits == 10 {
                let bias = srgb_bias().unwrap();
                assert_eq!(convert(Mapping::Srgb8(bias)), reference);
                for (v, &b) in bias.iter().enumerate() {
                    assert_eq!((v >> 6) as u16 + u16::from(b), t.gamma[v]);
                    let exact = gamma::srgb_gamma(v as u16, 10);
                    assert_eq!(gamma::srgb_gamma10(v as u16), exact, "code {v}");
                    assert_eq!(exact, t.gamma[v]);
                }
            }
        }
    }

    #[test]
    fn measured_planes_match_for_overlapping_tails_and_unaligned_slices() {
        let mut seed = 0xc455_2211u32;
        for bits in [10, 12, 14] {
            for transfer in [
                Transfer::Srgb,
                Transfer::Bt709,
                Transfer::Pq,
                Transfer::Hlg,
                Transfer::Linear,
                Transfer::Smpte428,
            ] {
                let dense = Mapping::Dense(gamma::tables(transfer, bits).unwrap());
                for w in (2..=68).step_by(2) {
                    let rgb: Vec<_> = (0..6 * w + 1)
                        .map(|i| {
                            seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                            match i % 9 {
                                0 => 0,
                                1 | 2 => (1u16 << bits) - 1,
                                _ => (seed >> (32 - bits)) as u16,
                            }
                        })
                        .collect();
                    let map = |m| {
                        let mut y = vec![u16::MAX; 2 * w + 2];
                        let mut uv = vec![i16::MIN; 3 * w / 2 + 2];
                        measure(
                            &rgb[1..],
                            &mut y[1..1 + 2 * w],
                            &mut uv[1..1 + 3 * w / 2],
                            m,
                        );
                        assert_eq!((y[0], y[2 * w + 1]), (u16::MAX, u16::MAX));
                        assert_eq!((uv[0], uv[3 * w / 2 + 1]), (i16::MIN, i16::MIN));
                        (y, uv)
                    };
                    let reference = map(dense);
                    for backend in [Backend::Scalar, Backend::detect()] {
                        for area in [16383, 16384] {
                            let candidate = mapping(transfer, bits, backend, w, area).unwrap();
                            assert_eq!(
                                map(candidate),
                                reference,
                                "{w}, {bits}, {transfer:?}, {backend:?}, {area}"
                            );
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn pixel_reader_replays_entire_bands_and_uses_absolute_windows() {
        for (w, h) in [
            (17usize, 5usize),
            (35, 13),
            (127, 129),
            (257, 259),
            (1057, 517),
        ] {
            let mut pixels = Vec::with_capacity(3 * w * h);
            for y in 0..h {
                for x in 0..w {
                    let n = x * 37 + y * 101 + x * y % 89;
                    pixels.extend([(41 + 13 * n) as u8, (65 + 9 * n) as u8, (57 + 17 * n) as u8]);
                }
            }
            let cw = w.div_ceil(2);
            let ch = h.div_ceil(2);
            let mut reference = vec![0u8; w * h + 2 * cw * ch];
            let (y, uv) = reference.split_at_mut(w * h);
            let (u, v) = uv.split_at_mut(cw * ch);
            let opts = crate::Options::default();
            let expected = crate::convert(
                Rgb::packed(&pixels, w, h, 8).unwrap(),
                Yuv420::planar(y, u, v, w, 8),
                opts,
            )
            .unwrap();
            if w <= 35 {
                assert_eq!((expected.iterations, expected.passes), (3, 3));
            }
            let mut output = vec![0u8; reference.len()];
            let mut count = 0;
            let mut first = None;
            let actual = convert_rgb8_rows(
                w,
                h,
                |x, y| {
                    assert!(x < w && y < h);
                    let i = (y * w + x) * 3;
                    [pixels[i], pixels[i + 1], pixels[i + 2]]
                },
                |row, project| {
                    assert_eq!(row, count % ch);
                    count += 1;
                    let (y, uv) = output.split_at_mut(w * h);
                    let (u, v) = uv.split_at_mut(cw * ch);
                    let (top, rest) = y[2 * row * w..].split_at_mut(w);
                    let len = rest.len().min(w);
                    project([
                        top,
                        &mut rest[..len],
                        &mut u[row * cw..][..cw],
                        &mut v[row * cw..][..cw],
                    ]);
                    if count == ch {
                        first = Some(output.clone());
                    }
                },
                opts,
            )
            .unwrap();
            assert_eq!(actual, expected);
            assert_eq!(count, ch * usize::from(actual.passes));
            if w <= 35 {
                assert_ne!(first.unwrap(), reference);
            }
            assert_eq!(output, reference);
        }
    }

    #[test]
    fn replay_resizes_the_pipeline_without_using_stale_neighbors() {
        let rgb: Vec<_> = (0..3 * 65 * 37).map(|i| (i * 139 + i / 17) as u8).collect();
        let image = Rgb::packed(&rgb, 65, 37, 8).unwrap();
        let src = Window::new(&image, 65, 37, 8);
        let new = || {
            Pipeline::new(
                66,
                Mapping::Knots(10),
                Backend::Scalar,
                crate::Arithmetic::Native,
            )
            .unwrap()
        };
        let run = |pipeline: &mut Pipeline, rounds| {
            pipeline.prepare(rounds).unwrap();
            let mut emitted = Vec::new();
            let sums = pipeline.sweep(src, rounds, 0, |index, band| {
                assert_eq!(index, emitted.len());
                emitted.push((band.y.clone(), band.uv.clone()));
            });
            assert_eq!(emitted.len(), 19);
            (sums, emitted)
        };
        let mut pipeline = new();
        for rounds in [2, 4, 3, 2] {
            assert_eq!(run(&mut pipeline, rounds), run(&mut new(), rounds));
        }
    }
}
