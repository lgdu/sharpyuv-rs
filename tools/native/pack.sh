#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# $1 is the captured run. Its parent must have space for a clean restore.
set -euo pipefail
here=$(dirname "$(realpath "$0")")
root=$(realpath "$1")
test "$(basename "$root")" = run
cd "$(dirname "$root")"
test -f run/seal.json
if ! test -f reader.json; then
    /usr/bin/python3 -B "$here/close.py" "$root" reader
fi
sha256sum reader.json | cut -d' ' -f1 >approved
if ! test -d first; then
    mkdir first
    (cd first && env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS \
        "$root/../reader/replay_native.py" "$root" "$(cat ../approved)")
fi
mkdir delivery
cp -a first delivery/
cp "$here/offline.sh" delivery/
sha256sum approved run/seal.json run/manifest.json run/approval.json run/lock.json \
    reader.json reader/*.py >SHA256SUMS
tar -cf - SHA256SUMS approved run reader reader.json | zstd -7 -T2 -q -o delivery/evidence.tar.zst
(cd delivery && sha256sum evidence.tar.zst >evidence.tar.zst.sha256)
bash delivery/offline.sh delivery verified | tee offline.log
cp offline.log verified/receipt.json delivery/
cp verified/independent/independent.json delivery/
cp "$here/check.sh" delivery/
bash delivery/check.sh verified | tee delivery/controls.log
