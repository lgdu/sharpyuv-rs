#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# A fresh live run on the prepared dual-architecture Linux acceptance machine.
set -eo pipefail
source /workspace/arch/use
set -u
here=$(cd "$(dirname "$0")" && pwd)
w=$1
[[ "$w" == /* ]]
mkdir "$w"
w=$(cd "$w" && pwd)
(
    cd /workspace
    sha256sum -c m1-linux-architectures.tar.sha256 m2-d2-linux.tar.sha256 m2-matrix-linux.tar.sha256
)
e=$w/e
/usr/bin/python3 -B "$here/prepare.py" "$e"
/usr/bin/python3 -IBS "$here/seal.py" freeze "$e"
tool=$e/tools/fault
pids=()
for arch in x86_64 aarch64; do
    for grade in D1 D2 S1; do
        /usr/bin/python3 -B "$tool/launch.py" "$e" "$w/formal" "$arch" "$grade" \
            > "$w/formal-$arch-$grade.log" 2>&1 &
        pids+=("$!")
    done
done
status=0
for pid in "${pids[@]}"; do
    wait "$pid" || status=1
done
[[ $status == 0 ]]
/usr/bin/python3 -IBS "$tool/seal.py" collect "$e" "$w/formal"
/usr/bin/python3 -IBS "$tool/seal.py" seal "$e"

cd "$w"
mkdir first relocated second
(
    cd first
    env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$tool/offline.py" "$e"
)
tar --sort=name --owner=0 --group=0 --numeric-owner --transform='s,^e\($\|/\),evidence\1,' -cf - e |
    zstd -T2 -6 -o evidence.tar.zst
tar --zstd -C relocated -xf evidence.tar.zst
replay=$w/relocated/evidence
(
    cd second
    env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$replay/tools/fault/offline.py" "$replay"
)
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$replay/tools/fault/seal.py" \
    compare "$replay" first second receipt.json
/usr/bin/python3 -IBS "$here/export.py" second/report.json .
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$here/test_evidence.py" "$replay" "$w/negative"
