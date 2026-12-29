#!/usr/bin/env bash
# Application-local Linux SDK. No system installation.
set -euo pipefail
cd "$(dirname "$0")/.."
export CARGO_TARGET_DIR="$PWD/target"
cargo build --release --locked -p sharpyuv-capi
name="sharpyuv-rs-0.1.0-linux-$(uname -m)-gnu"
base="$CARGO_TARGET_DIR/sdk"
dir="$base/$name"
mkdir -p "$dir/include/sharpyuv" "$dir/lib/pkgconfig"
install -m 644 capi/include/sharpyuv/*.h "$dir/include/sharpyuv/"
install -m 644 LICENSE NOTICE PATENTS "$dir/"
install -m 644 target/release/libsharpyuv_c.a "$dir/lib/libsharpyuv.a"
install -m 755 target/release/libsharpyuv_c.so "$dir/lib/libsharpyuv.so"
(git rev-parse HEAD 2>/dev/null || echo unversioned) > "$dir/COMMIT"
(git rev-parse 'HEAD^{tree}' 2>/dev/null || echo unversioned) > "$dir/SOURCE_TREE"
cat > "$dir/lib/pkgconfig/libsharpyuv.pc" <<'PC'
prefix=${pcfiledir}/../..
libdir=${prefix}/lib
includedir=${prefix}/include

Name: libsharpyuv
Description: sharpyuv-rs 0.1.0, SharpYUV 0.4.2 C API
Version: 0.4.2
Libs: -L${libdir} -lsharpyuv
Libs.private: -lm -lpthread -ldl
Cflags: -I${includedir}
PC
(
  cd "$base"
  tar --sort=name --owner=0 --group=0 --numeric-owner --mtime=@0 \
    --mode=u+rwX,go+rX,go-w -cf - "$name" | gzip -n > "$name.tar.gz"
  sha256sum "$name.tar.gz"
)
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
