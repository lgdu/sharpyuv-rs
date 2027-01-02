#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
set -eo pipefail
source /workspace/arch/use
set -u
t=$(cd "$(dirname "$0")" && pwd)
w=$1
e="$w/matrix"
for a in x86_64 aarch64; do
    for g in D1 D2 S1; do
        grep -q 'Matrix exit=0' "$w/screen-vm/$a-$g.log"
    done
done
/usr/bin/python3 -B "$t/qualify.py" "$w"
/usr/bin/python3 -B "$t/../matrix/seal.py" lock "$e"
bash "$t/guests.sh" "$w" formal
/usr/bin/python3 -B "$e/tools/matrix/archive.py" "$e" "$w/formal-vm"
