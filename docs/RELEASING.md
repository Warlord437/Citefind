# Releasing Citefind to PyPI

Publishing a GitHub release builds the package and uploads it to PyPI through
`.github/workflows/publish.yml`. The upload uses PyPI trusted publishing, so no
PyPI password or token is stored in the repo or its settings.

## One-time setup

1. Make an account at <https://pypi.org/account/register/> and turn on
   two-factor authentication, which PyPI requires for uploads.
2. On PyPI, open **Account settings > Publishing** and add a pending publisher
   with these values:
   - PyPI project name: `citefind`
   - Owner: `Warlord437`
   - Repository name: `citefind`
   - Workflow name: `publish.yml`
   - Environment name: `pypi`
3. Optional: in the GitHub repo, open **Settings > Environments**, add an
   environment called `pypi` and add yourself as a required reviewer. Each
   upload then waits for your approval in the Actions tab. Without this,
   GitHub makes the environment the first time the workflow runs.

The pending publisher reserves nothing. The `citefind` name is taken on PyPI
by whoever uploads first, so do the first release soon after the setup.

## Renaming the repository

PyPI trusts uploads from one repository name, so a rename needs a new
publisher before the next release:

1. On GitHub, open **Settings > General**, change the repository name and
   save. GitHub redirects the old web and clone addresses to the new one.
2. On PyPI, open the `citefind` project, then **Manage > Publishing**. Add a
   GitHub publisher with owner `Warlord437`, the new repository name,
   workflow `publish.yml` and environment `pypi`, then remove the publisher
   with the old name.
3. In your own clone, point it at the new address:
   `git remote set-url origin https://github.com/Warlord437/citefind.git`.
4. If GitHub Pages is on, its address changes to
   `https://warlord437.github.io/citefind/`; the old one is not redirected.

## Each release

1. Set `__version__` in `citefind/__init__.py` and rename the `Unreleased`
   heading in `CHANGELOG.md` to that version and date. Merge that change once
   its checks pass. The `install-check` job installs the built package in a
   new environment on Linux and macOS and checks it end to end on three real
   papers from arXiv, and on Linux it upgrades an index made by the latest
   release on PyPI. You can run the same check yourself:

   ```bash
   python3 -m venv /tmp/cf-check && /tmp/cf-check/bin/pip install .
   /tmp/cf-check/bin/python scripts/check_install.py --papers tests/install/papers.json --pdfs /tmp/papers --download
   /tmp/cf-check/bin/python scripts/check_install.py --papers tests/install/papers.json --pdfs /tmp/papers
   ```
2. On GitHub, open **Releases > Draft a new release**. Make a new tag on
   `main` named after the version with a `v` in front, for example `v2.0.0`.
   Paste the changelog section as the notes and publish the release.
3. Watch the **Publish to PyPI** run in the Actions tab. It stops before
   uploading if the tag and `__version__` differ.
4. Check it from a fresh virtual environment:

   ```bash
   python3 -m venv /tmp/cf && /tmp/cf/bin/pip install citefind
   /tmp/cf/bin/citefind --version
   ```

PyPI never accepts the same version twice, even after a delete. If an upload
goes wrong, fix it and release the next patch version.
