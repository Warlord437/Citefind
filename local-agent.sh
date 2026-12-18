#!/usr/bin/env bash
# Old name of ./citefind.sh, kept for one release.
echo "Note: local-agent is now called citefind. Use ./citefind.sh instead." >&2
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/citefind.sh" "$@"
