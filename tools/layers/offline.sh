#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# $1 delivery directory, $2 new (non-existent) work directory.
set -euo pipefail
delivery=$(realpath "$1")
work=$(realpath -m "$2")
mkdir "$work"
cd "$work"
mkdir empty audit payload
(cd "$delivery" && sha256sum -c evidence.tar.zst.sha256)
tar --zstd -xf "$delivery/evidence.tar.zst" -C payload
(cd payload && sha256sum -c SHA256SUMS)
(cd payload/independent && sha256sum -c SHA256SUMS)
py=(env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS)
read -r seal reader < payload/approved
(cd empty && "${py[@]}" "$work/payload/reader/replay.py" "$seal" "$reader")
(cd audit && "${py[@]}" "$work/payload/independent/crosscheck.py" "$work/payload")
# The first report is only opened here, once all independent calculations finish.
"${py[@]}" payload/independent/compare.py "$delivery/first" empty audit > receipt.json
cat receipt.json
