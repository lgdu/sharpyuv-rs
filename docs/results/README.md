# Native SharpYUV measurements

Both runs used the complete source tree of revision `f728ba21104e1927c90750bad39638fb0df42459`. The ARM64 runner used a separate snapshot with the identical Git tree `27a271df9c376f232ae79eebdc7bfb18caab789b`. Each host file records its checkout and the SHA-256 of its worker. The baseline is SharpYUV 0.4.2 from libwebp 1.6.0 with SIMD enabled. Each trial performs one single-threaded RGB to YUV 4:2:0 conversion on one logical CPU.

For each input and implementation we discard two warm-ups, take the median of 12 elapsed times and the largest of 12 process peak RSS readings. RSS includes the resident input and output. A positive saving means lower memory use. See the [method and reproduction steps](../validation.md).

## Equal-weight comparison

Each group uses the geometric mean of the per-image ratios. The SIMD column isolates the gain over the same Rust code with scalar kernels. The first three groups partition the 38 sRGB cases. The HDR group is separate.

| CPU | Group | Inputs | C / Rust | Time saved | Scalar / SIMD | RSS saved |
|---|---|---:|---:|---:|---:|---:|
| x86_64 | Photos | 26 | 7.32× | 86.3% | 2.53× | 43.6% |
| x86_64 | Large synthetic | 8 | 7.02× | 85.7% | 2.51× | 52.8% |
| x86_64 | Thumbnails | 4 | 4.92× | 79.7% | 2.12× | 6.6% |
| x86_64 | All sRGB | 38 | 6.96× | 85.6% | 2.48× | 42.7% |
| x86_64 | PQ and HLG | 2 | 61.93× | 98.4% | 1.70× | 23.6% |
| aarch64 | Photos | 26 | 6.89× | 85.5% | 1.75× | 39.5% |
| aarch64 | Large synthetic | 8 | 6.33× | 84.2% | 1.70× | 52.0% |
| aarch64 | Thumbnails | 4 | 4.15× | 75.9% | 1.43× | 10.1% |
| aarch64 | All sRGB | 38 | 6.41× | 84.4% | 1.70× | 39.9% |
| aarch64 | PQ and HLG | 2 | 36.85× | 97.3% | 1.33× | 21.1% |

The two HDR cases amplify the effect of caching the original transfer equations. They do not predict the speedup of an HEIC, AVIF or WebP codec.

### Per-input results against upstream C

| CPU | Faster with lower RSS | At least 2× speedup | RSS down ≥30% | Both thresholds |
|---|---:|---:|---:|---:|
| x86_64 | 40/40 | 40/40 | 34/40 | 34/40 |
| aarch64 | 40/40 | 40/40 | 34/40 | 34/40 |

## Change from the previous Rust implementation

This separate run alternates the two Rust workers on one logical CPU. Each input has 12 timed calls per revision after two discarded rounds. Both workers use automatic SIMD dispatch and must match their linked C reference, the output digest, the iteration count and the number of sweeps. The group values use the geometric mean of the per-image ratios. See the [revision and build instructions](../validation.md#compare-two-rust-revisions).

| CPU | Group | Faster | Before / after | Time saved | Peak RSS saved |
|---|---|---:|---:|---:|---:|
| x86_64 | Photos | 26/26 | 1.31× | 23.5% | 4.0% |
| x86_64 | Large synthetic | 8/8 | 1.32× | 24.4% | 0.8% |
| x86_64 | Thumbnails | 4/4 | 1.72× | 41.9% | 1.5% |
| x86_64 | All sRGB | 38/38 | 1.35× | 25.8% | 3.1% |
| x86_64 | PQ and HLG | 1/2 | 1.02× | 1.7% | -0.4% |
| x86_64 | All inputs | 39/40 | 1.33× | 24.8% | 2.9% |
| aarch64 | Photos | 26/26 | 1.18× | 15.5% | 1.8% |
| aarch64 | Large synthetic | 8/8 | 1.14× | 12.6% | 0.1% |
| aarch64 | Thumbnails | 4/4 | 1.12× | 10.9% | -2.1% |
| aarch64 | All sRGB | 38/38 | 1.17× | 14.4% | 1.0% |
| aarch64 | PQ and HLG | 2/2 | 1.10× | 9.4% | -1.4% |
| aarch64 | All inputs | 40/40 | 1.16× | 14.1% | 0.9% |

**x86_64** · [Workers](x86_64/paired-host.csv) · [Per-input comparison](x86_64/paired-summary.csv) · [Raw trials](x86_64/paired-trials.csv). The 12-round median increased for `pq` (5.8% longer).

A separate 240-round check of `icon32` used the same workers. Median time changed from 97.3 µs to 63.5 µs. The group counts and ratios above use the original 12 rounds. [Summary](x86_64/icon32-recheck/paired-summary.csv) · [Trials](x86_64/icon32-recheck/paired-trials.csv).

**aarch64** · [Workers](aarch64/paired-host.csv) · [Per-input comparison](aarch64/paired-summary.csv) · [Raw trials](aarch64/paired-trials.csv). No input was slower.

### Additional paired measurements

These new processes used the same pinned CPU and binaries. All inputs in each group were repeated, including the faster ones. The numbers above still use the original 12 trials.

| CPU | Inputs | Rounds per input | Faster | Time saved | Peak RSS saved | CSV |
|---|---|---:|---:|---:|---:|---|
| x86_64 | Photos | 60 | 26/26 | 25.2% | 3.9% | [Summary](x86_64/photos/paired-summary.csv) · [Trials](x86_64/photos/paired-trials.csv) |
| x86_64 | Thumbnails | 240 | 4/4 | 42.3% | 1.2% | [Summary](x86_64/thumbnails/paired-summary.csv) · [Trials](x86_64/thumbnails/paired-trials.csv) |
| aarch64 | Photos | 60 | 26/26 | 15.5% | 1.8% | [Summary](aarch64/photos/paired-summary.csv) · [Trials](aarch64/photos/paired-trials.csv) |
| aarch64 | Thumbnails | 240 | 4/4 | 11.3% | -2.1% | [Summary](aarch64/thumbnails/paired-summary.csv) · [Trials](aarch64/thumbnails/paired-trials.csv) |

A targeted follow-up repeated four x86-64 synthetic inputs. Each showed less than 10% improvement in either the initial run or a separate test with a persistent process. Both columns below use fresh processes. The additional rounds are excluded from the group statistics above. [Summary](x86_64/synthetic/paired-summary.csv) · [Trials](x86_64/synthetic/paired-trials.csv)

| Input | Time saved, 12 rounds | Time saved, 60 more rounds |
|---|---:|---:|
| `lines` | 28.9% | 15.7% |
| `rgb16` | 10.8% | 16.7% |
| `pq` | -5.8% | 11.0% |
| `hlg` | 8.7% | 11.3% |

## Thread and SIMD checks

In a separate 12 MP conversion, Linux reported one thread on the selected CPU for upstream C, Rust scalar and both Rust SIMD workers. A separate 1080p probe counted calls to the C luma update, RGB update and row filter. All three used SSE2 on x86-64 and NEON on ARM64. The control builds used the scalar C functions. Neither probe ran during timing.

| CPU | Thread observations | C kernel calls |
|---|---|---|
| x86_64 | [Samples](x86_64/threads.csv) | [Calls](x86_64/dispatch.csv) |
| aarch64 | [Samples](aarch64/threads.csv) | [Calls](aarch64/dispatch.csv) |

## x86_64 · C SSE2 and Rust AVX2

AMD EPYC 9V74 80-Core Processor · rustc 1.85.0 (4d91de4e4 2025-02-17) · cc (Debian 14.2.0-19) 14.2.0. [Environment](x86_64/host.csv) · [Raw trials](x86_64/trials.csv) · [Per-case summaries](x86_64/summary.csv)

| Input | Size | Bits | C ms | Scalar ms | SIMD ms | C / SIMD | C MiB | SIMD MiB | Saved | Sweeps |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| gallery1 | 550×368 | 8→8 | 16.929 | 5.987 | 2.709 | 6.25× | 3.73 | 2.46 | 34.1% | 1 |
| gallery5 | 1024×752 | 8→8 | 113.838 | 32.606 | 12.378 | 9.20× | 9.98 | 4.93 | 50.6% | 1 |
| noise | 1920×1080 | 8→8 | 246.354 | 94.038 | 30.004 | 8.21× | 24.19 | 10.59 | 56.2% | 1 |
| lines | 1921×1081 | 8→8 | 300.817 | 97.883 | 42.636 | 7.06× | 24.20 | 10.58 | 56.3% | 1 |
| gradient | 3840×2160 | 8→8 | 756.445 | 243.942 | 95.498 | 7.92× | 92.45 | 37.31 | 59.6% | 1 |
| noise10 | 1920×1080 | 10→10 | 309.500 | 132.875 | 44.325 | 6.98× | 33.07 | 19.50 | 41.0% | 1 |
| lines12 | 2049×1537 | 12→12 | 440.010 | 164.775 | 80.711 | 5.45× | 49.57 | 28.73 | 42.0% | 1 |
| rgb16 | 1025×769 | 16→8 | 111.638 | 36.908 | 17.091 | 6.53× | 12.33 | 7.28 | 41.0% | 1 |
| noise12MP | 4000×3000 | 8→8 | 1111.552 | 435.399 | 184.989 | 6.01× | 133.07 | 53.32 | 59.9% | 1 |
| gradient48MP | 8000×6000 | 8→8 | 5280.971 | 1726.012 | 616.862 | 8.56× | 527.96 | 207.94 | 60.6% | 1 |
| pq | 640×360 | 10→10 | 472.336 | 11.586 | 7.340 | 64.35× | 4.95 | 3.75 | 24.3% | 1 |
| hlg | 640×360 | 12→10 | 631.085 | 19.476 | 10.588 | 59.61× | 4.95 | 3.81 | 23.0% | 1 |
| icon32 | 32×32 | 8→8 | 0.196 | 0.074 | 0.086 | 2.27× | 1.59 | 1.54 | 2.7% | 1 |
| thumb96 | 96×96 | 8→8 | 1.548 | 0.505 | 0.190 | 8.14× | 1.67 | 1.59 | 4.7% | 1 |
| thumb160 | 160×160 | 8→8 | 2.702 | 1.149 | 0.420 | 6.43× | 1.86 | 1.59 | 14.3% | 1 |
| thumb12bit | 129×81 | 12→12 | 1.588 | 1.051 | 0.322 | 4.93× | 1.73 | 1.66 | 4.3% | 1 |
| kodim01 | 768×512 | 8→8 | 44.602 | 15.960 | 6.209 | 7.18× | 5.86 | 3.29 | 43.8% | 1 |
| kodim02 | 768×512 | 8→8 | 31.312 | 10.813 | 4.412 | 7.10× | 5.86 | 3.29 | 43.8% | 1 |
| kodim03 | 768×512 | 8→8 | 44.840 | 15.868 | 6.126 | 7.32× | 5.85 | 3.29 | 43.7% | 1 |
| kodim04 | 512×768 | 8→8 | 41.551 | 17.805 | 5.885 | 7.06× | 5.82 | 3.27 | 43.8% | 1 |
| kodim05 | 768×512 | 8→8 | 38.336 | 13.164 | 5.779 | 6.63× | 5.86 | 3.29 | 43.8% | 1 |
| kodim06 | 768×512 | 8→8 | 35.810 | 9.512 | 4.675 | 7.66× | 5.82 | 3.29 | 43.5% | 1 |
| kodim07 | 768×512 | 8→8 | 38.431 | 12.674 | 4.567 | 8.42× | 5.82 | 3.30 | 43.4% | 1 |
| kodim08 | 768×512 | 8→8 | 32.547 | 13.129 | 5.139 | 6.33× | 5.86 | 3.27 | 44.1% | 1 |
| kodim09 | 512×768 | 8→8 | 38.934 | 15.665 | 5.215 | 7.47× | 5.84 | 3.28 | 43.9% | 1 |
| kodim10 | 512×768 | 8→8 | 39.530 | 12.978 | 5.380 | 7.35× | 5.82 | 3.29 | 43.5% | 1 |
| kodim11 | 768×512 | 8→8 | 29.848 | 9.927 | 4.162 | 7.17× | 5.86 | 3.30 | 43.7% | 1 |
| kodim12 | 768×512 | 8→8 | 33.123 | 12.422 | 4.799 | 6.90× | 5.86 | 3.29 | 43.8% | 1 |
| kodim13 | 768×512 | 8→8 | 39.031 | 14.612 | 4.654 | 8.39× | 5.86 | 3.30 | 43.7% | 1 |
| kodim14 | 768×512 | 8→8 | 36.423 | 13.909 | 6.010 | 6.06× | 5.86 | 3.29 | 43.8% | 1 |
| kodim15 | 768×512 | 8→8 | 41.803 | 14.033 | 5.860 | 7.13× | 5.86 | 3.29 | 43.8% | 1 |
| kodim16 | 768×512 | 8→8 | 42.477 | 15.278 | 5.449 | 7.79× | 5.82 | 3.29 | 43.5% | 1 |
| kodim17 | 512×768 | 8→8 | 41.481 | 11.656 | 4.922 | 8.43× | 5.82 | 3.28 | 43.7% | 1 |
| kodim18 | 512×768 | 8→8 | 35.975 | 13.794 | 5.421 | 6.64× | 5.82 | 3.29 | 43.4% | 1 |
| kodim19 | 512×768 | 8→8 | 33.203 | 11.951 | 4.877 | 6.81× | 5.73 | 3.28 | 42.8% | 1 |
| kodim20 | 768×512 | 8→8 | 39.057 | 13.530 | 4.912 | 7.95× | 5.86 | 3.27 | 44.1% | 1 |
| kodim21 | 768×512 | 8→8 | 35.032 | 12.264 | 5.652 | 6.20× | 5.86 | 3.29 | 43.8% | 1 |
| kodim22 | 768×512 | 8→8 | 36.676 | 12.457 | 5.323 | 6.89× | 5.86 | 3.29 | 43.8% | 1 |
| kodim23 | 768×512 | 8→8 | 44.202 | 12.524 | 4.759 | 9.29× | 5.86 | 3.29 | 43.8% | 1 |
| kodim24 | 768×512 | 8→8 | 35.726 | 12.517 | 4.520 | 7.90× | 5.86 | 3.29 | 43.8% | 1 |

## aarch64 · C NEON and Rust NEON

0x41 0xd0c 1 · rustc 1.85.0 (4d91de4e4 2025-02-17) · cc (Ubuntu 13.3.0-6ubuntu2~24.04.2) 13.3.0. [Environment](aarch64/host.csv) · [Raw trials](aarch64/trials.csv) · [Per-case summaries](aarch64/summary.csv)

| Input | Size | Bits | C ms | Scalar ms | SIMD ms | C / SIMD | C MiB | SIMD MiB | Saved | Sweeps |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| gallery1 | 550×368 | 8→8 | 19.518 | 5.090 | 2.901 | 6.73× | 4.47 | 3.09 | 31.0% | 1 |
| gallery5 | 1024×752 | 8→8 | 74.220 | 18.373 | 10.439 | 7.11× | 10.72 | 5.56 | 48.1% | 1 |
| noise | 1920×1080 | 8→8 | 198.301 | 54.806 | 31.448 | 6.31× | 24.85 | 11.21 | 54.9% | 1 |
| lines | 1921×1081 | 8→8 | 259.867 | 65.747 | 35.183 | 7.39× | 24.85 | 11.22 | 54.8% | 1 |
| gradient | 3840×2160 | 8→8 | 789.105 | 191.212 | 105.512 | 7.48× | 93.10 | 37.91 | 59.3% | 1 |
| noise10 | 1920×1080 | 10→10 | 326.525 | 98.929 | 63.245 | 5.16× | 33.72 | 20.08 | 40.4% | 1 |
| lines12 | 2049×1537 | 12→12 | 399.340 | 114.008 | 72.497 | 5.51× | 50.22 | 29.41 | 41.4% | 1 |
| rgb16 | 1025×769 | 16→8 | 77.058 | 22.144 | 14.776 | 5.21× | 12.97 | 7.95 | 38.7% | 1 |
| noise12MP | 4000×3000 | 8→8 | 1140.976 | 304.735 | 172.573 | 6.61× | 133.72 | 53.85 | 59.7% | 1 |
| gradient48MP | 8000×6000 | 8→8 | 4551.670 | 1104.511 | 606.545 | 7.50× | 528.60 | 208.47 | 60.6% | 1 |
| pq | 640×360 | 10→10 | 325.470 | 10.454 | 8.210 | 39.64× | 5.60 | 4.41 | 21.3% | 1 |
| hlg | 640×360 | 12→10 | 360.762 | 14.601 | 10.535 | 34.24× | 5.72 | 4.53 | 20.8% | 1 |
| icon32 | 32×32 | 8→8 | 0.187 | 0.068 | 0.059 | 3.19× | 2.31 | 2.11 | 8.6% | 1 |
| thumb96 | 96×96 | 8→8 | 1.219 | 0.382 | 0.241 | 5.06× | 2.41 | 2.16 | 10.4% | 1 |
| thumb160 | 160×160 | 8→8 | 2.480 | 0.808 | 0.507 | 4.89× | 2.59 | 2.30 | 11.2% | 1 |
| thumb12bit | 129×81 | 12→12 | 1.380 | 0.533 | 0.368 | 3.76× | 2.46 | 2.21 | 10.3% | 1 |
| kodim01 | 768×512 | 8→8 | 37.700 | 9.638 | 5.482 | 6.88× | 6.47 | 3.92 | 39.4% | 1 |
| kodim02 | 768×512 | 8→8 | 37.844 | 9.536 | 5.393 | 7.02× | 6.47 | 3.92 | 39.4% | 1 |
| kodim03 | 768×512 | 8→8 | 37.613 | 9.544 | 5.422 | 6.94× | 6.47 | 3.92 | 39.4% | 1 |
| kodim04 | 512×768 | 8→8 | 37.623 | 9.543 | 5.493 | 6.85× | 6.47 | 3.91 | 39.6% | 1 |
| kodim05 | 768×512 | 8→8 | 37.763 | 9.678 | 5.489 | 6.88× | 6.47 | 3.92 | 39.4% | 1 |
| kodim06 | 768×512 | 8→8 | 37.714 | 9.594 | 5.502 | 6.85× | 6.47 | 3.92 | 39.4% | 1 |
| kodim07 | 768×512 | 8→8 | 37.723 | 9.573 | 5.445 | 6.93× | 6.47 | 3.92 | 39.4% | 1 |
| kodim08 | 768×512 | 8→8 | 37.746 | 9.811 | 5.721 | 6.60× | 6.47 | 3.92 | 39.4% | 1 |
| kodim09 | 512×768 | 8→8 | 37.771 | 9.529 | 5.473 | 6.90× | 6.47 | 3.91 | 39.6% | 1 |
| kodim10 | 512×768 | 8→8 | 37.610 | 9.567 | 5.469 | 6.88× | 6.47 | 3.91 | 39.6% | 1 |
| kodim11 | 768×512 | 8→8 | 37.662 | 9.539 | 5.429 | 6.94× | 6.47 | 3.92 | 39.4% | 1 |
| kodim12 | 768×512 | 8→8 | 37.738 | 9.640 | 5.513 | 6.85× | 6.47 | 3.92 | 39.4% | 1 |
| kodim13 | 768×512 | 8→8 | 37.634 | 9.758 | 5.623 | 6.69× | 6.47 | 3.92 | 39.4% | 1 |
| kodim14 | 768×512 | 8→8 | 38.367 | 9.666 | 5.533 | 6.93× | 6.47 | 3.92 | 39.4% | 1 |
| kodim15 | 768×512 | 8→8 | 37.658 | 9.677 | 5.562 | 6.77× | 6.47 | 3.92 | 39.4% | 1 |
| kodim16 | 768×512 | 8→8 | 37.557 | 9.469 | 5.333 | 7.04× | 6.47 | 3.92 | 39.4% | 1 |
| kodim17 | 512×768 | 8→8 | 37.843 | 9.510 | 5.421 | 6.98× | 6.47 | 3.91 | 39.6% | 1 |
| kodim18 | 512×768 | 8→8 | 37.638 | 9.488 | 5.396 | 6.98× | 6.47 | 3.91 | 39.6% | 1 |
| kodim19 | 512×768 | 8→8 | 37.671 | 9.565 | 5.519 | 6.83× | 6.47 | 3.91 | 39.6% | 1 |
| kodim20 | 768×512 | 8→8 | 37.700 | 9.565 | 5.426 | 6.95× | 6.47 | 3.92 | 39.4% | 1 |
| kodim21 | 768×512 | 8→8 | 37.723 | 9.540 | 5.423 | 6.96× | 6.47 | 3.92 | 39.4% | 1 |
| kodim22 | 768×512 | 8→8 | 37.655 | 9.596 | 5.447 | 6.91× | 6.47 | 3.92 | 39.4% | 1 |
| kodim23 | 768×512 | 8→8 | 37.744 | 9.687 | 5.556 | 6.79× | 6.47 | 3.92 | 39.4% | 1 |
| kodim24 | 768×512 | 8→8 | 37.772 | 9.628 | 5.499 | 6.87× | 6.47 | 3.92 | 39.4% | 1 |

## Variation across inputs

The two thresholds here are reference points for interpreting a result. They are evaluated for each image separately before rounding the displayed percentages.

| CPU | Faster and lower RSS | At least 2× and 30% lower RSS | Below either threshold |
|---|---:|---:|---|
| x86_64 | 40/40 | 34/40 | pq, hlg, icon32, thumb96, thumb160, thumb12bit |
| aarch64 | 40/40 | 34/40 | pq, hlg, icon32, thumb96, thumb160, thumb12bit |

On x86_64, the Rust scalar path was quicker than automatic SIMD on icon32. Small cold calls are sensitive to dispatch and timing overhead.

## Pixel checks

Each platform passed 4,608 grid cases and 1,024 stress cases with both native and scalar C builds. Both Rust kernels matched every Y, U and V sample of each matching reference. Every benchmark image also passed a direct comparison before timing.

Cross-platform digest differences in the 40 benchmarks occurred for `pq`, `hlg`. These are also differences between the two C builds. The per-platform acceptance criterion is exact equality with the corresponding C reference.
