# Correctness and measurement guide

[Per-image measurements and raw data](results/README.md) · [C integration](c-api.md)

The reference is [libwebp v1.6.0](https://github.com/webmproject/libwebp/tree/v1.6.0/sharpyuv),
which contains SharpYUV 0.4.2. The library and the optional C interface are pure Rust.
The separate validation executable links a local build of upstream C.

## Reproduce on Linux

Use Rust 1.85.0, a C compiler, CMake, GNU binutils, curl, Python 3.10 or later and a machine with AVX2 or AArch64 NEON.
The public CI file uses GitHub-hosted runners only. Measurements are opt-in.
Run from a clean checkout on an idle machine with at least 2 GiB free RAM.

```sh
export RUSTUP_TOOLCHAIN=1.85.0
bash tools/verify.sh
bash tools/measure.sh
bash tools/sdk.sh
```

- [reference.sh](../tools/reference.sh) checks the official tarball's SHA-256, builds a Release static library with SIMD enabled and checks for SSE2 or NEON machine code.
- [verify.sh](../tools/verify.sh) runs Rust tests, regenerates the sRGB knots and compares each plane with upstream. It also runs [extended.sh](../tools/extended.sh) with a second reference built with SIMD off.
- [measure.sh](../tools/measure.sh) retrieves and verifies public fixtures. For a quick synthetic run after verification use `python3 tools/bench.py --only noise gradient`. Use `--output` to keep a partial run separate.
- All generated inputs, binaries and CSV files stay below `target/` by default. Set `REF_DIR` to an absolute scratch directory to relocate the reference and images. The SDK is optional.
- `python3 tools/report.py --check` audits the checked-in results without downloading anything. To rebuild the report from new runs, copy each platform's complete `target/report/*.csv` to separate `x86_64/` and `aarch64/` folders under one directory, then run `python3 tools/report.py --root /path/to/directory`. The two clean checkouts must have the same Git tree. Separate runner snapshots can have different commit IDs when their complete file trees match.

Use `python3 tools/compare.py > target/results.html` for an offline Chinese viewer with group filters, per-input results, sortable ratios and all 12 measured times. Choose the previous Rust revision or upstream C as the reference. The viewer embeds the verified numbers and makes no network requests.

## Compare two Rust revisions

The paired run compares [`c61f2c5`](https://github.com/lgdu/sharpyuv-rs/commit/c61f2c5b89763e1c10697be931be5ecae404ff74) with [`f728ba2`](https://github.com/lgdu/sharpyuv-rs/commit/f728ba21104e1927c90750bad39638fb0df42459). The x86-64 baseline worker is the binary from the previous run at `1dbefef`. Its library, benchmark driver and build flags are identical to `c61f2c5`. The ARM64 baseline was rebuilt from `c61f2c5`. Use the same Rust toolchain, compiler flags and C reference for both revisions. Run the full verification and measurement commands above from the new checkout with its Git history available.

```sh
old=$(mktemp -d)
git archive c61f2c5b89763e1c10697be931be5ecae404ff74 | tar -x -C "$old"
export REF_DIR="${REF_DIR:-$PWD/target/reference}"
bash "$old/tools/build.sh"
python3 tools/latency.py "$old/target/oracle"
```

[latency.py](../tools/latency.py) runs both workers on the same logical CPU with automatic SIMD dispatch. Before timing, both workers compare all output samples with upstream. They must also agree on the final iteration and sweep counts. Each input gets two warm-up rounds, then 12 rounds alternating the order, so each revision goes first six times. Every conversion starts in a new process. All 1,120 observations, including warm-ups, are saved per platform. The Rust-versus-C comparison is a separate run, so its absolute times may differ.

Use `--only gallery5 gradient --output target/quick-pair` for a smoke test. For a full report, copy all three `paired-*.csv` files alongside each platform's regular results. The report checks that the candidate binary matches the one in the corresponding C comparison, then verifies trial order, outputs, convergence, medians and peak RSS.

For short calls, a few outliers can move the 12-trial median. A separate x86-64 check used `--only icon32 --repeats 240 --output target/report/icon32-recheck`. Copy that subdirectory as well to include the check in a regenerated report. The primary 12-trial data remain unchanged.

To check longer runs without changing the primary measurements, use the following commands in Bash. For a combined report, copy the resulting `photos/` and `thumbnails/` subdirectories from each host. The report checks the worker identities and requires complete results for both groups.

```sh
mapfile -t photos < <(PYTHONPATH=tools python3 -c 'import bench; print(*[r[0] for r in bench.STANDARD[:2] + bench.KODAK], sep="\n")')
python3 tools/latency.py "$old/target/oracle" --only "${photos[@]}" --repeats 60 --output target/report/photos
python3 tools/latency.py "$old/target/oracle" --only icon32 thumb96 thumb160 thumb12bit --repeats 240 --output target/report/thumbnails
```

For the additional x86-64 synthetic checks, copy the resulting `synthetic/` folder alongside the primary results. The 60 rounds use fresh processes and the same workers as the original 12.

```sh
python3 tools/latency.py "$old/target/oracle" --only lines rgb16 pq hlg --repeats 60 --output target/report/synthetic
```

### Verify thread counts and SIMD dispatch

On Linux x86-64, the [dispatcher](../src/avx2_detect.rs) queries the CPUID leaves needed for AVX2 and verifies that the operating system enables XMM and YMM state. This reduces first-call work on virtual machines. The decision is cached. Other x86 builds use Rust's standard feature detection. On the tested Linux build the decision matched the standard Rust macro for the native CPU and six QEMU 10.0.13 CPU configurations. With AVX2 or XSAVE masked the converter selected the scalar path. Emulated runs were used for correctness only.

The timing drivers pin each conversion to one logical CPU. Neither implementation spawns worker threads. Two optional Linux probes check the runtime behavior separately so that observation overhead stays outside the measurements. After the paired run, use the same `old` and `REF_DIR` variables.

```sh
python3 tools/threads.py "$old/target/oracle" > target/report/threads.csv
bash tools/dispatch.sh > target/report/dispatch.csv
```

[threads.py](../tools/threads.py) samples `Threads` and `Cpus_allowed_list` from the worker's Linux process status during a 12 MP synthetic conversion. It checks upstream, Rust scalar, Rust SIMD and the earlier Rust binary. Sampling cannot exclude transient changes between observations. [dispatch.sh](../tools/dispatch.sh) links a [test client](../tools/dispatch.c) separately to the same native and scalar C archives. It reads the selected DSP function pointers, forwards calls through counters for a second 1080p conversion and resolves the original functions using GNU `nm`. When included, both probes must be present on each platform to regenerate the report.

## Exact comparisons

The [Rust harness](../tools/oracle.rs) compares each visible Y, Cb and Cr sample by position and checks sentinel values in row padding. The first difference aborts with the input parameters and pixel coordinates. There is no error tolerance.

| Check | Coverage per platform |
|---|---|
| Matrix values | Five presets and 36 matrices computed from luma weights, range and bit depth |
| Transfer functions | 16 H.273 IDs × three internal depths, totaling 3,332,420 forward and inverse entries |
| Main grid | 16 transfers × four RGB depths × three YUV depths × 24 shapes = 4,608 images |
| Stress suite | 1,024 cases including odd strides, SIMD boundaries, saturation, nonuniform textures and repeat sweeps |
| sRGB boundary checks | 20 shapes × four RGB depths × three YUV depths = 240 extra cases per C build |
| C clients | 1,152 conversions with the same C object linked to upstream, then to Rust shared and static libraries |
| Timed inputs | 40 additional full-frame pixel comparisons before measurement, with a digest checked on every timed trial |

The [additional sRGB checks](../tools/extended.sh) cover sizes just below, at and above 16,384 pixels. They include single rows, single columns and overlapping SIMD tails. Each case runs in a fresh process. These separate checks write `target/report/boundaries.csv` and are excluded from the timing measurements and the following sample count.

The grid and stress cases cover 17,898,846 plane samples per Rust path and C reference. Both `Backend::Scalar` and `Backend::Auto` run against both matching arithmetic conventions. This reuses the same images four times. These checks cover the specified cases and compiler settings, with no claim of exhaustive coverage of every possible RGB image or compiler.

### Why the reference platform matters

- `Arithmetic::Native` follows the usual upstream CPU dispatch. For some highly saturated 12/16-bit inputs, the x86 SSE2 filter's final signed 16-bit addition can wrap before clipping. Its scalar tail uses a wider addition. AVX2 and Rust scalar both reproduce the upstream block boundary. `Arithmetic::Wide` selects the scalar C rule. A [regression test](../tests/conversion.rs) fixes one such sample at Y = 3367 versus 3341.
- Some transfer equations in a generic AArch64 GCC build use fused multiply-add. Generic x86-64 GCC uses separate roundings. Rust follows the respective calculation. The original C outputs for the measured PQ and HLG inputs therefore vary across the two hosts. Each Rust output is checked against the C build on that host. Changing libm, compiler or floating-point contraction flags warrants another comparison.
- All 16 transfer IDs are tested. The default sRGB path retains SharpYUV's piecewise integer interpolation. [tools/knots.rs](../tools/knots.rs) reproduces the checked-in 1,025 forward and 513 inverse knots. Both the compact and dense sRGB inverse mappings are checked against C over the full 65,536-entry domain for each internal precision. The table above counts only reachable entries, as in the earlier release.

## Benchmark design

| Set | Content |
|---|---|
| 26 public photos | [Google WebP Gallery](https://developers.google.com/speed/webp/gallery1) images 1 and 5, plus [all 24 Kodak RGB images](https://r0k.us/graphics/kodak/) |
| Eight larger synthetic inputs | Noise, gradients and fine lines, including 10-, 12- and 16-bit RGB, 4K, 12 MP and 48 MP |
| Four thumbnails | 32×32, 96×96, 160×160 and 129×81, including a saturated 12-bit case |
| Two HDR inputs | 640×360 synthetic PQ gradient and HLG noise, reported separately |

The [WebP fixture script](../tools/photos.sh) checks both the source files and the RGB bytes decoded with `dwebp -noasm`. The [Kodak manifest](../tools/kodak.csv) contains source and RGB digests. [kodak.py](../tools/kodak.py) accepts a pinned mirror of the original PNGs only when the same SHA-256 checks pass. It preserves RGB sample values without applying color profiles. Photos are downloaded on demand and stay out of version control. The synthetic 12 MP and 48 MP inputs measure memory scaling.

The [benchmark driver](../tools/bench.py) pins the parent and all workers to one logical CPU. Only one conversion runs at a time. The same executable calls upstream SIMD C, Rust scalar or Rust auto. It checks for AVX2 or NEON. Each invocation starts a fresh process. The three implementations run in all six relative orders, repeated twice, after two discarded rounds. There are 1,680 invocations per platform, 1,440 of them measured.

- **Time** is the median of 12 calls per implementation and input. The clock covers conversion, including validation, workspace allocation, transfer initialization and any repeat sweeps. Input preparation, creation of the caller's output buffers, digest calculation and process startup are outside the clock. Each trial starts with cold process-local tables.
- **Memory** is the maximum Linux `VmHWM` of those 12 processes, read from `/proc/self/status` after conversion and output hashing. This includes input, output, code, allocator and runtime. The report uses MiB, raw CSV uses KiB. The value is sensitive to page accounting, especially for icons. No baseline or output buffer is subtracted.
- **Speedup** divides the original time by Rust auto time. The SIMD column divides Rust scalar time by Rust auto time. The scalar setting disables explicit architecture kernels. LLVM may still vectorize ordinary loops. **RSS saved** is one minus Rust RSS divided by original RSS.
- **Group comparisons** use the geometric mean of ratios with one vote per image. Time saved uses one minus the reciprocal of the speedup. RSS saved uses one minus the geometric mean of the RSS ratios. The group values are neither the sum of all times nor the maximum across images.

The x86-64 run used a native AMD EPYC cloud workspace. The ARM64 run used a separate self-hosted Linux machine. They are independent comparisons with local upstream builds. CPU load and clock scaling can change absolute values. These numbers apply to the standalone safe Rust converter on packed RGB and caller-owned planes. They do not measure a codec, file I/O or the C adapter's occasional layout copies.

## Implementation and memory

The [streaming engine](../src/engine.rs) keeps two luma rows per band. The upper chroma neighbor already contains the current refinement, while the lower neighbor still holds the previous round. The last stage only needs the preceding chroma row. Stages are allocated on demand and reused across sweeps.

The [AVX2](../src/kernels/avx2.rs) and [NEON](../src/kernels/neon.rs) output kernels apply the color matrix to eight chroma cells at a time. Each cell supplies the same chroma contribution to four luma samples. They preserve wrapping 32-bit matrix arithmetic, the configured shift and final clipping. The scalar code handles the incomplete vector, odd column and odd row. A dedicated test compares widths 1 through 65, including offset slices, row padding, extreme signed residuals, arbitrary coefficients, both shifts and all output depths.

For an even-rounded width `w` and a maximum of `r` prepared refinement stages, the main scratch payload is **(36 + 14 × r) × w bytes**. One incoming band and each stage cost 14 bytes per padded column. RGB and residuals use 19 more, and the preceding chroma row uses 3. With two to four stages, that gives 64, 78 or 92 bytes per padded column, unchanged from the previous Rust revision. At width 8,000 the main buffers take 512,000 to 736,000 bytes. This excludes transfer tables, metadata, stack space and allocator rounding.

For larger inputs, a few windows predict the first candidate to materialize. The final selection always uses the original whole-image residual rule. If a candidate is wrong, the converter repeats the sweep at the required depth. At most three complete sweeps are needed. This trades possible extra work on unusual images for bounded scratch memory. Preview storage is dropped before creating the main pipeline.

### Linear-light luma and chroma

Within each 2×2 block, both the per-pixel luma and the per-channel mean use the same linear samples. The [AVX2 kernel](../src/kernels/avx2/measure.rs) evaluates eight blocks at a time for padded widths of at least 16. A partial final vector repeats the rightmost complete block of 16 pixels inside the row. The sRGB inverse uses 512 pairs of signed 16-bit coefficients per working depth. Truncating the original knots before forming each slope preserves SharpYUV's integer rounding. The 8-bit input path uses a 4 KiB forward table. Higher precisions share a 32 KiB forward table with one extra guard word for the last gather.

On ARM64 and in the scalar path, one unaligned word load reads a horizontal pair of samples in each channel. Each 8-bit sRGB lookup supplies both a linear value and its weighted luma contribution. The channel average uses those same values. At 8-bit input, the AVX2 and NEON interpolation kernels form a signed half sum and use 16-bit lanes, with clipping bounds documented in [kernels.rs](../src/kernels.rs). High bit depths keep the wider filter. Packed, even-width 8-bit RGB rows can supply all three expanded channels and the initial gray row in a single pass.

### sRGB lookup memory

The table shows **additional persistent heap bytes** for one previously unused precision. The input bit depth determines the working precision. The widths in the AVX2 column include any duplicated last pixel. The scalar rules also apply to narrower AVX2 rows.

| RGB input | Previous Rust, ≥16,384 pixels | AVX2, padded width ≥16 | NEON or scalar, ≥16,384 pixels |
|---|---:|---:|---:|
| 8-bit | 135,168 | 0 | 65,536 |
| 10-bit | 147,456 | 0 | 32,768 |
| 12- or 16-bit | 196,608 | 0 | 131,072 |

For smaller sRGB images, all paths avoid a persistent heap allocation for transfer tables. The scalar and NEON paths use an 8 KiB read-only inverse table at 8-bit input. Each word reproduces sixteen consecutive codes. The aligned group can rise by at most one, so its sum determines where that step occurs. The [reference harness](../tools/oracle.rs) checks this shortcut against all 65,536 codes in the original C inverse. On larger images, the scalar and NEON paths store an 8-bit difference from a linear ramp for 8-bit inputs. For 10-bit inputs four consecutive inverse entries need just one 16-bit word. They are either identical or increase by one within the group, which allows the exact step to be recovered from the sum. Higher input depths use the full 16-bit inverse table. Tests cover all 65,536 inverse codes, SIMD boundaries, offset slices and odd image sizes.

These byte counts exclude row buffers, shared read-only data, code and allocator overhead. Process peak RSS includes their resident pages and the caller's pixels. Other transfer functions use their own tables. Heap tables are immutable once initialized and shared across calls, so a long-lived process using multiple depths and transfers may retain several of them.
