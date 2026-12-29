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

# The sRGB inverse changes at 16,384 input pixels. An odd width of 15
# also becomes the first 16-column AVX2 block after edge duplication.
# Each check compares auto and scalar to the linked C reference.
python3 - <<'PY'
import csv
import itertools
import subprocess

shapes = [
    (1, 16383), (1, 16384), (1, 16385), (16383, 1), (16384, 1), (16385, 1),
    (14, 1170), (14, 1171), (15, 1092), (15, 1093), (16, 1023), (16, 1024),
    (17, 963), (17, 964), (31, 529), (32, 512), (33, 496),
    (127, 129), (128, 128), (129, 128),
]
with open("target/report/boundaries.csv", "w", newline="") as out:
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(("reference", "width", "height", "input", "output",
                     "pattern", "iterations", "passes"))
    for exe in ("oracle", "oracle-wide"):
        for (w, h), depth, bits in itertools.product(shapes, (8, 10, 12, 16), (8, 10, 12)):
            # Exercise noise, fine lines and saturated colors at each depth.
            pattern = {8: 0, 10: 2, 12: 3}[bits]
            args = (w, h, depth, bits, pattern)
            cmd = ["target/" + exe, "check", *map(str, args), "srgb"]
            iters, passes = subprocess.check_output(cmd, text=True).strip().split(",")
            writer.writerow((exe, *args, iters, passes))
print(f"Checked {len(shapes)*4*3} sRGB boundary cases against each C reference")
PY
