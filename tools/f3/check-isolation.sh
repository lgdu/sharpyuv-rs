#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# Operate in a fresh directory on the same volume. Never modify the input inodes.
set -euo pipefail
v=$(realpath "$1")
target=$(realpath -m "$2")
mkdir "$target" "$target/empty"
cp -al "$v/evidence" "$v/origin" "$v/audit" "$target"
cd "$target"
py=(env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS)
reject() {
    local name=$1 reason=$2
    shift 2
    if (cd empty && "${py[@]}" "$@") >"$name.log" 2>&1; then
        echo "accepted $name"
        exit 1
    fi
    grep -Fx "ValueError: $reason" "$name.log"
    test ! -e empty/report.json
    test ! -e empty/counts.json
}
key=repeat/raw/aarch64-S1/p00right-F3-duo/timer.json
mv "evidence/$key" saved.json
reject missing 'missing raw evidence' "$target/evidence/f3/replay_ab.py"
sed 's/"changes":\[\]/"changes":[[1,"created",2]]/' saved.json > "evidence/$key"
chmod 444 "evidence/$key"
reject altered "object mismatch $key" "$target/evidence/f3/replay_ab.py"
reject rebound 'unclean time interval' "$target/audit/crosscheck.py"
mv "evidence/$key" edited.json
mv saved.json "evidence/$key"
mv audit/crosscheck.py current.py
cp origin/evidence/noise/report.py audit/crosscheck.py
reject old 'export tool drift' "$target/audit/freeze_export.py"
mv audit/crosscheck.py unused.py
mv current.py audit/crosscheck.py
cp -al "$v/first" altered
mv altered/f3/report.json original.json
sed '0,/"replay":"pending"/s//"replay":"match"/' original.json > altered/f3/report.json
reject changed 'replay mismatch' "$target/audit/export_ab.py" "$target/altered" "$v/independent" "$target/unexpected"
test ! -e unexpected
