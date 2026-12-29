// SPDX-License-Identifier: BSD-3-Clause
//! AVX2 row kernels. Each interpolation lane carries one pair of pixels.
#[cfg(target_arch = "x86")]
use std::arch::x86::*;
#[cfg(target_arch = "x86_64")]
use std::arch::x86_64::*;

pub(super) mod measure;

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
    if max == 1023 {
        while i + 16 < cur.len() {
            // SAFETY: the last overlapping chroma load ends at i+16,
            // and both luma slices contain the next 32 samples.
            unsafe {
                let vert = |j: usize| {
                    let a = _mm256_loadu_si256(cur.as_ptr().add(j).cast());
                    let b = _mm256_loadu_si256(adj.as_ptr().add(j).cast());
                    _mm256_add_epi16(b, _mm256_add_epi16(a, _mm256_slli_epi16::<1>(a)))
                };
                let a = vert(i);
                let b = vert(i + 1);
                // The bounds and half-sum identity are documented on
                // Kernels::interpolate. AND plus arithmetic-shifted XOR
                // computes the signed floor average without overflow.
                let mid = _mm256_add_epi16(
                    _mm256_and_si256(a, b),
                    _mm256_srai_epi16::<1>(_mm256_xor_si256(a, b)),
                );
                // mulhrs with 4096 performs the rounded division by 8.
                let l = _mm256_mulhrs_epi16(_mm256_adds_epi16(a, mid), _mm256_set1_epi16(4096));
                let r = _mm256_mulhrs_epi16(_mm256_adds_epi16(b, mid), _mm256_set1_epi16(4096));
                let x = _mm256_unpacklo_epi16(l, r);
                let z = _mm256_unpackhi_epi16(l, r);
                let mut store = |at: usize, delta| {
                    let y = _mm256_loadu_si256(gray.as_ptr().add(at).cast());
                    let v = _mm256_add_epi16(y, delta);
                    let raw = _mm256_min_epi16(_mm256_max_epi16(_mm256_setzero_si256(), v), limit);
                    _mm256_storeu_si256(out.as_mut_ptr().add(at).cast(), raw);
                };
                store(2 * i, _mm256_permute2x128_si256::<0x20>(x, z));
                store(2 * i + 16, _mm256_permute2x128_si256::<0x31>(x, z));
            }
            i += 16;
        }
    }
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

/// Project eight chroma cells and their two 16-pixel luma rows at a time.
/// Use wrapping i32 math even when a custom matrix would fit narrower lanes.
#[target_feature(enable = "avx2")]
pub(super) unsafe fn project<O: crate::Sample>(
    rows: super::OutputRows<'_, O>,
    m: &crate::matrix::Scaled,
    cells: usize,
) {
    let super::OutputRows {
        residuals: [r, g, b],
        gray,
        mut luma,
        chroma: [u, v],
    } = rows;
    // SAFETY: Projector checked AVX2 and the complete eight-cell prefix.
    // Each iteration reads 8 i16 values from each residual row and 16
    // u16 values from each gray row. Sample is sealed to u8 and u16.
    // Unaligned stores write exactly 8 or 16 samples of the chosen size.
    unsafe {
        let bytes = size_of::<O>() == 1;
        let shift = _mm_cvtsi32_si128(i32::from(m.shift));
        let max = _mm256_set1_epi16(m.max as i16);
        let gain = _mm256_set1_epi32(m.luma_gain());
        let coefficients = m.rows.map(|row| row.map(|x| _mm256_set1_epi32(x)));
        let pack = |a: __m256i, b: __m256i| {
            let a = _mm256_sra_epi32(a, shift);
            let b = _mm256_sra_epi32(b, shift);
            if bytes {
                // The final unsigned byte pack expects signed words.
                _mm256_packs_epi32(a, b)
            } else {
                _mm256_min_epu16(_mm256_packus_epi32(a, b), max)
            }
        };
        let narrow = |y: __m256i| {
            _mm_packus_epi16(_mm256_castsi256_si128(y), _mm256_extracti128_si256::<1>(y))
        };
        for i in (0..cells).step_by(8) {
            let load =
                |src: &[i16]| _mm256_cvtepi16_epi32(_mm_loadu_si128(src.as_ptr().add(i).cast()));
            let (r, g, b) = (load(r), load(g), load(b));
            let dot = |axis: usize| {
                let [cr, cg, cb, bias] = coefficients[axis];
                let rg = _mm256_add_epi32(_mm256_mullo_epi32(cr, r), _mm256_mullo_epi32(cg, g));
                _mm256_add_epi32(rg, _mm256_add_epi32(_mm256_mullo_epi32(cb, b), bias))
            };
            // Packs operate within 128-bit lanes. Gather U and V into
            // separate halves before storing the two planes.
            let uv = _mm256_permute4x64_epi64::<0xd8>(pack(dot(1), dot(2)));
            if bytes {
                let uv = narrow(uv);
                _mm_storel_epi64(u.as_mut_ptr().add(i).cast(), uv);
                _mm_storel_epi64(v.as_mut_ptr().add(i).cast(), _mm_srli_si128::<8>(uv));
            } else {
                _mm_storeu_si128(u.as_mut_ptr().add(i).cast(), _mm256_castsi256_si128(uv));
                _mm_storeu_si128(
                    v.as_mut_ptr().add(i).cast(),
                    _mm256_extracti128_si256::<1>(uv),
                );
            }
            // Each chroma cell contributes the same base to four Y samples.
            // Unpacking both sources in lane order makes pack restore raster order.
            let base = dot(0);
            let lo = _mm256_unpacklo_epi32(base, base);
            let hi = _mm256_unpackhi_epi32(base, base);
            for (src, dst) in gray.iter().zip(luma.iter_mut()) {
                let y = _mm256_loadu_si256(src.as_ptr().add(2 * i).cast());
                let a = _mm256_unpacklo_epi16(y, _mm256_setzero_si256());
                let b = _mm256_unpackhi_epi16(y, _mm256_setzero_si256());
                let out = pack(
                    _mm256_add_epi32(lo, _mm256_mullo_epi32(gain, a)),
                    _mm256_add_epi32(hi, _mm256_mullo_epi32(gain, b)),
                );
                if bytes {
                    _mm_storeu_si128(dst.as_mut_ptr().add(2 * i).cast(), narrow(out));
                } else {
                    _mm256_storeu_si256(dst.as_mut_ptr().add(2 * i).cast(), out);
                }
            }
        }
    }
}
