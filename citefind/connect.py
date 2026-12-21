"""`citefind connect <app>`: hook Citefind up to an AI app in one step.

For apps that read an MCP config file (Claude Desktop, Cursor) it prints the
entry to add, and with ``--write`` adds it to the file itself after saving a
backup. For everything else it prints the exact command, URL or code to use.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

SERVER_NAME = "citefind"
OLD_SERVER_NAME = "local-agent"  # entry written before the rename

TARGETS = {
    "claude-desktop": "Claude Desktop app (MCP)",
    "claude-code": "Claude Code (MCP)",
    "cursor": "Cursor (MCP)",
    "open-webui": "Open WebUI, for Ollama and other local models (OpenAPI tool server)",
    "ollama": "Ollama models from your own code (OpenAI-compatible tool calls)",
    "openai": "OpenAI models from your own code (tool calls)",
    "groq": "Groq models from your own code (OpenAI-compatible tool calls)",
    "lmstudio": "LM Studio, vLLM, llama.cpp and other OpenAI-compatible servers",
    "anthropic": "Claude models through the Anthropic API from your own code (tool use)",
}

_OPENAI_COMPATIBLE = {
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "ollama": ("http://localhost:11434/v1", None),
    "lmstudio": ("http://localhost:1234/v1", None),
}


def mcp_command(agent: Optional[str], allow_notes: bool = False,
                config_path: Optional[str] = None, allow_facts: bool = False) -> Dict[str, Any]:
    """The command an MCP client should start. Uses this Python's full path,
    because desktop apps don't see the virtual environment's PATH."""
    args: List[str] = ["-m", "citefind.cli"]
    if config_path:
        args += ["--config", str(Path(config_path).expanduser().resolve())]
    args.append("mcp")
    if agent:
        args += ["--agent", agent]
    if allow_notes:
        args.append("--allow-notes")
    if allow_facts:
        args.append("--allow-facts")
    return {"command": sys.executable, "args": args}


def config_file_for(target: str) -> Optional[Path]:
    home = Path.home()
    if target == "claude-desktop":
        if sys.platform == "darwin":
            return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
        if os.name == "nt":
            return Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")) / "Claude" / "claude_desktop_config.json"
        return home / ".config" / "Claude" / "claude_desktop_config.json"
    if target == "cursor":
        return home / ".cursor" / "mcp.json"
    return None


def add_mcp_server(path: Path, entry: Dict[str, Any], name: str = SERVER_NAME) -> Dict[str, Any]:
    """Add or replace one server in an MCP config file, keeping everything else.
    An entry under the old name (local-agent) is removed, so the app does not
    start two copies. Returns {"path", "backup", "replaced", "removed_old"}."""
    data: Dict[str, Any] = {}
    backup = None
    if path.exists():
        raw = path.read_text(encoding="utf-8")
        if raw.strip():
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as e:
                raise SystemExit(f"{path} is not valid JSON ({e}). Fix it or add the entry by hand; "
                                 "nothing was changed.")
            if not isinstance(data, dict):
                raise SystemExit(f"{path} does not hold a JSON object; nothing was changed.")
        backup = path.with_name(path.name + f".bak-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(path, backup)
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise SystemExit(f'"mcpServers" in {path} is not an object; nothing was changed.')
    replaced = name in servers
    removed_old = name == SERVER_NAME and servers.pop(OLD_SERVER_NAME, None) is not None
    servers[name] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write a private temporary file in the same folder (a new, unguessable name,
    # never a file someone else put there), give it the old file's mode, which
    # may be 0600 because the file can hold other apps' tokens, then swap it in.
    import tempfile

    mode = (path.stat().st_mode & 0o777) if path.exists() else 0o600
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, indent=2) + "\n")
        if os.name != "nt":
            os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return {"path": str(path), "backup": str(backup) if backup else None, "replaced": replaced,
            "removed_old": removed_old}


def memory_url(config: Dict[str, Any], agent: Optional[str], host: Optional[str] = None) -> str:
    web = config.get("web", {})
    h = host or web.get("host", "127.0.0.1")
    if h in ("0.0.0.0", "::"):
        h = "127.0.0.1"
    url = f"http://{h}:{web.get('port', 8000)}/memory"
    return url + (f"/agent/{agent}" if agent else "")


def python_example(target: str, url: str, agent: Optional[str]) -> str:
    agent_arg = f', agent="{agent}"' if agent else ""
    if target == "anthropic":
        return f'''import anthropic
from citefind.memory_client import MemoryClient

memory = MemoryClient("{url.split('/memory')[0]}"{agent_arg})
client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
messages = [{{"role": "user", "content": "What do you remember about my travel plans?"}}]
while True:
    reply = client.messages.create(model="YOUR_CLAUDE_MODEL", max_tokens=1024, system=memory.system_prompt,
                                   tools=memory.tools("anthropic"), messages=messages)
    messages.append({{"role": "assistant", "content": reply.content}})
    if reply.stop_reason != "tool_use":
        break
    messages.append({{"role": "user", "content": memory.anthropic_results(reply.content)}})
print(reply.content[0].text)
'''
    base, key_env = _OPENAI_COMPATIBLE.get(target, _OPENAI_COMPATIBLE["ollama"])
    key = f'os.environ["{key_env}"]' if key_env else f'"{target}"'
    model = '"llama3.2"' if target == "ollama" else '"YOUR_MODEL"'
    note = {"ollama": "# Any Ollama model that supports tools works, for example llama3.1, qwen2.5 or mistral.\n",
            "lmstudio": "# Local servers ignore the API key. Set the model name your server shows.\n"}.get(
        target, "# Set YOUR_MODEL to a model of this provider that supports tool calls.\n")
    return note + f'''import os
from openai import OpenAI
from citefind.memory_client import MemoryClient

memory = MemoryClient("{url.split('/memory')[0]}"{agent_arg})
client = OpenAI(base_url="{base}", api_key={key})
messages = [{{"role": "system", "content": memory.system_prompt}},
            {{"role": "user", "content": "What do you remember about my travel plans?"}}]
while True:
    reply = client.chat.completions.create(model={model}, messages=messages,
                                           tools=memory.tools("openai")).choices[0].message
    messages.append(reply)
    if not reply.tool_calls:
        break
    messages += memory.openai_results(reply.tool_calls)
print(reply.content)
'''


NOTES_HINT = ("Saving notes is off, so the model can search and read but not save or forget notes.\n"
              "To allow it, set memory.allow_notes: true in config.yaml and restart the server.\n")


def describe(target: str, config: Dict[str, Any], agent: Optional[str], allow_notes: bool = False,
             config_path: Optional[str] = None, allow_facts: bool = False) -> str:
    """What to do to connect `target`, as text for the terminal."""
    entry = mcp_command(agent, allow_notes, config_path, allow_facts)
    can = ("search your files, quote them with page numbers, check claims against them and keep notes"
           if allow_notes else
           "search your files, quote them with page numbers and check claims against them. It can't save "
           "notes; add --allow-notes to let it")
    if allow_facts:
        can += ", and save Certified facts"
    who = f' for the agent "{agent}"' if agent else ""
    if target in ("claude-desktop", "cursor"):
        path = config_file_for(target)
        snippet = json.dumps({"mcpServers": {SERVER_NAME: entry}}, indent=2)
        app = "Claude Desktop" if target == "claude-desktop" else "Cursor"
        return (f"Add this to {path}{who}, or run this command again with --write to add it for you:\n\n"
                f"{snippet}\n\nThen quit and reopen {app}. It can then {can}.")
    if target == "claude-code":
        cmd = " ".join([_quote(entry["command"])] + [_quote(a) for a in entry["args"]])
        return ("Run this once (add --scope user to use it in every project):\n\n"
                f"  claude mcp add {SERVER_NAME} -- {cmd}\n")
    url = memory_url(config, agent)
    notes_on = bool((config.get("memory", {}) or {}).get("allow_notes", False))
    if target == "open-webui":
        key_note = ("\n  Also set the API key you configured as the tool server's Bearer key."
                    if (config.get("memory", {}) or {}).get("api_key") else "")
        docker_url = url.replace("127.0.0.1", "host.docker.internal").replace("localhost", "host.docker.internal")
        return ("1. Start the server: citefind serve --watch\n"
                "2. In Open WebUI open Settings > Tools (or Admin Settings > Tools), add a tool server with this URL:\n\n"
                f"     {url}\n\n"
                "   If Open WebUI runs in Docker, use this URL instead, and add host.docker.internal under\n"
                "   web.allowed_hosts in config.yaml so the server accepts it:\n\n"
                f"     {docker_url}\n\n"
                "3. Turn the tools on in a chat. Models that support tool calls (Llama 3.1+, Qwen 2.5+, Mistral...)\n"
                "   can then search your files" + (", save notes and recall them later." if notes_on else
                                                   " and the notes you keep.\n\n" + NOTES_HINT.rstrip("\n"))
                + key_note + "\n")
    if target in TARGETS:
        return ("1. Start the server: citefind serve --watch\n"
                f"2. Use the memory tools from Python{who}:\n\n" + python_example(target, url, agent) +
                f"\nTool definitions as JSON: {url}/tools?format={'anthropic' if target == 'anthropic' else 'openai'}\n"
                f"Run a tool call by POSTing {{\"name\": ..., \"arguments\": ...}} to {url}/call\n"
                + ("" if notes_on else "\n" + NOTES_HINT))
    raise SystemExit(f"Unknown app {target!r}. Choose one of: {', '.join(TARGETS)}")


def _quote(s: str) -> str:
    if s and all(c.isalnum() or c in "-_./:=@" for c in s):
        return s
    return "'" + s.replace("'", "'\"'\"'") + "'"
