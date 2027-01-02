#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
set -euo pipefail
base=$(cd "$(dirname "$0")" && pwd)
w=$(realpath -m "$1")
mkdir "$w"
cd "$base"
sha256sum -c evidence.tar.zst.sha256
tar --zstd --no-same-owner -xf evidence.tar.zst -C "$w"
e=$w/evidence
test "$(sha256sum "$e/manifest.json" | cut -d' ' -f1)" = "$(cat manifest.sha256)"
t=$e/noise
if [ -f reviewer.sha256 ]; then
    t=$w/reviewer
    test "$(sha256sum "$t/approval.json" | cut -d' ' -f1)" = "$(cat reviewer.sha256)"
fi
bash "$t/run.sh" "$e" "$w/independent"
sha256sum -c reference.tar.zst.sha256
tar --zstd --no-same-owner -xf reference.tar.zst -C "$w"
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$t/sign.py" "$w/first" "$w/independent" "$w/signed"
for f in groups.csv requests.csv cells.csv controls.csv bindings.csv receipt.json; do
    cmp "$f" "$w/signed/$f"
done
cmp f3-lock.json "$w/independent/aa/f3-lock.json"
