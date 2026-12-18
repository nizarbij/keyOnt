"""The agent of the web app: Claude Code run headless with Keystone's tools, streamed to the browser.
A fake `claude` prints the same stream-json events, so no model is called."""
import json
import sys
import textwrap

import pytest

from .conftest import SAMPLE

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from keystone.app import agent  # noqa: E402
from keystone.app.server import create_app  # noqa: E402

FAKE = textwrap.dedent('''
    import json, os, sys
    prompt = sys.stdin.read()
    args = sys.argv[1:]
    assert "--strict-mcp-config" in args and args[args.index("--tools") + 1] == "" and "mcp__keystone" in args
    assert not any(k.startswith("CLAUDE") for k in os.environ)  # a nested session would not load MCP servers
    assert not any(k.startswith("ANTHROPIC") for k in os.environ)  # never an API key: the subscription only
    source_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "source.txt")
    source = open(source_file).read().strip() if os.path.exists(source_file) else "none"
    mcp = json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]["keystone"]
    emit = lambda e: print(json.dumps(e), flush=True)
    emit({"type": "system", "subtype": "init", "session_id": "11111111-2222-3333-4444-555555555555", "model": "fake",
          "mcp_servers": [{"name": "keystone", "status": "connected"}], "apiKeySource": source})
    emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "mcp__keystone__add_git_project",
          "input": {"url": "https://github.com/o/r"}}]}})
    emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1",
          "content": [{"type": "text", "text": json.dumps({"project": "r", "counts": {"concepts": 3}})}]}]}})
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "Workspace " + mcp["args"][-1] + " | " + prompt[:40]}]}})
    emit({"type": "result", "subtype": "success", "session_id": "11111111-2222-3333-4444-555555555555", "is_error": False,
          "total_cost_usd": 0.01, "duration_ms": 1200, "num_turns": 2})
''')


@pytest.fixture()
def fake_claude(tmp_path, monkeypatch):
    script = tmp_path / "fake_claude.py"
    script.write_text(FAKE, encoding="utf-8")
    if sys.platform == "win32":
        exe = tmp_path / "claude.bat"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    else:
        exe = tmp_path / "claude"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        exe.chmod(0o755)
    monkeypatch.setenv("KEYSTONE_CLAUDE", str(exe))
    monkeypatch.setenv("CLAUDECODE", "1")  # as when the app itself runs inside Claude Code
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-must-never-reach-claude-code")
    agent.executable.cache_clear()
    agent.version.cache_clear()
    yield exe
    agent.executable.cache_clear()
    agent.version.cache_clear()


def events(response):
    return [json.loads(line[6:]) for line in response.text.split("\n\n") if line.startswith("data: ")]


def test_agent_streams_claude_code(tmp_path, fake_claude):
    c = TestClient(create_app(tmp_path / "ws"))
    assert c.get("/api/agent").json()["enabled"] is True
    r = c.post("/api/agent/run", json={"action": "discover", "argument": "https://github.com/o/r", "lang": "fr"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    ev = events(r)
    assert [e["type"] for e in ev] == ["start", "tool", "tool_result", "text", "done"]
    assert ev[0]["keystone"] == "connected" and ev[1]["name"] == "add_git_project"
    assert json.loads(ev[2]["summary"])["project"] == "r"
    assert str((tmp_path / "ws").resolve()) in ev[3]["text"]  # the MCP server works on this app's workspace
    assert ev[4]["session_id"].startswith("11111111")


def test_agent_needs_a_message_and_stays_off_remotely(tmp_path, fake_claude):
    c = TestClient(create_app(tmp_path / "ws"))
    assert c.post("/api/agent/run", json={"message": "  "}).status_code == 400
    remote = TestClient(create_app(tmp_path / "ws2", allow_paths=False))
    assert remote.get("/api/agent").json()["enabled"] is False
    assert remote.post("/api/agent/run", json={"message": "hello"}).status_code == 403


def test_quick_actions_use_the_shared_prompts():
    text = agent.instructions("security", "banking-risk")
    assert "security_overview" in text and text.endswith("The argument is: banking-risk")


def test_a_run_that_would_use_an_api_key_is_stopped_before_any_work(tmp_path, fake_claude):
    """Claude Code reports how it is paid at start: anything but the subscription stops the run at once."""
    (fake_claude.parent / "source.txt").write_text("apiKeyHelper", encoding="utf-8")
    c = TestClient(create_app(tmp_path / "ws"))
    ev = events(c.post("/api/agent/run", json={"message": "list the projects"}))
    assert [e["type"] for e in ev] == ["error"]
    assert "API key" in ev[0]["message"] and "apiKeyHelper" in ev[0]["message"]


def test_claudes_discovery_report_stays_with_the_project(tmp_path, fake_claude):
    """The Discover step runs Claude on the project plugged in; its last message is kept as the report."""
    c = TestClient(create_app(tmp_path / "ws"))
    c.post("/api/projects", json={"name": "Retail Lending", "path": str(SAMPLE)})
    ev = events(c.post("/api/agent/run", json={"action": "discover", "argument": "retail-lending", "project": "retail-lending"}))
    assert ev[-1]["type"] == "done"
    report = c.get("/api/projects/retail-lending/state").json()["agent_report"]
    assert report["by"] == "Claude (discovery agent)" and report["steps"] == ["add_git_project"]
    assert "Workspace" in report["text"] and report["at"]
    # the discovery instructions carry the mapping rules: Claude reads no file in the app
    assert "Rules for mapping house layouts" in agent.instructions("discover", "retail-lending")
