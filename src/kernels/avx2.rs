// SPDX-License-Identifier: BSD-3-Clause
//! AVX2 row kernels. Each interpolation lane carries one pair of pixels.
#[cfg(target_arch = "x86")]
use std::arch::x86::*;
#[cfg(target_arch = "x86_64")]
use std::arch::x86_64::*;

#[target_feature(enable = "avx2")]
pub(super) unsafe fn filter<const SSE: bool>(
    cur: &[i16],
    adj: &[i16],
    gray: &[u16],
    out: &mut [u16],
    max: i32,
) {
    let mut i = 0;
    // SAFETY: the caller verified the CPU feature (unsafe intrinsic on Rust 1.85).
    #[allow(unused_unsafe)]
    let limit = unsafe { _mm256_set1_epi16(max as i16) };
    // SAFETY: the caller verified the CPU feature (unsafe intrinsic on Rust 1.85).
    #[allow(unused_unsafe)]
    let round = unsafe { _mm256_set1_epi32(8) };
    while i + 8 < cur.len() {
        // SAFETY: i+8 is a readable neighbour in both rows. The caller
        // provides 2*(cur.len()-1) Y samples and the same number of outputs.
        unsafe {
            let vertical = |x: usize| {
                let a = _mm256_cvtepi16_epi32(_mm_loadu_si128(cur.as_ptr().add(x).cast()));
                let b = _mm256_cvtepi16_epi32(_mm_loadu_si128(adj.as_ptr().add(x).cast()));
                _mm256_add_epi32(_mm256_add_epi32(a, b), _mm256_slli_epi32::<1>(a))
            };
            let a = vertical(i);
            let b = vertical(i + 1);
            let common = _mm256_add_epi32(_mm256_add_epi32(a, b), round);
            let blend =
                |v| _mm256_srai_epi32::<4>(_mm256_add_epi32(common, _mm256_slli_epi32::<1>(v)));
            let pairs = _mm256_blend_epi16::<0xaa>(blend(a), _mm256_slli_epi32::<16>(blend(b)));
            let y = _mm256_loadu_si256(gray.as_ptr().add(2 * i).cast());
            let values = if SSE {
                _mm256_add_epi16(y, pairs)
            } else {
                _mm256_adds_epi16(y, pairs)
            };
            let clipped = _mm256_min_epi16(limit, _mm256_max_epi16(_mm256_setzero_si256(), values));
            _mm256_storeu_si256(out.as_mut_ptr().add(2 * i).cast(), clipped);
        }
        i += 8;
    }
    super::filter_scalar::<SSE>(&cur[i..], &adj[i..], &gray[2 * i..], &mut out[2 * i..], max);
}

#[target_feature(enable = "avx2")]
pub(super) unsafe fn luma(best: &mut [u16], target: &[u16], computed: &[u16], max: i32) -> u64 {
    let mut i = 0;
    // SAFETY: the caller verified the CPU feature (unsafe intrinsic on Rust 1.85).
    #[allow(unused_unsafe)]
    let mut sum = unsafe { _mm256_setzero_si256() };
    // SAFETY: the caller verified the CPU feature (unsafe intrinsic on Rust 1.85).
    #[allow(unused_unsafe)]
    let limit = unsafe { _mm256_set1_epi16(max as i16) };
    while i + 16 <= best.len() {
        // SAFETY: all slices have best.len() elements and contain this vector.
        unsafe {
            let t = _mm256_loadu_si256(target.as_ptr().add(i).cast());
            let c = _mm256_loadu_si256(computed.as_ptr().add(i).cast());
            let y = _mm256_loadu_si256(best.as_ptr().add(i).cast());
            let delta = _mm256_sub_epi16(t, c);
            let new_y = _mm256_add_epi16(y, delta);
            let clipped = _mm256_min_epi16(limit, _mm256_max_epi16(_mm256_setzero_si256(), new_y));
            _mm256_storeu_si256(best.as_mut_ptr().add(i).cast(), clipped);
            let partial = _mm256_madd_epi16(_mm256_abs_epi16(delta), _mm256_set1_epi16(1));
            // Widen to u64 before accumulating across arbitrarily long rows.
            let wide = _mm256_add_epi64(
                _mm256_srli_epi64::<32>(partial),
                _mm256_and_si256(partial, _mm256_set1_epi64x(0xffff_ffff)),
            );
            sum = _mm256_add_epi64(sum, wide);
        }
        i += 16;
    }
    let mut lanes = [0u64; 4];
    // SAFETY: the array contains exactly 32 bytes.
    unsafe {
        _mm256_storeu_si256(lanes.as_mut_ptr().cast(), sum);
    }
    lanes.iter().sum::<u64>()
        + super::luma_scalar(&mut best[i..], &target[i..], &computed[i..], max)
}

#[target_feature(enable = "avx2")]
pub(super) unsafe fn chroma(best: &mut [i16], target: &[i16], computed: &[i16]) {
    let mut i = 0;
    while i + 16 <= best.len() {
        // SAFETY: equal lengths and 16 more i16 values available at i.
        unsafe {
            let a = _mm256_loadu_si256(target.as_ptr().add(i).cast());
            let b = _mm256_loadu_si256(computed.as_ptr().add(i).cast());
            let old = _mm256_loadu_si256(best.as_ptr().add(i).cast());
            _mm256_storeu_si256(
                best.as_mut_ptr().add(i).cast(),
                _mm256_add_epi16(old, _mm256_sub_epi16(a, b)),
            );
        }
        i += 16;
    }
    super::chroma_scalar(&mut best[i..], &target[i..], &computed[i..]);
}
