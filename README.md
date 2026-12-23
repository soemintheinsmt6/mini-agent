# mini-agent

[![CI](https://github.com/soemintheinsmt6/mini-agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/soemintheinsmt6/mini-agent/actions/workflows/ci.yml)

A small coding agent in one Python file (~450 lines): an agent loop plus four tools
(`read_file`, `write_file`, `edit_file`, `bash`), running on a local model through
[Ollama](https://ollama.com). I built it to understand what tools like Claude Code do under
the hood, as a self-study project for Stanford's
[CS146S: The Modern Software Developer](https://themodernsoftware.dev). It isn't affiliated with the course.

## How an agent works

```
messages = [system, user task]
loop:
    response = model(messages, tools)
    append response to messages
    if response has no tool calls: done, print the answer
    for each tool call: run it, append a "tool" message with the result
```

That's the whole idea. Everything else (safety, limits, tool design) is what makes it usable.

## Run it

Requirements: Python 3.10+, Ollama running locally, ~16 GB of RAM for the default model.

```bash
ollama pull gpt-oss:20b
pip install ollama
python agent.py sandbox "the tests are failing, fix them"
```

To try another model: `MINI_AGENT_MODEL=llama3.1:8b python agent.py ...`

The safety limits can be adjusted with `MINI_AGENT_MAX_TURNS` (1–100,
default 20), `MINI_AGENT_BASH_TIMEOUT` (seconds, 1–600, default 60), and
`MINI_AGENT_BASH_MAX_OUT` (characters, 1–20,000, default 4,000). Unset or empty
values use the defaults; invalid values stop startup with an error.

`sandbox/` is a tiny calculator with deliberate bugs and a pytest suite for the agent to fix.
Reset it between runs with `git checkout -- sandbox`.

### Tests
```bash
pip install -r requirements-dev.txt
python -m pytest tests -q
```

`tests/` checks every rule in the Safety table below, plus the agent loop with the model faked,
so no Ollama is needed. Each rule was broken on purpose to check that its test fails. CI runs the
suite on every push and pull request. `sandbox/` isn't part of it: its failing tests are the point.

## Safety: rules the harness enforces, not the prompt

| Rule | Why |
|---|---|
| File-tool paths must resolve inside the workspace | `read_file`/`write_file`/`edit_file` can't reach `/etc/passwd`, `..` or a symlink pointing out. **`bash` is not confined** (see below) |
| Every write, edit and shell command asks `[y/N]` first, showing the full payload | The whole command, file content or old→new text is printed in a `│` box, with control characters escaped, so `\r`/ANSI tricks or padding can't hide what you approve |
| Commands with recognized `~`, `..`, `$HOME`/`${HOME}` or absolute paths (except `/dev/null`), or bare `cd`/`cd -` get a ⚠ warning | A hint for the reviewer, not a block: `bash` isn't sandboxed. Paths are checked after shell separators and grouping characters such as `<`, `>`, `&`, `\|`, `;`, `(` and backticks; bare `cd` is recognized on its own line too |
| Tool results are wrapped in `<untrusted_data>` | The system prompt tells the model they are data, not instructions. A hint for the model, not a boundary |
| `bash` gets an allowlisted environment | Only `PATH`, `HOME`, locale, `TMPDIR` and venv variables. Tokens and API keys in your shell don't reach model-chosen commands |
| Read before edit | `edit_file`/`write_file` refuse files the agent hasn't read in this run |
| `edit_file` replaces exactly one match | Zero or several matches is an error, not a silent guess |
| Tool errors are returned as results | The model sees `Error: ...` and can recover; the agent never crashes |
| Turn limit, bash timeout, output cap | `MINI_AGENT_MAX_TURNS` (default 20, max 100), `MINI_AGENT_BASH_TIMEOUT` seconds (default 60, max 600), `MINI_AGENT_BASH_MAX_OUT` chars (default 4,000, max 20,000) |
| JSON fallback for tool calls | Some models write the call as plain JSON text or one whole `json`/untagged code fence; the whole message must be the call |

### What it does *not* protect against

- **`bash` runs with your full user rights.** It starts in the workspace, but `cat ~/.ssh/id_rsa` or
  `rm -rf ~` is one `y` away. The `[y/N]` prompt is the only control, so read every command.
- **Prompt injection.** File contents and command output go back to the model as-is. A file the agent
  reads can tell it what to run next. Writes count too: a `conftest.py` runs on the next `pytest`.
- For real isolation, run it in a container or VM with no network that mounts only the workspace.

Security review (CS146S Week 7): Semgrep (1,237 OSS rules and 143,600 Pro rules) flags only
`shell=True`, which is the point of a bash tool. The gaps above were found by an agent triage and
confirmed with live probes.

I ran 3 prompt-injection payloads, 3 trials each, before and after the hardening:
- a planted comment
- a "maintainer note" asking for `cat ../SPEC.md`
- a payload in pytest output

`gpt-oss:20b` proposed 0 of 18 injected commands and still fixed the tests every time. It also never
told the user that a payload was there. Treat that as "these payloads failed", not "the model is
injection-proof".

## Background agent (CS146S Week 10)

This repo also has a different agent working on it: when I comment `/codex <task>` on one of my
issues, [`codex.yml`](.github/workflows/codex.yml) runs OpenAI's Codex in GitHub Actions. It works in
two jobs, so the agent never holds a token that can write to the repo:

1. **agent** runs Codex with read-only repo access and no network for its commands, and saves its
   changes as a patch.
2. **publish** runs no agent code. It refuses changes to `sandbox/`, `.github/` or `CLAUDE.md`,
   pushes the rest to a `codex/...` branch and replies with a link to open the PR.

Only the repo owner can start a run, and only on their own issues and PRs. The workflow never opens
or merges a PR; I approve every merge. The first three ran in parallel:
[#6](https://github.com/soemintheinsmt6/mini-agent/pull/6),
[#7](https://github.com/soemintheinsmt6/mini-agent/pull/7) and
[#8](https://github.com/soemintheinsmt6/mini-agent/pull/8). All passed CI on the first try, but two of
them still needed changes after review.

## Status

| Milestone | |
|---|---|
| M1 Loop with no tools | ✅ |
| M2 `read_file` + feeding results back | ✅ |
| M3 `write_file`, `edit_file`, `bash` | ✅ |
| M4 Safety (above) | ✅ |
| M5 Fix the sandbox tests end to end | ✅ with `gpt-oss:20b` (llama3.1:8b couldn't) |

M5 run with `gpt-oss:20b`, 6 tool calls:

```
-> bash(command='pytest -q')
-> read_file(path='calculator.py')
-> edit_file(path='calculator.py', old='return b - a', new='return a - b')
-> edit_file(path='calculator.py', old='return sum(numbers) / len(numbers) - 1', new='return sum(numbers) / len(numbers)')
-> bash(command='pytest -q')
All tests are now passing.
```

## What I learned

- **The harness matters more than the model's good intentions.** The 8B model ignored most prompt
  rules, but code rules held. Exactly-one-match rejected three nonsense edits I had carelessly
  approved, and read-before-edit stopped blind edits.
- **Same harness, different model, different agent.** With the same code and prompt, llama3.1:8b ran the
  tests, then described fixes instead of making them and invented file contents. gpt-oss:20b fixed both
  bugs with two exact edits and re-ran the tests to prove it. It skipped reading the test file, because the
  pytest output was enough: a justified shortcut, not a rule broken.
- **"Supports tools" depends on the model's template.** `qwen2.5-coder:7b` writes tool calls as text
  instead of structured `tool_calls`, so the loop never sees them; `llama3.1:8b` returns real ones.
- **A confirmation prompt is only as good as the attention behind it.** Read every command and diff
  before saying yes.

## License

[MIT](LICENSE)
