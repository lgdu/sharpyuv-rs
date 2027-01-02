#!/bin/bash
# Exercise the offline rejection paths on a separate scratch tree.
set -euo pipefail
src=$(realpath "$1")
temp=$(realpath -m "$2")
mkdir "$temp" "$temp/empty"
cp -al "$src/payload" "$temp/payload"
cd "$temp"
read -r seal reader <payload/approved
reject() {
    local name=$1 reason=$2
    if (cd empty && env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS \
        "$temp/payload/reader/replay.py" "$seal" "$reader") >"$name.log" 2>&1; then
        echo "unexpected acceptance $name"
        exit 1
    fi
    grep -Fx "ValueError: $reason" "$name.log"
    test -z "$(ls -A empty)"
}
mv payload/data/history/inputs/gallery5.z saved.z
reject missing 'object set mismatch'
mv saved.z payload/data/history/inputs/gallery5.z
mv payload/data/webp/runs.jsonl original
sed '1d' original >payload/data/webp/runs.jsonl
reject edited 'object mismatch webp/runs.jsonl'
mv payload/data/webp/runs.jsonl shortened
mv original payload/data/webp/runs.jsonl
mv payload/reader/pixels saved-reader
cp payload/data/history/bin/dump payload/reader/pixels
reject reader 'object mismatch pixels'
mv payload/reader/pixels wrong-reader
mv saved-reader payload/reader/pixels
mv payload/supplement/hlg.z missing-hdr
reject supplement 'object set mismatch'
mv missing-hdr payload/supplement/hlg.z
cp -a "$src/empty" different
echo ' ' >>different/results.json
if env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS \
    payload/independent/compare.py different "$src/empty" "$src/audit" >wrong.log 2>&1; then
    exit 1
fi
grep -Fx 'ValueError: report mismatch' wrong.log
