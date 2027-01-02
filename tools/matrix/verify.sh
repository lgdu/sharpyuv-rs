#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# Extract only the trusted bundle. Recompute before opening either supplied report.
set -euo pipefail
cd "$(dirname "$0")"
here=$PWD
out=${1:?Supply an absolute path for a new, empty directory}
[[ "$out" == /* ]]
mkdir "$out"
out=$(cd "$out" && pwd)
mkdir "$out/archive" "$out/check"
sha256sum --check < <(grep '  evidence.tar.zst$' SHA256SUMS)
tar --zstd -C "$out/archive" -xf evidence.tar.zst
e=$out/archive/evidence
cmp "$e/seal.json" seal.json
cd "$out/check"
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$e/reader/offline.py" "$e"
cd "$here"
sha256sum -c SHA256SUMS
cmp report.json "$out/check/report.json"
cmp replay.json "$out/check/report.json"
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS - "$e" "$here" "$out/check" "$out/receipt.json" <<'PYTHON'
import sys
from pathlib import Path
root, first, check, receipt = map(Path, sys.argv[1:])
sys.path.insert(0, str(root / "reader"))
from seal import compare
compare(root, first, check, receipt)
PYTHON
cmp "$out/receipt.json" receipt.json
cat "$out/receipt.json"
