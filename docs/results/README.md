# Native SharpYUV measurements

Both Linux runs used revision `499fc895112f1f80bdffa69c14e8cf5f7c61b51a`. The baseline is SharpYUV 0.4.2 from libwebp 1.6.0 with SIMD enabled. Each trial performs one complete RGB to YUV 4:2:0 conversion on one logical CPU.

For each input and implementation we discard two warm-ups, take the median of 12 elapsed times and the largest of 12 process peak RSS readings. RSS includes the resident input and output. A positive saving means lower memory use. See the [method and reproduction steps](../validation.md).

## Equal-weight comparison

Each group uses the geometric mean of the per-image ratios. The SIMD column isolates the gain over the same Rust code with scalar kernels. The first three groups partition the 38 sRGB cases. The HDR group is separate.

| CPU | Group | Inputs | C / Rust | Time saved | Scalar / SIMD | RSS saved |
|---|---|---:|---:|---:|---:|---:|
| x86_64 | Photos | 26 | 4.64× | 78.5% | 1.63× | 41.4% |
| x86_64 | Large synthetic | 8 | 4.83× | 79.3% | 1.66× | 52.4% |
| x86_64 | Thumbnails | 4 | 2.77× | 63.9% | 1.33× | 3.4% |
| x86_64 | All sRGB | 38 | 4.43× | 77.4% | 1.60× | 40.8% |
| x86_64 | PQ and HLG | 2 | 39.55× | 97.5% | 1.33× | 23.8% |
| aarch64 | Photos | 26 | 5.37× | 81.4% | 1.45× | 38.4% |
| aarch64 | Large synthetic | 8 | 5.15× | 80.6% | 1.46× | 52.0% |
| aarch64 | Thumbnails | 4 | 3.68× | 72.8% | 1.31× | 9.7% |
| aarch64 | All sRGB | 38 | 5.12× | 80.5% | 1.44× | 39.2% |
| aarch64 | PQ and HLG | 2 | 32.35× | 96.9% | 1.26× | 22.2% |

The two HDR cases amplify the effect of caching the original transfer equations. They do not predict the speedup of an HEIC, AVIF or WebP codec.

## Change from the previous Rust implementation

This separate run alternates the two Rust workers on one logical CPU. Each input has 12 timed calls per revision after two discarded rounds. Both workers use automatic SIMD dispatch and must match their linked C reference, the output digest, the iteration count and the number of sweeps. The group values use the geometric mean of the per-image ratios. See the [revision and build instructions](../validation.md#compare-two-rust-revisions).

| CPU | Group | Faster | Before / after | Time saved | Peak RSS saved |
|---|---|---:|---:|---:|---:|
| x86_64 | Photos | 26/26 | 1.71× | 41.6% | -3.9% |
| x86_64 | Large synthetic | 8/8 | 1.70× | 41.2% | -0.7% |
| x86_64 | Thumbnails | 3/4 | 1.58× | 36.6% | -10.3% |
| x86_64 | All sRGB | 37/38 | 1.69× | 41.0% | -3.8% |
| x86_64 | PQ and HLG | 2/2 | 1.13× | 11.5% | -3.1% |
| aarch64 | Photos | 26/26 | 1.91× | 47.6% | -2.7% |
| aarch64 | Large synthetic | 8/8 | 1.80× | 44.5% | -0.1% |
| aarch64 | Thumbnails | 4/4 | 1.83× | 45.5% | -3.0% |
| aarch64 | All sRGB | 38/38 | 1.88× | 46.7% | -2.1% |
| aarch64 | PQ and HLG | 2/2 | 1.40× | 28.7% | -1.2% |

**x86_64** · [Workers](x86_64/paired-host.csv) · [Per-input comparison](x86_64/paired-summary.csv) · [Raw trials](x86_64/paired-trials.csv). The following inputs took longer in this run — icon32 (13.8% longer).

A separate 240-round check of `icon32` used the same workers. Median time changed from 98.7 µs to 97.1 µs. The group counts and ratios above use the original 12 rounds. [Summary](x86_64/icon32-recheck/paired-summary.csv) · [Trials](x86_64/icon32-recheck/paired-trials.csv).

**aarch64** · [Workers](aarch64/paired-host.csv) · [Per-input comparison](aarch64/paired-summary.csv) · [Raw trials](aarch64/paired-trials.csv). No input was slower.

## x86_64 · C SSE2 and Rust AVX2

AMD EPYC 9V74 80-Core Processor · rustc 1.85.0 (4d91de4e4 2025-02-17) · cc (Debian 14.2.0-19) 14.2.0. [Environment](x86_64/host.csv) · [Raw trials](x86_64/trials.csv) · [Per-case summaries](x86_64/summary.csv)

| Input | Size | Bits | C ms | Scalar ms | SIMD ms | C / SIMD | C MiB | SIMD MiB | Saved | Sweeps |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| gallery1 | 550×368 | 8→8 | 21.792 | 6.491 | 5.336 | 4.08× | 3.73 | 2.59 | 30.4% | 1 |
| gallery5 | 1024×752 | 8→8 | 63.955 | 23.436 | 12.986 | 4.92× | 9.93 | 5.03 | 49.4% | 1 |
| noise | 1920×1080 | 8→8 | 184.810 | 72.856 | 42.325 | 4.37× | 24.18 | 10.71 | 55.7% | 1 |
| lines | 1921×1081 | 8→8 | 292.782 | 92.299 | 48.441 | 6.04× | 24.18 | 10.72 | 55.7% | 1 |
| gradient | 3840×2160 | 8→8 | 987.408 | 273.445 | 174.061 | 5.67× | 92.43 | 37.52 | 59.4% | 1 |
| noise10 | 1920×1080 | 10→10 | 290.927 | 119.149 | 65.268 | 4.46× | 33.06 | 19.63 | 40.6% | 1 |
| lines12 | 2049×1537 | 12→12 | 523.679 | 185.418 | 98.259 | 5.33× | 49.56 | 28.91 | 41.7% | 1 |
| rgb16 | 1025×769 | 16→8 | 83.725 | 33.912 | 26.126 | 3.20× | 12.31 | 7.46 | 39.4% | 1 |
| noise12MP | 4000×3000 | 8→8 | 1345.733 | 448.294 | 299.739 | 4.49× | 133.06 | 53.43 | 59.8% | 1 |
| gradient48MP | 8000×6000 | 8→8 | 5203.593 | 1519.276 | 902.829 | 5.76× | 527.93 | 208.05 | 60.6% | 1 |
| pq | 640×360 | 10→10 | 521.427 | 14.943 | 11.822 | 44.11× | 4.93 | 3.73 | 24.4% | 1 |
| hlg | 640×360 | 12→10 | 591.345 | 23.169 | 16.677 | 35.46× | 4.93 | 3.79 | 23.1% | 1 |
| icon32 | 32×32 | 8→8 | 0.123 | 0.059 | 0.084 | 1.47× | 1.57 | 1.54 | 1.7% | 1 |
| thumb96 | 96×96 | 8→8 | 0.712 | 0.339 | 0.260 | 2.74× | 1.67 | 1.59 | 4.7% | 1 |
| thumb160 | 160×160 | 8→8 | 1.608 | 0.685 | 0.606 | 2.65× | 1.85 | 1.80 | 2.3% | 1 |
| thumb12bit | 129×81 | 12→12 | 2.788 | 1.510 | 0.506 | 5.51× | 1.72 | 1.64 | 4.8% | 1 |
| kodim01 | 768×512 | 8→8 | 49.296 | 17.060 | 12.367 | 3.99× | 5.85 | 3.43 | 41.3% | 1 |
| kodim02 | 768×512 | 8→8 | 30.326 | 9.713 | 6.099 | 4.97× | 5.81 | 3.43 | 41.0% | 1 |
| kodim03 | 768×512 | 8→8 | 34.050 | 12.877 | 7.559 | 4.50× | 5.85 | 3.43 | 41.4% | 1 |
| kodim04 | 512×768 | 8→8 | 35.111 | 11.138 | 7.647 | 4.59× | 5.80 | 3.41 | 41.1% | 1 |
| kodim05 | 768×512 | 8→8 | 36.570 | 12.923 | 7.626 | 4.80× | 5.85 | 3.43 | 41.4% | 1 |
| kodim06 | 768×512 | 8→8 | 36.065 | 12.044 | 8.570 | 4.21× | 5.85 | 3.43 | 41.4% | 1 |
| kodim07 | 768×512 | 8→8 | 32.169 | 10.461 | 6.673 | 4.82× | 5.89 | 3.43 | 41.8% | 1 |
| kodim08 | 768×512 | 8→8 | 34.856 | 11.358 | 6.339 | 5.50× | 5.89 | 3.43 | 41.8% | 1 |
| kodim09 | 512×768 | 8→8 | 29.827 | 12.235 | 7.005 | 4.26× | 5.81 | 3.41 | 41.2% | 1 |
| kodim10 | 512×768 | 8→8 | 35.419 | 12.593 | 8.161 | 4.34× | 5.85 | 3.41 | 41.7% | 1 |
| kodim11 | 768×512 | 8→8 | 36.434 | 12.642 | 6.178 | 5.90× | 5.81 | 3.43 | 41.0% | 1 |
| kodim12 | 768×512 | 8→8 | 40.936 | 12.582 | 6.981 | 5.86× | 5.89 | 3.43 | 41.8% | 1 |
| kodim13 | 768×512 | 8→8 | 40.122 | 14.440 | 8.721 | 4.60× | 5.85 | 3.43 | 41.4% | 1 |
| kodim14 | 768×512 | 8→8 | 38.806 | 13.805 | 10.180 | 3.81× | 5.85 | 3.43 | 41.4% | 1 |
| kodim15 | 768×512 | 8→8 | 40.909 | 11.965 | 9.490 | 4.31× | 5.89 | 3.38 | 42.6% | 1 |
| kodim16 | 768×512 | 8→8 | 28.926 | 11.547 | 6.971 | 4.15× | 5.85 | 3.43 | 41.3% | 1 |
| kodim17 | 512×768 | 8→8 | 35.166 | 12.801 | 7.353 | 4.78× | 5.80 | 3.42 | 41.1% | 1 |
| kodim18 | 512×768 | 8→8 | 30.539 | 11.239 | 7.607 | 4.01× | 5.85 | 3.42 | 41.6% | 1 |
| kodim19 | 512×768 | 8→8 | 37.639 | 12.822 | 8.406 | 4.48× | 5.80 | 3.41 | 41.3% | 1 |
| kodim20 | 768×512 | 8→8 | 34.729 | 13.964 | 7.486 | 4.64× | 5.80 | 3.43 | 40.9% | 1 |
| kodim21 | 768×512 | 8→8 | 37.042 | 13.617 | 7.317 | 5.06× | 5.85 | 3.43 | 41.4% | 1 |
| kodim22 | 768×512 | 8→8 | 39.574 | 14.987 | 6.895 | 5.74× | 5.85 | 3.43 | 41.5% | 1 |
| kodim23 | 768×512 | 8→8 | 45.903 | 15.543 | 9.666 | 4.75× | 5.85 | 3.43 | 41.4% | 1 |
| kodim24 | 768×512 | 8→8 | 34.315 | 13.921 | 7.803 | 4.40× | 5.85 | 3.43 | 41.4% | 1 |

## aarch64 · C NEON and Rust NEON

0x41 0xd0c 1 · rustc 1.85.0 (4d91de4e4 2025-02-17) · cc (Ubuntu 13.3.0-6ubuntu2~24.04.2) 13.3.0. [Environment](aarch64/host.csv) · [Raw trials](aarch64/trials.csv) · [Per-case summaries](aarch64/summary.csv)

| Input | Size | Bits | C ms | Scalar ms | SIMD ms | C / SIMD | C MiB | SIMD MiB | Saved | Sweeps |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| gallery1 | 550×368 | 8→8 | 19.605 | 5.377 | 3.705 | 5.29× | 4.47 | 3.16 | 29.4% | 1 |
| gallery5 | 1024×752 | 8→8 | 74.026 | 19.392 | 13.233 | 5.59× | 10.72 | 5.63 | 47.5% | 1 |
| noise | 1920×1080 | 8→8 | 197.367 | 58.885 | 40.507 | 4.87× | 24.85 | 11.22 | 54.8% | 1 |
| lines | 1921×1081 | 8→8 | 259.313 | 67.908 | 43.049 | 6.02× | 24.85 | 11.23 | 54.8% | 1 |
| gradient | 3840×2160 | 8→8 | 790.313 | 200.787 | 135.297 | 5.84× | 93.10 | 37.92 | 59.3% | 1 |
| noise10 | 1920×1080 | 10→10 | 325.636 | 106.327 | 74.164 | 4.39× | 33.72 | 20.13 | 40.3% | 1 |
| lines12 | 2049×1537 | 12→12 | 397.858 | 122.992 | 85.975 | 4.63× | 50.22 | 29.41 | 41.4% | 1 |
| rgb16 | 1025×769 | 16→8 | 76.684 | 22.428 | 16.108 | 4.76× | 12.97 | 7.96 | 38.7% | 1 |
| noise12MP | 4000×3000 | 8→8 | 1133.406 | 325.963 | 222.943 | 5.08× | 133.72 | 53.97 | 59.6% | 1 |
| gradient48MP | 8000×6000 | 8→8 | 4528.743 | 1150.636 | 772.136 | 5.87× | 528.60 | 208.60 | 60.5% | 1 |
| pq | 640×360 | 10→10 | 323.875 | 11.313 | 9.400 | 34.46× | 5.60 | 4.34 | 22.4% | 1 |
| hlg | 640×360 | 12→10 | 358.953 | 15.499 | 11.815 | 30.38× | 5.72 | 4.47 | 21.9% | 1 |
| icon32 | 32×32 | 8→8 | 0.181 | 0.060 | 0.050 | 3.58× | 2.25 | 2.05 | 8.9% | 1 |
| thumb96 | 96×96 | 8→8 | 1.221 | 0.400 | 0.294 | 4.16× | 2.34 | 2.09 | 10.5% | 1 |
| thumb160 | 160×160 | 8→8 | 2.492 | 0.899 | 0.661 | 3.77× | 2.52 | 2.30 | 8.7% | 1 |
| thumb12bit | 129×81 | 12→12 | 1.399 | 0.567 | 0.427 | 3.28× | 2.40 | 2.15 | 10.6% | 1 |
| kodim01 | 768×512 | 8→8 | 37.741 | 10.323 | 7.075 | 5.33× | 6.47 | 3.99 | 38.3% | 1 |
| kodim02 | 768×512 | 8→8 | 37.807 | 10.119 | 6.933 | 5.45× | 6.47 | 3.99 | 38.3% | 1 |
| kodim03 | 768×512 | 8→8 | 37.735 | 10.185 | 6.987 | 5.40× | 6.47 | 3.99 | 38.3% | 1 |
| kodim04 | 512×768 | 8→8 | 37.677 | 10.167 | 7.051 | 5.34× | 6.47 | 3.98 | 38.6% | 1 |
| kodim05 | 768×512 | 8→8 | 37.692 | 10.272 | 7.071 | 5.33× | 6.47 | 3.99 | 38.3% | 1 |
| kodim06 | 768×512 | 8→8 | 37.711 | 10.184 | 6.991 | 5.39× | 6.47 | 3.99 | 38.3% | 1 |
| kodim07 | 768×512 | 8→8 | 37.727 | 10.263 | 7.079 | 5.33× | 6.47 | 3.99 | 38.3% | 1 |
| kodim08 | 768×512 | 8→8 | 37.765 | 10.502 | 7.303 | 5.17× | 6.47 | 3.99 | 38.3% | 1 |
| kodim09 | 512×768 | 8→8 | 37.828 | 10.130 | 6.974 | 5.42× | 6.47 | 3.98 | 38.6% | 1 |
| kodim10 | 512×768 | 8→8 | 37.782 | 10.167 | 7.004 | 5.39× | 6.47 | 3.98 | 38.6% | 1 |
| kodim11 | 768×512 | 8→8 | 37.700 | 10.078 | 6.864 | 5.49× | 6.47 | 3.99 | 38.3% | 1 |
| kodim12 | 768×512 | 8→8 | 37.785 | 10.265 | 7.107 | 5.32× | 6.47 | 3.99 | 38.3% | 1 |
| kodim13 | 768×512 | 8→8 | 37.789 | 10.359 | 7.178 | 5.26× | 6.47 | 3.99 | 38.3% | 1 |
| kodim14 | 768×512 | 8→8 | 37.657 | 10.293 | 7.092 | 5.31× | 6.47 | 3.99 | 38.3% | 1 |
| kodim15 | 768×512 | 8→8 | 37.890 | 10.340 | 7.144 | 5.30× | 6.47 | 3.99 | 38.3% | 1 |
| kodim16 | 768×512 | 8→8 | 37.636 | 9.983 | 6.795 | 5.54× | 6.47 | 3.99 | 38.3% | 1 |
| kodim17 | 512×768 | 8→8 | 37.640 | 10.084 | 6.957 | 5.41× | 6.47 | 3.98 | 38.6% | 1 |
| kodim18 | 512×768 | 8→8 | 37.708 | 10.054 | 6.936 | 5.44× | 6.47 | 3.98 | 38.6% | 1 |
| kodim19 | 512×768 | 8→8 | 37.655 | 10.197 | 7.097 | 5.31× | 6.47 | 3.98 | 38.6% | 1 |
| kodim20 | 768×512 | 8→8 | 37.648 | 10.102 | 6.917 | 5.44× | 6.47 | 3.99 | 38.3% | 1 |
| kodim21 | 768×512 | 8→8 | 37.755 | 10.182 | 6.989 | 5.40× | 6.47 | 3.99 | 38.3% | 1 |
| kodim22 | 768×512 | 8→8 | 37.825 | 10.249 | 7.068 | 5.35× | 6.47 | 3.99 | 38.3% | 1 |
| kodim23 | 768×512 | 8→8 | 37.730 | 10.356 | 7.135 | 5.29× | 6.47 | 3.99 | 38.3% | 1 |
| kodim24 | 768×512 | 8→8 | 37.777 | 10.248 | 7.103 | 5.32× | 6.47 | 3.99 | 38.3% | 1 |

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
