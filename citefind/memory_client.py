"""A small client for the memory API of a running `citefind serve`.

It only uses the standard library, so it works next to any model SDK:

    from citefind.memory_client import MemoryClient

    memory = MemoryClient("http://127.0.0.1:8000", agent="research-bot")
    tools = memory.tools("openai")         # or "anthropic"
    ...                                    # send tools to your model
    messages += memory.openai_results(reply.tool_calls)

The agent name picks which notes are used; each agent only sees its own.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Iterable, List, Optional


class MemoryClient:
    def __init__(self, url: str = "http://127.0.0.1:8000", agent: Optional[str] = None,
                 api_key: Optional[str] = None, timeout: float = 60):
        base = url.rstrip("/")
        if base.endswith("/memory") or "/memory/agent/" in base:
            self.url = base
        else:
            self.url = base + "/memory" + (f"/agent/{urllib.parse.quote(agent)}" if agent else "")
        if api_key is None:
            api_key = os.environ.get("CITEFIND_API_KEY") or os.environ.get("LA_API_KEY")
        self.api_key = api_key
        self.timeout = timeout
        self._tools: Dict[str, Any] = {}

    # ------------------------------------------------------------ transport

    def _request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None,
                 params: Optional[Dict[str, Any]] = None) -> Any:
        url = self.url + path
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        headers = {"Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read().decode()).get("detail")
            except Exception:
                detail = None
            raise RuntimeError(f"Memory API {e.code}: {detail or e.reason}") from None
        except urllib.error.URLError as e:
            raise RuntimeError(f"Can't reach the memory API at {self.url} ({e.reason}). "
                               "Is `citefind serve` running?") from None

    # ---------------------------------------------------------------- tools

    def _tool_info(self, fmt: str) -> Dict[str, Any]:
        if fmt not in self._tools:
            self._tools[fmt] = self._request("GET", "/tools", params={"format": fmt})
        return self._tools[fmt]

    def tools(self, fmt: str = "openai") -> List[Dict[str, Any]]:
        """Tool definitions for your model: "openai" (also Groq, Ollama, vLLM,
        LM Studio...) or "anthropic"."""
        return self._tool_info(fmt)["tools"]

    @property
    def system_prompt(self) -> str:
        """A short instruction that tells the model when to use its memory."""
        return self._tool_info("openai")["system_prompt"]

    def call(self, name: str, arguments: Any = None) -> Dict[str, Any]:
        """Run one tool call; arguments may be a dict or a JSON string."""
        return self._request("POST", "/call", {"name": name, "arguments": arguments})["result"]

    def openai_results(self, tool_calls: Iterable[Any]) -> List[Dict[str, Any]]:
        """Run the tool calls of an OpenAI-style reply and return the "tool"
        messages to append to the conversation."""
        out = []
        for tc in tool_calls:
            fn = tc["function"] if isinstance(tc, dict) else tc.function
            name = fn["name"] if isinstance(fn, dict) else fn.name
            args = fn["arguments"] if isinstance(fn, dict) else fn.arguments
            tc_id = tc["id"] if isinstance(tc, dict) else tc.id
            out.append({"role": "tool", "tool_call_id": tc_id, "content": json.dumps(self.call(name, args))})
        return out

    def anthropic_results(self, content: Iterable[Any]) -> List[Dict[str, Any]]:
        """Run the tool_use blocks of a Claude reply and return the tool_result
        blocks for the next user message."""
        out = []
        for block in content:
            kind = block["type"] if isinstance(block, dict) else block.type
            if kind != "tool_use":
                continue
            name = block["name"] if isinstance(block, dict) else block.name
            args = block["input"] if isinstance(block, dict) else block.input
            bid = block["id"] if isinstance(block, dict) else block.id
            out.append({"type": "tool_result", "tool_use_id": bid, "content": json.dumps(self.call(name, args))})
        return out

    # ------------------------------------------------------ direct helpers

    def search(self, query: str, limit: int = 5, include_files: bool = True,
               tags: Optional[List[str]] = None) -> Dict[str, Any]:
        return self._request("POST", "/search", {"query": query, "limit": limit,
                                                  "include_files": include_files, "tags": tags})

    def save(self, text: str, tags: Optional[List[str]] = None) -> Dict[str, Any]:
        return self._request("POST", "/save", {"text": text, "tags": tags})

    def forget(self, ids: List[str]) -> Dict[str, Any]:
        return self._request("POST", "/forget", {"ids": list(ids)})

    def notes(self, limit: int = 50, offset: int = 0, tag: Optional[str] = None) -> Dict[str, Any]:
        return self._request("GET", "/notes", params={"limit": limit, "offset": offset, "tag": tag})
