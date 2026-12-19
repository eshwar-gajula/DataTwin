#!/usr/bin/env sh
set -eu
python scripts/benchmark.py --rows "${1:-100000}" --width "${2:-8}"
