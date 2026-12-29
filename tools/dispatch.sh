#!/usr/bin/env bash
# Count DSP calls in an independent test linked with each C reference.
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
ref="${REF_DIR:-$PWD/target/reference}"
mkdir -p target
for build in cmake plain; do
  cc -Wall -Wextra -O2 -no-pie -I "$ref/libwebp-1.6.0" "$src/dispatch.c" "$ref/$build/libsharpyuv.a" -lm -pthread -o "target/dispatch-$build"
done
python3 - <<'PY'
import platform, subprocess
native = {'x86_64':'SSE2', 'aarch64':'NEON'}[platform.machine()]
print('build,function,calls')
for build, expected in [('cmake', native), ('plain', 'C')]:
    binary = 'target/dispatch-' + build
    symbols = subprocess.check_output(['nm', '--defined-only', binary], text=True)
    names = {int(f[0],16): f[2] for line in symbols.splitlines() if len(f:=line.split())==3}
    for line in subprocess.check_output([binary],text=True).splitlines():
        address, count = line.split()
        name = names[int(address,16)]
        if not name.endswith("_" + expected) or int(count) <= 0:
            raise RuntimeError(f"unexpected DSP call count for {name}: {count}")
        print(build,name,count,sep=',')
PY
