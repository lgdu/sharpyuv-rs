# sharpyuv-rs

用纯 Rust 将 RGB 转成 YUV 4:2:0。针对解码时使用双线性色度上采样的图像，减少彩色文字、细线和边缘的色度损失。

[English](README.md) · [完整基准](docs/results/README.md) · [C 接口](docs/c-api.md) · [验证方法](docs/validation.md) · [原装 cwebp 换库冒烟](docs/d1.md) · [静态替换冒烟](docs/static.md)

- Rust 库没有外部依赖，构建时无需安装 C 版 SharpYUV。
- x86-64 自动启用 AVX2，ARM64 自动启用 NEON，其他平台使用标量路径。
- 支持 8、10、12、16 位 RGB 输入及 8、10、12 位 YUV 输出，支持奇数尺寸、交错通道和独立平面。
- 主要工作内存随宽度增长。图像宽 8,000 像素时，主行缓冲区最多占用 736,000 字节，与高度无关。

[Linux GNU SDK v0.1.0](docs/linux-sdk.md) · [静态应用实测](docs/s1-link-x64.md)

## 实测表现

以 libwebp 1.6.0 自带的 SharpYUV 0.4.2 为基线，原版在 x86-64 上使用 SSE2，在 ARM64 上使用 NEON。每台 Linux 主机上，两种实现均以单线程运行，固定在同一个逻辑核上。

| 26 张公开照片 | 加速比 | 耗时下降 | 进程峰值内存下降 |
|---|---:|---:|---:|
| x86-64 · AVX2 | 7.32× | 86.3% | 43.6% |
| ARM64 · NEON | 6.89× | 85.5% | 39.5% |

两张 Google WebP 图库照片和完整 Kodak 24 张照片按单图比值取几何平均。内存包含输入和输出。[40 组完整结果](docs/results/README.md)还覆盖缩略图、高位深、4800 万像素合成图、PQ 和 HLG。以上数据只衡量颜色转换。

[Linux 原生 F3 验收](docs/m3-native.md)覆盖两种架构的 D1、D2、S1。相同 26 张照片的 WebPEncode 耗时在 x86-64 上下降 38.8%～41.3%，在 AArch64 上下降 34.1%～34.2%。[x86-64 小图进程复测](docs/m3-scan3-x64.md)中，D2 每次启动 cwebp 处理一张 22×18 图片，耗时分别增加 5.27% 和 5.70%。[Linux 发布候选](docs/m4-linux.md)保留上游默认。

[P1 的 WebP 分段对照](docs/m3-layers.md)在另一台原生 x86-64 主机上测了同一批照片。启用 Sharp 后，静态链接客户端的完整 WebPEncode 耗时两轮分别下降 40.5% 和 41.6%。结果限于这台机器和该配置。

[与上一版 Rust `c61f2c5` 交替测试](docs/results/README.md#change-from-the-previous-rust-implementation)时，同一组照片在 x86-64 和 ARM64 上的耗时分别缩短 23.5% 和 15.5%，进程峰值内存分别下降 4.0% 和 1.8%。

每个平台都用 5,632 组图像对照原版的 SIMD 和标量构建。Rust 两条路径与相应基线的 Y、U、V 样本逐个一致。原版在不同架构上的部分高位深和 HDR 舍入行为有差异，详见[验证说明](docs/validation.md#why-the-reference-platform-matters)。

## 快速使用

使用 Rust 1.85 或更高版本，在应用的 `Cargo.toml` 中添加以下依赖。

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

默认使用 WebP 8 位矩阵和 sRGB 传递函数。高位深输出可用 `Matrix::from_kr_kb` 按目标位深计算矩阵，再选择 `Transfer::Pq` 或 `Transfer::Hlg`。Rust 接口以样本数表示步长，色度平面宽高分别向上取半。RGBA 输入只读取 RGB 通道。

运行 `cargo test --locked` 可执行离线测试。Linux 下运行 `bash tools/verify.sh` 可与原版对照，运行 `bash tools/measure.sh` 可复现基准。用 `python3 tools/compare.py > target/results.html` 可以把仓库附带的双平台记录生成离线交互报告。

本项目采用 [BSD-3-Clause](LICENSE)，源自 WebP 项目的 SharpYUV。请保留 [NOTICE](NOTICE) 和 [PATENTS](PATENTS)。
