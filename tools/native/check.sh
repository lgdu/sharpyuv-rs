#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# Run after offline.sh. Exercise faults on isolated copies, never on sealed input.
set -euo pipefail
root=$(realpath "$1")
cd "$root"
mkdir tests
py=(env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS)
reader="$root/payload/reader"
read -r expected < payload/approved
reject() {
    local label=$1 reason=$2
    shift 2
    mkdir "tests/$label"
    if (cd "tests/$label" && "$@") >"tests/$label.log" 2>&1; then
        echo "accepted $label" >&2
        exit 1
    fi
    grep -F "ValueError: $reason" "tests/$label.log"
}
cp -a payload/reader tests/old
mv tests/old/compare_native.py tests/previous.py
# Older checker from the archived upstream-noise tooling.
cp payload/run/pre/harness/d1/compare.py tests/old/compare_native.py
chmod 444 tests/old/compare_native.py
reject tool 'reader tools' "${py[@]}" "$root/tests/old/replay_native.py" "$root/payload/run" "$expected"
cp -a empty tests/report
sed -i '0,/"default_candidate": /s/"default_candidate": [a-z]*/"default_candidate": null/' tests/report/report.json
reject altered 'replay differs from publication' "${py[@]}" "$reader/compare_native.py" \
    "$root/tests/report" "$root/empty" "$root/independent"
mkdir tests/missing
cp -a payload/reader.json tests/missing/
# A hard-link clone needs only a new directory entry to simulate a lost request.
cp -al payload/run tests/missing/
mv tests/missing/run/raw/repeat/D1/repeat-legacy0L-serial.z tests/omitted.z
reject absent 'missing raw evidence' "${py[@]}" "$reader/replay_native.py" "$root/tests/missing/run" "$expected"
(cd payload && sha256sum -c SHA256SUMS)
