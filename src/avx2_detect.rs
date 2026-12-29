// SPDX-License-Identifier: BSD-3-Clause
//! A new converter process needs one x86 feature decision. In a virtual
//! machine, querying unrelated CPUID leaves can dominate a thumbnail.

#[cfg(not(all(target_arch = "x86_64", target_os = "linux", not(miri))))]
pub(super) fn available() -> bool {
    std::is_x86_feature_detected!("avx2")
}

#[cfg(all(target_arch = "x86_64", target_os = "linux", not(miri)))]
pub(super) fn available() -> bool {
    use std::sync::OnceLock;
    static AVX2: OnceLock<bool> = OnceLock::new();
    cfg!(target_feature = "avx2") || *AVX2.get_or_init(linux::detect)
}

#[cfg(all(target_arch = "x86_64", target_os = "linux", not(miri)))]
mod linux {
    use std::arch::x86_64::{__cpuid, __cpuid_count, _xgetbv};

    // CPUID.01H:ECX must report XSAVE, OSXSAVE and AVX. CPUID.07H.0:EBX
    // bit 5 indicates AVX2. XCR0 bits 1 and 2 enable XMM and YMM state.
    const SAVE_AND_AVX: u32 = (1 << 26) | (1 << 27) | (1 << 28);
    const AVX2: u32 = 1 << 5;
    const XMM_YMM: u64 = (1 << 1) | (1 << 2);

    fn enabled(ecx: u32, ebx: u32, xcr0: impl FnOnce() -> u64) -> bool {
        ecx & SAVE_AND_AVX == SAVE_AND_AVX && ebx & AVX2 != 0 && xcr0() & XMM_YMM == XMM_YMM
    }

    pub(super) fn detect() -> bool {
        // SAFETY: CPUID is part of x86-64. Check the maximum basic leaf
        // before requesting leaf 7, subleaf 0. Rust 1.85 requires unsafe.
        #[allow(unused_unsafe)]
        let (ecx, ebx) = unsafe {
            if __cpuid(0).eax < 7 {
                return false;
            }
            (__cpuid(1).ecx, __cpuid_count(7, 0).ebx)
        };
        // SAFETY: enabled calls this closure only after verifying both
        // hardware XSAVE and OSXSAVE. XCR0 is then a valid register.
        enabled(ecx, ebx, || unsafe { _xgetbv(0) })
    }

    #[cfg(test)]
    mod tests {
        use super::*;

        #[test]
        fn dispatch_matches_standard_detection() {
            assert_eq!(
                super::super::available(),
                std::is_x86_feature_detected!("avx2")
            );
        }

        #[test]
        fn require_os_and_cpu_support_before_reading_xcr0() {
            let never = || panic!("XGETBV must not run without the required features");
            for missing in [26, 27, 28] {
                assert!(!enabled(u32::MAX ^ (1 << missing), u32::MAX, never));
            }
            assert!(!enabled(u32::MAX, !AVX2, never));
            for state in 0..8 {
                assert_eq!(enabled(SAVE_AND_AVX, AVX2, || state), state & 6 == 6);
            }
        }
    }
}
