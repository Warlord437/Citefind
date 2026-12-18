#!/usr/bin/env python3
"""Old checkout shim: `python local-agent/cli.py ...` still runs Citefind.

Kept for one release. Use the installed command instead: `citefind ...`
(pip install -e .).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from citefind.cli import legacy_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(legacy_main())
