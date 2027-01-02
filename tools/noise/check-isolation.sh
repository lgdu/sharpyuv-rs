#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# Supplementary tests for the sealed 0.7.3 acquisition and 0.7.4 reviewer.
set -euo pipefail
verified=$(realpath "$1")
w=$(realpath -m "$2")
mkdir "$w" "$w/empty"
# Keep all original files read-only. Move only directory entries of a new local copy.
cp -al "$verified/evidence" "$w/"
cp -a "$verified/reviewer" "$w/"
cd "$w"
python=(env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS)
reject_review() {
    if (cd empty && "${python[@]}" "$w/reviewer/replay.py") > "$1.log" 2>&1; then
        exit 1
    fi
    grep -Fx "ValueError: $2" "$1.log"
    test ! -e empty/report.json && test ! -e empty/f3-lock.json
}
mv reviewer/noise_rules.py approved.py
cp evidence/noise/noise_rules.py reviewer/
reject_review old 'review tools'
mv reviewer/noise_rules.py old.py
mv approved.py reviewer/noise_rules.py
key=raw/x86_64-D1/p00left-AA-serial/timer.json
mv "evidence/$key" timer.original
reject_review missing 'missing raw evidence'
sed 's/"after"/"other"/' timer.original > "evidence/$key"
chmod 444 "evidence/$key"
reject_review tampered "object mismatch $key"
mkdir altered altered/aa
cp -a "$verified/first/scan" altered/
cp "$verified/first/aa/report.json" altered/aa/
sed '0,/"B_timing":null/s//"B_timing":123/' "$verified/first/aa/f3-lock.json" > altered/aa/f3-lock.json
if "${python[@]}" reviewer/sign.py altered "$verified/independent" unexpected > manifest-change.log 2>&1; then
    exit 1
fi
grep -Fx 'ValueError: report mismatch' manifest-change.log
test ! -e unexpected
