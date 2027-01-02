#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# bash verify.sh /absolute/path/that/does/not/exist
set -euo pipefail
export LC_ALL=C PATH=/usr/bin:/bin
unset TAR_OPTIONS ZSTD_CLEVEL LD_LIBRARY_PATH LD_PRELOAD
cd "$(dirname "$0")"
dest=$1
[[ "$dest" == /* && ! -e "$dest" ]]
sha256sum --check --quiet INPUTS.sha256
mkdir "$dest"
tar --no-same-owner -xf evidence.tar.zst -C "$dest"
mkdir "$dest/replay"
(
    cd "$dest/replay"
    env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$dest/e/review/offline.py" "$dest/e"
)
# Compare only after the clean interpreter exits. No reports enter the raw tree.
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$dest/e/review/compare.py" "$PWD/first" "$dest/replay" "$dest/receipt.json"
cmp receipt.json "$dest/receipt.json"
cmp replay.json "$dest/replay/report.json"
sha256sum --check --quiet SHA256SUMS
echo 'Matched P1 diagnostics and partial regressions.'
