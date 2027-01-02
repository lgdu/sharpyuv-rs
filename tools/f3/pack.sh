#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"
dst=m3-f3-linux
mkdir "$dst" restored
sha256sum origin/evidence/manifest.json origin/reviewer/approval.json origin/f3-lock.json \
    origin/receipt.json evidence/approval.json evidence/manifest.json evidence/seal.json \
    audit/approval.json > "$dst/inputs.sha256"
pack_tree() {
    local name=$1
    shift
    tar --sort=name --owner=0 --group=0 --numeric-owner -cf - "$@" |
        zstd --long=27 -T2 -11 -o "$dst/$name.tar.zst"
    (cd "$dst"; sha256sum "$name.tar.zst" > "$name.tar.zst.sha256")
}
bash audit/run.sh "$root/first"
pack_tree evidence origin evidence audit
tar --zstd --no-same-owner -xf "$dst/evidence.tar.zst" -C restored
(cd restored; sha256sum -c "../$dst/inputs.sha256")
bash restored/audit/run.sh "$root/second"
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS restored/audit/export_ab.py \
    "$root/first" "$root/second" "$root/signed"
pack_tree reference first
cp -r signed "$dst/"
cp audit/verify.sh origin/f3-lock.json "$dst/"
tar --sort=name --owner=0 --group=0 --numeric-owner -cf "$dst.tar" "$dst"
sha256sum "$dst.tar" > "$dst.tar.sha256"
