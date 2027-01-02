#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
out=$(realpath -m "$1")
mkdir "$out" "$out/f3" "$out/independent"
py=(env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS)
"${py[@]}" "$root/audit/freeze_export.py"
bash "$root/origin/reviewer/run.sh" "$root/origin/evidence" "$out/parent"
cmp "$root/origin/f3-lock.json" "$out/parent/aa/f3-lock.json"
test "$(sha256sum "$out/parent/aa/report.json" | cut -d' ' -f1)" = 6e6dde40fc7399da5ba5bc0a17dac854dde2731e446ecb3afc88f48d0d8a45da
(cd "$out/f3"; "${py[@]}" "$root/evidence/f3/replay_ab.py")
(cd "$out/independent"; "${py[@]}" "$root/audit/crosscheck.py")
