"""An agent that answers from your files and checks its own answer before showing it.

    python examples/agent_answer.py "When did the harbor bridge open?"

`ask_model` is any function that takes a prompt and returns text. It uses
Ollama when it is installed and running (pip install "citefind[ai-labels]"),
and otherwise just returns the best quote, so the example runs anywhere.
The check needs the claim check: run `citefind setup` once.
"""

import sys

import citefind


def ask_model(prompt: str) -> str:
    try:
        import ollama

        return ollama.generate(model="llama3.2", prompt=prompt)["response"]
    except Exception:
        return ""


def answer(question: str) -> str:
    with citefind.open(claim_check=True) as cf:
        hits = cf.search(question, k=4)
        if not hits:
            return "Nothing in your files answers that."
        context = "\n".join(f"[{i + 1}] {h.citation}: {h.quote}" for i, h in enumerate(hits))
        prompt = (f"Answer the question using only these quotes, in two or three sentences.\n\n{context}\n\n"
                  f"Question: {question}\nAnswer:")
        text = ask_model(prompt) or hits[0].quote

        report = cf.check_answer(text, sources=[h.path for h in hits])
        lines = [text, ""]
        for c in report.sentences:
            where = c.evidence[0]["location"] if c.evidence else "no source"
            lines.append(f"  {c.verdict:16} {c.claim}  ({where})")
        if report.flagged:
            lines.append("\nSome sentences aren't backed by your files; drop or fix them before relying on this.")
        return "\n".join(lines)


if __name__ == "__main__":
    print(answer(" ".join(sys.argv[1:]) or "What do my files say about sleep and memory?"))
