#!/usr/bin/env sh
set -eu
ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT"
if [ ! -f .venv/bin/activate ]; then
  echo "Create the virtual environment and install backend dependencies first. See README.md." >&2
  exit 1
fi
. .venv/bin/activate
npm run dev
