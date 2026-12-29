# sharpyuv-rs

Sharp RGB to YUV 4:2:0 conversion in pure Rust. Keep colored text, fine lines and edges crisp when the decoder uses bilinear chroma upsampling.

[中文](README.zh-CN.md) · [Benchmarks](docs/results/README.md) · [C interface](docs/c-api.md) · [Validation](docs/validation.md)

- Zero external Rust dependencies. No C compiler or system SharpYUV library needed by the Rust crate.
- Automatic AVX2 on x86-64 and NEON on AArch64, with a portable scalar path.
- 8/10/12/16-bit RGB to 8/10/12-bit YUV. Supports odd sizes, RGB/BGR, RGBA and separate planes.
- At 8,000 pixels wide, the main row buffers use at most 736,000 bytes regardless of height.

## Measured on Linux

One logical CPU, compared with the SIMD-enabled [SharpYUV 0.4.2](https://github.com/webmproject/libwebp/tree/v1.6.0/sharpyuv) in libwebp 1.6.0.

| Public photos · 26 inputs | Speedup | Less time | Lower peak RSS |
|---|---:|---:|---:|
| x86-64 · AVX2 | 4.64× | 78.5% | 41.4% |
| ARM64 · NEON | 5.37× | 81.4% | 38.4% |

Two WebP Gallery images and all 24 Kodak photos, weighted equally by geometric mean. Peak RSS includes the input and output. The [full 40-input report](docs/results/README.md) also covers thumbnails, high bit depths, 48 MP synthetic data, PQ and HLG. Those numbers describe standalone conversion.

In [alternating tests against the previous Rust version](docs/results/README.md#change-from-the-previous-rust-implementation), all 26 photos converted faster. Time fell 41.6% on x86-64 and 47.6% on ARM64. Process peak RSS increased 3.9% and 2.7% respectively.

On both platforms, Rust scalar and SIMD matched every Y, U and V sample in 5,632 test images for each corresponding native and scalar C build. [Why the reference build matters](docs/validation.md#why-the-reference-platform-matters).

## Get started

With Rust 1.85 or newer, add this dependency to your application's `Cargo.toml`.

```toml
[dependencies.sharpyuv]
package = "sharpyuv-rs"
git = "https://github.com/lgdu/sharpyuv-rs.git"
rev = "1e0b2c7b17996d15ef8ec6e842ae32bd10b1dabb"
```

The Git example pins the earlier public version. To use the optimized code measured here, put this checkout next to your project and replace `git` and `rev` with `path = "../sharpyuv-rs"`.

```rust
use sharpyuv::{convert, Options, Rgb, Yuv420};

fn main() -> Result<(), sharpyuv::Error> {
    let rgb = [255u8, 0, 0,  0, 255, 0,  0, 0, 255,  255, 255, 255];
    let mut y = [0u8; 4];
    let (mut u, mut v) = ([0u8; 1], [0u8; 1]);
    let stats = convert(
        Rgb::packed(&rgb, 2, 2, 8)?,
        Yuv420::planar(&mut y, &mut u, &mut v, 2, 8),
        Options::default(),
    )?;
    println!("{:?}  Y={y:?} U={u:?} V={v:?}", stats.backend);
    Ok(())
}
```

The default is the WebP 8-bit matrix with sRGB transfer. For HDR, choose the transfer and build a matrix for the output bit depth. Rust strides count samples. Chroma planes have dimensions `width.div_ceil(2) × height.div_ceil(2)`. Alpha is ignored.

Run `cargo test --locked` for offline tests or `bash tools/verify.sh` for differential testing on Linux.

## License

[BSD-3-Clause](LICENSE). Derived from work by the WebP contributors. See [NOTICE](NOTICE) and [PATENTS](PATENTS).
