#!/usr/bin/env bash
# Application-local Linux SDK. No system installation.
set -euo pipefail
cd "$(dirname "$0")/.."
export CARGO_TARGET_DIR="$PWD/target"
cargo build --release --locked -p sharpyuv-capi
name="sharpyuv-rs-0.1.0-linux-$(uname -m)-gnu"
base="$CARGO_TARGET_DIR/sdk"
dir="$base/$name"
python3 tools/d1/package.py --dev "$base"
if [[ -f target/c-api/upstream.bin ]]; then
  export PKG_CONFIG_PATH="$dir/lib/pkgconfig"
  if command -v pkg-config >/dev/null; then
    cc -std=c11 -O2 -Werror -Wall -Wextra $(pkg-config --cflags libsharpyuv) \
      tools/c_client.c $(pkg-config --libs libsharpyuv) -o target/c-api/sdk-client
  else
    cc -std=c11 -O2 -Werror -Wall -Wextra -I "$dir/include" tools/c_client.c \
      -L "$dir/lib" -lsharpyuv -o target/c-api/sdk-client
  fi
  LD_LIBRARY_PATH="$dir/lib" target/c-api/sdk-client | cmp target/c-api/upstream.bin -
fi
