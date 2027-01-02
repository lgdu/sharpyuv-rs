#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
w=$(realpath -m "$1")
mkdir "$w"
cd "$here"
sha256sum -c evidence.tar.zst.sha256
tar --zstd --no-same-owner -xf evidence.tar.zst -C "$w"
e=$w/evidence
test "$(sha256sum "$e/manifest.json" | cut -d' ' -f1)" = "$(cat manifest.sha256)"
mkdir "$w/independent"
(cd "$w/independent" && env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$e/scans/replay.py")
sha256sum -c reference.tar.zst.sha256
tar --zstd --no-same-owner -xf reference.tar.zst -C "$w"
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$e/scans/sign.py" \
    "$w/first/report.json" "$w/independent/report.json" "$w/signed"
for file in receipt.json requests.csv controls.csv groups.csv; do
    cmp "$file" "$w/signed/$file"
done
