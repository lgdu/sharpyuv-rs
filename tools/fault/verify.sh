#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# Run from the trusted extracted delivery, with a new absolute path.
set -euo pipefail
cd "$(dirname "$0")"
here=$PWD
out=$1
[[ "$out" == /* ]]
mkdir "$out"
out=$(cd "$out" && pwd)
mkdir "$out/archive" "$out/check"
sha256sum --check < <(grep '  evidence.tar.zst$' SHA256SUMS)
tar --zstd -C "$out/archive" -xf evidence.tar.zst
e=$out/archive/evidence
for file in freeze.json manifest.json seal.json inputs.json index.json; do
    cmp "$e/$file" "$file"
done

# Do not open a supplied report until the reconstruction is complete.
cd "$out/check"
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$e/tools/fault/offline.py" "$e"
cd "$here"
sha256sum -c SHA256SUMS
cmp report.json "$out/check/report.json"
cmp replay.json "$out/check/report.json"
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS \
    "$e/tools/fault/seal.py" compare "$e" "$here" "$out/check" "$out/receipt.json"
cmp "$out/receipt.json" receipt.json
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS export.py "$out/check/report.json" "$out/check"
for file in coverage.csv requests.csv controls.csv failures.csv; do
    cmp "$file" "$out/check/$file"
done
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS test_evidence.py "$e" "$out/negative"
cmp negative.json "$out/negative/tests.json"
echo 'M2 fault injection, replay and CSV files verified.'
