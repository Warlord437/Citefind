# Examples

- `agent_answer.py`: search your files, have a model answer from the quotes, then check every sentence of the answer with `cf.check_answer` before showing it.
- `agent_memory.py`: save claims inside a task with `cf.task(...)`. Each save is checked; guesses stay as drafts on the task.

Both need an index (`citefind index <folder>`) and the claim check (`citefind setup`).
