#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
set -euo pipefail
base=$(realpath "$1")
e=$base/evidence
dst=$base/m3-scans-linux
mkdir "$dst" "$base/first" "$base/second" "$base/restored"
(cd "$base/first" && env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$e/scans/replay.py")
pack_tree() {
    tar --sort=name --owner=0 --group=0 --numeric-owner -C "$base" -cf - "$1" |
        zstd --long=27 -T2 -11 -o "$dst/$2.tar.zst"
    (cd "$dst"; sha256sum "$2.tar.zst" > "$2.tar.zst.sha256")
}
pack_tree evidence evidence
sha256sum "$e/manifest.json" | cut -d' ' -f1 > "$dst/manifest.sha256"
cp "$e/scans/verify.sh" "$dst/"
tar --zstd --no-same-owner -xf "$dst/evidence.tar.zst" -C "$base/restored"
t=$base/restored/evidence/scans
(cd "$base/second" && env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$t/replay.py")
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$t/sign.py" \
    "$base/first/report.json" "$base/second/report.json" "$base/signed"
pack_tree first reference
cp "$base"/signed/* "$dst/"
tar --sort=name --owner=0 --group=0 --numeric-owner -C "$base" -cf "$base/m3-scans-linux.tar" m3-scans-linux
(cd "$base"; sha256sum m3-scans-linux.tar > m3-scans-linux.tar.sha256)
