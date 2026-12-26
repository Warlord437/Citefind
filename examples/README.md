# Examples

- `agent_answer.py`: search your files, have a model answer from the quotes, then check every sentence of the answer with `cf.check_answer` before showing it.
- `two_agents.py`: a writer agent saves notes in a task; a reader agent gets them back with `cf.handoff(task)` as one list for its prompt. Wrong claims and guesses are left out.
- `agent_memory.py`: save claims inside a task with `cf.task(...)`. Each save is checked; guesses stay as drafts on the task.

All three need an index (`citefind index <folder>`) and the claim check (`citefind setup`).
