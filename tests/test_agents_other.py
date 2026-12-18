"""The other agents of the web app (GitHub Copilot, ChatGPT through Codex, Gemini): each runs on the user's
own subscription with ONTOGEN's tools only. Fake CLIs print the events, so no model is called."""
import json
import sys
import textwrap

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from keystone.app import agent  # noqa: E402
from keystone.app.server import create_app  # noqa: E402

FAKE = textwrap.dedent('''
    import json, os, sys
    args = sys.argv[1:]
    keys = [k for k in os.environ if k.startswith(("OPENAI", "GEMINI_API", "GOOGLE_API", "ANTHROPIC", "COPILOT_PROVIDER_"))]
    assert not keys, keys  # never a key of any provider
    mode = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "mode.txt")).read().strip()
    emit = lambda e: print(json.dumps(e), flush=True)
    if args[:2] == ["help", "config"]:
        for line in ("  `model`: AI model to use for Copilot CLI", '    - "claude-sonnet-5.5"', '    - "gpt-6.2-sol"', "", "  `other`: x"):
            print(line)
        sys.exit(0)
    if args[:2] == ["debug", "models"]:
        print(json.dumps({"models": [{"slug": "gpt-6.3-astra", "display_name": "GPT-6.3-Astra", "description": "Most capable", "visibility": "list"},
                                     {"slug": "internal-x", "visibility": "hide"}]}))
        sys.exit(0)
    if args[:2] == ["models", "list"]:
        print("Loaded cached credentials.")
        print(json.dumps([{"id": "auto", "displayName": "Auto", "description": "Gemini decides"}, {"id": "gemini-2.5-pro", "displayName": "gemini-2.5-pro"}]))
        sys.exit(0)
    if args[:2] == ["login", "status"]:
        print("Logged in using an API key - sk-***" if mode == "codex-apikey" else "Logged in using ChatGPT")
        sys.exit(0)
    if mode == "gemini-signed-out":  # quits at once, without reading its input
        sys.stderr.write("Please set an Auth method in your settings.json or specify GEMINI_API_KEY")
        sys.exit(41)
    prompt = sys.stdin.read()
    if mode.startswith("codex"):
        assert args[0] == "exec" and "--json" in args and 'forced_login_method="chatgpt"' in args
        emit({"type": "thread.started", "thread_id": "th-123"})
        emit({"type": "item.started", "item": {"id": "i1", "type": "mcp_tool_call", "server": "keystone", "tool": "list_projects", "arguments": {}}})
        emit({"type": "item.completed", "item": {"id": "i1", "type": "mcp_tool_call", "status": "completed", "result": {"open": None}}})
        emit({"type": "item.completed", "item": {"id": "i2", "type": "agent_message", "text": "Codex report: " + prompt[:20]}})
        emit({"type": "turn.completed", "usage": {}})
    elif mode == "gemini":
        settings = json.load(open(os.path.join(os.getcwd(), ".gemini", "settings.json")))
        assert settings["security"]["auth"]["enforcedType"] == "oauth-personal" and "run_shell_command" in settings["tools"]["exclude"]
        emit({"type": "init", "session_id": "gem-1", "model": "gemini-2.5-pro"})
        emit({"type": "tool_use", "tool_name": "describe_platform", "tool_id": "t1", "parameters": {"folder": "p"}})
        emit({"type": "tool_result", "tool_id": "t1", "status": "success", "output": "{\\"assets\\": 3}"})
        emit({"type": "message", "role": "assistant", "content": "Gemini ", "delta": True})
        emit({"type": "message", "role": "assistant", "content": "report", "delta": True})
        emit({"type": "result", "status": "success", "stats": {}})
    elif mode == "copilot":
        assert "--deny-tool" in args and "--allow-tool" in args and args[args.index("--model") + 1] == "gpt-5"
        emit({"type": "session.start", "data": {"sessionId": "cp-9"}})
        emit({"type": "tool.execution_start", "data": {"toolCallId": "c1", "toolName": "keystone-who_can_access", "arguments": {"target": "gold"}}})
        emit({"type": "tool.execution_complete", "data": {"toolCallId": "c1", "success": True, "result": {"principals": ["READER"]}}})
        emit({"type": "assistant.message", "data": {"content": "Copilot report"}})
        emit({"type": "result", "data": {}})
''')


@pytest.fixture()
def fake(tmp_path, monkeypatch):
    script = tmp_path / "fake_cli.py"
    script.write_text(FAKE, encoding="utf-8")
    for var in ("KEYSTONE_CODEX", "KEYSTONE_GEMINI", "KEYSTONE_COPILOT"):  # a whole command, as the app runs node
        monkeypatch.setenv(var, json.dumps([sys.executable, str(script)]))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-must-not-pass")
    monkeypatch.setenv("GEMINI_API_KEY", "must-not-pass")
    monkeypatch.setenv("COPILOT_PROVIDER_API_KEY", "must-not-pass")

    def mode(m):
        (tmp_path / "mode.txt").write_text(m, encoding="utf-8")
    return mode


def run(tmp_path, body):
    c = TestClient(create_app(tmp_path / "ws"))
    r = c.post("/api/agent/run", json=body)
    return [json.loads(x[6:]) for x in r.text.split("\n\n") if x.startswith("data: ")]


def test_codex_on_the_chatgpt_plan(tmp_path, fake):
    fake("codex")
    ev = run(tmp_path, {"message": "list the projects", "agent": "codex"})
    assert [e["type"] for e in ev] == ["start", "tool", "tool_result", "text", "done"]
    assert ev[0]["session_id"] == "th-123" and ev[1]["name"] == "list_projects" and ev[3]["text"].startswith("Codex report")


def test_codex_with_an_api_key_is_refused_before_it_runs(tmp_path, fake):
    fake("codex-apikey")
    ev = run(tmp_path, {"message": "list the projects", "agent": "codex"})
    assert [e["type"] for e in ev] == ["error"] and "API key" in ev[0]["message"]


def test_gemini_with_google_sign_in(tmp_path, fake):
    fake("gemini")
    ev = run(tmp_path, {"message": "check the platform", "agent": "gemini"})
    assert [e["type"] for e in ev] == ["start", "tool", "tool_result", "text", "done"]
    assert ev[3]["text"] == "Gemini report"  # streamed deltas joined


def test_copilot_with_the_model_chosen_in_copilot(tmp_path, fake):
    fake("copilot")
    ev = run(tmp_path, {"message": "who can read gold?", "agent": "copilot", "model": "gpt-5"})
    assert [e["type"] for e in ev] == ["start", "tool", "tool_result", "text", "done"]
    assert ev[1]["name"] == "who_can_access" and ev[0]["session_id"] == "cp-9"
    assert (tmp_path / "ws" / ".agent-logs" / "copilot.jsonl").exists()  # the raw output, to check how it was read


def test_the_app_lists_the_agents(tmp_path, fake):
    agents = TestClient(create_app(tmp_path / "ws")).get("/api/agent").json()["agents"]
    assert [a["id"] for a in agents] == ["claude", "copilot", "codex", "gemini"]
    assert all(a["signin"] for a in agents)


def test_each_agent_lists_the_models_of_the_plan(tmp_path, fake):
    """The Model chooser shows the models each agent offers, asked to the agent itself."""
    fake("codex")
    c = TestClient(create_app(tmp_path / "ws"))
    agent._MODELS.clear()
    ids = lambda a: [m["id"] for m in c.get(f"/api/agent/models?agent_id={a}").json()["models"]]  # noqa: E731
    assert ids("copilot") == ["auto", "claude-sonnet-5.5", "gpt-6.2-sol"]
    assert ids("codex") == ["gpt-6.3-astra"]  # hidden models are not offered
    assert ids("gemini") == ["auto", "gemini-2.5-pro"]
    assert ids("claude") == ["sonnet", "opus", "haiku"]
    assert c.get("/api/agent/models?agent_id=nobody").status_code == 400
    agent._MODELS.clear()


def test_an_agent_that_quits_at_once_is_explained(tmp_path, fake):
    """Gemini not signed in quits before reading its (long) message: no broken pipe, a clear sign-in message,
    and no advice to set an API key."""
    fake("gemini-signed-out")
    ev = run(tmp_path, {"message": "list the projects " * 2000, "agent": "gemini"})
    assert [e["type"] for e in ev] == ["error"]
    assert "Login with Google" in ev[0]["message"] and "never uses a Gemini API key" in ev[0]["message"]
