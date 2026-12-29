// SPDX-License-Identifier: BSD-3-Clause
//! The reference library is linked only into this validation program.
use sharpyuv::{
    Backend, Error, Matrix, Options, PlaneMut, Range, Rgb, Sample, Transfer, Yuv420, convert,
};
use std::ffi::c_void;
use std::time::Instant;

#[path = "../src/gamma.rs"]
mod gamma;

#[repr(C)]
struct ColorSpace {
    kr: f32,
    kb: f32,
    bits: i32,
    range: i32,
}
#[repr(C)]
struct COptions {
    matrix: *const Matrix,
    transfer: i32,
}
unsafe extern "C" {
    fn SharpYuvGetVersion() -> i32;
    fn SharpYuvGetConversionMatrix(i: i32) -> *const Matrix;
    fn SharpYuvComputeConversionMatrix(c: *const ColorSpace, m: *mut Matrix);
    fn SharpYuvConvertWithOptions(
        r: *const c_void,
        g: *const c_void,
        b: *const c_void,
        step: i32,
        stride: i32,
        depth: i32,
        y: *mut c_void,
        ys: i32,
        u: *mut c_void,
        us: i32,
        v: *mut c_void,
        vs: i32,
        output: i32,
        w: i32,
        h: i32,
        opts: *const COptions,
    ) -> i32;
    fn SharpYuvInitGammaTables();
    fn SharpYuvGammaToLinear(v: u16, bits: i32, transfer: i32) -> u32;
    fn SharpYuvLinearToGamma(v: u32, bits: i32, transfer: i32) -> u16;
}

fn curves() {
    unsafe {
        SharpYuvInitGammaTables();
    }
    println!("bits,transfer,linear_samples,gamma_samples,linear_mismatches,gamma_mismatches");
    let mut bad = 0;
    for bits in [10u8, 12, 14] {
        for transfer in gamma::Transfer::ALL {
            let t = gamma::tables(transfer, bits).unwrap();
            let mut diffs = [0usize; 2];
            let mut high = 0;
            for (x, &v) in t.linear.iter().enumerate() {
                let expected =
                    unsafe { SharpYuvGammaToLinear(x as u16, bits as i32, transfer as i32) };
                high = high.max(expected as usize);
                if v != expected as i32 {
                    if diffs[0] == 0 {
                        eprintln!("linear {bits} {transfer:?} at {x}: {v} != {expected}");
                    }
                    diffs[0] += 1;
                }
            }
            // sRGB completes its last interpolation interval for u16 indexing.
            // Check that interval as well, but keep reporting the reachable
            // domain so the counts remain comparable with earlier runs.
            let expected_len = if transfer == gamma::Transfer::Srgb {
                gamma::LEVELS
            } else {
                high + 1
            };
            assert!(high < t.gamma.len());
            assert_eq!(t.gamma.len(), expected_len);
            for (x, &v) in t.gamma.iter().enumerate() {
                let expected =
                    unsafe { SharpYuvLinearToGamma(x as u32, bits as i32, transfer as i32) };
                if transfer == gamma::Transfer::Srgb {
                    assert_eq!(gamma::srgb_gamma(x as u16, bits), expected);
                    if bits == 10 {
                        assert_eq!(gamma::srgb_gamma10(x as u16), expected, "code {x}");
                    }
                }
                if v != expected {
                    if diffs[1] == 0 {
                        eprintln!("gamma {bits} {transfer:?} at {x}: {v} != {expected}");
                    }
                    diffs[1] += 1;
                }
            }
            println!(
                "{bits},{transfer:?},{},{},{},{}",
                t.linear.len(),
                high + 1,
                diffs[0],
                diffs[1]
            );
            bad += diffs[0] + diffs[1];
        }
    }
    assert_eq!(bad, 0);
}

fn matrices() {
    for (i, m) in [
        Matrix::WEBP,
        Matrix::BT601_LIMITED,
        Matrix::BT601_FULL,
        Matrix::BT709_LIMITED,
        Matrix::BT709_FULL,
    ]
    .into_iter()
    .enumerate()
    {
        assert_eq!(unsafe { *SharpYuvGetConversionMatrix(i as i32) }, m);
    }
    for bits in [8, 10, 12] {
        for full in [true, false] {
            for (kr, kb) in [
                (0.299, 0.114),
                (0.2126, 0.0722),
                (0.2627, 0.0593),
                (0.30, 0.11),
                (0.212, 0.087),
                (0.25, 0.25),
            ] {
                let mut c = Matrix([[0; 4]; 3]);
                unsafe {
                    SharpYuvComputeConversionMatrix(
                        &ColorSpace {
                            kr,
                            kb,
                            bits: bits as i32,
                            range: (!full) as i32,
                        },
                        &mut c,
                    );
                }
                let m = Matrix::from_kr_kb(
                    kr,
                    kb,
                    bits,
                    if full { Range::Full } else { Range::Limited },
                )
                .unwrap();
                assert_eq!(m, c, "{kr} {kb} bits {bits}, full {full}");
            }
        }
    }
}

#[derive(Clone, Copy, Debug)]
struct Case {
    w: usize,
    h: usize,
    input: u8,
    output: u8,
    transfer: Transfer,
    matrix: Matrix,
    layout: usize,
    pattern: usize,
    seed: u32,
}

fn generate<I: Sample>(c: Case) -> (Vec<I>, usize, usize, [usize; 3]) {
    let Case {
        w,
        h,
        layout,
        pattern,
        input,
        mut seed,
        ..
    } = c;
    let pad = if layout == 0 { 0 } else { 5 };
    let step = [3, 4, 1, 3][layout];
    let stride = step * w + pad;
    let len = stride * h;
    let offsets = match layout {
        2 => [0, len, len * 2],
        3 => [2, 1, 0],
        _ => [0, 1, 2],
    };
    let mut data = vec![I::from_code(0xff); if layout == 2 { len * 3 } else { len }];
    if pattern == 6 {
        use std::io::Read;
        assert_eq!((input, layout), (8, 0));
        let mut file = std::fs::File::open(std::env::var_os("SHARP_PPM").unwrap()).unwrap();
        let header = format!("P6\n{w} {h}\n255\n");
        let mut buf = [0u8; 4096];
        file.read_exact(&mut buf[..header.len()]).unwrap();
        assert_eq!(&buf[..header.len()], header.as_bytes());
        for block in data.chunks_mut(buf.len()) {
            file.read_exact(&mut buf[..block.len()]).unwrap();
            for (v, b) in block.iter_mut().zip(buf.iter()) {
                *v = I::from_code(*b as u16);
            }
        }
        assert_eq!(file.read(&mut buf).unwrap(), 0);
        return (data, step, stride, offsets);
    }
    let max = (1usize << input) - 1;
    for y in 0..h {
        for x in 0..w {
            for (k, offset) in offsets.into_iter().enumerate() {
                seed ^= seed << 13;
                seed ^= seed >> 17;
                seed ^= seed << 5;
                let value = match pattern {
                    0 => seed as usize & max,
                    1 => [x * max / w, y * max / h, (x + y) * max / (w + h)][k],
                    2 => {
                        if (x + 2 * y + 3 * k) % 13 == 0 {
                            max
                        } else {
                            0
                        }
                    }
                    3 => {
                        if seed & 1 == 0 {
                            max
                        } else {
                            0
                        }
                    }
                    4 => [max, max / 3, max / 2][k],
                    5 => ((x / 3 + y / 3 + k * 2) & 1) * max,
                    7 => {
                        if y < h / 5 || y > h * 4 / 5 {
                            ((seed & 1) as usize) * max
                        } else {
                            max / 2
                        }
                    }
                    8 => {
                        if y % 42 > 22 {
                            seed as usize & max
                        } else {
                            x * max / w
                        }
                    }
                    _ => unreachable!(),
                };
                data[offset + stride * y + step * x] = I::from_code(value as u16);
            }
        }
    }
    (data, step, stride, offsets)
}

struct Planes<T> {
    data: [Vec<T>; 3],
    strides: [usize; 3],
}
impl<T: Sample> Planes<T> {
    fn new(c: Case) -> Self {
        let w = c.w.div_ceil(2);
        let h = c.h.div_ceil(2);
        let pad = if c.layout == 0 { 0 } else { 1 };
        let strides = [c.w + 7 * pad, w + 3 * pad, w + 9 * pad];
        let data = std::array::from_fn(|i| vec![T::from_code(0xad); strides[i] * [c.h, h, h][i]]);
        Self { data, strides }
    }
    fn output(&mut self, depth: u8) -> Yuv420<'_, T> {
        let [y, u, v] = &mut self.data;
        Yuv420 {
            y: PlaneMut {
                data: y,
                stride: self.strides[0],
            },
            u: PlaneMut {
                data: u,
                stride: self.strides[1],
            },
            v: PlaneMut {
                data: v,
                stride: self.strides[2],
            },
            depth,
        }
    }
    fn compare(&self, expected: &Self, c: Case, name: &str) {
        for i in 0..3 {
            let width = if i == 0 { c.w } else { c.w.div_ceil(2) };
            for (j, (&a, &b)) in self.data[i].iter().zip(&expected.data[i]).enumerate() {
                let (x, y) = (j % self.strides[i], j / self.strides[i]);
                let (a, b) = (a.into(), b.into());
                if x >= width {
                    assert_eq!((a, b), (0xad, 0xad), "modified padding");
                }
                if a != b {
                    panic!("{name} {c:?} plane {i} ({x},{y}): Rust {a}, upstream {b}");
                }
            }
        }
    }
}

fn upstream<I: Sample, O: Sample>(src: Rgb<'_, I>, dst: Yuv420<'_, O>, opts: Options) {
    let [r, g, b] = src.channels.map(|p| p.as_ptr().cast());
    let stride = |p: &PlaneMut<'_, O>| (size_of::<O>() * p.stride) as i32;
    let opt = COptions {
        matrix: &opts.matrix,
        transfer: opts.transfer as i32,
    };
    // Layout is constructed by generate/Planes::new using valid, bounded fixture sizes.
    let ok = unsafe {
        SharpYuvConvertWithOptions(
            r,
            g,
            b,
            (size_of::<I>() * src.step) as i32,
            (size_of::<I>() * src.stride) as i32,
            src.depth as i32,
            dst.y.data.as_mut_ptr().cast(),
            stride(&dst.y),
            dst.u.data.as_mut_ptr().cast(),
            stride(&dst.u),
            dst.v.data.as_mut_ptr().cast(),
            stride(&dst.v),
            dst.depth as i32,
            src.width as i32,
            src.height as i32,
            &opt,
        )
    };
    assert_eq!(ok, 1, "upstream rejected fixture");
}

fn run<I: Sample, O: Sample>(c: Case, mode: &str) -> (u8, u8) {
    assert!((1..=32768).contains(&c.w) && (1..=32768).contains(&c.h));
    assert!(matches!(c.input, 8 | 10 | 12 | 16) && matches!(c.output, 8 | 10 | 12));
    assert!(c.w * c.h <= 64_000_000);
    let (data, step, stride, offsets) = generate::<I>(c);
    let src = Rgb {
        channels: offsets.map(|start| &data[start..]),
        width: c.w,
        height: c.h,
        depth: c.input,
        step,
        stride,
    };
    let options = Options {
        matrix: c.matrix,
        transfer: c.transfer,
        backend: Backend::Auto,
        arithmetic: if cfg!(plain) {
            sharpyuv::Arithmetic::Wide
        } else {
            sharpyuv::Arithmetic::Native
        },
    };
    let mut out = Planes::<O>::new(c);
    if mode == "verify" {
        let mut reference = Planes::<O>::new(c);
        upstream(src, reference.output(c.output), options);
        let stats = convert(src, out.output(c.output), options).unwrap();
        out.compare(&reference, c, "auto");
        let mut scalar = Planes::<O>::new(c);
        let scalar_stats = convert(
            src,
            scalar.output(c.output),
            Options {
                backend: Backend::Scalar,
                ..options
            },
        )
        .unwrap();
        scalar.compare(&reference, c, "scalar");
        assert_eq!(stats.iterations, scalar_stats.iterations);
        return (stats.iterations, stats.passes);
    }
    let start = Instant::now();
    let (iterations, passes) = match mode {
        "original" => {
            upstream(src, out.output(c.output), options);
            (0, 0)
        }
        "auto" | "scalar" => {
            let opts = if mode == "auto" {
                options
            } else {
                Options {
                    backend: Backend::Scalar,
                    ..options
                }
            };
            let stats = convert(src, out.output(c.output), opts).unwrap();
            (stats.iterations, stats.passes)
        }
        _ => panic!("unknown mode"),
    };
    let ns = start.elapsed().as_nanos();
    let mut hash = 0xcbf29ce484222325u64;
    for p in &out.data {
        for &v in p {
            hash = (hash ^ u64::from(v.into())).wrapping_mul(0x100000001b3);
        }
    }
    let status = std::fs::read_to_string("/proc/self/status").unwrap();
    let rss = status
        .lines()
        .find(|l| l.starts_with("VmHWM:"))
        .unwrap()
        .split_whitespace()
        .nth(1)
        .unwrap();
    println!("{ns},{rss},{iterations},{passes},{hash:016x}");
    (iterations, passes)
}
fn dispatch(c: Case, mode: &str) -> (u8, u8) {
    match (c.input == 8, c.output == 8) {
        (true, true) => run::<u8, u8>(c, mode),
        (true, false) => run::<u8, u16>(c, mode),
        (false, true) => run::<u16, u8>(c, mode),
        (false, false) => run::<u16, u16>(c, mode),
    }
}

fn check() {
    matrices();
    let mut seed = 0x12345678u32;
    println!(
        "backend,input,output,transfer,cases,y_samples,u_samples,v_samples,round2,round3,round4,replays"
    );
    for transfer in Transfer::ALL {
        for input in [8, 10, 12, 16] {
            for output in [8, 10, 12] {
                let mut rounds = [0; 5];
                let (mut y, mut uv, mut replays) = (0, 0, 0);
                let sizes = [
                    (1, 1),
                    (1, 17),
                    (19, 1),
                    (2, 2),
                    (3, 5),
                    (8, 7),
                    (15, 16),
                    (16, 15),
                    (17, 17),
                    (18, 3),
                    (21, 12),
                    (31, 2),
                    (32, 5),
                    (33, 9),
                    (34, 15),
                    (65, 63),
                    (127, 64),
                    (128, 71),
                    (129, 81),
                    (4, 34),
                    (89, 6),
                    (13, 9),
                    (47, 21),
                    (80, 45),
                ];
                for (i, (w, h)) in sizes.into_iter().enumerate() {
                    let (kr, kb) = [(0.299, 0.114), (0.2126, 0.0722), (0.2627, 0.0593)][i % 3];
                    let range = if i % 2 == 0 {
                        Range::Full
                    } else {
                        Range::Limited
                    };
                    let mut matrix = Matrix::from_kr_kb(kr, kb, output, range).unwrap();
                    if output == 8 && i < 5 {
                        matrix = [
                            Matrix::WEBP,
                            Matrix::BT601_FULL,
                            Matrix::BT709_LIMITED,
                            Matrix::BT709_FULL,
                            Matrix::BT601_LIMITED,
                        ][i];
                    }
                    seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                    let c = Case {
                        w,
                        h,
                        input,
                        output,
                        transfer,
                        matrix,
                        layout: (i + input as usize / 2) % 4,
                        pattern: (i + transfer as usize) % 6,
                        seed,
                    };
                    let (n, p) = dispatch(c, "verify");
                    rounds[n as usize] += 1;
                    replays += usize::from(p > 1);
                    y += w * h;
                    uv += w.div_ceil(2) * h.div_ceil(2);
                }
                println!(
                    "{:?},{input},{output},{transfer:?},{},{y},{uv},{uv},{},{},{},{replays}",
                    Backend::detect(),
                    sizes.len(),
                    rounds[2],
                    rounds[3],
                    rounds[4]
                );
            }
        }
    }
}

// Cover non-aligned widths around SIMD boundaries plus mixed textures that
// exercise whole-image replay even when the small preview looks smooth.
fn stress() {
    let mut state = 0x9e3779b9u32;
    let mut rand = || {
        state ^= state << 13;
        state ^= state >> 17;
        state ^= state << 5;
        state
    };
    println!("backend,transfer,cases,y_samples,u_samples,v_samples,replays,three_sweeps");
    for t in Transfer::ALL {
        let mut y = 0;
        let mut uv = 0;
        let mut replay = 0;
        let mut three = 0;
        for i in 0..64 {
            let input = [8, 10, 12, 16][rand() as usize % 4];
            let output = [8, 10, 12][rand() as usize % 3];
            let (w, h, pattern) = match i {
                0 => (257, 257, 7),
                1 => (321, 205, 8),
                2 => (257, 33, 3),
                _ => (
                    1 + (rand() as usize % 131),
                    1 + (rand() as usize % 63),
                    rand() as usize % 6,
                ),
            };
            let range = if rand() % 2 == 0 {
                Range::Full
            } else {
                Range::Limited
            };
            let matrix = Matrix::from_kr_kb(0.299, 0.114, output, range).unwrap();
            let c = Case {
                w,
                h,
                input,
                output,
                pattern,
                transfer: t,
                matrix,
                layout: rand() as usize % 4,
                seed: rand(),
            };
            let (_, passes) = dispatch(c, "verify");
            y += w * h;
            uv += w.div_ceil(2) * h.div_ceil(2);
            replay += usize::from(passes > 1);
            three += usize::from(passes == 3);
        }
        println!(
            "{:?},{t:?},64,{y},{uv},{uv},{replay},{three}",
            Backend::detect()
        );
    }
}

fn main() {
    assert_eq!(unsafe { SharpYuvGetVersion() }, 0x00040002);
    let args: Vec<_> = std::env::args().collect();
    match args[1].as_str() {
        "verify" => check(),
        "curves" => curves(),
        "stress" => stress(),
        "backend" => println!("{:?}", Backend::detect()),
        mode => {
            let w = args[2].parse().unwrap();
            let h = args[3].parse().unwrap();
            let input = args[4].parse().unwrap();
            let output = args[5].parse().unwrap();
            let pattern = args[6].parse().unwrap();
            let transfer = match args.get(7).map(String::as_str).unwrap_or("srgb") {
                "srgb" => Transfer::Srgb,
                "pq" => Transfer::Pq,
                "hlg" => Transfer::Hlg,
                _ => panic!("unknown transfer"),
            };
            let (kr, kb) = if transfer == Transfer::Srgb {
                (0.2126, 0.0722)
            } else {
                (0.2627, 0.0593)
            };
            let matrix = Matrix::from_kr_kb(kr, kb, output, Range::Limited).unwrap();
            let c = Case {
                w,
                h,
                input,
                output,
                transfer,
                matrix,
                layout: 0,
                pattern,
                seed: 0x12345678,
            };
            let (n, p) = dispatch(c, if mode == "check" { "verify" } else { mode });
            if mode == "check" {
                println!("{n},{p}");
            }
        }
    }
}
