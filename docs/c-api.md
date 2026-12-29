# Using the C interface

The optional `sharpyuv-capi` workspace member exports the six public functions declared in SharpYUV 0.4.2's two C headers. It depends only on the Rust library. The headers under [capi/include](../capi/include/sharpyuv) are unchanged copies of the upstream headers. The test harness checks them byte for byte.

## Build an application-local Linux SDK

```sh
bash tools/sdk.sh
sdk="$PWD/target/sdk/sharpyuv-rs-0.1.0-linux-$(uname -m)-gnu"
export PKG_CONFIG_PATH="$sdk/lib/pkgconfig"
cc -std=c11 tools/c_client.c $(pkg-config --cflags --libs libsharpyuv) -o target/client
LD_LIBRARY_PATH="$sdk/lib" target/client > target/output.bin
```

The archive contains the include directory, `libsharpyuv.so`, `libsharpyuv.a`, a relocatable pkg-config file, license notices and the checkout's `COMMIT` and `SOURCE_TREE` identifiers. For a static link on the tested Linux targets use the archive followed by `-lpthread -lm -ldl`. A compiler and pkg-config are only needed to build the example above. On a different libc or an older Linux system, rebuild from source. Use the application-local library path to avoid changing system packages.

## Buffer contract

- C steps and strides count **bytes**. Rust steps and strides count **samples**. Use native-endian 16-bit storage for depths above eight, with each value in the declared range.
- Pass a valid matrix, options and readable source planes. Keep all output planes disjoint from each other and the input. Addressable rows must fit the supplied step and stride. Null inputs, unsupported precisions or invalid layouts can cause a conversion to return zero. Raw pointers cannot carry their allocation lengths.
- The adapter borrows aligned, tightly packed RGB, BGR and planar buffers. It copies visible input samples for padded, bottom-up, unaligned or alpha-interleaved layouts. Non-contiguous outputs are staged separately before copying visible pixels into each row. This avoids creating Rust references to uninitialized padding. Such paths can allocate full-size temporary buffers. The safe Rust API handles positive strides on initialized slices directly.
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
