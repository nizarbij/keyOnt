"""The agent inside the web app: Claude Code, run headless on the server, with Keystone's tools only.

The browser sends a message (or a quick action: discover a Git repository, check the platform, review the
accesses, map house layouts); the server starts `claude -p` with the Keystone MCP server on this app's
workspace, and streams what Claude does (text, tool calls, results) back as server-sent events. Whatever
the agent does (a project plugged in, discovery run, layouts mapped) is in the workspace the app shows,
so the pages refresh with it. No VS Code needed.

Claude Code uses the Claude subscription signed in on the machine the app runs on (`claude` installed and
signed in once), and nothing else: the app never passes an API key, a proxy or a cloud provider to it, and
stops a run at once, before any request to the model, if Claude Code reports another way to pay (an API key,
an apiKeyHelper setting). Usage counts against the subscription's limits; nothing is billed per token.
Claude gets no file, shell or web tool: only Keystone's, so it reads metadata through Keystone like the
other agents. Set KEYSTONE_CLAUDE to the executable, KEYSTONE_AGENT_MODEL to choose the model.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator

PROMPTS = Path(__file__).resolve().parents[3] / ".github" / "prompts"
ACTIONS = {"discover": "keystone-discover", "platform": "keystone-check-platform",
           "security": "keystone-security-review", "layouts": "keystone-map-layouts"}
_FALLBACK = {  # when the repository's prompt files are not there (an installed package)
    "discover": "Plug in the source with add_git_project (a URL) or add_folder_project (a folder), or run_discovery "
                "when the argument is a project already plugged in; map unrecognised "
                "layouts with find_unrecognised_layouts and map_layout, run_discovery, then describe_platform and "
                "security_overview, and report what was read, the ontology, the platform, the accesses and the links.",
    "platform": "Call describe_platform with the project name and report the platform by category, what pipelines "
                "deploy or validate, the accesses and what looks missing.",
    "security": "Call security_overview, then who_can_access on the most sensitive objects; report principals, "
                "privileges with their evidence (file:line), masks, row filters and the findings ranked by risk.",
    "layouts": "Call find_unrecognised_layouts with the project name and map each layout with map_layout; never invent "
               "fields; then run_discovery.",
}


@lru_cache(maxsize=1)
def executable() -> str | None:
    """The Claude Code executable: KEYSTONE_CLAUDE, or `claude` on the PATH (its native binary on Windows)."""
    if os.environ.get("KEYSTONE_CLAUDE"):
        return os.environ["KEYSTONE_CLAUDE"]
    found = shutil.which("claude")
    if not found:
        return None
    native = Path(found).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    return str(native) if found.lower().endswith((".cmd", ".ps1")) and native.exists() else found


@lru_cache(maxsize=1)
def version() -> str | None:
    exe = executable()
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30, env=_clean_env())
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


# Variables never passed to Claude Code: those of an enclosing Claude Code session (a nested one would not
# load MCP servers), and every way to pay other than the subscription (API keys, proxies, cloud providers).
_DROP = re.compile(r"(CLAUDE|MCP_|ANTHROPIC_|AWS_BEARER_TOKEN_BEDROCK)", re.I)


def _clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not _DROP.match(k)}


def paid_by_subscription(source: Any) -> bool:
    """Claude Code reports how it is paid at start: "none" means no API key, so the signed-in subscription."""
    return source in (None, "none")


def instructions(action: str, argument: str) -> str:
    """A quick action's prompt: the same instructions the Copilot and Claude Code commands follow."""
    file = PROMPTS / f"{ACTIONS[action]}.prompt.md"
    if file.exists():
        body = re.sub(r"^---\n.*?\n---\n", "", file.read_text(encoding="utf-8"), count=1, flags=re.S)
    else:
        body = _FALLBACK[action]
    rules = PROMPTS / f"{ACTIONS['layouts']}.prompt.md"
    if action == "discover" and rules.exists():  # Claude reads no file here: give it the mapping rules too
        rules_text = re.sub(r"^---\n.*?\n---\n", "", rules.read_text(encoding="utf-8"), count=1, flags=re.S)
        body += f"\n\nRules for mapping house layouts (step 2):\n{rules_text.strip()}"
    return f"{body.strip()}\n\nThe argument is: {argument or '(none)'}"


def system_prompt(project: str | None, lang: str) -> str:
    language = "French" if lang == "fr" else "English"
    return (
        "You are Keystone's agent, inside the Keystone web app. Keystone builds a company's ontology and maps its "
        "data platform from metadata. You act only through the keystone tools: never ask for files, never write "
        "code, never guess beyond what the tools return. "
        + (f"The user is looking at the project '{project}': call open_project('{project}') before any other "
           "question tool, unless they ask about another project. " if project else
           "No project is selected: call list_projects first. ")
        + "Every project you plug in or discover appears in the app at once; give the links the tools return. "
        "After mapping layouts, call run_discovery yourself: the user has no Refresh to press. "
        "Cite evidence (file:line) for access rights and definitions. Keep answers short, in Markdown, with "
        f"tables when they help. Answer in {language}."
    )


def mcp_config(workspace: Path, app_url: str) -> str:
    return json.dumps({"mcpServers": {"keystone": {
        "type": "stdio", "command": sys.executable,
        "args": ["-m", "keystone.cli", "serve", "--workspace", str(workspace.resolve())],
        "env": {"KEYSTONE_APP_URL": app_url}}}})


def run(workspace: Path, message: str, app_url: str, project: str | None = None, session_id: str | None = None,
        lang: str = "en") -> Iterator[dict[str, Any]]:
    """Run one turn of the agent; yields events: start, text, tool, tool_result, done, error."""
    exe = executable()
    if not exe:
        yield {"type": "error", "message": "Claude Code is not installed on the server (npm i -g @anthropic-ai/claude-code), "
                                           "or set KEYSTONE_CLAUDE to its path."}
        return
    args = [exe, "-p", "--output-format", "stream-json", "--verbose",
            "--mcp-config", mcp_config(workspace, app_url), "--strict-mcp-config",
            "--tools", "", "--allowedTools", "mcp__keystone", "--permission-mode", "dontAsk",
            "--append-system-prompt", system_prompt(project, lang)]
    if session_id and re.fullmatch(r"[0-9a-f-]{36}", session_id):
        args += ["--resume", session_id]
    # Sonnet by default: it uses far less of the subscription's limits than Opus, and is enough to drive tools.
    args += ["--model", os.environ.get("KEYSTONE_AGENT_MODEL") or "sonnet"]
    proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            cwd=str(workspace.resolve()), env=_clean_env(), text=True, encoding="utf-8",
                            errors="replace", bufsize=1)
    finished = False
    try:
        assert proc.stdin and proc.stdout
        proc.stdin.write(message)
        proc.stdin.close()
        for line in proc.stdout:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            for out in _events(event):
                if out["type"] == "start" and not paid_by_subscription(out.get("billing")):
                    proc.kill()  # before the first request to the model: nothing is billed
                    yield {"type": "error", "message": f"Stopped: Claude Code would use an API key ({out['billing']}). "
                           "Keystone only uses the Claude subscription signed in on this machine: remove the key "
                           "or the apiKeyHelper setting, then sign in with `claude`."}
                    return
                finished = finished or out["type"] in ("done", "error")
                yield out
        proc.wait(timeout=30)
        if not finished:
            err = (proc.stderr.read() if proc.stderr else "").strip()
            yield {"type": "error", "message": err[-600:] or f"Claude Code stopped (exit code {proc.returncode})."}
    finally:
        if proc.poll() is None:  # the browser went away, or Stop was pressed
            proc.kill()


def _short(content: Any) -> str:
    if isinstance(content, list):
        content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    text = str(content or "")
    try:  # a Keystone tool answers in JSON: keep its gist
        data = json.loads(text)
        if isinstance(data, dict):
            keys = [k for k in ("project", "answer", "status", "found", "counts", "principals", "saved", "yield", "message")
                    if k in data]
            text = json.dumps({k: data[k] for k in keys} or data, ensure_ascii=False)
    except (json.JSONDecodeError, TypeError):
        pass
    return text[:400]


def _events(e: dict[str, Any]) -> Iterator[dict[str, Any]]:
    kind = e.get("type")
    if kind == "system" and e.get("subtype") == "init":
        servers = {s.get("name"): s.get("status") for s in e.get("mcp_servers") or []}
        yield {"type": "start", "session_id": e.get("session_id"), "model": e.get("model"),
               "keystone": servers.get("keystone", "missing"), "billing": e.get("apiKeySource")}
    elif kind == "assistant":
        for c in (e.get("message") or {}).get("content") or []:
            if c.get("type") == "text" and c.get("text", "").strip():
                yield {"type": "text", "text": c["text"]}
            elif c.get("type") == "tool_use":
                yield {"type": "tool", "id": c.get("id"), "name": str(c.get("name", "")).replace("mcp__keystone__", ""),
                       "input": c.get("input") or {}}
    elif kind == "user":
        for c in (e.get("message") or {}).get("content") or []:
            if isinstance(c, dict) and c.get("type") == "tool_result":
                yield {"type": "tool_result", "id": c.get("tool_use_id"), "is_error": bool(c.get("is_error")),
                       "summary": _short(c.get("content"))}
    elif kind == "result":
        yield {"type": "done", "session_id": e.get("session_id"), "is_error": bool(e.get("is_error")),
               "result": e.get("result") if e.get("is_error") else None,
               "cost_usd": e.get("total_cost_usd"), "duration_ms": e.get("duration_ms"), "turns": e.get("num_turns")}
