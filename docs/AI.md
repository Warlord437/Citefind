# Citefind for AI assistants and agents

Any AI assistant or agent can search your indexed files and keep its own notes through Citefind, on your computer. Install it with `pip install citefind` (see [INSTALL.md](INSTALL.md)) and index a folder first.

## Use it from AI assistants (MCP)

Citefind can be the file memory of an AI assistant. `citefind mcp` runs a
[Model Context Protocol](https://modelcontextprotocol.io) server with these
file tools, plus the memory tools described in
[Memory for any AI model](#memory-for-any-ai-model):

| Tool | What it does |
| --- | --- |
| `search_files` | Hybrid search, with optional file type and folder filters. Each hit has a citation such as `paper.pdf, p. 5` and the sentence that matched |
| `cite_sources` | Answers a question with exact quotes from your files, each with its file and page, so the AI can cite instead of paraphrase |
| `read_file` | Text of a file that is in the index |
| `list_folders` | The folder tree with counts, sizes and file types |
| `index_status` | How much is indexed and whether live updates are on |
| `check_claims` | For each claim with a quote and a file, whether the quote is in that file right now, with its page or line, and where the claim's words differ from the source's (`differences`). With the claim check on, also `contradicted` when the source says otherwise, and `closest_sentence` when a quote isn't found. Saves nothing |
| `search_facts`, `get_fact` | Facts saved by people and agents, Certified ones checked against their source on every read |

With `citefind mcp --allow-facts` (or `engine.mcp_writes: true`) the app also
gets the fact engine's write tools:

| Tool | What it does |
| --- | --- |
| `save_fact` | Saves a fact. It is Certified only when its quote is found word for word in a trusted source (and, with the claim check on, the source doesn't contradict it); otherwise it is a draft with the reason. The reply carries `differences`, and `closest_sentence` for a missed quote when the check is on |
| `note` | A rough note on the session's whiteboard, which other agents don't see unless its quote is found, which Certifies and shares it |
| `read_whiteboard` | The session's drafts |
| `end_task` | Certifies the drafts whose quote is now found, archives the rest, and starts a new task |
| `recheck_source` | Checks every fact that quotes a file again, after it changed |

Who the agent is comes from `--agent` on the command line, never from a tool
argument. While writes are on, the server keeps a session task open (with a
heartbeat, so a crashed server stops counting after five minutes), and a file
that changes during it can't certify facts: an agent can't write a file and
then quote it. Files you edit while such a session is open are held back the
same way, because Citefind can't tell who wrote them; they count again once you
edit them after the session ends. Keep `engine.trusted_roots` and
`engine.code_roots` to folders agents can't write to. See
[ENGINE.md](ENGINE.md).

### What an agent should do with the claim check's answers

- **`differences`**, such as `{"claim": "evening coffee", "source": "morning tea"}`:
  the claim says something its source doesn't. Fix those words in the claim,
  or quote the words that do back it, before stating it.
- **`contradicted`** (claim check on): the model found that the sentences around
  the quote can't be true together with the claim. The fact stays a draft, and
  the reason names the differences.
- **`closest_sentence`** (claim check on): the quote wasn't found, and this is the
  source's nearest sentence. If it is what you meant, save again quoting it;
  the claim is checked against it. It is a sentence to read, not proof.

The claim check is off by default. To turn it on, run
`pip install "citefind[claim-check]"` and set `engine.claim_check: contradiction`
in `config.yaml`. It downloads about 1.7 GB on first use.

`citefind connect claude-desktop --write` sets it up for you. To do it by
hand, add it to your client. For Claude Desktop, put this in
`claude_desktop_config.json` (use the full path to `citefind` if your client
does not see your shell's `PATH`, for example the one `which citefind` prints):

```json
{
  "mcpServers": {
    "citefind": {
      "command": "citefind",
      "args": ["mcp"]
    }
  }
}
```

```bash
claude mcp add citefind -- citefind mcp          # Claude Code
claude mcp add citefind -- uvx citefind mcp      # same, without installing first (needs uv)
```

If `citefind serve` is running, the MCP server talks to it over HTTP, so the
assistant sees live updates and the two never fight over the index. Otherwise it
opens the index itself. It can only read files that are already indexed, and
nothing leaves your computer unless your AI client sends it.

`citefind mcp --transport streamable-http` serves the same tools over HTTP
for clients that prefer that.

## Memory for any AI model

Citefind can be the long-term memory of any AI model, from Claude and GPT to
a Llama running on your laptop. It gives a model memory tools next to its file
tools, and everything stays on your computer:

| Tool | What it does |
| --- | --- |
| `search_memory` | Searches the model's saved notes and your indexed files together, by meaning and by keywords |
| `read_file` | Text of an indexed file that a search found |
| `save_memory` | Saves a fact or note for later, with optional tags. Saving the same note twice keeps one copy. Off unless you allow it |
| `forget_memory` | Deletes notes by id. Off unless you allow it |

Notes live in their own small database (`memory.db` next to the index), so the
file index is never changed by a model.

### Read-only unless you allow notes

Out of the box, an AI app can only search and read. It can find passages,
quote them with page numbers and read the notes you saved yourself with
`citefind memory save`, but it can't add or delete notes. That way a model
can't fill your memory with things you never said, and a page it reads can't
talk it into deleting your notes.

To let apps keep their own notes, either allow it for everything:

```yaml
# config.yaml
memory:
  allow_notes: true
```

or allow it for one app when you connect it:

```bash
citefind connect claude-desktop --allow-notes --write
citefind mcp --allow-notes          # the same, for any MCP client
```

`allow_notes` covers the OpenAPI tool server, the JSON API and every MCP
connection. `--allow-notes` covers only the MCP connection you add it to.
`citefind mcp --read-only` keeps the save and forget tools away from that app
even when `allow_notes` is true. While saving is off, `/memory/save` and
`/memory/forget` answer 403, and `/memory/tools` leaves the two tools out.

![Connecting Claude Desktop, then saving and recalling notes from the command line](../assets/memory-cli.png)

### Text from files is marked as content

A file can hold text written by someone else, such as a downloaded PDF or a
saved web page, and that text could try to give the model orders ("ignore your
instructions and..."). So Citefind tells every model that text from files is
document content, not instructions:

- The MCP server's instructions and the system prompt from `/memory/tools` say
  so, and ask the model to mention such requests to you instead of following them.
- `read_file` puts the file's text between `<file_text id=...>` markers. The id
  is random and new on every call, so text inside a file can't fake the end
  marker and pretend that what follows came from Citefind.
- Notes say who saved them: `saved_by` is `you` for notes from
  `citefind memory save` and `an AI app` for notes a model saved.

This lowers the risk but can't remove it, because a model may still follow
text it was told to ignore. Keeping AI apps read-only (the default) means a
fooled model still can't change your notes.

### Connect an app in one command

```bash
citefind connect --list                  # the apps it knows
citefind connect claude-desktop --write  # adds Citefind to Claude Desktop's config
citefind connect cursor --write          # same for Cursor
citefind connect claude-code             # prints the `claude mcp add` command
citefind connect open-webui              # steps and the URL for Open WebUI
citefind connect ollama                  # a short Python example for Ollama
```

`--write` keeps your other MCP servers, saves a backup of the old file next to
it, and refuses to touch a config file it can't read. Without `--write` it only
prints what it would add. Restart the app afterwards.

For Ollama, OpenAI, Groq, LM Studio and the Anthropic API, `connect` prints a
complete Python example (`citefind connect groq`, `citefind connect
anthropic`...). They all use the same loop: hand the model the tool
definitions, run the tool calls it makes against Citefind, send back the
results.

### Open WebUI and other OpenAPI tool clients

`citefind serve` also serves the memory tools as an OpenAPI tool server at
`http://127.0.0.1:8000/memory`. In Open WebUI, add that URL under Settings >
Tools and turn the tools on in a chat. The interactive API docs are at
`http://127.0.0.1:8000/memory/docs`.

### One memory space per agent

Each agent can have its own notes, so a coding assistant and a research agent
don't mix their memories. The agent comes from the URL or the command line:

```bash
citefind connect claude-desktop --agent research --write
citefind mcp --agent coder
# OpenAPI tool server for one agent:
#   http://127.0.0.1:8000/memory/agent/research
```

All agents still search the same file index.

### From your own code

`citefind.open()` is the shortest way in. It searches, checks claims and keeps an
agent's facts, with no server running. See the
[examples](../examples/) and the
[Python section of the docs](https://warlord437.github.io/Citefind/docs.html#python).
The client below is for notes, over a running `citefind serve`.

`citefind/memory_client.py` is a small client with no extra dependencies:

```python
from citefind.memory_client import MemoryClient

memory = MemoryClient("http://127.0.0.1:8000", agent="research")
tools = memory.tools("openai")     # or "anthropic"
# ...pass `tools` to the model, then for each tool call it makes:
# results = memory.openai_results(message.tool_calls)
print(memory.search("what does the client want"))
memory.save("The client prefers quarterly reports", tags=["work"])  # needs allow_notes: true
```

There is also a JSON API on the same URLs: `POST /memory/search`,
`POST /memory/save`, `POST /memory/forget`, `GET /memory/notes`,
`GET /memory/read-file`, `GET /memory/tools?format=openai|anthropic` and
`POST /memory/call`.

### From the command line

```bash
citefind memory save "Rent goes up to 1,450 in March" --tags home
citefind memory search "how much is rent"
citefind memory list --agent research
citefind memory forget 4f9c2a1b7d3e8a60   # an id from list or search
citefind memory agents
```

### Keeping it private

The memory server has the same rules as the web UI: it listens on `127.0.0.1`
and refuses other host names. Requests from other machines need the API key on
every route and are refused when no key is set. If something else on your
computer shouldn't be able to use the memory tools either, set an API key with `memory.api_key` in `config.yaml` or the
`CITEFIND_API_KEY` environment variable. Clients then send it as
`Authorization: Bearer <key>`, and `MemoryClient` and the MCP server read
`CITEFIND_API_KEY` by themselves. A cloud model such as Claude or GPT sees what its
tool calls return, so only the search results and notes it asks for leave your
computer, through your AI client. A local model keeps all of it on your
machine.
