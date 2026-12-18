"""Old entry point: ``python -m search.cli`` runs ``citefind``. Kept for one release."""

from citefind.cli import legacy_main

if __name__ == "__main__":
    raise SystemExit(legacy_main())
