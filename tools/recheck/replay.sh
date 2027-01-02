#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# Every parser runs in its own empty directory. The first output is not an input.
set -euo pipefail
e=$(realpath "$1")
out=$(realpath -m "$2")
mkdir "$out"
python_offline() {
    env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$@"
}
cd "$out"
python_offline "$e/tools/recheck/bundle.py" validate "$e"
for n in matrix grid fault; do
    parser="$e/$n/tools/$n/offline.py"
    if [[ $n == matrix ]]; then parser="$e/matrix/reader/offline.py"; fi
    mkdir "$n"
    (cd "$n"; python_offline "$parser" "$e/$n")
done
for n in origin static deployment series ivy join; do
    mkdir "$n"
    (cd "$n"; python_offline "$e/tools/recheck/worker.py" "$n" "$e")
done
