// SPDX-License-Identifier: BSD-3-Clause
//! libwebp's additional (non-public) SharpYUV entry point. Keep its
//! process-wide settings entirely separate from the Rust API.
use sharpyuv::{Arithmetic, Backend, Options};
use std::ffi::c_int;
use std::sync::Mutex;

type VP8CPUInfo = unsafe extern "C" fn(c_int) -> c_int;

#[derive(Clone, Copy)]
struct Dispatch {
    // No explicit initialization means automatic dispatch. Some(0) means
    // the caller explicitly passed NULL. Never call a saved address.
    callback: Option<usize>,
    backend: Backend,
    arithmetic: Arithmetic,
}

static DISPATCH: Mutex<Dispatch> = Mutex::new(Dispatch {
    callback: None,
    backend: Backend::Auto,
    arithmetic: Arithmetic::Native,
});

// CPUFeature values from libwebp 1.6.0 src/dsp/cpu.h. The callback can
// restrict the available kernels, but cannot enable unsupported instructions.
fn select(allowed: impl Fn(c_int) -> bool) -> (Backend, Arithmetic) {
    #[cfg(any(target_arch = "x86", target_arch = "x86_64"))]
    {
        const SSE2: c_int = 0;
        const AVX2: c_int = 5;
        if std::is_x86_feature_detected!("sse2") && allowed(SSE2) {
            let backend = if Backend::detect() == Backend::Avx2 && allowed(AVX2) {
                Backend::Avx2
            } else {
                Backend::Scalar
            };
            return (backend, Arithmetic::Native);
        }
    }
    #[cfg(target_arch = "aarch64")]
    {
        const NEON: c_int = 6;
        // Upstream's default NEON build omits the C kernels entirely.
        if Backend::detect() == Backend::Neon
            && (!cfg!(feature = "neon-scalar-fallback") || allowed(NEON))
        {
            return (Backend::Neon, Arithmetic::Native);
        }
    }
    #[cfg(not(any(target_arch = "x86", target_arch = "x86_64", target_arch = "aarch64")))]
    let _ = allowed;
    (Backend::Scalar, Arithmetic::Wide)
}

/// # Safety
/// A non-null callback must implement VP8CPUInfo, remain callable until
/// this function returns and, as in libwebp, must not reenter SharpYUV.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn SharpYuvInit(cpu_info: Option<VP8CPUInfo>) {
    let callback = Some(cpu_info.map_or(0, |f| f as usize));
    let mut state = DISPATCH.lock().unwrap_or_else(|e| e.into_inner());
    if state.callback != callback {
        let (backend, arithmetic) = select(|feature| {
            // SAFETY: use only the supplied function and valid CPUFeature
            // discriminants during this initialization call.
            cpu_info.is_some_and(|f| unsafe { f(feature) != 0 })
        });
        *state = Dispatch {
            callback,
            backend,
            arithmetic,
        };
    }
}

// Copy once per conversion and release the lock before processing any rows.
pub(super) fn options() -> Options {
    let state = *DISPATCH.lock().unwrap_or_else(|e| e.into_inner());
    Options {
        backend: state.backend,
        arithmetic: state.arithmetic,
        ..Options::default()
    }
}
