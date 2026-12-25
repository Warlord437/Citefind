#!/usr/bin/env bash
# Install Citefind into its own virtual environment.
#
# From a checkout:   ./install.sh
# Or remotely:       curl -fsSL https://raw.githubusercontent.com/Warlord437/citefind/main/install.sh | bash
#
# What it does:
#   1. clones the repo to ~/.citefind/app (skipped when run from a checkout)
#   2. creates a virtual environment in <repo>/.venv and installs the package
#   3. links the `citefind` command into ~/.local/bin
#
# Nothing else on your system is changed. Docker is not required.
set -euo pipefail

REPO_URL="https://github.com/Warlord437/citefind.git"
# An install made under the old name (local-agent) is updated in place.
DEFAULT_APP_DIR="$HOME/.citefind/app"
[ -d "$HOME/.local-agent/app/.git" ] && [ ! -d "$DEFAULT_APP_DIR" ] && DEFAULT_APP_DIR="$HOME/.local-agent/app"
APP_DIR="${CITEFIND_APP_DIR:-${LOCAL_AGENT_APP_DIR:-$DEFAULT_APP_DIR}}"
BIN_DIR="${CITEFIND_BIN_DIR:-${LOCAL_AGENT_BIN_DIR:-$HOME/.local/bin}}"
EXTRAS="${CITEFIND_EXTRAS:-${LOCAL_AGENT_EXTRAS:-}}"   # e.g. CITEFIND_EXTRAS=ocr,rtf ./install.sh

if [ -f "pyproject.toml" ] && [ -d "citefind" ]; then
  APP_DIR="$(pwd)"
  echo "Installing Citefind from $APP_DIR"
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

# Offer the optional parts (claim check, GPU search, scanned PDFs) with their
# download sizes, when someone is at the terminal and didn't pick extras above.
if [ -z "$EXTRAS" ] && [ -t 0 ] && [ -t 1 ] && [ -z "${CI:-}" ]; then
  .venv/bin/citefind setup || true
fi

mkdir -p "$BIN_DIR"
ln -sf "$APP_DIR/.venv/bin/citefind" "$BIN_DIR/citefind"
# Keep an existing local-agent link working for one release.
if [ -L "$BIN_DIR/local-agent" ]; then
  ln -sf "$APP_DIR/.venv/bin/local-agent" "$BIN_DIR/local-agent"
fi

echo
echo "Installed. Try:"
echo "  citefind index ~/Documents"
echo "  citefind find \"what you are looking for\""
echo "  citefind serve        # web UI at http://127.0.0.1:8000"
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) echo; echo "Note: $BIN_DIR is not on your PATH. Add it, or run $APP_DIR/.venv/bin/citefind" ;;
esac
echo
echo "The first index or search downloads the embedding model (about 90 MB)."
echo "Run citefind setup any time to add the claim check, GPU search or scanned-PDF reading."
