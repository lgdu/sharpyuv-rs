// SPDX-License-Identifier: BSD-3-Clause
use sharpyuv::{
    Arithmetic, Backend, Error, Matrix, Options, PlaneMut, Range, Rgb, Transfer, Yuv420, convert,
};

const RGB: [u8; 27] = [
    255, 0, 0, 0, 255, 0, 0, 0, 255, 40, 80, 120, 1, 2, 3, 0, 255, 255, 128, 128, 128, 255, 255,
    255, 255, 255, 0,
];

// Direct output of SharpYuvConvert in libwebp 1.6.0 including the replicated edges.
#[test]
fn webp_odd_rgb() {
    let (mut y, mut u, mut v) = ([0u8; 9], [0u8; 4], [0u8; 4]);
    let stats = convert(
        Rgb::packed(&RGB, 3, 3, 8).unwrap(),
        Yuv420::planar(&mut y, &mut u, &mut v, 3, 8),
        Options::default(),
    )
    .unwrap();
    assert_eq!(y, [103, 196, 3, 74, 12, 180, 129, 239, 222]);
    assert_eq!(u, [39, 255, 169, 0]);
    assert_eq!(v, [160, 0, 120, 191]);
    assert_eq!(stats.backend, Backend::detect());
}

#[test]
fn rgb16_to_limited_bt2020_12() {
    let input = RGB.map(|v| v as u16 * 257);
    let mut y = [0u16; 9];
    let (mut u, mut v) = ([0u16; 4], [0u16; 4]);
    let options = Options {
        matrix: Matrix::from_kr_kb(0.2627, 0.0593, 12, Range::Limited).unwrap(),
        ..Options::default()
    };
    convert(
        Rgb::packed(&input, 3, 3, 16).unwrap(),
        Yuv420::planar(&mut y, &mut u, &mut v, 3, 12),
        options,
    )
    .unwrap();
    assert_eq!(y, [1765, 3255, 52, 1302, 319, 2895, 1996, 3743, 3889]);
    assert_eq!(u, [639, 4095, 2705, 0]);
    assert_eq!(v, [2457, 0, 1982, 2769]);
}

#[test]
fn padded_bgra_keeps_output_padding_and_ignores_alpha() {
    let mut src = [255u8; 44];
    for (i, rgb) in RGB.chunks_exact(3).enumerate() {
        let start = (i / 3) * 16 + (i % 3) * 4;
        src[start..start + 3].copy_from_slice(&[rgb[2], rgb[1], rgb[0]]);
        src[start + 3] = i as u8;
    }
    let input = Rgb {
        width: 3,
        height: 3,
        depth: 8,
        step: 4,
        stride: 16,
        channels: [&src[2..], &src[1..], &src],
    };
    let (mut y, mut u, mut v) = ([66u8; 11], [66u8; 5], [66u8; 6]);
    let dst = Yuv420 {
        depth: 8,
        y: PlaneMut {
            stride: 4,
            data: &mut y,
        },
        u: PlaneMut {
            stride: 3,
            data: &mut u,
        },
        v: PlaneMut {
            stride: 4,
            data: &mut v,
        },
    };
    convert(input, dst, Options::default()).unwrap();
    assert_eq!(y, [103, 196, 3, 66, 74, 12, 180, 66, 129, 239, 222]);
    assert_eq!(u, [39, 255, 66, 169, 0]);
    assert_eq!(v, [160, 0, 66, 66, 120, 191]);
}

#[test]
fn color_matrix_constants_and_exceptions() {
    for (kr, kb, range, want) in [
        (0.299, 0.114, Range::Full, Matrix::BT601_FULL),
        (0.299, 0.114, Range::Limited, Matrix::BT601_LIMITED),
        (0.2126, 0.0722, Range::Full, Matrix::BT709_FULL),
        (0.2126, 0.0722, Range::Limited, Matrix::BT709_LIMITED),
    ] {
        assert_eq!(Matrix::from_kr_kb(kr, kb, 8, range).unwrap(), want);
    }
    for (kr, kb) in [
        (f32::NAN, 0.1),
        (0.0, f32::INFINITY),
        (0.5, 0.5),
        (-0.2, 0.1),
    ] {
        assert_eq!(
            Matrix::from_kr_kb(kr, kb, 8, Range::Full),
            Err(Error::Matrix)
        );
    }
    assert_eq!(
        Matrix::from_kr_kb(0.3, 0.11, 16, Range::Full),
        Err(Error::Depth)
    );
}

#[test]
fn validation_is_atomic() {
    let data = [0u16; 9];
    let bad = [0, 0, 0, 0, 0, 0, 0, 0, 1024u16];
    let valid = Rgb::planar(&data, &data, &data, 3, 3, 10);
    let mut y = [85u8; 9];
    let mut u = [85u8; 4];
    let mut v = [85u8; 4];
    let mut check = |src, err| {
        assert_eq!(
            convert(
                src,
                Yuv420::planar(&mut y, &mut u, &mut v, 3, 8),
                Options::default()
            ),
            Err(err)
        );
        assert_eq!((y, u, v), ([85; 9], [85; 4], [85; 4]));
    };
    check(Rgb { width: 0, ..valid }, Error::Dimensions);
    check(Rgb { height: 0, ..valid }, Error::Dimensions);
    check(
        Rgb {
            width: usize::MAX,
            ..valid
        },
        Error::Dimensions,
    );
    check(
        Rgb {
            height: usize::MAX,
            ..valid
        },
        Error::Dimensions,
    );
    check(
        Rgb {
            stride: usize::MAX,
            ..valid
        },
        Error::Layout,
    );
    check(
        Rgb {
            step: usize::MAX,
            ..valid
        },
        Error::Layout,
    );
    check(Rgb { step: 0, ..valid }, Error::Layout);
    check(Rgb { stride: 2, ..valid }, Error::Layout);
    check(Rgb { depth: 9, ..valid }, Error::Depth);
    check(Rgb { depth: 8, ..valid }, Error::Depth);
    check(
        Rgb {
            channels: [&data, &data, &data[..8]],
            ..valid
        },
        Error::Layout,
    );
    check(
        Rgb {
            channels: [&data, &data, &bad],
            ..valid
        },
        Error::SampleRange,
    );
    for depth in [10, 12, 16] {
        assert_eq!(
            convert(
                valid,
                Yuv420::planar(&mut y, &mut u, &mut v, 3, depth),
                Options::default()
            ),
            Err(Error::Depth)
        );
    }
    assert_eq!(
        convert(
            valid,
            Yuv420::planar(&mut y, &mut u, &mut v[..3], 3, 8),
            Options::default()
        ),
        Err(Error::Layout)
    );
    let opts = Options {
        matrix: Matrix([[i32::MAX; 4]; 3]),
        ..Options::default()
    };
    assert_eq!(
        convert(valid, Yuv420::planar(&mut y, &mut u, &mut v, 3, 8), opts),
        Err(Error::Matrix)
    );
    assert_eq!((y, u, v), ([85; 9], [85; 4], [85; 4]));
}

#[test]
fn native_and_scalar_agree_on_vector_boundaries() {
    for w in 1usize..=70 {
        let h = 1 + (w * 7) % 15;
        let data: Vec<_> = (0..w * h * 3)
            .map(|i| ((i * 1237 + i / 7) % 4096) as u16)
            .collect();
        let src = Rgb::packed(&data, w, h, 12).unwrap();
        let plane = w.div_ceil(2) * h.div_ceil(2);
        let test = |backend| {
            let mut out = vec![0u16; w * h + 2 * plane];
            let (y, uv) = out.split_at_mut(w * h);
            let (u, v) = uv.split_at_mut(plane);
            let opts = Options {
                backend,
                matrix: Matrix::from_kr_kb(0.299, 0.114, 10, Range::Full).unwrap(),
                ..Options::default()
            };
            let stats = convert(src, Yuv420::planar(y, u, v, w, 10), opts).unwrap();
            (out, stats.iterations, stats.passes)
        };
        assert_eq!(test(Backend::Scalar), test(Backend::Auto), "width {w}");
    }
}

#[test]
fn strided_channels_end_at_the_last_visible_sample() {
    // Both sides of the compact/dense table threshold, plus incomplete
    // output blocks and very narrow images. Gaps contain invalid codes.
    for (w, h) in [(1usize, 2049usize), (127, 129), (128, 128), (129, 129)] {
        let plane = w.div_ceil(2) * h.div_ceil(2);
        let convert_input = |src: Rgb<'_, u16>| {
            let mut output = vec![0u8; w * h + 2 * plane];
            let (y, uv) = output.split_at_mut(w * h);
            let (u, v) = uv.split_at_mut(plane);
            let stats = convert(src, Yuv420::planar(y, u, v, w, 8), Options::default()).unwrap();
            (output, stats)
        };
        let values: [Vec<u16>; 3] = std::array::from_fn(|channel| {
            (0..w * h)
                .map(|i| ((i * 277 + i / 3 + channel * 379) & 1023) as u16)
                .collect()
        });
        let expected = convert_input(Rgb::planar(&values[0], &values[1], &values[2], w, h, 10));
        for step in [1, 2, 3, 4, 7] {
            let width = (w - 1) * step + 1;
            let stride = width + 7;
            let data = values.each_ref().map(|channel| {
                let mut buf = vec![u16::MAX; (h - 1) * stride + width];
                for (i, &code) in channel.iter().enumerate() {
                    buf[i / w * stride + (i % w) * step] = code;
                }
                buf
            });
            let input = Rgb {
                channels: data.each_ref().map(Vec::as_slice),
                width: w,
                height: h,
                depth: 10,
                step,
                stride,
            };
            assert_eq!(convert_input(input), expected, "step {step}, width {w}");
        }
    }
}

#[test]
fn unavailable_backend_is_not_silently_ignored() {
    let mut y = [0u8; 9];
    let mut u = [0u8; 4];
    let mut v = [0u8; 4];
    for backend in [Backend::Avx2, Backend::Neon] {
        if backend == Backend::detect() {
            continue;
        }
        let opts = Options {
            backend,
            ..Options::default()
        };
        assert_eq!(
            convert(
                Rgb::packed(&RGB, 3, 3, 8).unwrap(),
                Yuv420::planar(&mut y, &mut u, &mut v, 3, 8),
                opts
            ),
            Err(Error::UnsupportedBackend)
        );
    }
}

#[test]
fn shared_transfer_tables_are_thread_safe() {
    let work = || {
        let mut results = Vec::new();
        for transfer in Transfer::ALL {
            let mut y = [0u8; 9];
            let mut u = [0u8; 4];
            let mut v = [0u8; 4];
            let opts = Options {
                transfer,
                arithmetic: Arithmetic::Wide,
                ..Options::default()
            };
            convert(
                Rgb::packed(&RGB, 3, 3, 8).unwrap(),
                Yuv420::planar(&mut y, &mut u, &mut v, 3, 8),
                opts,
            )
            .unwrap();
            results.push((y, u, v));
        }
        results
    };
    let threads: Vec<_> = (0..4).map(|_| std::thread::spawn(work)).collect();
    let reference = work();
    for h in threads {
        assert_eq!(h.join().unwrap(), reference);
    }
}

// This saturated case distinguishes the SIMD-enabled x86 and scalar builds
// of upstream 0.4.2. Rust backend selection must not change either result.
#[cfg(target_arch = "x86_64")]
#[test]
fn saturated_interpolation_follows_the_chosen_reference() {
    let mut seed = 2733594321u32;
    let (w, h) = (129usize, 81usize);
    let pixels: Vec<u16> = (0..3 * w * h)
        .map(|_| {
            seed ^= seed << 13;
            seed ^= seed >> 17;
            seed ^= seed << 5;
            if seed & 1 == 0 { 4095 } else { 0 }
        })
        .collect();
    for backend in [Backend::Scalar, Backend::Auto] {
        for (arithmetic, expected) in [(Arithmetic::Native, 3367), (Arithmetic::Wide, 3341)] {
            let mut y = vec![0u16; w * h];
            let mut u = vec![0u16; w.div_ceil(2) * h.div_ceil(2)];
            let mut v = u.clone();
            convert(
                Rgb::packed(&pixels, w, h, 12).unwrap(),
                Yuv420::planar(&mut y, &mut u, &mut v, w, 12),
                Options {
                    transfer: Transfer::Log100,
                    matrix: Matrix::from_kr_kb(0.299, 0.114, 12, Range::Full).unwrap(),
                    backend,
                    arithmetic,
                },
            )
            .unwrap();
            assert_eq!(y[78 * w + 91], expected);
        }
    }
}

#[test]
fn range_checks_cover_packed_tails_and_ignore_gap_samples() {
    let (w, h) = (35, 3);
    for bits in [10, 12] {
        let max = (1u16 << bits) - 1;
        let packed = vec![max; w * h * 3];
        let render = |rgb: Rgb<'_, u16>| {
            let mut y = vec![0x5au8; w * h];
            let mut u = vec![0x5au8; w.div_ceil(2) * h.div_ceil(2)];
            let mut v = u.clone();
            let res = convert(
                rgb,
                Yuv420::planar(&mut y, &mut u, &mut v, w, 8),
                Options::default(),
            );
            if res.is_err() {
                assert!(y.iter().chain(&u).chain(&v).all(|&x| x == 0x5a));
            }
            res.map(|_| (y, u, v))
        };
        let reference = render(Rgb::packed(&packed, w, h, bits).unwrap()).unwrap();
        for at in [
            0,
            3 * w - 1,
            3 * w,
            packed.len() - 3,
            packed.len() - 2,
            packed.len() - 1,
        ] {
            let mut bad = packed.clone();
            bad[at] = max + 1;
            assert_eq!(
                render(Rgb::packed(&bad, w, h, bits).unwrap()),
                Err(Error::SampleRange)
            );
        }
        let mut padded = Vec::new();
        for _ in 0..w * h {
            padded.extend([max, max, max, u16::MAX]);
        }
        let rgba = Rgb {
            channels: [&padded, &padded[1..], &padded[2..]],
            width: w,
            height: h,
            depth: bits,
            step: 4,
            stride: w * 4,
        };
        assert_eq!(render(rgba).unwrap(), reference);
        let n = packed.len();
        let limited = Rgb {
            channels: [&packed[..n - 2], &packed[1..n - 1], &packed[2..]],
            ..Rgb::packed(&packed, w, h, bits).unwrap()
        };
        assert_eq!(render(limited).unwrap(), reference);
    }
}
