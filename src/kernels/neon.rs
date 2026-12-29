// SPDX-License-Identifier: BSD-3-Clause
//! AArch64 NEON row kernels.
use std::arch::aarch64::*;

#[target_feature(enable = "neon")]
pub(super) unsafe fn filter(cur: &[i16], adj: &[i16], gray: &[u16], out: &mut [u16], max: i32) {
    let mut i = 0;
    // SAFETY: the caller verified the CPU feature (unsafe intrinsic on Rust 1.85).
    #[allow(unused_unsafe)]
    let limit = unsafe { vdupq_n_s16(max as i16) };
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
