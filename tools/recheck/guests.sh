#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
set -eo pipefail
source /workspace/arch/use
set -u
w=$1
case "$2" in
    screen|formal) e=$w/matrix; tool="$(dirname "$0")/../matrix/vm.py"; opts=("$2")
                   if [[ "$2" == formal ]]; then tool=$e/tools/matrix/vm.py; fi ;;
    grid|fault) e=$w/$2; tool="$e/tools/$2/launch.py"; opts=() ;;
    *) exit 2 ;;
esac
out=$w/$2-vm
mkdir "$out"
pids=()
for grade in D1 D2 S1; do
    for a in aarch64 x86_64; do
        /usr/bin/python3 -B "$tool" "$e" "$out" "$a" "$grade" "${opts[@]}" > "$out/$a-$grade.log" 2>&1 &
        pids+=("$!")
    done
done
status=0
for pid in "${pids[@]}"; do
    wait "$pid" || status=1
done
exit "$status"
