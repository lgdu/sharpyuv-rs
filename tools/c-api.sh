#!/usr/bin/env bash
# Run on Linux. No system installation or global loader configuration needed.
set -euo pipefail
cd "$(dirname "$0")/.."
root="${REF_DIR:-$PWD/target/reference}"
test -f "$root/cmake/libsharpyuv.a" || bash tools/reference.sh
export CARGO_TARGET_DIR="$PWD/target"
cargo build --locked --release -p sharpyuv-capi
dir="$PWD/target/c-api"
mkdir -p "$dir/lib" "$PWD/target/report"
for h in sharpyuv.h sharpyuv_csp.h; do
  cmp "capi/include/sharpyuv/$h" "$root/libwebp-1.6.0/sharpyuv/$h"
done
cc -std=c11 -O2 -Wall -Wextra -Werror -I "$root/libwebp-1.6.0" -c tools/c_client.c -o "$dir/client.o"
cc "$dir/client.o" "$root/cmake/libsharpyuv.a" -lm -lpthread -o "$dir/upstream"
ln -sfn "$PWD/target/release/libsharpyuv_c.so" "$dir/lib/libsharpyuv.so"
ln -sfn "$PWD/target/release/libsharpyuv_c.a" "$dir/lib/libsharpyuv.a"
cc "$dir/client.o" -L "$dir/lib" -Wl,-rpath,"$dir/lib" -lsharpyuv -o "$dir/shared"
cc "$dir/client.o" "$dir/lib/libsharpyuv.a" -lpthread -lm -ldl -o "$dir/static"
env -u LD_LIBRARY_PATH ldd "$dir/shared" | grep -F "$dir/lib/libsharpyuv.so"
report="$PWD/target/report/c-api.csv"
echo 'client,conversions,bytes,sha256' > "$report"
for kind in upstream shared static; do
  env -u LD_LIBRARY_PATH "$dir/$kind" >"$dir/$kind.bin"
  if [[ "$kind" != upstream ]]; then
    cmp "$dir/upstream.bin" "$dir/$kind.bin"
  fi
  printf '%s,1152,%s,%s\n' "$kind" "$(wc -c < "$dir/$kind.bin")" "$(sha256sum "$dir/$kind.bin" | cut -d' ' -f1)" >> "$report"
done
cat "$report"
