# Security

Local-Agent indexes your private files, so security reports are taken seriously.

## Reporting a problem

Please report vulnerabilities privately through GitHub:
**Security → Report a vulnerability** on this repository
(https://github.com/Warlord437/Context-Based-File-Search/security/advisories/new).
Do not open a public issue for security problems.

Please include what you found, how to reproduce it and which version you used
(`local-agent --version`).

## How Local-Agent is meant to run

- Everything runs on your machine. Your files, the index and the embedding model
  stay local. The only network access is the one-time model download from
  Hugging Face and, if you configure one, your own Qdrant server or Ollama.
- The web UI listens on `127.0.0.1` by default and has **no login**. Anyone who
  can reach the port can search your indexed files. Don't expose it to a network
  (`--host 0.0.0.0`) unless you put your own authentication in front of it.
- The server only answers requests whose `Host` header is `localhost` or
  `127.0.0.1` (plus anything you add to `web.allowed_hosts`). This blocks DNS
  rebinding attacks from websites you visit.
- "Open file" in the web UI only opens files that are in the index and inside
  your home folder.
- The index (`store/` or `~/.local-agent/store`) contains text from your files.
  Treat it like the files themselves and never commit it.
