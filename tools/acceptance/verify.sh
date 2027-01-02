#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# From the extracted package: bash verify.sh /absolute/path/to/new-directory [directory-of-parent-tars]
set -euo pipefail
export LC_ALL=C PATH=/usr/bin:/bin
unset TAR_OPTIONS ZSTD_CLEVEL
cd "$(dirname "$0")"
dest=$1
pool=$(realpath "${2:-.}")
[[ "$dest" == /* && ! -e "$dest" ]]
mkdir "$dest"
sha256sum --check --quiet INPUTS.sha256
tar --no-same-owner -xf supplement.tar.zst -C "$dest"
e="$dest/evidence"
mkdir "$dest/replay" "$dest/signed"
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$e/tools/acceptance/rebuild.py" "$e" "$pool" "$dest/replay"
# Only after reconstructing the evidence do we open the reference results.
tar --no-same-owner -xf reference.tar.zst -C "$dest"
env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$e/tools/acceptance/sign.py" "$e" "$dest/first" "$dest/replay" "$dest/signed"
for f in receipt.json controls.csv checks.csv coverage.csv; do
    cmp "$dest/signed/$f" "$f"
done
cmp "$dest/replay/verdict/report.json" replay.json
cmp "$dest/first/verdict/report.json" report.json
sha256sum --check --quiet SHA256SUMS
echo 'Independent M2 review matched.'
