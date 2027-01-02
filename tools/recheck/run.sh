#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# Collect into a new staging directory. Local host prerequisites are documented in README.md.
set -eo pipefail
source /workspace/arch/use
set -u
t=$(cd "$(dirname "$0")" && pwd)
w=$(realpath -m "$1")
plan=$(realpath "$2")
mkdir "$w"
py=/usr/bin/python3
"$py" -B "$t/setup.py" "$w"
bash "$t/guests.sh" "$w" screen
bash "$t/matrix.sh" "$w" >"$w/matrix.log" 2>&1 &
formal=$!
for suite in grid fault; do
    "$py" -B "$t/consumers.py" "$w" "$suite"
    "$py" -IBS "$t/../$suite/seal.py" freeze "$w/$suite"
done
bash "$t/guests.sh" "$w" grid &
grid=$!
"$py" -B "$t/extras.py" "$w" prepare "$plan"
"$py" -B "$t/extras.py" "$w" dev
"$py" -B "$t/queue.py" ivy "$w"
"$py" -B "$t/staticcheck.py" "$w" acquire
"$py" -IBS "$t/bundle.py" lock "$w"
"$py" -B "$t/queue.py" run "$w" >"$w/queue.log" 2>&1 &
more=$!
wait "$grid"
wait "$more"
for suite in grid fault; do
    tool="$w/$suite/tools/$suite/seal.py"
    "$py" -IBS "$tool" collect "$w/$suite" "$w/$suite-vm"
    "$py" -IBS "$tool" seal "$w/$suite"
done
wait "$formal"
tool="$w/release/evidence/tools/recheck"
"$py" -B "$tool/postflight.py" "$w/matrix"
"$py" -B "$w/matrix/reader/seal.py" seal "$w/matrix"
"$py" -IBS "$tool/bundle.py" assemble "$w"
bash "$tool/pack.sh" "$w"
