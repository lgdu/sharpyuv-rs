# Native SharpYUV measurements

Both runs used the complete source tree of revision `1dbefef45cacd2345425bd654d6a82ecc9f2f7a6`. The ARM64 runner used a separate snapshot with the identical Git tree `69968ddf2d56202a1da94c5ac28295230271cf9e`. Each host file records its checkout and the SHA-256 of its worker. The baseline is SharpYUV 0.4.2 from libwebp 1.6.0 with SIMD enabled. Each trial performs one complete RGB to YUV 4:2:0 conversion on one logical CPU.

For each input and implementation we discard two warm-ups, take the median of 12 elapsed times and the largest of 12 process peak RSS readings. RSS includes the resident input and output. A positive saving means lower memory use. See the [method and reproduction steps](../validation.md).

## Equal-weight comparison

Each group uses the geometric mean of the per-image ratios. The SIMD column isolates the gain over the same Rust code with scalar kernels. The first three groups partition the 38 sRGB cases. The HDR group is separate.

| CPU | Group | Inputs | C / Rust | Time saved | Scalar / SIMD | RSS saved |
|---|---|---:|---:|---:|---:|---:|
| x86_64 | Photos | 26 | 5.69× | 82.4% | 2.00× | 41.3% |
| x86_64 | Large synthetic | 8 | 5.79× | 82.7% | 2.03× | 52.4% |
| x86_64 | Thumbnails | 4 | 2.99× | 66.6% | 1.34× | 3.2% |
| x86_64 | All sRGB | 38 | 5.34× | 81.3% | 1.92× | 40.8% |
| x86_64 | PQ and HLG | 2 | 45.20× | 97.8% | 1.70× | 23.8% |
| aarch64 | Photos | 26 | 5.85× | 82.9% | 1.58× | 38.4% |
| aarch64 | Large synthetic | 8 | 5.53× | 81.9% | 1.57× | 52.0% |
| aarch64 | Thumbnails | 4 | 3.87× | 74.1% | 1.39× | 9.7% |
| aarch64 | All sRGB | 38 | 5.54× | 81.9% | 1.55× | 39.2% |
| aarch64 | PQ and HLG | 2 | 33.67× | 97.0% | 1.30× | 22.2% |

The two HDR cases amplify the effect of caching the original transfer equations. They do not predict the speedup of an HEIC, AVIF or WebP codec.

## Change from the previous Rust implementation

This separate run alternates the two Rust workers on one logical CPU. Each input has 12 timed calls per revision after two discarded rounds. Both workers use automatic SIMD dispatch and must match their linked C reference, the output digest, the iteration count and the number of sweeps. The group values use the geometric mean of the per-image ratios. See the [revision and build instructions](../validation.md#compare-two-rust-revisions).

| CPU | Group | Faster | Before / after | Time saved | Peak RSS saved |
|---|---|---:|---:|---:|---:|
| x86_64 | Photos | 26/26 | 2.05× | 51.1% | -4.1% |
| x86_64 | Large synthetic | 8/8 | 1.91× | 47.6% | -0.7% |
| x86_64 | Thumbnails | 4/4 | 1.71× | 41.5% | -8.2% |
| x86_64 | All sRGB | 38/38 | 1.98× | 49.4% | -3.8% |
| x86_64 | PQ and HLG | 2/2 | 1.47× | 31.9% | -3.4% |
| x86_64 | All inputs | 40/40 | 1.95× | 48.7% | -3.8% |
| aarch64 | Photos | 26/26 | 2.07× | 51.8% | -2.7% |
| aarch64 | Large synthetic | 8/8 | 1.94× | 48.3% | -0.1% |
| aarch64 | Thumbnails | 4/4 | 1.90× | 47.3% | -3.0% |
| aarch64 | All sRGB | 38/38 | 2.02× | 50.6% | -2.1% |
| aarch64 | PQ and HLG | 2/2 | 1.45× | 31.2% | -1.2% |
| aarch64 | All inputs | 40/40 | 1.99× | 49.8% | -2.1% |

**x86_64** · [Workers](x86_64/paired-host.csv) · [Per-input comparison](x86_64/paired-summary.csv) · [Raw trials](x86_64/paired-trials.csv). No input was slower.

A separate 240-round check of `icon32` used the same workers. Median time changed from 96.8 µs to 90.5 µs. The group counts and ratios above use the original 12 rounds. [Summary](x86_64/icon32-recheck/paired-summary.csv) · [Trials](x86_64/icon32-recheck/paired-trials.csv).

**aarch64** · [Workers](aarch64/paired-host.csv) · [Per-input comparison](aarch64/paired-summary.csv) · [Raw trials](aarch64/paired-trials.csv). No input was slower.

## x86_64 · C SSE2 and Rust AVX2

AMD EPYC 9V74 80-Core Processor · rustc 1.85.0 (4d91de4e4 2025-02-17) · cc (Debian 14.2.0-19) 14.2.0. [Environment](x86_64/host.csv) · [Raw trials](x86_64/trials.csv) · [Per-case summaries](x86_64/summary.csv)

| Input | Size | Bits | C ms | Scalar ms | SIMD ms | C / SIMD | C MiB | SIMD MiB | Saved | Sweeps |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| gallery1 | 550×368 | 8→8 | 24.020 | 7.097 | 3.472 | 6.92× | 3.73 | 2.59 | 30.4% | 1 |
| gallery5 | 1024×752 | 8→8 | 65.591 | 22.966 | 10.004 | 6.56× | 9.98 | 5.07 | 49.2% | 1 |
| noise | 1920×1080 | 8→8 | 189.386 | 70.194 | 36.340 | 5.21× | 24.18 | 10.72 | 55.7% | 1 |
| lines | 1921×1081 | 8→8 | 311.088 | 115.388 | 47.796 | 6.51× | 24.18 | 10.71 | 55.7% | 1 |
| gradient | 3840×2160 | 8→8 | 846.493 | 260.938 | 126.473 | 6.69× | 92.43 | 37.43 | 59.5% | 1 |
| noise10 | 1920×1080 | 10→10 | 517.682 | 183.142 | 96.476 | 5.37× | 33.06 | 19.63 | 40.6% | 1 |
| lines12 | 2049×1537 | 12→12 | 394.846 | 176.157 | 80.694 | 4.89× | 49.56 | 28.91 | 41.7% | 1 |
| rgb16 | 1025×769 | 16→8 | 101.292 | 32.795 | 16.143 | 6.27× | 12.31 | 7.45 | 39.5% | 1 |
| noise12MP | 4000×3000 | 8→8 | 1252.690 | 385.624 | 222.502 | 5.63× | 133.06 | 53.43 | 59.8% | 1 |
| gradient48MP | 8000×6000 | 8→8 | 5369.712 | 1853.464 | 892.188 | 6.02× | 527.93 | 208.06 | 60.6% | 1 |
| pq | 640×360 | 10→10 | 565.819 | 15.852 | 11.448 | 49.43× | 4.93 | 3.73 | 24.5% | 1 |
| hlg | 640×360 | 12→10 | 520.706 | 26.400 | 12.599 | 41.33× | 4.93 | 3.79 | 23.2% | 1 |
| icon32 | 32×32 | 8→8 | 0.232 | 0.064 | 0.091 | 2.54× | 1.57 | 1.55 | 1.5% | 1 |
| thumb96 | 96×96 | 8→8 | 0.891 | 0.375 | 0.272 | 3.27× | 1.66 | 1.59 | 4.0% | 1 |
| thumb160 | 160×160 | 8→8 | 1.742 | 0.926 | 0.572 | 3.05× | 1.84 | 1.79 | 2.8% | 1 |
| thumb12bit | 129×81 | 12→12 | 1.213 | 0.801 | 0.383 | 3.17× | 1.71 | 1.64 | 4.6% | 1 |
| kodim01 | 768×512 | 8→8 | 41.607 | 11.687 | 6.488 | 6.41× | 5.85 | 3.43 | 41.4% | 1 |
| kodim02 | 768×512 | 8→8 | 37.598 | 13.033 | 7.009 | 5.36× | 5.85 | 3.43 | 41.3% | 1 |
| kodim03 | 768×512 | 8→8 | 34.487 | 11.407 | 5.741 | 6.01× | 5.85 | 3.43 | 41.4% | 1 |
| kodim04 | 512×768 | 8→8 | 39.529 | 13.333 | 8.804 | 4.49× | 5.68 | 3.42 | 39.9% | 1 |
| kodim05 | 768×512 | 8→8 | 31.594 | 12.125 | 5.740 | 5.50× | 5.85 | 3.43 | 41.3% | 1 |
| kodim06 | 768×512 | 8→8 | 38.194 | 12.660 | 6.725 | 5.68× | 5.85 | 3.43 | 41.4% | 1 |
| kodim07 | 768×512 | 8→8 | 34.034 | 13.096 | 7.132 | 4.77× | 5.85 | 3.43 | 41.4% | 1 |
| kodim08 | 768×512 | 8→8 | 33.760 | 11.179 | 6.598 | 5.12× | 5.85 | 3.43 | 41.5% | 1 |
| kodim09 | 512×768 | 8→8 | 38.560 | 14.307 | 6.598 | 5.84× | 5.81 | 3.41 | 41.2% | 1 |
| kodim10 | 512×768 | 8→8 | 38.930 | 13.028 | 7.213 | 5.40× | 5.81 | 3.41 | 41.2% | 1 |
| kodim11 | 768×512 | 8→8 | 40.976 | 15.021 | 6.133 | 6.68× | 5.85 | 3.43 | 41.4% | 1 |
| kodim12 | 768×512 | 8→8 | 40.690 | 14.706 | 7.894 | 5.15× | 5.85 | 3.43 | 41.4% | 1 |
| kodim13 | 768×512 | 8→8 | 29.568 | 10.566 | 5.410 | 5.47× | 5.89 | 3.42 | 41.9% | 1 |
| kodim14 | 768×512 | 8→8 | 26.777 | 9.944 | 4.859 | 5.51× | 5.85 | 3.43 | 41.5% | 1 |
| kodim15 | 768×512 | 8→8 | 35.958 | 16.084 | 7.320 | 4.91× | 5.81 | 3.41 | 41.2% | 1 |
| kodim16 | 768×512 | 8→8 | 34.999 | 12.474 | 5.605 | 6.24× | 5.85 | 3.43 | 41.5% | 1 |
| kodim17 | 512×768 | 8→8 | 41.091 | 12.258 | 5.705 | 7.20× | 5.85 | 3.41 | 41.7% | 1 |
| kodim18 | 512×768 | 8→8 | 53.327 | 24.971 | 10.304 | 5.18× | 5.79 | 3.42 | 41.0% | 1 |
| kodim19 | 512×768 | 8→8 | 33.860 | 9.893 | 5.218 | 6.49× | 5.80 | 3.42 | 41.1% | 1 |
| kodim20 | 768×512 | 8→8 | 33.116 | 10.316 | 6.695 | 4.95× | 5.85 | 3.43 | 41.5% | 1 |
| kodim21 | 768×512 | 8→8 | 48.291 | 21.615 | 10.148 | 4.76× | 5.85 | 3.43 | 41.4% | 1 |
| kodim22 | 768×512 | 8→8 | 36.055 | 13.679 | 6.802 | 5.30× | 5.85 | 3.43 | 41.4% | 1 |
| kodim23 | 768×512 | 8→8 | 38.437 | 12.792 | 6.032 | 6.37× | 5.85 | 3.43 | 41.4% | 1 |
| kodim24 | 768×512 | 8→8 | 59.424 | 19.916 | 8.705 | 6.83× | 5.85 | 3.43 | 41.4% | 1 |

## aarch64 · C NEON and Rust NEON

0x41 0xd0c 1 · rustc 1.85.0 (4d91de4e4 2025-02-17) · cc (Ubuntu 13.3.0-6ubuntu2~24.04.2) 13.3.0. [Environment](aarch64/host.csv) · [Raw trials](aarch64/trials.csv) · [Per-case summaries](aarch64/summary.csv)

| Input | Size | Bits | C ms | Scalar ms | SIMD ms | C / SIMD | C MiB | SIMD MiB | Saved | Sweeps |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| gallery1 | 550×368 | 8→8 | 19.509 | 5.387 | 3.429 | 5.69× | 4.47 | 3.16 | 29.4% | 1 |
| gallery5 | 1024×752 | 8→8 | 73.663 | 19.317 | 12.136 | 6.07× | 10.72 | 5.63 | 47.5% | 1 |
| noise | 1920×1080 | 8→8 | 197.531 | 58.620 | 37.798 | 5.23× | 24.85 | 11.22 | 54.8% | 1 |
| lines | 1921×1081 | 8→8 | 259.345 | 67.737 | 40.202 | 6.45× | 24.85 | 11.23 | 54.8% | 1 |
| gradient | 3840×2160 | 8→8 | 788.554 | 200.704 | 123.881 | 6.37× | 93.10 | 37.92 | 59.3% | 1 |
| noise10 | 1920×1080 | 10→10 | 325.468 | 106.397 | 70.777 | 4.60× | 33.72 | 20.13 | 40.3% | 1 |
| lines12 | 2049×1537 | 12→12 | 399.070 | 123.361 | 81.584 | 4.89× | 50.22 | 29.41 | 41.4% | 1 |
| rgb16 | 1025×769 | 16→8 | 77.000 | 22.418 | 15.056 | 5.11× | 12.97 | 7.96 | 38.7% | 1 |
| noise12MP | 4000×3000 | 8→8 | 1141.509 | 327.292 | 207.843 | 5.49× | 133.72 | 53.97 | 59.6% | 1 |
| gradient48MP | 8000×6000 | 8→8 | 4521.865 | 1146.832 | 703.242 | 6.43× | 528.60 | 208.60 | 60.5% | 1 |
| pq | 640×360 | 10→10 | 323.929 | 11.251 | 9.037 | 35.84× | 5.60 | 4.34 | 22.4% | 1 |
| hlg | 640×360 | 12→10 | 358.873 | 15.393 | 11.346 | 31.63× | 5.72 | 4.47 | 21.9% | 1 |
| icon32 | 32×32 | 8→8 | 0.182 | 0.060 | 0.049 | 3.70× | 2.25 | 2.05 | 8.9% | 1 |
| thumb96 | 96×96 | 8→8 | 1.214 | 0.425 | 0.278 | 4.37× | 2.34 | 2.09 | 10.7% | 1 |
| thumb160 | 160×160 | 8→8 | 2.482 | 0.887 | 0.630 | 3.94× | 2.52 | 2.30 | 8.7% | 1 |
| thumb12bit | 129×81 | 12→12 | 1.381 | 0.552 | 0.394 | 3.51× | 2.40 | 2.15 | 10.6% | 1 |
| kodim01 | 768×512 | 8→8 | 37.622 | 10.188 | 6.463 | 5.82× | 6.47 | 3.99 | 38.3% | 1 |
| kodim02 | 768×512 | 8→8 | 37.682 | 10.011 | 6.299 | 5.98× | 6.47 | 3.99 | 38.3% | 1 |
| kodim03 | 768×512 | 8→8 | 37.697 | 10.191 | 6.465 | 5.83× | 6.47 | 3.99 | 38.3% | 1 |
| kodim04 | 512×768 | 8→8 | 37.631 | 10.185 | 6.496 | 5.79× | 6.47 | 3.98 | 38.6% | 1 |
| kodim05 | 768×512 | 8→8 | 37.696 | 10.248 | 6.525 | 5.78× | 6.47 | 3.99 | 38.3% | 1 |
| kodim06 | 768×512 | 8→8 | 37.645 | 10.133 | 6.437 | 5.85× | 6.47 | 3.99 | 38.3% | 1 |
| kodim07 | 768×512 | 8→8 | 37.779 | 10.184 | 6.434 | 5.87× | 6.47 | 3.99 | 38.3% | 1 |
| kodim08 | 768×512 | 8→8 | 37.765 | 10.449 | 6.736 | 5.61× | 6.47 | 3.99 | 38.3% | 1 |
| kodim09 | 512×768 | 8→8 | 37.646 | 10.019 | 6.326 | 5.95× | 6.47 | 3.98 | 38.6% | 1 |
| kodim10 | 512×768 | 8→8 | 37.680 | 10.088 | 6.437 | 5.85× | 6.47 | 3.98 | 38.6% | 1 |
| kodim11 | 768×512 | 8→8 | 37.813 | 10.064 | 6.324 | 5.98× | 6.47 | 3.99 | 38.3% | 1 |
| kodim12 | 768×512 | 8→8 | 37.761 | 10.199 | 6.487 | 5.82× | 6.47 | 3.99 | 38.3% | 1 |
| kodim13 | 768×512 | 8→8 | 37.752 | 10.301 | 6.573 | 5.74× | 6.47 | 3.99 | 38.3% | 1 |
| kodim14 | 768×512 | 8→8 | 37.770 | 10.249 | 6.491 | 5.82× | 6.47 | 3.99 | 38.3% | 1 |
| kodim15 | 768×512 | 8→8 | 37.767 | 10.253 | 6.529 | 5.78× | 6.47 | 3.99 | 38.3% | 1 |
| kodim16 | 768×512 | 8→8 | 37.658 | 9.964 | 6.228 | 6.05× | 6.47 | 3.99 | 38.3% | 1 |
| kodim17 | 512×768 | 8→8 | 37.626 | 10.026 | 6.362 | 5.91× | 6.47 | 3.98 | 38.6% | 1 |
| kodim18 | 512×768 | 8→8 | 37.649 | 10.039 | 6.333 | 5.94× | 6.47 | 3.98 | 38.6% | 1 |
| kodim19 | 512×768 | 8→8 | 37.684 | 10.115 | 6.453 | 5.84× | 6.47 | 3.98 | 38.6% | 1 |
| kodim20 | 768×512 | 8→8 | 37.768 | 10.101 | 6.393 | 5.91× | 6.47 | 3.99 | 38.3% | 1 |
| kodim21 | 768×512 | 8→8 | 37.644 | 10.094 | 6.398 | 5.88× | 6.47 | 3.99 | 38.3% | 1 |
| kodim22 | 768×512 | 8→8 | 37.647 | 10.137 | 6.416 | 5.87× | 6.47 | 3.99 | 38.3% | 1 |
| kodim23 | 768×512 | 8→8 | 37.738 | 10.330 | 6.600 | 5.72× | 6.47 | 3.99 | 38.3% | 1 |
| kodim24 | 768×512 | 8→8 | 37.752 | 10.255 | 6.512 | 5.80× | 6.47 | 3.99 | 38.3% | 1 |

## Variation across inputs

The two thresholds here are reference points for interpreting a result. They are evaluated for each image separately before rounding the displayed percentages.

| CPU | Faster and lower RSS | At least 2× and 30% lower RSS | Below either threshold |
|---|---:|---:|---|
| x86_64 | 40/40 | 34/40 | pq, hlg, icon32, thumb96, thumb160, thumb12bit |
| aarch64 | 40/40 | 33/40 | gallery1, pq, hlg, icon32, thumb96, thumb160, thumb12bit |

On x86_64, the Rust scalar path was quicker than automatic SIMD on icon32. Small cold calls are sensitive to dispatch and timing overhead.

## Pixel checks

Each platform passed 4,608 grid cases and 1,024 stress cases with both native and scalar C builds. Both Rust kernels matched every Y, U and V sample of each matching reference. Every benchmark image also passed a direct comparison before timing.

Cross-platform digest differences in the 40 benchmarks occurred for `pq`, `hlg`. These are also differences between the two C builds. The per-platform acceptance criterion is exact equality with the corresponding C reference.
