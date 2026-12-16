#!/usr/bin/env bash
# Install Local-Agent into its own virtual environment.
#
# From a checkout:   ./install.sh
# Or remotely:       curl -fsSL https://raw.githubusercontent.com/Warlord437/Context-Based-File-Search/main/install.sh | bash
#
# What it does:
#   1. clones the repo to ~/.local-agent/app (skipped when run from a checkout)
#   2. creates a virtual environment in <repo>/.venv and installs the package
#   3. links the `local-agent` command into ~/.local/bin
#
# Nothing else on your system is changed. Docker is not required.
set -euo pipefail

REPO_URL="https://github.com/Warlord437/Context-Based-File-Search.git"
APP_DIR="${LOCAL_AGENT_APP_DIR:-$HOME/.local-agent/app}"
BIN_DIR="${LOCAL_AGENT_BIN_DIR:-$HOME/.local/bin}"
EXTRAS="${LOCAL_AGENT_EXTRAS:-}"   # e.g. LOCAL_AGENT_EXTRAS=ocr,rtf ./install.sh

if [ -f "pyproject.toml" ] && [ -d "search" ]; then
  APP_DIR="$(pwd)"
  echo "Installing Local-Agent from $APP_DIR"
else
  command -v git >/dev/null || { echo "git is required"; exit 1; }
  if [ -d "$APP_DIR/.git" ]; then
    echo "Updating $APP_DIR"
    git -C "$APP_DIR" pull --ff-only
  else
    echo "Cloning into $APP_DIR"
    mkdir -p "$(dirname "$APP_DIR")"
    git clone --depth 1 "$REPO_URL" "$APP_DIR"
  fi
fi
cd "$APP_DIR"

PYTHON="${PYTHON:-python3}"
command -v "$PYTHON" >/dev/null || { echo "Python 3.10 or newer is required"; exit 1; }
"$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
  || { echo "Python 3.10 or newer is required (found $("$PYTHON" --version))"; exit 1; }

[ -d .venv ] || "$PYTHON" -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
if [ -n "$EXTRAS" ]; then
  .venv/bin/pip install --quiet -e ".[${EXTRAS}]"
else
  .venv/bin/pip install --quiet -e .
fi

mkdir -p "$BIN_DIR"
ln -sf "$APP_DIR/.venv/bin/local-agent" "$BIN_DIR/local-agent"

echo
echo "Installed. Try:"
echo "  local-agent index ~/Documents"
echo "  local-agent find \"what you are looking for\""
echo "  local-agent serve        # web UI at http://127.0.0.1:8000"
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) echo; echo "Note: $BIN_DIR is not on your PATH. Add it, or run $APP_DIR/.venv/bin/local-agent" ;;
esac
echo
echo "The first index or search downloads the embedding model (about 90 MB)."
