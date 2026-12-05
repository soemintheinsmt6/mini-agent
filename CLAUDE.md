# mini-agent

A ~400-line coding agent on a local Ollama model. All the code is in `agent.py`; the README
explains the design and the safety rules.

## Commands
- Install: `pip install -r requirements-dev.txt`
- Test: `python -m pytest tests -q` (no model needed: `chat` is faked in the tests)

## Rules
- **Never edit `sandbox/`.** Its bugs and failing tests are deliberate: it's what the agent
  practices on. Never run `pytest` on it to "fix" it, and never include it in a change.
- **Keep every safety rule** in the README's "Safety" table. Don't weaken, remove or bypass one
  (path confinement, the `[y/N]` prompts and what they show, read-before-edit,
  exactly-one-match, the bash env allowlist, the `<untrusted_data>` wrapper, the limits).
- When behavior changes, add or update a test in `tests/test_agent.py`, and update the README's
  Safety table if a rule is affected.
- Tests must not call a real model, need Ollama, or touch the network.
- Keep changes small and in the style of the file: tools return error strings, never raise.
- Python 3.10+; no new runtime dependencies besides `ollama`.
