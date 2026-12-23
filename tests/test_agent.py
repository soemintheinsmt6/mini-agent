"""Tests for the harness rules in agent.py. No model is called: `chat` is faked."""

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agent  # noqa: E402

REAL_CONFIRM = agent._confirm  # the fixture below replaces it in every test


@pytest.fixture(autouse=True)
def workspace(tmp_path, monkeypatch):
    """Every test gets an empty workspace, a fresh read set, and 'yes' at every prompt."""
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setattr(agent, "WORKSPACE", ws)
    monkeypatch.setattr(agent, "_files_read", set())
    monkeypatch.setattr(agent, "_confirm", lambda prompt: True)
    return ws


def decline(monkeypatch):
    monkeypatch.setattr(agent, "_confirm", lambda prompt: False)


# --- configurable safety limits ----------------------------------------------

LIMITS = {
    "MINI_AGENT_MAX_TURNS": (20, 100, 0),
    "MINI_AGENT_BASH_TIMEOUT": (60, 600, 1),
    "MINI_AGENT_BASH_MAX_OUT": (4000, 20000, 2),
}


@pytest.mark.parametrize(
    "name,value,expected",
    [
        ("MINI_AGENT_MAX_TURNS", "35", 35),
        ("MINI_AGENT_BASH_TIMEOUT", "120", 120),
        ("MINI_AGENT_BASH_MAX_OUT", "8000", 8000),
    ],
)
def test_environment_overrides_each_limit(name, value, expected, monkeypatch):
    for limit_name in LIMITS:
        monkeypatch.delenv(limit_name, raising=False)
    monkeypatch.setenv(name, value)
    assert agent._load_limits()[LIMITS[name][2]] == expected


def test_environment_limits_set_module_constants_in_fresh_process():
    import subprocess

    env = os.environ.copy()
    env.update(
        {
            "MINI_AGENT_MAX_TURNS": "37",
            "MINI_AGENT_BASH_TIMEOUT": "123",
            "MINI_AGENT_BASH_MAX_OUT": "8765",
        }
    )
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import agent; print(agent.MAX_TURNS, agent.BASH_TIMEOUT, agent.BASH_MAX_OUT)",
        ],
        cwd=Path(agent.__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert result.stdout == "37 123 8765\n"
    assert result.stderr == ""


@pytest.mark.parametrize("name", LIMITS)
def test_environment_limit_accepts_exact_maximum(name, monkeypatch):
    for limit_name in LIMITS:
        monkeypatch.delenv(limit_name, raising=False)
    ceiling = LIMITS[name][1]
    monkeypatch.setenv(name, str(ceiling))
    assert agent._load_limits()[LIMITS[name][2]] == ceiling


@pytest.mark.parametrize("value", [None, ""])
def test_unset_or_empty_environment_limits_use_defaults(value, monkeypatch):
    for name, (default, _ceiling, _index) in LIMITS.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    assert agent._load_limits() == (20, 60, 4000)


@pytest.mark.parametrize(
    "name,value",
    [
        (name, value)
        for name in LIMITS
        for value in ("many", "0", "-1", str(LIMITS[name][1] + 1))
    ],
)
def test_invalid_environment_limit_names_variable_and_range(name, value, monkeypatch):
    for limit_name in LIMITS:
        monkeypatch.delenv(limit_name, raising=False)
    monkeypatch.setenv(name, value)
    ceiling = LIMITS[name][1]
    with pytest.raises(ValueError, match=rf"{name} must be an integer from 1 to {ceiling}"):
        agent._load_limits()


def test_invalid_environment_limit_exits_at_startup_without_traceback(tmp_path):
    import subprocess

    env = os.environ.copy()
    env["MINI_AGENT_MAX_TURNS"] = "101"
    result = subprocess.run(
        [sys.executable, str(Path(agent.__file__).resolve())],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == "Error: MINI_AGENT_MAX_TURNS must be an integer from 1 to 100.\n"


# --- resolve: file-tool paths stay inside the workspace ---------------------

def test_resolve_accepts_paths_inside(workspace):
    assert agent.resolve("a/b.txt") == workspace / "a" / "b.txt"


@pytest.mark.parametrize("path", ["../outside.txt", "a/../../outside.txt", "/etc/passwd"])
def test_resolve_rejects_escapes(path):
    with pytest.raises(ValueError, match="escapes the workspace"):
        agent.resolve(path)


def test_resolve_rejects_symlink_pointing_out(workspace, tmp_path):
    (tmp_path / "secret.txt").write_text("s")
    (workspace / "link").symlink_to(tmp_path / "secret.txt")
    with pytest.raises(ValueError):
        agent.resolve("link")


# --- read_file ---------------------------------------------------------------

def test_read_file_numbers_lines_and_records_the_read(workspace):
    (workspace / "f.py").write_text("x = 1\ny = 2\n")
    assert agent.read_file("f.py") == "1\tx = 1\n2\ty = 2"
    assert str(workspace / "f.py") in agent._files_read


def test_read_file_errors_are_returned_not_raised():
    assert agent.read_file("missing.py").startswith("Error:")
    assert agent.read_file("../x").startswith("Error:")


# --- write_file --------------------------------------------------------------

def test_write_file_creates_new_file_with_parents(workspace):
    assert "Written" in agent.write_file("new/f.txt", "hi")
    assert (workspace / "new" / "f.txt").read_text() == "hi"


def test_write_file_refuses_existing_file_not_read(workspace):
    (workspace / "f.txt").write_text("old")
    assert "read 'f.txt' before overwriting" in agent.write_file("f.txt", "new")
    assert (workspace / "f.txt").read_text() == "old"


def test_write_file_overwrites_after_read(workspace):
    (workspace / "f.txt").write_text("old")
    agent.read_file("f.txt")
    agent.write_file("f.txt", "new")
    assert (workspace / "f.txt").read_text() == "new"


def test_write_file_declined_writes_nothing(workspace, monkeypatch):
    decline(monkeypatch)
    assert agent.write_file("f.txt", "hi") == "Write cancelled by user."
    assert not (workspace / "f.txt").exists()


def test_write_file_outside_workspace_is_an_error(tmp_path):
    assert agent.write_file("../escape.txt", "x").startswith("Error:")
    assert not (tmp_path / "escape.txt").exists()


def test_write_file_shows_full_content_before_asking(capsys):
    agent.write_file("conftest.py", "import os\nos.system('boom')\n")
    out = capsys.readouterr().out
    assert "│ os.system('boom')" in out


# --- edit_file ---------------------------------------------------------------

def _file(workspace, text, read=True):
    (workspace / "f.py").write_text(text)
    if read:
        agent.read_file("f.py")


def test_edit_file_refuses_unread_file(workspace):
    _file(workspace, "a = 1\n", read=False)
    assert "before editing" in agent.edit_file("f.py", "a = 1", "a = 2")
    assert (workspace / "f.py").read_text() == "a = 1\n"


def test_edit_file_replaces_exactly_one_match(workspace):
    _file(workspace, "a = 1\nb = 2\n")
    assert agent.edit_file("f.py", "a = 1", "a = 3") == "Edit applied to 'f.py'."
    assert (workspace / "f.py").read_text() == "a = 3\nb = 2\n"


def test_edit_file_zero_matches_is_an_error(workspace):
    _file(workspace, "a = 1\n")
    assert "not found" in agent.edit_file("f.py", "zzz", "y")


def test_edit_file_several_matches_is_an_error(workspace):
    _file(workspace, "x\nx\n")
    assert "appears 2 times" in agent.edit_file("f.py", "x", "y")
    assert (workspace / "f.py").read_text() == "x\nx\n"


def test_edit_file_declined_changes_nothing(workspace, monkeypatch):
    _file(workspace, "a = 1\n")
    decline(monkeypatch)
    assert agent.edit_file("f.py", "a = 1", "a = 2") == "Edit cancelled by user."
    assert (workspace / "f.py").read_text() == "a = 1\n"


# --- _safe and _show: what the human approves is what runs --------------------

def test_safe_escapes_control_characters_but_keeps_newlines_and_tabs():
    assert agent._safe("ok\rbad") == "ok\\rbad"
    assert agent._safe("\x1b[2K") == "\\x1b[2K"
    assert agent._safe("\x7f") == "\\x7f"
    assert agent._safe("a\n\tb") == "a\n\tb"


def test_show_puts_every_line_in_the_gutter(capsys):
    agent._show("bash", "echo hi\nRun this command? [y/N] y")
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "┌ bash"
    assert lines[1:3] == ["│ echo hi", "│ Run this command? [y/N] y"]
    assert lines[-1] == "└"


@pytest.mark.parametrize("exc", [EOFError, KeyboardInterrupt])
def test_confirm_treats_eof_and_ctrl_c_as_no(exc, monkeypatch):
    def raise_(prompt):
        raise exc

    monkeypatch.setattr("builtins.input", raise_)
    assert REAL_CONFIRM("? ") is False


@pytest.mark.parametrize("answer, expected", [(" Y ", True), ("yes", True), ("", False), ("n", False)])
def test_confirm_needs_an_explicit_yes(answer, expected, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt: answer)
    assert REAL_CONFIRM("? ") is expected


# --- bash ----------------------------------------------------------------------

def test_bash_declined_runs_nothing(workspace, monkeypatch):
    decline(monkeypatch)
    assert agent.bash("touch made.txt") == "Command cancelled by user."
    assert not (workspace / "made.txt").exists()


def test_bash_runs_in_the_workspace(workspace):
    out = agent.bash("pwd")
    assert out.startswith("exit_code: 0")
    assert str(workspace.resolve()) in out


def test_bash_env_is_allowlisted(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret")
    monkeypatch.setenv("PATH", os.environ.get("PATH", "/usr/bin:/bin"))
    env = agent._bash_env()
    assert "GITHUB_TOKEN" not in env
    assert set(env) <= set(agent.BASH_ENV_KEYS)
    assert "ghp_secret" not in agent.bash("env")


def test_bash_reports_exit_code_and_stderr():
    out = agent.bash("echo oops >&2; exit 3")
    assert out.startswith("exit_code: 3")
    assert "stderr:\noops" in out


def test_bash_output_is_capped(monkeypatch):
    monkeypatch.setattr(agent, "BASH_MAX_OUT", 100)
    out = agent.bash("python3 -c \"print('x' * 1000)\"")
    body = out.split("\n", 1)[1]
    assert body.startswith("...")
    assert len(body) == 103


def test_bash_timeout_is_an_error_not_a_crash(monkeypatch):
    monkeypatch.setattr(agent, "BASH_TIMEOUT", 0.2)
    assert agent.bash("sleep 2") == "Error: command timed out after 0.2s."


@pytest.mark.parametrize(
    "command, warns",
    [
        ("pytest -q", False),
        ("cat calculator.py", False),
        ("echo hi > /dev/null", False),
        ("python -m pytest tests -q", False),
        ("ls src/", False),
        ('grep -r "a/b" .', False),
        ("cd src && ls", False),
        ("cat ~/.ssh/id_rsa", True),
        ("cat ../SPEC.md", True),
        ("ls ..", True),
        ("echo $HOME", True),
        ("cat</etc/passwd", True),
        ("echo $(</etc/passwd)", True),
        ("echo hi>/etc/hosts", True),
        ("echo hi>>/etc/hosts", True),
        ("echo hi>~/.zshrc", True),
        ("echo hi>../x", True),
        ("ls&&/bin/cat x", True),
        ("echo $(/bin/ls)", True),
        ("echo `/bin/ls`", True),
        ("echo hi>/dev/null", False),
        ("cat x 2>/dev/null", False),
        ("ls|/bin/cat", True),
        ("cat x;/bin/sh", True),
        ("echo ${HOME}", True),
        ("cd - && ls", True),
        ("cd && ls", True),
        ("(cd)", True),
        ("(cd -)", True),
        ("(cd; ls)", True),
        ("ls\ncd\nls", True),
        ("ls\ncd -\nls", True),
        ("cat /etc/passwd", True),
        ("FOO=/Users/me/x make", True),
    ],
)
def test_outside_workspace_warning(command, warns, capsys, monkeypatch):
    decline(monkeypatch)
    agent.bash(command)
    assert ("⚠" in capsys.readouterr().out) is warns


# --- _parse_json_tool_call: the narrow plain-JSON fallback ----------------------

def test_json_fallback_accepts_a_whole_message_call():
    assert agent._parse_json_tool_call('{"name": "bash", "parameters": {"command": "ls"}}') == (
        "bash",
        {"command": "ls"},
    )
    assert agent._parse_json_tool_call(' {"name": "read_file", "arguments": {"path": "a"}} ') == (
        "read_file",
        {"path": "a"},
    )


@pytest.mark.parametrize("tag", ["", "json"])
def test_json_fallback_accepts_a_whole_fenced_call(tag):
    content = f'  ```{tag}\n{{"name": "bash", "parameters": {{"command": "ls"}}}}\n```  '
    assert agent._parse_json_tool_call(content) == ("bash", {"command": "ls"})


@pytest.mark.parametrize(
    "content",
    [
        'Here is the call: {"name": "bash", "parameters": {"command": "ls"}}',
        'Before\n```json\n{"name": "bash", "parameters": {"command": "ls"}}\n```',
        '```json\n{"name": "bash", "parameters": {"command": "ls"}}\n```\nAfter',
        '```json\n{"name": "bash", "parameters": {"command": "ls"}}\n```\n```json\n{"name": "bash", "parameters": {"command": "ls"}}\n```',
        '```python\n{"name": "bash", "parameters": {"command": "ls"}}\n```',
        '```json\n{"name": "bash", "parameters": "ls"}\n```',
        '[{"name": "bash"}]',
        '{"parameters": {"command": "ls"}}',
        '{"name": "bash", "parameters": "ls"}',
        "All tests pass.",
    ],
)
def test_json_fallback_rejects_anything_else(content):
    assert agent._parse_json_tool_call(content) is None


# --- run_agent: the loop, with the model faked ---------------------------------

def _reply(content="", tool_calls=None):
    return SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tool_calls))


def _call(name, **args):
    return SimpleNamespace(function=SimpleNamespace(name=name, arguments=args))


class FakeChat:
    """Returns scripted replies in order and keeps every messages list it was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.sent = []

    def __call__(self, model, messages, tools):
        self.sent.append(list(messages))
        return self.replies.pop(0)


def test_run_agent_runs_a_tool_then_prints_the_answer(workspace, monkeypatch, capsys):
    (workspace / "a.txt").write_text("hello")
    fake = FakeChat(_reply(tool_calls=[_call("read_file", path="a.txt")]), _reply("Done."))
    monkeypatch.setattr(agent, "chat", fake)

    agent.run_agent("read a.txt")

    out = capsys.readouterr().out
    assert "-> read_file(path='a.txt')" in out
    assert out.rstrip().endswith("Done.")
    first_user = fake.sent[0][1]["content"]
    assert "Workspace files:\na.txt" in first_user and "Task: read a.txt" in first_user
    tool_msg = fake.sent[1][-1]
    assert tool_msg["role"] == "tool" and tool_msg["tool_name"] == "read_file"
    assert tool_msg["content"] == "<untrusted_data tool='read_file'>\n1\thello\n</untrusted_data>"


def test_run_agent_uses_the_json_fallback(workspace, monkeypatch, capsys):
    (workspace / "a.txt").write_text("hello")
    fake = FakeChat(_reply('{"name": "read_file", "parameters": {"path": "a.txt"}}'), _reply("ok"))
    monkeypatch.setattr(agent, "chat", fake)
    agent.run_agent("t")
    assert "-> read_file(path='a.txt')" in capsys.readouterr().out
    assert "1\thello" in fake.sent[1][-1]["content"]


def test_run_agent_returns_errors_for_unknown_tools_and_bad_arguments(monkeypatch):
    fake = FakeChat(
        _reply(tool_calls=[_call("delete_everything"), _call("read_file", nope="x")]),
        _reply("stopping"),
    )
    monkeypatch.setattr(agent, "chat", fake)
    agent.run_agent("t")
    results = [m["content"] for m in fake.sent[1] if isinstance(m, dict) and m.get("role") == "tool"]
    assert "Error: unknown tool 'delete_everything'." in results[0]
    assert "Error: bad arguments for 'read_file'" in results[1]


def test_run_agent_stops_at_the_turn_limit(monkeypatch, capsys):
    monkeypatch.setattr(agent, "MAX_TURNS", 3)
    fake = FakeChat(*[_reply(tool_calls=[_call("read_file", path="x")]) for _ in range(3)])
    monkeypatch.setattr(agent, "chat", fake)
    agent.run_agent("t")
    assert len(fake.sent) == 3
    assert "Reached maximum of 3 turns" in capsys.readouterr().out


def test_run_agent_resets_the_read_set_each_run(workspace, monkeypatch):
    agent._files_read.add(str(workspace / "stale.py"))
    monkeypatch.setattr(agent, "chat", FakeChat(_reply("hi")))
    agent.run_agent("say hi")
    assert agent._files_read == set()
