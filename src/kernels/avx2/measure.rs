// SPDX-License-Identifier: BSD-3-Clause
//! Evaluate eight 2×2 cells together. Each lookup feeds both the linear
//! luma dot product and the matching channel's four-sample mean.
use super::*;
use crate::{Backend, gamma};

#[derive(Clone, Copy)]
enum Curve {
    Srgb,
    Full(&'static gamma::Tables),
}

/// Constructed once per conversion. The private fields tie CPU support
/// to the validated working depth and the two lookup domains.
#[derive(Clone, Copy)]
pub(crate) struct Measure {
    bits: u8,
    curve: Curve,
}

impl Measure {
    pub(crate) fn new(
        backend: Backend,
        bits: u8,
        dense: Option<&'static gamma::Tables>,
    ) -> Option<Self> {
        if backend != Backend::Avx2 || Backend::detect() != backend || !matches!(bits, 10 | 12 | 14)
        {
            return None;
        }
        let curve = match dense {
            None => Curve::Srgb,
            Some(t) if t.linear.len() == 1 << bits && t.gamma.len() == gamma::LEVELS => {
                Curve::Full(t)
            }
            _ => return None,
        };
        Some(Self { bits, curve })
    }

    pub(crate) fn max(self) -> i32 {
        (1 << self.bits) - 1
    }

    pub(crate) fn run(self, rgb: &[u16], y: &mut [u16], uv: &mut [i16]) {
        let cells = y.len() / 4;
        assert!(cells >= 8 && cells * 4 == y.len());
        assert_eq!(Some(rgb.len()), cells.checked_mul(12));
        assert_eq!(uv.len(), cells * 3);
        // SAFETY: new verified AVX2 and the table lengths. The checks
        // above cover every sample of both rows and all three planes.
        unsafe {
            match self.curve {
                Curve::Srgb => {
                    let inverse = gamma::SEGMENTS[((self.bits - 10) / 2) as usize].as_ptr();
                    if self.bits == 10 {
                        // The 8-bit source path hits this 4 KiB table on
                        // every iteration. Use a single gather per vector.
                        static FORWARD10: [i32; 1024] = {
                            let mut table = [0; 1024];
                            let mut i = 0;
                            while i < table.len() {
                                table[i] = gamma::srgb_linear(i, 10);
                                i += 1;
                            }
                            table
                        };
                        blocks::<true, false>(rgb, y, uv, &FORWARD10, inverse, 0);
                    } else {
                        // High bit depths share the scalar 14-bit table.
                        blocks::<true, true>(rgb, y, uv, &[], inverse, 14 - u32::from(self.bits));
                    }
                }
                Curve::Full(t) => {
                    blocks::<false, false>(rgb, y, uv, &t.linear, t.gamma.as_ptr().cast(), 0)
                }
            }
        }
    }
}

#[inline]
#[target_feature(enable = "avx2")]
unsafe fn gray(r: __m256i, g: __m256i, b: __m256i) -> __m256i {
    // The weights total 65536. Even for all-65535 input, the biased
    // sum fits in u32. Extract the high half with a logical shift.
    #[allow(unused_unsafe)]
    unsafe {
        let r = _mm256_mullo_epi32(r, _mm256_set1_epi32(13933));
        let g = _mm256_mullo_epi32(g, _mm256_set1_epi32(46871));
        let b = _mm256_mullo_epi32(b, _mm256_set1_epi32(4732));
        let rg = _mm256_add_epi32(r, g);
        let blue = _mm256_add_epi32(b, _mm256_set1_epi32(32768));
        _mm256_srli_epi32::<16>(_mm256_add_epi32(rg, blue))
    }
}

#[inline]
#[target_feature(enable = "avx2")]
unsafe fn encode<const SRGB: bool>(x: __m256i, inverse: *const i32) -> __m256i {
    // SAFETY: gray and the rounded mean are in 0..=65535. The sRGB
    // segment index is at most 511. A full-table gather always begins
    // at an even index <= 65534, so both halves are readable even for
    // the last sample. Gather permits unaligned memory.
    unsafe {
        if SRGB {
            let i = _mm256_srli_epi32::<7>(x);
            let pair = _mm256_i32gather_epi32::<4>(inverse, i);
            let frac = _mm256_and_si256(x, _mm256_set1_epi32(127));
            let factor = _mm256_or_si256(frac, _mm256_set1_epi32(64 << 16));
            // (b-a)*frac + (2*a+1)*64, with the upstream Q7 rounding.
            _mm256_srli_epi32::<7>(_mm256_madd_epi16(factor, pair))
        } else {
            let even = _mm256_and_si256(x, _mm256_set1_epi32(65534));
            let pair = _mm256_i32gather_epi32::<2>(inverse, even);
            let shift = _mm256_and_si256(_mm256_slli_epi32::<4>(x), _mm256_set1_epi32(16));
            _mm256_and_si256(_mm256_srlv_epi32(pair, shift), _mm256_set1_epi32(65535))
        }
    }
}

#[inline]
#[target_feature(enable = "avx2")]
unsafe fn decode<const WIDE: bool>(
    p: *const u16,
    linear: &[i32],
    shift: u32,
) -> (__m256i, __m256i) {
    // SAFETY: the caller supplies 16 samples. The wide gather reads
    // two consecutive u16s (including the guard at 16384 if needed).
    // The other kernels index a nonempty power-of-two i32 table. Both
    // paths mask the input indices before addressing memory.
    unsafe {
        let pair = _mm256_loadu_si256(p.cast());
        if WIDE {
            // A 12-bit code points to every fourth 14-bit entry.
            let idx = _mm256_sll_epi16(pair, _mm_cvtsi32_si128(shift as i32));
            let lo = _mm256_and_si256(idx, _mm256_set1_epi32(16383));
            let hi = _mm256_and_si256(_mm256_srli_epi32::<16>(idx), _mm256_set1_epi32(16383));
            let a = _mm256_i32gather_epi32::<2>(gamma::FORWARD.as_ptr().cast(), lo);
            let b = _mm256_i32gather_epi32::<2>(gamma::FORWARD.as_ptr().cast(), hi);
            return (
                _mm256_and_si256(a, _mm256_set1_epi32(65535)),
                _mm256_and_si256(b, _mm256_set1_epi32(65535)),
            );
        }
        let mask = _mm256_set1_epi32((linear.len() - 1) as i32);
        let lo = _mm256_and_si256(pair, mask);
        let hi = _mm256_and_si256(_mm256_srli_epi32::<16>(pair), mask);
        (
            _mm256_i32gather_epi32::<4>(linear.as_ptr(), lo),
            _mm256_i32gather_epi32::<4>(linear.as_ptr(), hi),
        )
    }
}

#[inline]
#[target_feature(enable = "avx2")]
unsafe fn row<const SRGB: bool, const WIDE: bool>(
    rgb: *const u16,
    y: *mut u16,
    w: usize,
    linear: &[i32],
    inverse: *const i32,
    shift: u32,
) -> [__m256i; 3] {
    // SAFETY: each of the three channels and the output contain 16
    // samples at this position. blocks supplies the matching inverse.
    unsafe {
        let (r0, r1) = decode::<WIDE>(rgb, linear, shift);
        let (g0, g1) = decode::<WIDE>(rgb.add(w), linear, shift);
        let (b0, b1) = decode::<WIDE>(rgb.add(2 * w), linear, shift);
        let even = encode::<SRGB>(gray(r0, g0, b0), inverse);
        let odd = encode::<SRGB>(gray(r1, g1, b1), inverse);
        let pairs = _mm256_blend_epi16::<0xaa>(even, _mm256_slli_epi32::<16>(odd));
        _mm256_storeu_si256(y.cast(), pairs);
        [
            _mm256_add_epi32(r0, r1),
            _mm256_add_epi32(g0, g1),
            _mm256_add_epi32(b0, b1),
        ]
    }
}

#[inline]
#[target_feature(enable = "avx2")]
unsafe fn mean<const SRGB: bool>(a: __m256i, b: __m256i, inverse: *const i32) -> __m256i {
    // SAFETY: each sum holds two linear samples in 0..=65535. The
    // rounded four-way mean is in range for the supplied inverse.
    unsafe {
        let sum = _mm256_add_epi32(_mm256_add_epi32(a, b), _mm256_set1_epi32(2));
        encode::<SRGB>(_mm256_srli_epi32::<2>(sum), inverse)
    }
}

#[target_feature(enable = "avx2")]
unsafe fn blocks<const SRGB: bool, const WIDE: bool>(
    rgb: &[u16],
    y: &mut [u16],
    uv: &mut [i16],
    linear: &[i32],
    inverse: *const i32,
    shift: u32,
) {
    let half = y.len() / 4;
    let w = 2 * half;
    let mut i = 0;
    loop {
        // SAFETY: i <= half-8, hence both rows have 16 visible or padded
        // luma samples per channel and each residual plane has 8 slots.
        // Only the last block may overlap. It repeats identical stores
        // from unchanged inputs and never reads past a row.
        unsafe {
            let x = 2 * i;
            let [r0, g0, b0] = row::<SRGB, WIDE>(
                rgb.as_ptr().add(x),
                y.as_mut_ptr().add(x),
                w,
                linear,
                inverse,
                shift,
            );
            let [r1, g1, b1] = row::<SRGB, WIDE>(
                rgb.as_ptr().add(x + 3 * w),
                y.as_mut_ptr().add(x + w),
                w,
                linear,
                inverse,
                shift,
            );
            let r = mean::<SRGB>(r0, r1, inverse);
            let g = mean::<SRGB>(g0, g1, inverse);
            let b = mean::<SRGB>(b0, b1, inverse);
            let mid = gray(r, g, b);
            for (plane, c) in [r, g, b].into_iter().enumerate() {
                let v = _mm256_sub_epi32(c, mid);
                let packed =
                    _mm_packs_epi32(_mm256_castsi256_si128(v), _mm256_extracti128_si256::<1>(v));
                _mm_storeu_si128(uv.as_mut_ptr().add(plane * half + i).cast(), packed);
            }
        }
        if i + 8 == half {
            return;
        }
        i = (i + 8).min(half - 8);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn inverse_gathers_cover_the_full_u16_domain() {
        if Backend::detect() != Backend::Avx2 {
            return;
        }
        // SAFETY: AVX2 was detected above. Every lookup index below
        // is in the complete u16 domain. Both local rows have eight lanes.
        unsafe { check_inverse() }
    }

    #[target_feature(enable = "avx2")]
    unsafe fn check_inverse() {
        let full: Vec<_> = (0..=u16::MAX).map(|x| x.wrapping_mul(397)).collect();
        for base in (0..gamma::LEVELS).step_by(8) {
            let x: [i32; 8] = std::array::from_fn(|i| (base + i) as i32);
            let mut actual = [0i32; 8];
            // SAFETY: all eight codes fit in u16, and both tested
            // table formats have their full expected lengths.
            unsafe {
                let indices = _mm256_loadu_si256(x.as_ptr().cast());
                let a = encode::<false>(indices, full.as_ptr().cast());
                _mm256_storeu_si256(actual.as_mut_ptr().cast(), a);
                assert_eq!(actual, x.map(|i| i32::from(full[i as usize])));
                for (j, table) in gamma::SEGMENTS.iter().enumerate() {
                    let a = encode::<true>(indices, table.as_ptr());
                    _mm256_storeu_si256(actual.as_mut_ptr().cast(), a);
                    let bits = 10 + 2 * j as u8;
                    assert_eq!(
                        actual,
                        x.map(|i| i32::from(gamma::srgb_gamma(i as u16, bits)))
                    );
                }
            }
        }
    }
}
