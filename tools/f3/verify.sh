#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
set -euo pipefail
w=$(realpath -m "$1")
mkdir "$w"
cd "$(dirname "$0")"
sha256sum -c evidence.tar.zst.sha256
tar --zstd --no-same-owner -xf evidence.tar.zst -C "$w"
(cd "$w"; sha256sum -c "$OLDPWD/inputs.sha256")
bash "$w/audit/run.sh" "$w/independent"
# Do not extract or read the reference before the preceding process exits.
sha256sum -c reference.tar.zst.sha256
tar --zstd --no-same-owner -xf reference.tar.zst -C "$w"
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$w/audit/export_ab.py" \
    "$w/first" "$w/independent" "$w/signed"
diff -qr signed "$w/signed"
cmp f3-lock.json "$w/independent/parent/aa/f3-lock.json"
