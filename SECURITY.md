# Security

Citefind indexes your private files, so security reports are taken seriously.

## Reporting a problem

Please report vulnerabilities privately through GitHub:
**Security → Report a vulnerability** on this repository
(https://github.com/Warlord437/Context-Based-File-Search/security/advisories/new).
Do not open a public issue for security problems.

Please include what you found, how to reproduce it and which version you used
(`citefind --version`).

## How Citefind is meant to run

- Everything runs on your machine. Your files, the index and the embedding model
  stay local. The only network access is the one-time model download from
  Hugging Face and, if you configure one, your own Qdrant server or Ollama.
- The web UI listens on `127.0.0.1` by default and has no login for requests
  from your own computer.
- Requests from other machines (when you serve on `--host 0.0.0.0`, or for
  Docker) must send the API key from `memory.api_key` or `CITEFIND_API_KEY` as
  `Authorization: Bearer <key>`, on every route. With no key set they are
  refused. The browser UI doesn't send the key, so use it from your own
  computer.
- The server only answers requests whose `Host` header is `localhost` or
  `127.0.0.1` (plus anything you add to `web.allowed_hosts`). This blocks DNS
  rebinding attacks from websites you visit. A program on another machine can
  send any host name, which is why those requests also need the key.
- "Open file" in the web UI only opens files that are in the index and inside
  your home folder.
- **Tunnels make remote users look local.** A request that reaches the server
  through an SSH tunnel, `socat` or a similar forwarder running on this
  computer arrives from `127.0.0.1`, so it is treated as local and needs no
  key. Don't forward the port to people you wouldn't give your files to.
- Websites you visit can't make the server change anything: requests other
  than reads are refused when the browser says they came from another site
  (`Origin` or `Sec-Fetch-Site`). Pages carry a Content-Security-Policy that
  allows scripts only from this server and the one pinned graph library.
- Files are read only when they are regular files in the index. A file that
  was indexed and then replaced by a symbolic link, a pipe or a device is not
  read, and a link inside a watched folder is not followed out of it, also in
  polling mode. `/` and system folders can't be added as folders to index.
- Search results and file text given to AI apps are marked as file content,
  so text inside a file is not taken as a request from you.
- The index (`store/` or `~/.citefind/store`) contains text from your files.
  Citefind creates that folder readable only by you and sets its database
  files (`catalog.db`, `memory.db`, `facts.db` and the seal key
  `facts.db.key`) to mode 0600. Treat it like the files themselves and never
  commit it.
- `pyproject.toml` sets minimum versions of the PDF, XML, web and MCP
  libraries at the first releases with no known security advisories.
