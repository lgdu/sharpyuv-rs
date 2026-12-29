#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash tools/photos.sh
python3 tools/bench.py "$@"
