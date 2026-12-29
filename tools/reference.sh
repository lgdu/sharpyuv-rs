#!/usr/bin/env bash
# Build the unmodified upstream reference outside the library crate.
set -euo pipefail
cd "$(dirname "$0")/.."
root="${REF_DIR:-$PWD/target/reference}"
archive="libwebp-1.6.0.tar.gz"
mkdir -p "$root"
if [[ ! -f "$root/$archive" ]]; then
  curl --fail --location --retry 3 --silent --show-error \
    "https://storage.googleapis.com/downloads.webmproject.org/releases/webp/$archive" -o "$root/$archive"
fi
(
  cd "$root"
  echo "e4ab7009bf0629fd11982d4c2aa83964cf244cffba7347ecd39019a9e38c4564  $archive" | sha256sum -c -
  tar xzf "$archive"
)
cmake -S "$root/libwebp-1.6.0" -B "$root/cmake" \
  -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DWEBP_ENABLE_SIMD=ON \
  -DWEBP_BUILD_EXTRAS=OFF -DWEBP_BUILD_ANIM_UTILS=OFF -DWEBP_BUILD_CWEBP=OFF \
  -DWEBP_BUILD_DWEBP=OFF -DWEBP_BUILD_GIF2WEBP=OFF -DWEBP_BUILD_IMG2WEBP=OFF \
  -DWEBP_BUILD_VWEBP=OFF -DWEBP_BUILD_WEBPINFO=OFF -DWEBP_BUILD_WEBPMUX=OFF \
  -DWEBP_BUILD_LIBWEBPMUX=OFF -DWEBP_BUILD_WEBP_JS=OFF
cmake --build "$root/cmake" --target sharpyuv --parallel 2
nm "$root/cmake/libsharpyuv.a" > "$root/symbols.txt"
case "$(uname -m)" in
  x86_64) grep -w 'SharpYuvUpdateY_SSE2' "$root/symbols.txt";;
  aarch64) grep -w 'SharpYuvUpdateY_NEON' "$root/symbols.txt";;
esac
