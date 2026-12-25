"""``citefind setup``: choose optional parts after installing.

pip can't ask questions while it installs, so Citefind asks on the first run
in a terminal (and whenever you run ``citefind setup``). It never asks inside
code, an MCP server, a pipe or CI: there, pass ``--with`` or ``--yes``.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

CPU_TORCH_INDEX = "https://download.pytorch.org/whl/cpu"

# Download sizes measured on PyPI for Python 3.13 wheels, December 2026.
_TORCH = {"Linux": "about 2.3 GB with its CUDA libraries", "Darwin": "about 125 MB", "Windows": "about 132 MB"}

PARTS: List[Dict[str, object]] = [
    {"name": "claim-check", "default": True,
     "what": "Claim check: a model reads the sentence behind each saved claim and says whether it backs the "
             "claim. Citefind needs it to pick the proof itself when a model's quote is off.",
     "size": lambda s: ("PyTorch (CPU build on Linux) and transformers, then a 1.7 GB model on first use"),
     "modules": ("transformers", "torch", "sentencepiece", "google.protobuf")},
    {"name": "gpu", "default": False,
     "what": "GPU search: runs the search model on PyTorch, for an NVIDIA GPU or Apple silicon. Without it, "
             "search runs on ONNX Runtime on the CPU, with the same results.",
     "size": lambda s: "PyTorch, " + _TORCH.get(s, "1 to 2 GB"),
     "modules": ("sentence_transformers", "torch")},
    {"name": "ocr", "default": False,
     "what": "Scanned PDFs: reads text from page images. Also needs the Tesseract program "
             "(brew install tesseract, or apt install tesseract-ocr).",
     "size": lambda s: "about 15 MB",
     "modules": ("pytesseract", "PIL")},
]


def installed(part: Dict[str, object]) -> bool:
    for name in part["modules"]:  # type: ignore[union-attr]
        try:
            if importlib.util.find_spec(name) is None:
                return False
        except (ImportError, ValueError):
            return False
    return True


def requirements(extra: str) -> List[str]:
    """The packages an extra adds, read from Citefind's own metadata, so versions match the installed release."""
    out = []
    for req in importlib.metadata.requires("citefind") or []:
        if re.search(r"""extra\s*==\s*["']%s["']""" % re.escape(extra), req):
            out.append(req.split(";")[0].strip())
    return out


def can_prompt() -> bool:
    """True only in a person's terminal: never in CI, a pipe, or an MCP server."""
    if os.environ.get("CI") or os.environ.get("CITEFIND_NO_SETUP_PROMPT"):
        return False
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def marker_path() -> Path:
    from .config import default_home

    return default_home() / ".setup-asked"


def pip_available() -> bool:
    return importlib.util.find_spec("pip") is not None


def install_commands(names: Sequence[str]) -> List[List[str]]:
    """The pip commands that install the chosen parts into this Python."""
    cmds: List[List[str]] = []
    py = [sys.executable, "-m", "pip", "install"]
    pkgs: List[str] = []
    for name in names:
        pkgs += requirements(name)
    if "claim-check" in names and "gpu" not in names and platform.system() == "Linux" \
            and importlib.util.find_spec("torch") is None:
        # PyPI's Linux torch brings about 2 GB of CUDA libraries the claim check doesn't need on a CPU.
        cmds.append(py + ["torch", "--index-url", CPU_TORCH_INDEX])
        pkgs = [p for p in pkgs if not p.lower().startswith("torch")]
    if pkgs:
        cmds.append(py + sorted(set(pkgs)))
    return cmds


def enable_claim_check(say=print) -> None:
    """Turn ``engine.claim_check`` on in the config file Citefind reads, without rewriting what's there."""
    from .config import _find_config_path, default_home

    path = _find_config_path()
    if path is None:
        path = default_home() / "config.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("engine:\n  claim_check: on\n", encoding="utf-8")
        say(f"Turned the claim check on in {path}.")
        return
    import yaml

    text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(text) or {}
    engine = data.get("engine") if isinstance(data, dict) else None
    if isinstance(engine, dict) and "claim_check" in engine:
        say(f"{path} already sets engine.claim_check: {engine['claim_check']!r}. Set it to on to use the check.")
        return
    if engine is None and not re.search(r"^engine\s*:", text, re.M):
        with open(path, "a", encoding="utf-8") as f:
            f.write(("" if text.endswith("\n") or not text else "\n") + "engine:\n  claim_check: on\n")
        say(f"Turned the claim check on in {path}.")
        return
    say(f"Add this under engine: in {path} to turn the claim check on:\n  claim_check: on")


def choose(parts: List[Dict[str, object]], ask=input, say=print) -> List[str]:
    """Show the parts with their sizes and let the person tick them. Enter takes what's ticked."""
    system = platform.system()
    ticked = {p["name"] for p in parts if p["default"] and not installed(p)}
    while True:
        say("\nOptional parts of Citefind (the base install already searches and certifies quotes):\n")
        for i, p in enumerate(parts, 1):
            mark = "installed" if installed(p) else ("x" if p["name"] in ticked else " ")
            say(f"  {i}. [{mark}] {p['what']}\n       Download: {p['size'](system)}")  # type: ignore[operator]
        answer = ask("\nPress Enter to install the ticked parts, type numbers to tick or untick, or n for none: ")
        answer = (answer or "").strip().lower()
        if answer == "":
            return [p["name"] for p in parts if p["name"] in ticked]  # type: ignore[misc]
        if answer in ("n", "no", "none", "q"):
            return []
        for tok in re.split(r"[\s,]+", answer):
            if tok.isdigit() and 1 <= int(tok) <= len(parts):
                name = parts[int(tok) - 1]["name"]
                if not installed(parts[int(tok) - 1]):
                    ticked ^= {name}


def run(with_parts: Optional[Sequence[str]] = None, yes: bool = False, list_only: bool = False,
        ask=input, say=print) -> int:
    names = [p["name"] for p in PARTS]
    if list_only:
        system = platform.system()
        for p in PARTS:
            state = "installed" if installed(p) else ("suggested" if p["default"] else "optional")
            say(f"{p['name']:12} {state:10} {p['size'](system)}")  # type: ignore[operator]
        return 0
    if with_parts is not None:
        unknown = [n for n in with_parts if n not in names]
        if unknown:
            say(f"Unknown part: {', '.join(unknown)}. Choose from {', '.join(names)}.")
            return 2
        chosen = [n for n in with_parts if not installed(next(p for p in PARTS if p["name"] == n))]
    elif yes:
        chosen = [p["name"] for p in PARTS if p["default"] and not installed(p)]
    elif can_prompt():
        chosen = choose(PARTS, ask=ask, say=say)
    else:
        say("citefind setup asks which parts to add only in a terminal. Here, pass --with claim-check,gpu,ocr "
            "or --yes for the suggested parts. citefind setup --list shows them.")
        return 0
    try:
        marker_path().parent.mkdir(parents=True, exist_ok=True)
        marker_path().touch()
    except OSError:
        pass
    if not chosen:
        say("Nothing to install. Run citefind setup any time to add parts.")
        return 0
    if not pip_available():
        extras = ",".join(chosen)
        tool = "uv tool install --force" if shutil.which("uv") else "pip install"
        say(f"This Citefind has no pip of its own (as with uv tool install). Run:\n  {tool} \"citefind[{extras}]\"")
        if "claim-check" in chosen and platform.system() == "Linux":
            say(f"On a CPU-only Linux machine, add --index {CPU_TORCH_INDEX} to skip PyTorch's CUDA libraries.")
        return 0
    for cmd in install_commands(chosen):
        say("Running: " + " ".join(cmd[1:]))
        code = subprocess.call(cmd)
        if code != 0:
            say("The install failed; nothing else was changed. Fix the error above and run citefind setup again.")
            return code
    if "claim-check" in chosen:
        enable_claim_check(say)
    say("Done.")
    return 0


def first_run_offer(command: str) -> None:
    """Offer setup once, on the first command run in a terminal. Never for mcp, which talks over stdin."""
    if command not in ("index", "bfs-index", "find", "search", "serve", "demo", "watch") or not can_prompt():
        return
    try:
        if marker_path().exists():
            return
    except Exception:
        return
    if all(installed(p) for p in PARTS if p["default"]):
        return
    try:
        answer = input("Citefind can add optional parts now, such as the claim check. See them? [Y/n] ")
    except EOFError:
        return
    if answer.strip().lower() in ("", "y", "yes"):
        run()
    else:
        try:
            marker_path().parent.mkdir(parents=True, exist_ok=True)
            marker_path().touch()
        except OSError:
            pass
        print("Run citefind setup any time to add them.\n")
