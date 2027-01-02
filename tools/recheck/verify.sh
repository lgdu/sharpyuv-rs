#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# Run from the unpacked delivery, passing a new directory on a filesystem with 4 GiB free.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(realpath -m "$1")
mkdir "$work"
cd "$here"
sha256sum -c evidence.tar.zst.sha256
tar --zstd --no-same-owner -xf evidence.tar.zst -C "$work"
e=$work/evidence
test "$(sha256sum "$e/manifest.json"|cut -d' ' -f1)" = "$(cat manifest.sha256)"
bash "$e/tools/recheck/replay.sh" "$e" "$work/independent"
# The reference is only extracted after all fresh calculations.
sha256sum -c reference.tar.zst.sha256
tar --zstd --no-same-owner -xf reference.tar.zst -C "$work"
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$e/tools/recheck/sign.py" \
    "$e" "$work/first" "$work/independent" "$work/signed"
for n in receipt.json gates.csv groups.csv; do
    cmp "$n" "$work/signed/$n"
done
