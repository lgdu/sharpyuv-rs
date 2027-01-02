# Using the C interface

The optional `sharpyuv-capi` workspace member exports the six public functions declared in SharpYUV 0.4.2's two C headers and the `SharpYuvInit` entry point used internally by libwebp 1.6.0. It depends only on the Rust library. The headers under [capi/include](../capi/include/sharpyuv) are unchanged copies of the upstream headers. The test harness checks them byte for byte.

## Build an application-local Linux SDK

```sh
bash tools/sdk.sh
sdk="$PWD/target/sdk/sharpyuv-rs-0.1.0-linux-$(uname -m)-gnu"
export PKG_CONFIG_PATH="$sdk/lib/pkgconfig"
cc -std=c11 tools/c_client.c $(pkg-config --cflags --libs libsharpyuv) -o target/client
LD_LIBRARY_PATH="$sdk/lib" target/client > target/output.bin
```

The SDK provides headers under both `include/webp/sharpyuv` and `include/sharpyuv`. It includes `libsharpyuv.a`, a relocatable pkg-config file, license notices and a file manifest. Keep the two relative links in the shared library chain intact when extracting the archive.

```text
libsharpyuv.so -> libsharpyuv.so.0 -> libsharpyuv.so.0.1.2
```

The ELF SONAME is `libsharpyuv.so.0`. The package version reported by `pkg-config` is 1.6.0 for compatibility with libwebp. The Rust crate version is 0.1.0 and `SharpYuvGetVersion` reports the C interface version 0.4.2. For a static link, use the full path to `libsharpyuv.a` followed by its system dependencies. The `--static` flag to pkg-config adds private dependencies but the linker can still select a shared library for `-lsharpyuv`. Use application-local paths to avoid changing system packages.

The command above builds an incremental development SDK. The [D1 builder](../tools/d1/package.py) instead compiles an archive of the selected Git commit in an empty workspace with no network dependencies, ambient Cargo cache or inherited CPU flags. It records the compiler and linker commands, native static dependencies, archive members, exported symbols and digests outside the SDK. A new output directory is required for each build. Preserve `build.json`, `raw/`, `package.json`, `sdk.tar.gz` and the extracted `sdk/` together for offline verification with `python3 tools/d1/package.py --verify OUTPUT`. The package checks alone establish no deployment or performance guarantee.

## Buffer contract

- C steps and strides count **bytes**. Rust steps and strides count **samples**. Use native-endian 16-bit storage for depths above eight, with each value in the declared range.
- Pass a valid matrix, options and readable source planes. Keep all output planes disjoint from each other and the input. Addressable rows must fit the supplied step and stride. Null inputs, unsupported precisions or invalid layouts can cause a conversion to return zero. Raw pointers cannot carry their allocation lengths.
- The adapter still borrows aligned, tightly packed RGB, BGR and planar buffers. For 8-bit RGB to 8-bit YUV with byte step 4 it reads only the three visible components into the current working band, including for prediction windows and convergence replays. Alpha and gaps need not be initialized. The output is written directly to visible Y, U and V rows, including padded or bottom-up rows. The first workspace allocation precedes the first output write. As with the upstream API, discard output on failure.
- Other non-contiguous C layouts can allocate full-size temporary buffers. The safe Rust API handles positive strides on initialized slices directly.
- `SharpYuvGetVersion` reports the supported C interface version, 0.4.2. The Rust project uses independent version numbers. Internal upstream DSP and table functions are outside this public interface.

## Interoperability

`bash tools/verify.sh` compiles [one C client](../tools/c_client.c) with the original headers, then links its object against upstream, the shared Rust library and the static Rust library. It checks all six functions, version initialization, preset and custom matrices, all 12 input/output depth pairs, 16 transfer characteristics and six layouts including negative steps and strides. The byte streams, including padding, must match before the script records their SHA-256 values.

To reproduce the downstream comparison on Linux with the matching checkout of [libheif-rs](https://github.com/lgdu/libheif-rs/tree/b047520111be6bf75c592daf54498e88054d2f83), use a Rust toolchain suitable for that project after the previous verification.

```sh
bash tools/heif.sh ../libheif-rs
```

The script selects each implementation through the dynamic loader in separate processes. It checks the resolved library and compares the generated events for constant, gradient and line inputs. The x86-64 run matched 38,332 records per pattern, 114,996 in total. These are color conversion records from the wider libheif-rs test, including paths that do not use SharpYUV. The downstream checkout's default dependency is unchanged.

An additional x86-64 C++17 smoke test used the same public headers and test vectors. After running the C verification and SDK build, the following command translates the C alignment keyword for the C++ compiler.

```sh
sdk="$PWD/target/sdk/sharpyuv-rs-0.1.0-linux-$(uname -m)-gnu"
c++ -std=c++17 -D_Alignas=alignas -x c++ -O2 -Wall -Wextra -Werror \
    -I "$sdk/include" tools/c_client.c -L "$sdk/lib" -lsharpyuv -o target/client-cxx
LD_LIBRARY_PATH="$sdk/lib" target/client-cxx | cmp target/c-api/upstream.bin -
```

## Initialization and dynamic replacement

The C adapter accepts libwebp 1.6.0's nullable CPU callback in `SharpYuvInit`. Each conversion copies the current dispatch policy once. Repeating a callback address retains the cached selection. Passing NULL disables detection until another callback is explicitly supplied. On x86-64 a denial of SSE2 selects wide scalar arithmetic, and AVX2 also requires CPU and OS support. AArch64 defaults to the upstream mandatory-NEON policy. Use the C adapter feature `neon-scalar-fallback` when comparing with an upstream build that retains the C fallback. The pure Rust API keeps its own options.

The [Linux x86-64 and AArch64 smoke test](d1.md) builds stock cwebp and its private dependencies, then checks replacement and rollback. It records execution and output in the same process. The application-local SDK alone does not certify a specific installation.

The [static smoke test](static.md) reuses the same SDK and the original libwebp.a. It relinks a public WebP API client and an independent direct C client. The WebP client's own link command determines its S1 result. Check the recorded runtime dependencies before deploying the executable.
