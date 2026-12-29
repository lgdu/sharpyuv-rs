// SPDX-License-Identifier: BSD-3-Clause
//! AArch64 NEON row kernels.
use std::arch::aarch64::*;

#[target_feature(enable = "neon")]
pub(super) unsafe fn filter(cur: &[i16], adj: &[i16], gray: &[u16], out: &mut [u16], max: i32) {
    let mut i = 0;
    // SAFETY: the caller verified the CPU feature (unsafe intrinsic on Rust 1.85).
    #[allow(unused_unsafe)]
    let limit = unsafe { vdupq_n_s16(max as i16) };
    // See Kernels::interpolate for the ten-bit bounds and rounding.
    if max == 1023 {
        while i + 8 < cur.len() {
            // SAFETY: i+8 is available in each chroma slice. Two
            // disjoint eight-sample stores cover 16 luma samples.
            unsafe {
                let vertical = |x: usize| {
                    let a = vld1q_s16(cur.as_ptr().add(x));
                    let b = vld1q_s16(adj.as_ptr().add(x));
                    vmlaq_n_s16(b, a, 3)
                };
                let a = vertical(i);
                let b = vertical(i + 1);
                let mid = vhaddq_s16(a, b);
                let p = vrshrq_n_s16::<3>(vqaddq_s16(a, mid));
                let q = vrshrq_n_s16::<3>(vqaddq_s16(b, mid));
                let pairs = vzipq_s16(p, q);
                let mut store = |x: usize, delta| {
                    let y = vreinterpretq_s16_u16(vld1q_u16(gray.as_ptr().add(x)));
                    let clipped = vminq_s16(limit, vmaxq_s16(vdupq_n_s16(0), vaddq_s16(y, delta)));
                    vst1q_u16(out.as_mut_ptr().add(x), vreinterpretq_u16_s16(clipped));
                };
                store(2 * i, pairs.0);
                store(2 * i + 8, pairs.1);
            }
            i += 8;
        }
    }
    while i + 4 < cur.len() {
        // SAFETY: the last overlapping four-sample load ends at i+4.
        // Eight Y values and outputs fit in the corresponding pixel rows.
        unsafe {
            let vertical = |x: usize| {
                let a = vld1_s16(cur.as_ptr().add(x));
                let b = vld1_s16(adj.as_ptr().add(x));
                vmlal_n_s16(vmovl_s16(b), a, 3)
            };
            let a = vertical(i);
            let b = vertical(i + 1);
            let common = vaddq_s32(a, b);
            let blend = |v| vrshrn_n_s32::<4>(vaddq_s32(common, vshlq_n_s32::<1>(v)));
            let pairs = vzip_s16(blend(a), blend(b));
            let y = vreinterpretq_s16_u16(vld1q_u16(gray.as_ptr().add(2 * i)));
            let values = vqaddq_s16(y, vcombine_s16(pairs.0, pairs.1));
            let clipped = vminq_s16(limit, vmaxq_s16(vdupq_n_s16(0), values));
            vst1q_u16(out.as_mut_ptr().add(2 * i), vreinterpretq_u16_s16(clipped));
        }
        i += 4;
    }
    super::filter_scalar::<false>(&cur[i..], &adj[i..], &gray[2 * i..], &mut out[2 * i..], max);
}

#[target_feature(enable = "neon")]
pub(super) unsafe fn luma(best: &mut [u16], target: &[u16], computed: &[u16], max: i32) -> u64 {
    let mut i = 0;
    // SAFETY: the caller verified the CPU feature (unsafe intrinsic on Rust 1.85).
    #[allow(unused_unsafe)]
    let mut sum = unsafe { vdupq_n_u64(0) };
    // SAFETY: the caller verified the CPU feature (unsafe intrinsic on Rust 1.85).
    #[allow(unused_unsafe)]
    let limit = unsafe { vdupq_n_s16(max as i16) };
    while i + 8 <= best.len() {
        // SAFETY: the caller checked all three lengths, eight samples remain.
        unsafe {
            let t = vld1q_u16(target.as_ptr().add(i));
            let c = vld1q_u16(computed.as_ptr().add(i));
            let y = vld1q_u16(best.as_ptr().add(i));
            let v = vreinterpretq_s16_u16(vaddq_u16(y, vsubq_u16(t, c)));
            let clipped = vminq_s16(limit, vmaxq_s16(vdupq_n_s16(0), v));
            vst1q_u16(best.as_mut_ptr().add(i), vreinterpretq_u16_s16(clipped));
            sum = vpadalq_u32(sum, vpaddlq_u16(vabdq_u16(t, c)));
        }
        i += 8;
    }
    // SAFETY: NEON is enabled by the dispatch guard (Rust 1.85).
    #[allow(unused_unsafe)]
    let residual = unsafe { vaddvq_u64(sum) };
    residual + super::luma_scalar(&mut best[i..], &target[i..], &computed[i..], max)
}

#[target_feature(enable = "neon")]
pub(super) unsafe fn chroma(best: &mut [i16], target: &[i16], computed: &[i16]) {
    let mut i = 0;
    while i + 8 <= best.len() {
        // SAFETY: equal lengths and eight i16 values available at i.
        unsafe {
            let a = vld1q_s16(target.as_ptr().add(i));
            let b = vld1q_s16(computed.as_ptr().add(i));
            let old = vld1q_s16(best.as_ptr().add(i));
            vst1q_s16(best.as_mut_ptr().add(i), vaddq_s16(old, vsubq_s16(a, b)));
        }
        i += 8;
    }
    super::chroma_scalar(&mut best[i..], &target[i..], &computed[i..]);
}

/// Eight 4:2:0 cells per iteration. Keep the signed matrix operations
/// at 32 bits just like the scalar wrapping multiply and add operations.
#[target_feature(enable = "neon")]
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
    // SAFETY: Projector verified NEON and the complete eight-cell prefix.
    // Each iteration reads 8 residuals per plane and 16 gray samples per
    // row. The sealed Sample type is u8 or u16, and each store covers
    // exactly eight samples in one of the four disjoint output slices.
    unsafe {
        let gain = m.luma_gain();
        let shift = vdupq_n_s32(-i32::from(m.shift));
        let limit = vdupq_n_u16(m.max as u16);
        let pack = |a: int32x4_t, b: int32x4_t| {
            let lo = vqmovun_s32(vshlq_s32(a, shift));
            vqmovun_high_s32(lo, vshlq_s32(b, shift))
        };
        let store = |dst: *mut O, samples: uint16x8_t| {
            if size_of::<O>() == 1 {
                vst1_u8(dst.cast(), vqmovn_u16(samples));
            } else {
                vst1q_u16(dst.cast(), vminq_u16(samples, limit));
            }
        };
        for i in (0..cells).step_by(8) {
            let load = |src: &[i16]| {
                let x = vld1q_s16(src.as_ptr().add(i));
                [vmovl_s16(vget_low_s16(x)), vmovl_high_s16(x)]
            };
            let (r, g, b) = (load(r), load(g), load(b));
            let dot = |axis: usize, j: usize| {
                let [cr, cg, cb, bias] = m.rows[axis];
                let a = vmlaq_n_s32(vdupq_n_s32(bias), r[j], cr);
                vmlaq_n_s32(vmlaq_n_s32(a, g[j], cg), b[j], cb)
            };
            store(u.as_mut_ptr().add(i), pack(dot(1, 0), dot(1, 1)));
            store(v.as_mut_ptr().add(i), pack(dot(2, 0), dot(2, 1)));
            for j in 0..2 {
                let base = dot(0, j);
                let lo = vzip1q_s32(base, base);
                let hi = vzip2q_s32(base, base);
                let x = 2 * i + 8 * j;
                for (src, dst) in gray.iter().zip(luma.iter_mut()) {
                    let y = vld1q_u16(src.as_ptr().add(x));
                    let a = vreinterpretq_s32_u32(vmovl_u16(vget_low_u16(y)));
                    let b = vreinterpretq_s32_u32(vmovl_high_u16(y));
                    let out = pack(vmlaq_n_s32(lo, a, gain), vmlaq_n_s32(hi, b, gain));
                    store(dst.as_mut_ptr().add(x), out);
                }
            }
        }
    }
}
