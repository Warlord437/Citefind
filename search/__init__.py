"""Old package name of Citefind, kept for one release.

Citefind used to install a top-level ``search`` package. Old AI app settings
start ``python -m search.cli mcp``, so ``search.cli`` still runs Citefind.
Everything else lives in the ``citefind`` package. This package will be
removed in the next release; run ``citefind connect <app> --write`` to update
those settings.
"""
