#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
set -euo pipefail
base=$(realpath "$1")
e=$base/evidence
dst=$base/m3-noise-linux
mkdir "$dst"  "$base/restored"
t=$e/noise
extra=()
if [ -d "$base/reviewer" ]; then
    t=$base/reviewer
    extra=(reviewer)
    sha256sum "$t/approval.json" | cut -d' ' -f1 > "$dst/reviewer.sha256"
fi
bash "$t/run.sh" "$e" "$base/first"
pack_tree() {
    tar --sort=name --owner=0 --group=0 --numeric-owner -C "$base" -cf - "$1" "${@:3}" |
        zstd --long=27 -T2 -11 -o "$dst/$2.tar.zst"
    (cd "$dst"; sha256sum "$2.tar.zst" > "$2.tar.zst.sha256")
}
pack_tree evidence evidence "${extra[@]}"
sha256sum "$e/manifest.json" | cut -d' ' -f1 > "$dst/manifest.sha256"
cp "$t/verify.sh" "$dst/"
tar --zstd --no-same-owner -xf "$dst/evidence.tar.zst" -C "$base/restored"
t=$base/restored/evidence/noise
if [ -d "$base/restored/reviewer" ]; then
    t=$base/restored/reviewer
    test "$(sha256sum "$t/approval.json" | cut -d' ' -f1)" = "$(cat "$dst/reviewer.sha256")"
fi
bash "$t/run.sh" "$base/restored/evidence" "$base/second"
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$t/sign.py" \
    "$base/first" "$base/second" "$base/signed"
pack_tree first reference
cp "$base/first/aa/f3-lock.json" "$dst/"
cp "$base"/signed/* "$dst/"
tar --sort=name --owner=0 --group=0 --numeric-owner -C "$base" -cf "$base/m3-noise-linux.tar" m3-noise-linux
(cd "$base"; sha256sum m3-noise-linux.tar > m3-noise-linux.tar.sha256)
