#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
root="${REF_DIR:-$PWD/target/reference}"
test -f "$root/cmake/libsharpyuv.a" || bash tools/reference.sh
export CARGO_TARGET_DIR="$PWD/target"
cargo build --release --locked -p sharpyuv-rs
rustc --edition=2024 -Copt-level=3 -Ccodegen-units=1 -Dwarnings \
  -L "native=$root/cmake" -l static=sharpyuv -l m -l pthread \
  --extern sharpyuv=target/release/libsharpyuv.rlib \
  tools/oracle.rs -o target/oracle
