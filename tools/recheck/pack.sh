#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# Generate the first result, then relocate only raw inputs for independent verification.
set -euo pipefail
w=$(realpath "$1")
base=$w/release
e=$base/evidence
dst=$base/m3-p0-linux
t=$e/tools/recheck
mkdir "$dst"
bash "$t/replay.sh" "$e" "$base/first"
pack_tree() {
    tar --sort=name --owner=0 --group=0 --numeric-owner -C "$base" -cf - "$1" |
        zstd --long=27 -T2 -11 -o "$dst/$2.tar.zst"
    (cd "$dst"; sha256sum "$2.tar.zst" > "$2.tar.zst.sha256")
}
pack_tree evidence evidence
pack_tree first reference
sha256sum "$e/manifest.json" | cut -d' ' -f1 > "$dst/manifest.sha256"
cp "$t/verify.sh" "$dst/"
mkdir "$base/restored"
tar --zstd --no-same-owner -xf "$dst/evidence.tar.zst" -C "$base/restored"
moved=$base/restored/evidence
bash "$moved/tools/recheck/replay.sh" "$moved" "$base/second"
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$moved/tools/recheck/sign.py" \
    "$moved" "$base/first" "$base/second" "$base/signed"
cp "$base"/signed/* "$dst/"
tar --sort=name --owner=0 --group=0 --numeric-owner -C "$base" -cf "$base/m3-p0-linux.tar" m3-p0-linux
(cd "$base"; sha256sum m3-p0-linux.tar >m3-p0-linux.tar.sha256)
