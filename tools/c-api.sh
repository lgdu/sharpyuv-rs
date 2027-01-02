#!/usr/bin/env bash
# Linux development regression. Release provenance and F1/F2 use tools/d1.
set -euo pipefail
cd "$(dirname "$0")/.."
unset LD_LIBRARY_PATH LD_PRELOAD LD_AUDIT
export CARGO_TARGET_DIR="$PWD/target"
base="$PWD/target/c-api"
mkdir -p "$base" target/report
dir=$(mktemp -d "$base/grid.XXXXXXXX")
# A failed rerun cannot leave a usable previous report or SDK comparison.
for file in target/report/c-api{,-grid,-controls}.csv "$base/upstream.bin"; do
  if [[ -f "$file" ]]; then mv "$file" "$dir/previous-$(basename "$file")"; fi
done

root="${REF_DIR:-$PWD/target/reference}"
test -f "$root/cmake/libsharpyuv.a" || bash tools/reference.sh
src="$root/libwebp-1.6.0"
for h in sharpyuv.h sharpyuv_csp.h; do
  cmp "capi/include/sharpyuv/$h" "$src/sharpyuv/$h"
done
# Keep the historical static reference intact. Link the dynamic clients
# against a real shared C reference once, before switching their provider.
cmake -S "$src" -B "$root/c-api-shared" -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_SHARED_LIBS=ON -DWEBP_ENABLE_SIMD=ON -DWEBP_BUILD_EXTRAS=OFF
cmake --build "$root/c-api-shared" --target sharpyuv --parallel 2
cargo build --locked --release -p sharpyuv-capi
readelf -d target/release/libsharpyuv_c.so | grep -F '(SONAME)' | grep -F '[libsharpyuv.so.0]'
mkdir "$dir/lib"
cp "$root/c-api-shared/libsharpyuv.so.0.1.2" "$dir/lib/"
ln -s libsharpyuv.so.0.1.2 "$dir/lib/libsharpyuv.so.0"
ln -s libsharpyuv.so.0 "$dir/lib/libsharpyuv.so"
for ndebug in 0 1; do
  flag=-UNDEBUG
  if [[ $ndebug == 1 ]]; then flag=-DNDEBUG; fi
  obj="$dir/client-$ndebug.o"
  cc -std=c11 -O2 -Wall -Wextra -Werror "$flag" -I "$src" -c tools/c_client.c -o "$obj"
  cc "$obj" "$root/cmake/libsharpyuv.a" -lm -lpthread -o "$dir/upstream-$ndebug"
  cc "$obj" target/release/libsharpyuv_c.a -lpthread -lm -ldl -o "$dir/static-$ndebug"
  cc "$obj" -L "$dir/lib" -Wl,-rpath,"$dir/lib" -lsharpyuv -o "$dir/shared-$ndebug"
  readelf -d "$dir/shared-$ndebug" | grep -F '[libsharpyuv.so.0]'
  ldd "$dir/shared-$ndebug" | grep -F "$dir/lib/libsharpyuv.so.0"
done
python3 tools/c_grid.py "$dir" target/release/libsharpyuv_c.so
cp "$dir/upstream-0.bin" "$base/upstream.bin"
cp "$dir"/c-api{,-grid,-controls}.csv target/report/
cat target/report/c-api-grid.csv
