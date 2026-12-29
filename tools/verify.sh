#!/usr/bin/env bash
# Full Linux differential suite. Only the test executables link C SharpYUV.
set -euo pipefail
cd "$(dirname "$0")/.."
cargo test --release --locked --workspace
mkdir -p target/report
rustc --edition=2024 tools/knots.rs -o target/knots
target/knots | cmp - src/knots.rs
bash tools/build.sh
target/oracle curves > target/report/curves.csv
target/oracle verify > target/report/verify.csv
bash tools/extended.sh
