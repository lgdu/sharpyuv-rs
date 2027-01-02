#!/bin/bash
# SPDX-License-Identifier: BSD-3-Clause
set -euo pipefail
t=$(cd "$(dirname "$0")" && pwd)
e=$(realpath "$1")
w=$(realpath -m "$2")
mkdir "$w" "$w/scan" "$w/aa"
(cd "$w/scan"; env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$e/scan/scans/replay.py")
test "$(sha256sum "$w/scan/report.json" | cut -d' ' -f1)" = 45e20431c858fc3d605fe869b9eaf7a45aad233a86ad910365c971cd8d83ec3c
(cd "$w/aa"; env -i LC_ALL=C PATH=/nonexistent /usr/bin/python3 -IBS "$t/replay.py")
