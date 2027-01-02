#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# Usage on the provisioned acceptance host: bash tools/acceptance/run.sh /workspace/new-acceptance /absolute/path/to/plan.txt
set -eo pipefail
source /workspace/arch/use
set -u
here=$(cd "$(dirname "$0")" && pwd)
w=$1
[[ "$w" == /* ]]
mkdir "$w"
cd /workspace
sha256sum -c m1-linux-architectures.tar.sha256 m2-{d2,matrix,c-grid,fault}-linux.tar.sha256
/usr/bin/python3 -IBS "$here/collect.py" prepare "$w/run"
/usr/bin/python3 -IBS "$here/collect.py" freeze "$w/run"
pids=()
for arch in x86_64 aarch64; do
    for g in D1 D2 S1; do
        /usr/bin/python3 -IBS "$w/run/tools/acceptance/collect.py" collect "$w/run" "$w/run/raw" "$arch" "$g" >"$w/$arch-$g.log" 2>&1 &
        pids+=("$!")
    done
done
status=0
for p in "${pids[@]}"; do
    wait "$p" || status=1
done
(( status == 0 ))
/usr/bin/python3 -IBS "$here/cpu_extra.py" "$w/run"
/usr/bin/python3 -IBS "$here/seal.py" freeze "$w/run" "$2"
/usr/bin/python3 -IBS "$here/enrich.py" "$w/run"
/usr/bin/python3 -IBS "$here/seal.py" close "$w/run"
