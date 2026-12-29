#!/usr/bin/env bash
# Validate both native and wide interpolation, then the optional C ABI.
set -euo pipefail
cd "$(dirname "$0")/.."
root="${REF_DIR:-$PWD/target/reference}"
mkdir -p target/report
target/oracle stress > target/report/stress.csv
cmake -S "$root/libwebp-1.6.0" -B "$root/plain" -DWEBP_ENABLE_SIMD=OFF \
  -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DWEBP_BUILD_EXTRAS=OFF
cmake --build "$root/plain" --target sharpyuv --parallel 2
nm "$root/plain/libsharpyuv.a" > "$root/plain-symbols.txt"
grep -w 'SharpYuvUpdateY_C' "$root/plain-symbols.txt"
if grep -E 'SharpYuvUpdateY_(NEON|SSE2)' "$root/plain-symbols.txt"; then
  echo 'Expected a reference with SIMD disabled' >&2
  exit 1
fi
rustc --edition=2024 -Copt-level=3 -Ccodegen-units=1 -Dwarnings --cfg plain \
  -L "native=$root/plain" -l static=sharpyuv -l m -l pthread \
  --extern sharpyuv=target/release/libsharpyuv.rlib \
  tools/oracle.rs -o target/oracle-wide
target/oracle-wide verify > target/report/wide.csv
target/oracle-wide stress > target/report/wide-stress.csv
bash tools/c-api.sh
