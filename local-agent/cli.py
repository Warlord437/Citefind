#!/usr/bin/env python3
"""Compatibility shim: `python local-agent/cli.py ...` still works from a checkout.

Prefer the installed command: `local-agent ...` (pip install -e .).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from search.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
