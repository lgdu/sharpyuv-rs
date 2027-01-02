#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# Use only with an authenticated delivery. No tool discovery, compilation or sampling.
set -euo pipefail
delivery=$(realpath "$1")
work=$(realpath -m "$2")
mkdir "$work"
cd "$work"
mkdir empty independent payload
(cd "$delivery" && sha256sum -c evidence.tar.zst.sha256)
tar --zstd -xf "$delivery/evidence.tar.zst" -C payload
(cd payload && sha256sum -c SHA256SUMS)
py=(env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS)
reader="$work/payload/reader"
raw="$work/payload/run"
read -r expected < payload/approved
(cd empty && "${py[@]}" "$reader/replay_native.py" "$raw" "$expected")
(cd independent && "${py[@]}" "$reader/confirm.py" "$raw")
# Do not read any published result before both calculations are complete.
"${py[@]}" "$reader/compare_native.py" "$delivery/first" empty independent > receipt.json
cat receipt.json
