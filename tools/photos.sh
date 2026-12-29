#!/usr/bin/env bash
# Retrieve public Google WebP gallery fixtures. Keep images out of version control.
set -euo pipefail
cd "$(dirname "$0")/.."
root="${REF_DIR:-$PWD/target/reference}"
cmake -S "$root/libwebp-1.6.0" -B "$root/cmake" -DWEBP_BUILD_DWEBP=ON
cmake --build "$root/cmake" --target dwebp --parallel 2
cd "$root"
for n in 1 5; do
  path="gallery$n.webp"
  if [[ ! -f "$path" ]]; then
    curl --retry 3 -fsSL "https://www.gstatic.com/webp/gallery/$n.webp" -o "$path"
  fi
done
sha256sum -c <<'SUMS'
4a5afeaff8483923da964bc7896f02d0283e8bff99b5b8f82a31ae3214dab1d0  gallery1.webp
eb4f6043f17a868cb6618a97fb5ba9a130c7f10b13b1db83fcf2df10ecbe1f23  gallery5.webp
SUMS
for n in 1 5; do
  "$root/cmake/dwebp" -noasm "gallery$n.webp" -ppm -o "gallery$n.ppm"
done
sha256sum -c <<'SUMS'
f9b8b9d2d118ca2904d8d785a508a1664454fca4e96ec4f6d64dd5dec9265f07  gallery1.ppm
132a10ccdfc5c60437aabe065c86b566a687588dde86e2618f3981fe88614b54  gallery5.ppm
SUMS
