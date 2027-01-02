#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# Developer CI only. Consume the SDK which just passed the D1 and S1 smoke tests.
set -euo pipefail
unset LD_LIBRARY_PATH LD_PRELOAD LD_AUDIT
cd "$(dirname "$0")/../.."
src=$(realpath "$1")
out=$(realpath -m "$2")
mkdir "$out"
python3 -IBS - "$src" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0,'tools/d1')
import package
d = Path(sys.argv[1])
c = d/'candidate'
build = package.verify_build(c)
record = package.verify(c)
for name, sha in record['upstream'].items():
    package.require(package.sha(d/'upstream'/name)==sha,'upstream '+name)
print(build['target'], build['build_id'], record['sha256'])
PY
lib=$out/lib
mkdir "$lib"
install -m 0600 "$src/upstream/libsharpyuv.so.0.1.2" "$lib/"
ln -s libsharpyuv.so.0.1.2 "$lib/libsharpyuv.so.0"
ln -s libsharpyuv.so.0 "$lib/libsharpyuv.so"
sdk=$src/candidate/sdk
export PKG_CONFIG_LIBDIR="$sdk/lib/pkgconfig"
read -r -a inc <<<"$(pkg-config --cflags libsharpyuv)"
read -r -a deps <<<"$(pkg-config --libs --static libsharpyuv)"
for mode in 0 1; do
    flag=-UNDEBUG
    if [[ $mode == 1 ]]; then flag=-DNDEBUG; fi
    obj=$out/client-$mode.o
    cc -O2 -Wall -Wextra -Werror -std=c11 "$flag" "${inc[@]}" -c tools/c_client.c -o "$obj"
    cc "$obj" "$src/upstream/libsharpyuv.a" -lpthread -lm -o "$out/upstream-$mode"
    cc "$obj" -L"$lib" -Wl,-rpath,"$lib" -lsharpyuv -o "$out/shared-$mode"
    args=()
    for arg in "${deps[@]}"; do
        case $arg in
            -L*) ;;
            -lsharpyuv) args+=("$sdk/lib/libsharpyuv.a") ;;
            *) args+=("$arg") ;;
        esac
    done
    cc "$obj" "${args[@]}" -o "$out/static-$mode"
    readelf -d "$out/shared-$mode" | grep -F '[libsharpyuv.so.0]'
    ldd "$out/shared-$mode" | grep -F "$lib/libsharpyuv.so.0"
done
python3 -IBS tools/c_grid.py "$out" "$sdk/lib/libsharpyuv.so.0.1.2"
cmp "$sdk/lib/libsharpyuv.so.0.1.2" "$lib/libsharpyuv.so.0.1.2"
