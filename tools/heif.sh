#!/usr/bin/env bash
# Optional downstream replay. Pass the path to an unmodified libheif-rs checkout.
set -euo pipefail
cd "$(dirname "$0")/.."
project="$(realpath "${1:?supply the directory of a libheif-rs checkout}")"
expected=b047520111be6bf75c592daf54498e88054d2f83
test "$(git -C "$project" rev-parse HEAD)" = "$expected"
git -C "$project" diff --exit-code HEAD -- crates/heif-pixels crates/heif-core
root="${REF_DIR:-$PWD/target/reference}"
work="$PWD/target/downstream"
mkdir -p "$work"/{c,rust} target/report
cc -shared -Wl,--whole-archive "$root/cmake/libsharpyuv.a" -Wl,--no-whole-archive -lpthread -lm -o "$work/c/libsharpyuv.so"
ln -sfn "$PWD/target/release/libsharpyuv_c.so" "$work/rust/libsharpyuv.so"
ln -sfn libsharpyuv.so "$work/rust/libsharpyuv.so.0"
export CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0
export CARGO_TARGET_DIR="$work/build" HEIF_RS_SHARPYUV_DIR="$work/c"
unset HEIF_RS_STATIC_SHARPYUV
report="$PWD/target/report/heif.csv"
echo "heif_revision,pattern,records,sha256" > "$report"
cd "$project"
for pattern in constant gradient line; do
  for provider in c rust; do
    export LD_LIBRARY_PATH="$work/$provider"
    export P181_COLOR_EVENTS="$work/$provider/$pattern.csv"
    unset P19_PATTERN P19_OPAQUE_EVENTS
    if [[ "$pattern" != constant ]]; then
      export P19_PATTERN="$pattern" P19_OPAQUE_EVENTS="$work/$provider/$pattern-opaque.csv"
    fi
    cargo test --locked -p heif-pixels --test color_state
    find "$CARGO_TARGET_DIR" -type f -executable -name 'color_state-*' -exec ldd {} \; | grep -F "$work/$provider/libsharpyuv.so"
  done
  cmp "$work/c/$pattern.csv" "$work/rust/$pattern.csv"
  if [[ "$pattern" != constant ]]; then
    cmp "$work/c/$pattern-opaque.csv" "$work/rust/$pattern-opaque.csv"
  fi
  lines="$(wc -l < "$work/c/$pattern.csv")"
  test "$lines" = 38332
  echo "$expected,$pattern,$lines,$(sha256sum "$work/c/$pattern.csv" | cut -d' ' -f1)" >> "$report"
done
cat "$report"
