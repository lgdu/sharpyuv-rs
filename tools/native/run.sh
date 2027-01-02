#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
# Run on a verified native host of the seed architecture only.
set -euo pipefail
umask 077
export LC_ALL=C
unset PYTHONPATH PYTHONHOME
seed=$(realpath "$1")
work=$(realpath -m "$2")
py=(/usr/bin/python3 -B)
e="$work/run"
driver="$seed/pre/native"
test ! -e "$work"
"${py[@]}" "$driver/stage.py" start "$seed" "$e"
native="$e/pre/native"
mkdir "$e/gate"
cp "$native"/{verify_native,timing}.py "$e/gate/"
chmod 444 "$e/gate/"*.py
"${py[@]}" "$native/plan.py" "$e"
for block in functional noise main repeat; do
    unshare --user --map-root-user --mount --fork "${py[@]}" "$native/launch.py" "$e" "$block"
    cache="$e/pre/harness/d1/__pycache__"
    if test -d "$cache"; then
        mv "$cache" "$e/raw/$block/generated-cache"
    fi
    case "$block" in
        functional) "${py[@]}" "$e/gate/verify_native.py" "$e" ;;
        noise) "${py[@]}" "$e/gate/timing.py" "$e" ;;
    esac
done
"${py[@]}" "$native/close.py" "$e" raw
unshare --user --map-root-user --net --fork bash "$native/pack.sh" "$e"
