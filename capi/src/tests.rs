// SPDX-License-Identifier: BSD-3-Clause
use super::*;
use cpu::SharpYuvInit;
use sharpyuv::{Arithmetic, Backend};
use std::mem::offset_of;
use std::sync::{
    Barrier,
    atomic::{AtomicUsize, Ordering},
};

#[test]
fn c_layout_and_version_contract() {
    assert_eq!((size_of::<Matrix>(), align_of::<Matrix>()), (48, 4));
    assert_eq!(
        (
            size_of::<SharpYuvColorSpace>(),
            align_of::<SharpYuvColorSpace>()
        ),
        (16, 4)
    );
    assert_eq!(offset_of!(SharpYuvColorSpace, kr), 0);
    assert_eq!(offset_of!(SharpYuvColorSpace, kb), 4);
    assert_eq!(offset_of!(SharpYuvColorSpace, depth), 8);
    assert_eq!(offset_of!(SharpYuvColorSpace, range), 12);
    let word = size_of::<*const Matrix>();
    assert_eq!(
        (size_of::<SharpYuvOptions>(), align_of::<SharpYuvOptions>()),
        (2 * word, word)
    );
    assert_eq!(offset_of!(SharpYuvOptions, matrix), 0);
    assert_eq!(offset_of!(SharpYuvOptions, transfer), word);

    assert_eq!(SharpYuvGetVersion(), 0x0004_0002);
    assert!(SharpYuvGetConversionMatrix(5).is_null());
    let matrix = SharpYuvGetConversionMatrix(0);
    let mut opts = SharpYuvOptions {
        matrix: ptr::null(),
        transfer: 0,
    };
    // SAFETY: the preset is static and opts is writable. Null arguments
    // are explicitly supported by the version-checked initializer.
    unsafe {
        assert_eq!(
            SharpYuvOptionsInitInternal(ptr::null(), &mut opts, VERSION),
            0
        );
        assert_eq!(
            SharpYuvOptionsInitInternal(matrix, ptr::null_mut(), VERSION),
            0
        );
        for version in [0x0104_0002, 0x0003_0002] {
            assert_eq!(SharpYuvOptionsInitInternal(matrix, &mut opts, version), 0);
        }
        assert_eq!(
            SharpYuvOptionsInitInternal(matrix, &mut opts, 0x0004_ffff),
            1
        );
    }
    assert_eq!(opts.matrix, matrix);
    assert_eq!(opts.transfer, 13);
}

fn sample() -> [u8; 12] {
    let pixels = [255u8, 0, 0, 0, 0, 255].repeat(4);
    let mut out = [0u8; 12];
    let rgb = pixels.as_ptr();
    let y = out.as_mut_ptr();
    // SAFETY: 4x2 packed RGB and disjoint 8-, 2-, 2-byte output planes.
    let ok = unsafe {
        SharpYuvConvert(
            rgb.cast(),
            rgb.add(1).cast(),
            rgb.add(2).cast(),
            3,
            12,
            8,
            y.cast(),
            4,
            y.add(8).cast(),
            2,
            y.add(10).cast(),
            2,
            8,
            4,
            2,
            &Matrix::WEBP,
        )
    };
    assert_eq!(ok, 1);
    out
}

fn parallel(init: impl Fn() + Sync) -> [u8; 12] {
    let barrier = Barrier::new(4);
    let concurrent = std::thread::scope(|scope| {
        let handles: [_; 4] = std::array::from_fn(|_| {
            scope.spawn(|| {
                barrier.wait();
                init();
                sample()
            })
        });
        handles.map(|h| h.join().unwrap())
    });
    let serial = sample();
    assert_eq!(concurrent, [serial; 4]);
    serial
}

// This is the only test in this process that changes the C callback.
#[test]
fn cold_start_repeated_init_and_policy_switches() {
    static QUERIES: AtomicUsize = AtomicUsize::new(0);
    extern "C" fn allow(_: c_int) -> c_int {
        QUERIES.fetch_add(1, Ordering::Relaxed);
        1
    }
    extern "C" fn deny(_: c_int) -> c_int {
        0
    }
    extern "C" fn sse2_only(feature: c_int) -> c_int {
        (feature == 0) as c_int
    }
    let policy = || {
        let opts = cpu::options();
        (opts.backend, opts.arithmetic)
    };
    let auto = (Backend::Auto, Arithmetic::Native);
    assert_eq!(policy(), auto);
    let expected = parallel(|| {});
    // SAFETY: all callbacks are static and accept any CPUFeature value.
    unsafe {
        assert_eq!(parallel(|| SharpYuvInit(Some(allow))), expected);
        let queries = QUERIES.load(Ordering::Relaxed);
        let enabled = policy();
        SharpYuvInit(Some(allow));
        assert_eq!(QUERIES.load(Ordering::Relaxed), queries);
        assert_eq!(policy(), enabled);
        SharpYuvInit(Some(sse2_only));
        #[cfg(target_arch = "x86_64")]
        {
            assert_eq!(enabled, (Backend::detect(), Arithmetic::Native));
            assert_eq!(queries, 1 + usize::from(Backend::detect() == Backend::Avx2));
            assert_eq!(policy(), (Backend::Scalar, Arithmetic::Native));
        }
        SharpYuvInit(Some(deny));
        let disabled = policy();
        #[cfg(all(target_arch = "aarch64", not(feature = "neon-scalar-fallback")))]
        assert_eq!(disabled, enabled);
        #[cfg(any(not(target_arch = "aarch64"), feature = "neon-scalar-fallback"))]
        assert_eq!(disabled, (Backend::Scalar, Arithmetic::Wide));
        SharpYuvInit(Some(allow));
        assert_eq!(policy(), enabled);
        SharpYuvInit(None);
        assert_eq!(parallel(|| {}), expected);
        assert_eq!(policy(), disabled);
        let rust = Options::default();
        assert_eq!((rust.backend, rust.arithmetic), auto);
        SharpYuvInit(Some(allow));
        assert_eq!(policy(), enabled);
        assert_eq!(QUERIES.load(Ordering::Relaxed), 3 * queries);
    }
}

// Exercise the ABI with holes that really are uninitialized, including
// the byte between pixels. The final row ends at its last visible byte.
#[test]
fn argb_visible_samples_only_and_disjoint_output_rows() {
    use std::mem::MaybeUninit;
    for (w, h) in [
        (1usize, 1usize),
        (1, 7),
        (4, 2),
        (5, 5),
        (35, 13),
        (129, 127),
    ] {
        let cw = w.div_ceil(2);
        let ch = h.div_ceil(2);
        let mut rgb = vec![0u8; 3 * w * h];
        for (i, v) in rgb.iter_mut().enumerate() {
            *v = (i * 19 + i / 5) as u8;
        }
        let mut expected = [vec![0u8; w * h], vec![0; cw * ch], vec![0; cw * ch]];
        let [y, u, v] = &mut expected;
        convert(
            Rgb::packed(&rgb, w, h, 8).unwrap(),
            Yuv420::planar(y, u, v, w, 8),
            Options::default(),
        )
        .unwrap();
        for (pad, reverse) in [(0, false), (13, false), (9, true)] {
            let stride = 4 * w + pad;
            let mut input = vec![MaybeUninit::<u8>::uninit(); stride * (h - 1) + 4 * w - 1];
            for row in 0..h {
                let start = if reverse { h - 1 - row } else { row } * stride;
                for x in 0..w {
                    for k in 0..3 {
                        input[start + 4 * x + 2 - k].write(rgb[3 * (row * w + x) + k]);
                    }
                }
            }
            let origin = input
                .as_ptr()
                .wrapping_add(if reverse { (h - 1) * stride } else { 0 });
            let widths = [w, cw, cw];
            let heights = [h, ch, ch];
            let pitches = [w + pad, cw + 2 * pad, cw + 3 * pad];
            let mut out: [_; 3] = std::array::from_fn(|k| vec![0xd7; 2 + pitches[k] * heights[k]]);
            let starts: [*mut c_void; 3] = std::array::from_fn(|k| {
                let first = if reverse { heights[k] - 1 } else { 0 };
                out[k]
                    .as_mut_ptr()
                    .wrapping_add(1 + first * pitches[k])
                    .cast()
            });
            let signed = |n: usize| if reverse { -(n as i32) } else { n as i32 };
            // SAFETY: all RGB addresses are initialized above. Rows are
            // disjoint in each direction and inside the supplied allocations.
            let status = unsafe {
                SharpYuvConvert(
                    origin.add(2).cast(),
                    origin.add(1).cast(),
                    origin.cast(),
                    4,
                    signed(stride),
                    8,
                    starts[0],
                    signed(pitches[0]),
                    starts[1],
                    signed(pitches[1]),
                    starts[2],
                    signed(pitches[2]),
                    8,
                    w as i32,
                    h as i32,
                    &Matrix::WEBP,
                )
            };
            assert_eq!(status, 1);
            for k in 0..3 {
                let mut reference = vec![0xd7; out[k].len()];
                for (row, data) in expected[k].chunks_exact(widths[k]).enumerate() {
                    let start = 1 + (if reverse { heights[k] - 1 - row } else { row }) * pitches[k];
                    reference[start..start + data.len()].copy_from_slice(data);
                }
                assert_eq!(
                    out[k], reference,
                    "{w}x{h}, pad {pad}, reverse {reverse}, plane {k}"
                );
            }
        }
    }
}
