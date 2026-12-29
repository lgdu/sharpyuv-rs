// SPDX-License-Identifier: BSD-3-Clause
//! Block operations shared by the streaming pipeline. Dispatch only once per
//! conversion. Use the scalar code for borders and incomplete vectors.
use crate::{Backend, Sample, matrix::Scaled};

#[cfg(any(target_arch = "x86", target_arch = "x86_64"))]
mod avx2;
#[cfg(any(target_arch = "x86", target_arch = "x86_64"))]
pub(crate) use avx2::measure::Measure;
#[cfg(target_arch = "aarch64")]
mod neon;

/// Two visible luma rows share one row of R, G and B residuals. Only
/// complete 2x2 cells enter an architecture-specific output kernel.
pub(super) struct OutputRows<'a, O> {
    pub residuals: [&'a [i16]; 3],
    pub gray: [&'a [u16]; 2],
    pub luma: [&'a mut [O]; 2],
    pub chroma: [&'a mut [O]; 2],
}

type Project<O> = unsafe fn(OutputRows<'_, O>, &Scaled, usize);

pub(super) struct Projector<O>(Option<Project<O>>);

impl<O: Sample> Projector<O> {
    pub fn new(backend: Backend) -> Self {
        Self(match backend {
            #[cfg(any(target_arch = "x86", target_arch = "x86_64"))]
            Backend::Avx2 if Backend::detect() == backend => Some(avx2::project::<O>),
            #[cfg(target_arch = "aarch64")]
            Backend::Neon if Backend::detect() == backend => Some(neon::project::<O>),
            _ => None,
        })
    }

    /// Return the number of chroma samples written. The caller handles
    /// incomplete vectors and the possibly unpaired last row or column.
    #[inline]
    pub fn write(&self, rows: OutputRows<'_, O>, matrix: &Scaled) -> usize {
        let Some(project) = self.0 else { return 0 };
        let cells = rows.chroma[0].len() / 8 * 8;
        if cells != 0 {
            assert!(rows.chroma[1].len() >= cells);
            assert!(rows.residuals.iter().all(|r| r.len() >= cells));
            assert!(rows.gray.iter().all(|r| r.len() / 2 >= cells));
            assert!(rows.luma.iter().all(|r| r.len() / 2 >= cells));
            // SAFETY: new selected a supported CPU kernel. Each input
            // and disjoint output holds the full prefix checked above.
            unsafe { project(rows, matrix, cells) };
        }
        cells
    }
}

type Filter = unsafe fn(&[i16], &[i16], &[u16], &mut [u16], i32);

pub(super) struct Kernels {
    filter: Filter,
    luma: unsafe fn(&mut [u16], &[u16], &[u16], i32) -> u64,
    chroma: unsafe fn(&mut [i16], &[i16], &[i16]),
}
impl Kernels {
    pub fn new(backend: Backend, arithmetic: crate::Arithmetic) -> Self {
        #[cfg(any(target_arch = "x86", target_arch = "x86_64"))]
        let sse = arithmetic == crate::Arithmetic::Native && std::is_x86_feature_detected!("sse2");
        #[cfg(not(any(target_arch = "x86", target_arch = "x86_64")))]
        let sse = {
            let _ = arithmetic;
            false
        };
        match backend {
            #[cfg(any(target_arch = "x86", target_arch = "x86_64"))]
            Backend::Avx2 if Backend::detect() == backend => Self {
                filter: if sse {
                    avx2::filter::<true>
                } else {
                    avx2::filter::<false>
                },
                luma: avx2::luma,
                chroma: avx2::chroma,
            },
            #[cfg(target_arch = "aarch64")]
            Backend::Neon if Backend::detect() == backend => Self {
                filter: neon::filter,
                luma: neon::luma,
                chroma: neon::chroma,
            },
            _ => Self {
                filter: if sse {
                    filter_scalar::<true>
                } else {
                    filter_scalar::<false>
                },
                luma: luma_scalar,
                chroma: chroma_scalar,
            },
        }
    }

    // At 8-bit input, a chroma residual is bounded by 1024. After
    // three updates the current band is bounded by 7*1024 and its
    // already updated neighbor by 9*1024. Thus 3*cur+adj fits in i16.
    // floor((3*a+b+8)/16) = floor((a+floor((a+b)/2)+4)/8).
    // Saturating the latter sum can only affect deltas outside +/-4095,
    // already guaranteed to clip when added to a 10-bit gray sample.
    pub fn interpolate(&self, cur: &[i16], adj: &[i16], gray: &[u16], out: &mut [u16], max: i32) {
        let last = cur.len() - 1;
        assert_eq!(cur.len(), adj.len());
        assert_eq!(gray.len(), cur.len() * 2);
        assert_eq!(out.len(), gray.len());
        let edge = |i: usize, x: usize| {
            let color = (3 * cur[i] as i32 + adj[i] as i32 + 2) >> 2;
            (gray[x] as i32 + color).clamp(0, max) as u16
        };
        out[0] = edge(0, 0);
        out[2 * last + 1] = edge(last, 2 * last + 1);
        // SAFETY: new selects a supported kernel, lengths above guarantee
        // n+1 chroma inputs and exactly 2*n readable and writable pixels.
        unsafe {
            (self.filter)(cur, adj, &gray[1..=2 * last], &mut out[1..=2 * last], max);
        }
    }

    pub fn update_y(&self, best: &mut [u16], target: &[u16], computed: &[u16], max: i32) -> u64 {
        assert_eq!(best.len(), target.len());
        assert_eq!(best.len(), computed.len());
        // SAFETY: supported kernel, equally long disjoint input/output slices.
        unsafe { (self.luma)(best, target, computed, max) }
    }

    pub fn update_uv(&self, best: &mut [i16], target: &[i16], computed: &[i16]) {
        assert_eq!(best.len(), target.len());
        assert_eq!(best.len(), computed.len());
        // SAFETY: supported kernel, equally long disjoint input/output slices.
        unsafe { (self.chroma)(best, target, computed) }
    }
}

fn filter_scalar<const SSE: bool>(
    cur: &[i16],
    adj: &[i16],
    gray: &[u16],
    out: &mut [u16],
    max: i32,
) {
    let vertical = |i: usize| 3 * cur[i] as i32 + adj[i] as i32;
    let mut left = vertical(0);
    // The SSE2 32-bit filter narrows every complete block of four
    // chroma pairs before the final addition. The tail always uses i32.
    let vector_end = if SSE && max == 16383 {
        (cur.len() - 1) / 4 * 4
    } else {
        0
    };
    for (i, (src, dst)) in gray
        .chunks_exact(2)
        .zip(out.chunks_exact_mut(2))
        .enumerate()
    {
        let right = vertical(i + 1);
        let clip = |v: i32| {
            let sum = if i < vector_end { v as i16 as i32 } else { v };
            sum.clamp(0, max) as u16
        };
        dst[0] = clip(src[0] as i32 + ((left * 3 + right + 8) >> 4));
        dst[1] = clip(src[1] as i32 + ((right * 3 + left + 8) >> 4));
        left = right;
    }
}

fn luma_scalar(best: &mut [u16], target: &[u16], computed: &[u16], max: i32) -> u64 {
    let mut diff = 0;
    for ((dst, &t), &c) in best.iter_mut().zip(target).zip(computed) {
        let d = t as i32 - c as i32;
        diff += d.unsigned_abs() as u64;
        *dst = (*dst as i32 + d).clamp(0, max) as u16;
    }
    diff
}
fn chroma_scalar(best: &mut [i16], target: &[i16], computed: &[i16]) {
    for ((dst, &t), &c) in best.iter_mut().zip(target).zip(computed) {
        *dst = dst.wrapping_add(t).wrapping_sub(c);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ten_bit_interpolation_matches_wide_at_stage_limits() {
        let native = Kernels::new(Backend::detect(), crate::Arithmetic::Native);
        let wide = Kernels::new(Backend::Scalar, crate::Arithmetic::Wide);
        let mut seed = 0x17ba_39b2u32;
        let mut next = || {
            seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
            seed
        };
        for len in 1..=73 {
            for phase in 0..24 {
                let mut values = |bound: i32| -> Vec<i16> {
                    (0..len)
                        .map(|i| {
                            (match (phase + i) % 8 {
                                0 => bound,
                                1 => -bound,
                                2 => -1,
                                3 => 0,
                                4 => 1,
                                _ => (next() % (2 * bound + 1) as u32) as i32 - bound,
                            }) as i16
                        })
                        .collect()
                };
                let cur = values(7 * 1024);
                let adj = values(9 * 1024);
                let gray: Vec<u16> = (0..2 * len).map(|_| (next() >> 22) as u16).collect();
                let mut a = vec![0x7777; gray.len() + 2];
                let mut b = a.clone();
                wide.interpolate(&cur, &adj, &gray, &mut a[1..1 + 2 * len], 1023);
                native.interpolate(&cur, &adj, &gray, &mut b[1..1 + 2 * len], 1023);
                assert_eq!(a, b, "len {len}, phase {phase}");
            }
        }
    }
}
