#!/usr/bin/env bash
# Run Local-Agent from this checkout without activating the virtual environment.
# Set it up first with ./install.sh (or: python3 -m venv .venv && .venv/bin/pip install -e .)
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ ! -x "$DIR/.venv/bin/local-agent" ]; then
  echo "Not installed yet. Run ./install.sh first." >&2
  exit 1
fi
exec "$DIR/.venv/bin/local-agent" "$@"
