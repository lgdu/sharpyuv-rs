# sharpyuv-rs

Sharp RGB to YUV 4:2:0 conversion in pure Rust. Keep colored text, fine lines and edges crisp when the decoder uses bilinear chroma upsampling.

[中文](README.zh-CN.md) · [Benchmarks](docs/results/README.md) · [C interface](docs/c-api.md) · [Validation](docs/validation.md) · [D1 smoke test](docs/d1.md) · [Static smoke test](docs/static.md)

- Zero external Rust dependencies. No C compiler or system SharpYUV library needed by the Rust crate.
- Automatic AVX2 on x86-64 and NEON on AArch64, with a portable scalar path.
- 8/10/12/16-bit RGB to 8/10/12-bit YUV. Supports odd sizes, RGB/BGR, RGBA and separate planes.
- At 8,000 pixels wide, the main row buffers use at most 736,000 bytes regardless of height.

[Linux GNU SDK v0.1.0](docs/linux-sdk.md) · [Static application measurements](docs/s1-link-x64.md)

## Measured on Linux

Both implementations used one thread pinned to the same logical CPU on each machine. Upstream [SharpYUV 0.4.2](https://github.com/webmproject/libwebp/tree/v1.6.0/sharpyuv) in libwebp 1.6.0 used SSE2 on x86-64 and NEON on ARM64.

| Public photos · 26 inputs | Speedup | Less time | Lower peak RSS |
|---|---:|---:|---:|
| x86-64 · AVX2 | 7.32× | 86.3% | 43.6% |
| ARM64 · NEON | 6.89× | 85.5% | 39.5% |

Two WebP Gallery images and all 24 Kodak photos, weighted equally by geometric mean. Peak RSS includes the input and output. The [full 40-input report](docs/results/README.md) also covers thumbnails, high bit depths, 48 MP synthetic data, PQ and HLG. Those numbers describe standalone conversion.

The [native Linux F3 measurements](docs/m3-native.md) cover the same 26 photos with D1, D2 and S1 on both architectures. Across two runs, WebPEncode time fell by 38.8% to 41.3% on x86-64 and 34.1% to 34.2% on AArch64. A [native D2 follow-up](docs/m3-scan3-x64.md) on x86-64 found 5.27% and 5.70% longer process times for a single 22×18 image per cwebp invocation. The [Linux release candidate](docs/m4-linux.md) remains opt-in.

A [separate P1 study](docs/m3-layers.md) used the same photos on another native x86-64 host. With Sharp enabled, the statically linked client spent 40.5% and 41.6% less time in WebPEncode across two runs. These results are specific to that machine and configuration.

The [native AArch64 follow-up](docs/m3-resident-arm.md) measures all 40 inputs, three C layouts and a long-running S1 client. On kodim01, median encoding time fell by about 31% at both one and two concurrent requests. Small-image results vary by metric.

In [alternating runs against Rust `c61f2c5`](docs/results/README.md#change-from-the-previous-rust-implementation), the same photos took 23.5% less time on x86-64 and 15.5% less on ARM64. Peak RSS fell by 4.0% and 1.8%, respectively.

On both platforms, Rust scalar and SIMD matched every Y, U and V sample in 5,632 test images for each corresponding native and scalar C build. [Why the reference build matters](docs/validation.md#why-the-reference-platform-matters).

## Get started

With Rust 1.85 or newer, add this dependency to your application's `Cargo.toml`.

```toml
[dependencies.sharpyuv]
package = "sharpyuv-rs"
git = "https://github.com/lgdu/sharpyuv-rs.git"
rev = "f728ba21104e1927c90750bad39638fb0df42459"
```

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
