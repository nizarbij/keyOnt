"""The agents inside the web app: Claude Code, GitHub Copilot, ChatGPT (Codex) or Gemini, run headless on
the server on the user's own subscription, with ONTOGEN's tools only.

The browser sends a message (or a quick action: discover a Git repository, check the platform, review the
accesses, map house layouts); the server starts `claude -p` with the ONTOGEN MCP server on this app's
workspace, and streams what Claude does (text, tool calls, results) back as server-sent events. Whatever
the agent does (a project plugged in, discovery run, layouts mapped) is in the workspace the app shows,
so the pages refresh with it. No VS Code needed.

Claude Code uses the Claude subscription signed in on the machine the app runs on (`claude` installed and
signed in once), and nothing else: the app never passes an API key, a proxy or a cloud provider to it, and
stops a run at once, before any request to the model, if Claude Code reports another way to pay (an API key,
an apiKeyHelper setting). Usage counts against the subscription's limits; nothing is billed per token.
Claude gets no file, shell or web tool: only ONTOGEN's, so it reads metadata through ONTOGEN like the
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
        "You are ONTOGEN's agent, inside the ONTOGEN web app. ONTOGEN builds a company's ontology and maps its "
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
        lang: str = "en", agent: str = "claude", model: str | None = None) -> Iterator[dict[str, Any]]:
    """Run one turn of an agent (claude, copilot, codex, gemini); yields events: start, text, tool,
    tool_result, done, error."""
    if agent != "claude":
        if agent not in DRIVERS:
            yield {"type": "error", "message": f"unknown agent {agent}"}
            return
        yield from run_other(DRIVERS[agent], workspace, message, app_url, project, session_id, lang, model)
        return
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
    chosen = model if model and _MODEL.fullmatch(model) else None
    args += ["--model", chosen or os.environ.get("KEYSTONE_AGENT_MODEL") or "sonnet"]
    proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            cwd=str(workspace.resolve()), env=_clean_env(), text=True, encoding="utf-8",
                            errors="replace", bufsize=1)
    finished = False
    try:
        assert proc.stdin and proc.stdout
        _send(proc, message)
        for line in proc.stdout:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            for out in _events(event):
                if out["type"] == "start" and not paid_by_subscription(out.get("billing")):
                    proc.kill()  # before the first request to the model: nothing is billed
                    yield {"type": "error", "message": f"Stopped: Claude Code would use an API key ({out['billing']}). "
                           "ONTOGEN only uses the Claude subscription signed in on this machine: remove the key "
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


def _send(proc: subprocess.Popen, text: str) -> None:
    """Give the agent its message. An agent that quits at once (not signed in) closes its input first:
    what it said is then read from its output, not lost in a broken pipe."""
    try:
        if text:
            proc.stdin.write(text)
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        try:  # close it now, so nothing tries to flush the pipe again later
            proc.stdin.close()
        except (BrokenPipeError, OSError, ValueError):
            pass


def _short(content: Any) -> str:
    if isinstance(content, list):
        content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    text = str(content or "")
    try:  # a ONTOGEN tool answers in JSON: keep its gist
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


# --- other agents: GitHub Copilot, ChatGPT (Codex), Gemini ---------------------------------------------
#
# Each runs as its own command-line agent, signed in with the user's own subscription (GitHub Copilot,
# ChatGPT, Google), never with an API key: key variables are removed from what it receives, and a run that
# would use one is refused before it starts. They get the same instructions and only ONTOGEN's tools.
# Their raw output of the last run is kept in <workspace>/.agent-logs/<agent>.jsonl, to check how it was read.

_ALL_KEYS = re.compile(r"(CLAUDE|MCP_|ANTHROPIC_|AWS_BEARER_TOKEN_BEDROCK|OPENAI_|CODEX_API_KEY|AZURE_OPENAI|"
                       r"GEMINI_API_KEY|GOOGLE_API_KEY|GOOGLE_GENAI_USE_VERTEXAI|COPILOT_PROVIDER)", re.I)
_MODEL = re.compile(r"[\w.:/-]{1,80}")
_VERSIONS: dict[str, str | None] = {}
LABELS = {"claude": "Claude", "copilot": "GitHub Copilot", "codex": "ChatGPT (Codex)", "gemini": "Gemini"}


def _npm_command(name: str, env_var: str) -> list[str] | None:
    """The command to start an npm-installed CLI: node and its entry script (not the .cmd shim, whose
    argument quoting is unsafe on Windows), or the executable itself elsewhere."""
    if os.environ.get(env_var):  # a path, or a whole command as a JSON list: ["python", "fake_cli.py"]
        value = os.environ[env_var]
        return json.loads(value) if value.startswith("[") else [value]
    found = shutil.which(name)
    if not found:
        return None
    if found.lower().endswith((".cmd", ".ps1", ".bat")):
        shim = Path(found).with_suffix(".cmd")
        m = re.search(r'"%dp0%\\([^"]+\.(?:js|cjs|mjs))"', shim.read_text(encoding="utf-8", errors="replace")) if shim.exists() else None
        node = shutil.which("node")
        if m and node:
            return [node, str(shim.parent / m.group(1))]
    return [found]


class Driver:
    id = label = vendor = ""
    signin = ""            # what to run once, in a terminal, to sign in
    models: list[str] = []  # suggestions; the user may type another
    env_var = ""

    def command(self) -> list[str] | None:
        return _npm_command(self.id_cli, self.env_var)

    id_cli = ""

    def env(self) -> dict[str, str]:
        return {k: v for k, v in os.environ.items() if not _ALL_KEYS.match(k)}

    def version(self) -> str | None:
        if self.id in _VERSIONS:  # starting a CLI takes seconds: once per server is enough
            return _VERSIONS[self.id]
        cmd = self.command()
        if not cmd:
            return None
        _VERSIONS[self.id] = self._version(cmd)
        return _VERSIONS[self.id]

    def _version(self, cmd: list[str]) -> str | None:
        try:
            out = subprocess.run([*cmd, "--version"], capture_output=True, text=True, timeout=60, env=self.env())
            return (out.stdout or out.stderr).strip().splitlines()[0][:80] or None
        except (OSError, subprocess.SubprocessError, IndexError):
            return None

    def preflight(self, cmd: list[str], env: dict[str, str]) -> str | None:
        """None when the agent may run on the subscription; else why not (nothing was sent to a model)."""
        return None

    def list_models(self, cmd: list[str], env: dict[str, str]) -> list[dict[str, str]]:
        """The models the agent offers: [{id, label, description}]. Empty when it cannot say."""
        return []

    def _output(self, args: list[str], env: dict[str, str]) -> str:
        try:
            out = subprocess.run(args, capture_output=True, text=True, timeout=90, env=env, encoding="utf-8", errors="replace")
            return out.stdout or ""
        except (OSError, subprocess.SubprocessError):
            return ""

    def build(self, cmd: list[str], workspace: Path, message: str, system: str, mcp: dict[str, Any],
              session: str | None, model: str | None) -> tuple[list[str], str]:
        raise NotImplementedError

    def parse(self, e: dict[str, Any], st: dict[str, Any]) -> Iterator[dict[str, Any]]:
        yield from _generic(e, st)


class Copilot(Driver):
    id, id_cli, label, vendor, env_var = "copilot", "copilot", "GitHub Copilot", "GitHub", "KEYSTONE_COPILOT"
    signin = "copilot  (then /login, with the GitHub account that has Copilot)"
    models = ["auto"]  # the real list comes from `copilot help config`

    def env(self) -> dict[str, str]:
        env = super().env()
        # Copilot's own "bring your own key" providers are ignored: the run is on the Copilot subscription.
        env["COPILOT_PROVIDERS_CONFIG"] = str(Path(env.get("TEMP", "/tmp")) / "ontogen-no-providers.json")
        Path(env["COPILOT_PROVIDERS_CONFIG"]).write_text("{}", encoding="utf-8")
        env["COPILOT_AUTO_UPDATE"] = "false"
        return env

    def list_models(self, cmd, env):
        # `copilot help config` lists the model ids Copilot accepts, under the `model` setting.
        text = self._output([*cmd, "help", "config"], env)
        block = re.search(r"`model`:.*?\n((?:\s+- \"[^\"]+\"\n?)+)", text, re.S)
        ids = re.findall(r'- "([^"]+)"', block.group(1)) if block else []
        return [{"id": "auto", "label": "Auto", "description": "Copilot picks the model"}] + \
            [{"id": i, "label": i, "description": ""} for i in ids if i != "auto"]

    def build(self, cmd, workspace, message, system, mcp, session, model):
        server = mcp["mcpServers"]["keystone"]
        config = {"mcpServers": {"keystone": {"type": "local", "command": server["command"], "args": server["args"],
                                              "env": server["env"], "tools": ["*"]}}}
        args = [*cmd, "-p", f"{system}\n\n{message}", "--output-format", "json", "--no-color",
                "--additional-mcp-config", json.dumps(config), "--disable-builtin-mcps",
                "--allow-tool", "keystone", "--deny-tool", "shell", "--deny-tool", "write", "--deny-tool", "read",
                "--deny-tool", "url", "--model", model or "auto"]
        if session:
            args += ["--resume", session]
        return args, ""


class Codex(Driver):
    id, id_cli, label, vendor, env_var = "codex", "codex", "ChatGPT (Codex)", "OpenAI", "KEYSTONE_CODEX"
    signin = "codex login  (choose “Sign in with ChatGPT”)"
    models: list[str] = []  # the real list comes from `codex debug models`

    def preflight(self, cmd, env):
        try:
            out = subprocess.run([*cmd, "login", "status"], capture_output=True, text=True, timeout=60, env=env)
        except (OSError, subprocess.SubprocessError) as exc:
            return f"Codex could not start ({exc})."
        status = (out.stdout + out.stderr).strip()
        if "chatgpt" in status.lower():
            return None
        if "api key" in status.lower():
            return ("Stopped: Codex is signed in with an API key. ONTOGEN only uses your ChatGPT plan: "
                    "run `codex logout`, then `codex login` and choose “Sign in with ChatGPT”.")
        return f"Codex is not signed in ({status or 'no status'}): run `codex login` once and sign in with ChatGPT."

    def list_models(self, cmd, env):
        # `codex debug models` prints the model catalog; the ones meant to be listed are shown.
        try:
            catalog = json.loads(self._output([*cmd, "debug", "models"], env) or "{}")
        except json.JSONDecodeError:
            return []
        return [{"id": m["slug"], "label": m.get("display_name") or m["slug"], "description": m.get("description") or ""}
                for m in catalog.get("models", []) if isinstance(m, dict) and m.get("slug") and m.get("visibility", "list") == "list"]

    def build(self, cmd, workspace, message, system, mcp, session, model):
        server = mcp["mcpServers"]["keystone"]
        toml_list = "[" + ", ".join(json.dumps(a) for a in server["args"]) + "]"
        toml_env = "{" + ", ".join(f"{k} = {json.dumps(v)}" for k, v in server["env"].items()) + "}"
        opts = ["--json", "--skip-git-repo-check", "-s", "read-only", "-C", str(workspace.resolve()),
                "-c", 'forced_login_method="chatgpt"',
                "-c", f"mcp_servers.keystone.command={json.dumps(server['command'])}",
                "-c", f"mcp_servers.keystone.args={toml_list}", "-c", f"mcp_servers.keystone.env={toml_env}"]
        if model:
            opts += ["-m", model]
        args = [*cmd, "exec", *opts] + (["resume", session, "-"] if session else ["-"])
        return args, f"{system}\n\n{message}"

    def parse(self, e, st):
        kind = e.get("type", "")
        item = e.get("item") if isinstance(e.get("item"), dict) else {}
        if kind == "thread.started":
            yield {"type": "start", "session_id": e.get("thread_id"), "model": None, "keystone": "unknown"}
        elif kind in ("item.started", "item.completed") and item.get("type") == "mcp_tool_call":
            if kind == "item.started":
                yield {"type": "tool", "id": item.get("id"), "name": str(item.get("tool", "")), "input": item.get("arguments") or {}}
            else:
                yield {"type": "tool_result", "id": item.get("id"), "is_error": item.get("status") == "failed" or bool(item.get("error")),
                       "summary": _short(item.get("result") or item.get("error") or "")}
        elif kind == "item.completed" and item.get("type") == "agent_message" and item.get("text"):
            yield {"type": "text", "text": item["text"]}
        elif kind in ("item.started", "item.completed") and item.get("type") == "command_execution":
            if kind == "item.started":  # read-only sandbox; shown so nothing is hidden
                yield {"type": "tool", "id": item.get("id"), "name": "shell", "input": {"command": item.get("command", "")}}
            else:
                yield {"type": "tool_result", "id": item.get("id"), "is_error": item.get("exit_code") not in (0, None),
                       "summary": _short(item.get("aggregated_output", ""))}
        elif kind == "turn.completed":
            yield {"type": "done", "session_id": st.get("session"), "is_error": False}
        elif kind in ("turn.failed", "error"):
            err = e.get("error") if isinstance(e.get("error"), dict) else {}
            yield {"type": "error", "message": str(err.get("message") or e.get("message") or kind)}


class Gemini(Driver):
    id, id_cli, label, vendor, env_var = "gemini", "gemini", "Gemini", "Google", "KEYSTONE_GEMINI"
    signin = "gemini  (choose “Login with Google”)"
    models = ["auto"]  # the real list comes from `gemini models list`
    BUILTIN = ["run_shell_command", "write_file", "replace", "read_file", "read_many_files", "glob",
               "search_file_content", "list_directory", "web_fetch", "google_web_search", "save_memory", "write_todos"]

    def list_models(self, cmd, env):
        text = self._output([*cmd, "models", "list", "-o", "json"], env)
        start = text.find("[")
        try:
            models = json.loads(text[start:]) if start >= 0 else []
        except json.JSONDecodeError:
            return []
        return [{"id": m.get("id") or m.get("modelId"), "label": m.get("displayName") or m.get("name") or m.get("id"),
                 "description": m.get("description") or ""} for m in models if isinstance(m, dict) and (m.get("id") or m.get("modelId"))]

    def build(self, cmd, workspace, message, system, mcp, session, model):
        # Gemini reads MCP servers and settings from the folder it runs in: the workspace's .gemini/.
        server = mcp["mcpServers"]["keystone"]
        settings = {"mcpServers": {"keystone": {"command": server["command"], "args": server["args"],
                                                "env": server["env"], "trust": True}},
                    "security": {"auth": {"selectedType": "oauth-personal", "enforcedType": "oauth-personal"}},
                    "tools": {"exclude": self.BUILTIN}}
        folder = workspace.resolve() / ".gemini"
        folder.mkdir(exist_ok=True)
        (folder / "settings.json").write_text(json.dumps(settings, indent=1), encoding="utf-8")
        args = [*cmd, "-p", " ", "-o", "stream-json", "--approval-mode", "yolo", "--skip-trust",
                "--allowed-mcp-server-names", "keystone"]
        if model:
            args += ["-m", model]
        if session:
            args += ["--resume", session]
        return args, f"{system}\n\n{message}"

    def parse(self, e, st):
        kind = e.get("type", "")
        if kind == "init":
            yield {"type": "start", "session_id": e.get("session_id"), "model": e.get("model"), "keystone": "unknown"}
        elif kind == "message" and e.get("role") == "assistant":
            if e.get("delta"):
                st["buffer"] = st.get("buffer", "") + str(e.get("content", ""))
            elif e.get("content"):
                yield from _flush(st)
                yield {"type": "text", "text": str(e["content"])}
        elif kind == "tool_use":
            yield from _flush(st)
            yield {"type": "tool", "id": e.get("tool_id"), "name": str(e.get("tool_name", "")), "input": e.get("parameters") or {}}
        elif kind == "tool_result":
            yield {"type": "tool_result", "id": e.get("tool_id"), "is_error": e.get("status") not in ("success", None),
                   "summary": _short(e.get("output") or e.get("error") or "")}
        elif kind == "result":
            yield from _flush(st)
            failed = e.get("status") not in ("success", None)
            yield {"type": "done", "session_id": st.get("session"), "is_error": failed,
                   "result": str(e.get("error") or e.get("status")) if failed else None}
        elif kind == "error":
            yield {"type": "error", "message": str(e.get("message") or e.get("error") or "Gemini error")}
        else:
            yield from _generic(e, st)


DRIVERS: dict[str, Driver] = {d.id: d for d in (Copilot(), Codex(), Gemini())}


def _flush(st: dict[str, Any]) -> Iterator[dict[str, Any]]:
    if st.get("buffer", "").strip():
        yield {"type": "text", "text": st["buffer"]}
    st["buffer"] = ""


def _tool_name(name: Any) -> str:
    """keystone-list_projects, mcp__keystone__list_projects, keystone/list_projects -> list_projects."""
    return re.sub(r"^(?:mcp__)?keystone(?:__|[-./:])", "", str(name or ""))


def _generic(e: dict[str, Any], st: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Events of a JSON-lines agent whose format is read by shape: session, assistant text (and deltas),
    tool calls and results, the end, errors."""
    kind = str(e.get("type") or e.get("event") or e.get("kind") or "").lower()
    data = e.get("data") if isinstance(e.get("data"), dict) else e
    session = data.get("sessionId") or data.get("session_id") or e.get("sessionId") or e.get("session_id")
    if session and not st.get("session"):
        st["session"] = session
        yield {"type": "start", "session_id": session, "model": data.get("model"), "keystone": "unknown"}
    is_tool = "tool" in kind
    if kind == "error" or (not is_tool and isinstance(e.get("error"), (str, dict)) and e.get("error")):
        err = e.get("error") or data.get("message") or kind
        yield {"type": "error", "message": str(err.get("message") if isinstance(err, dict) else err)}
    elif is_tool and any(w in kind for w in ("start", "call", "request", "use", "begin")):
        yield from _flush(st)
        yield {"type": "tool", "id": data.get("toolCallId") or data.get("tool_call_id") or data.get("id") or data.get("tool_id"),
               "name": _tool_name(data.get("toolName") or data.get("tool_name") or data.get("name") or data.get("tool")),
               "input": data.get("arguments") or data.get("args") or data.get("input") or data.get("parameters") or {}}
    elif is_tool and any(w in kind for w in ("complete", "result", "end", "output", "finish")):
        failed = data.get("success") is False or str(data.get("status", "")).lower() in ("error", "failed", "failure")
        yield {"type": "tool_result", "id": data.get("toolCallId") or data.get("tool_call_id") or data.get("id") or data.get("tool_id"),
               "is_error": failed, "summary": _short(data.get("result") or data.get("output") or data.get("content") or data.get("error") or "")}
    elif any(w in kind for w in ("message", "text", "content", "delta")) and data.get("role", "assistant") == "assistant":
        text = data.get("content") or data.get("text") or data.get("delta") or ""
        if isinstance(text, list):
            text = " ".join(c.get("text", "") for c in text if isinstance(c, dict))
        if "delta" in kind or data.get("delta") is True:
            st["buffer"] = st.get("buffer", "") + str(text)
        elif str(text).strip():
            yield from _flush(st)
            yield {"type": "text", "text": str(text)}
    elif any(w in kind for w in ("result", "complete", "end", "idle", "finish")):
        yield from _flush(st)
        failed = data.get("exitCode") not in (0, None) or str(data.get("status", "")).lower() in ("error", "failed")
        # A failed end says why on stderr (not signed in, a limit): the runner reports it with the sign-in hint.
        yield {"type": "done", "session_id": st.get("session"), "is_error": failed, "result": None,
               "usage": data.get("usage")}


CLAUDE_MODELS = [{"id": "sonnet", "label": "Sonnet", "description": "Claude Code's latest Sonnet: the default here, lighter on the plan"},
                 {"id": "opus", "label": "Opus", "description": "Claude Code's latest Opus: the most capable, uses more of the plan"},
                 {"id": "haiku", "label": "Haiku", "description": "Claude Code's latest Haiku: the fastest"}]
_MODELS: dict[str, list[dict[str, str]]] = {}


def models_of(agent: str, refresh: bool = False) -> dict[str, Any]:
    """The models an agent offers, asked to the agent itself (cached), for the app's Model chooser."""
    if agent == "claude":
        return {"agent": agent, "models": CLAUDE_MODELS, "source": "agent", "default": "sonnet"}
    driver = DRIVERS.get(agent)
    if driver is None:
        raise ValueError(f"unknown agent {agent}")
    if refresh or agent not in _MODELS:
        cmd = driver.command()
        _MODELS[agent] = driver.list_models(cmd, driver.env()) if cmd else []
    listed = _MODELS[agent]
    suggested = [{"id": m, "label": m, "description": ""} for m in driver.models if m]
    return {"agent": agent, "models": listed or suggested, "source": "agent" if listed else "suggested",
            "default": "auto" if agent == "copilot" else ""}


def agents_status() -> list[dict[str, Any]]:
    """The agents the server can run, for the app's selector."""
    claude = {"id": "claude", "label": "Claude", "vendor": "Anthropic", "available": bool(executable()), "version": version(),
              "signin": "claude  (sign in with your Claude account)", "models": ["sonnet", "opus", "haiku"]}
    others = []
    for d in DRIVERS.values():
        cmd = d.command()
        others.append({"id": d.id, "label": d.label, "vendor": d.vendor, "available": bool(cmd),
                       "version": d.version() if cmd else None, "signin": d.signin, "models": d.models})
    return [claude, *others]


def run_other(driver: Driver, workspace: Path, message: str, app_url: str, project: str | None,
              session_id: str | None, lang: str, model: str | None) -> Iterator[dict[str, Any]]:
    cmd = driver.command()
    if not cmd:
        yield {"type": "error", "message": f"{driver.label} is not installed on the server. Then sign in once: {driver.signin}"}
        return
    env = driver.env()
    if problem := driver.preflight(cmd, env):
        yield {"type": "error", "message": problem}
        return
    if model and not _MODEL.fullmatch(model):
        model = None
    if session_id and not re.fullmatch(r"[\w-]{6,80}", session_id):
        session_id = None
    args, stdin = driver.build(cmd, workspace, message, system_prompt(project, lang),
                               json.loads(mcp_config(workspace, app_url)), session_id, model)
    logs = workspace.resolve() / ".agent-logs"
    logs.mkdir(exist_ok=True)
    proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            cwd=str(workspace.resolve()), env=env, text=True, encoding="utf-8", errors="replace", bufsize=1)
    st: dict[str, Any] = {"session": session_id}
    plain: list[str] = []
    started = finished = failed_end = False
    try:
        assert proc.stdin and proc.stdout
        _send(proc, stdin)
        with (logs / f"{driver.id}.jsonl").open("w", encoding="utf-8") as raw:
            for line in proc.stdout:
                raw.write(line)
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    if line.strip():
                        plain.append(line.rstrip())
                    continue
                if not isinstance(event, dict):
                    continue
                for out in driver.parse(event, st):
                    if out["type"] == "done" and out.get("is_error") and not out.get("result"):
                        failed_end = True  # say why once the process has ended (its stderr)
                        continue
                    if out["type"] == "start":
                        st["session"] = out.get("session_id") or st.get("session")
                        if started:
                            continue
                        started = True
                    finished = finished or out["type"] in ("done", "error")
                    yield out
        proc.wait(timeout=30)
        yield from _flush(st)
        if not finished:
            err = (proc.stderr.read() if proc.stderr else "").strip()
            if proc.returncode == 0 and not failed_end:
                if plain:  # an agent that printed text, not JSON lines
                    yield {"type": "text", "text": "\n".join(plain)}
                yield {"type": "done", "session_id": st.get("session"), "is_error": False}
            else:
                said = err + " " + " ".join(plain)
                if driver.id == "gemini" and re.search(r"auth method|GEMINI_API_KEY|oauth|login required", said, re.I):
                    yield {"type": "error", "message": "Gemini is not signed in on this machine. Run `gemini` once in a "
                           "terminal and choose “Login with Google” (ONTOGEN never uses a Gemini API key), then try again."}
                    return
                hint = f" Sign in once, in a terminal: {driver.signin}" if re.search(r"auth|login|sign", said, re.I) else ""
                yield {"type": "error", "message": ((err or "\n".join(plain))[-600:] or f"{driver.label} stopped (exit code {proc.returncode}).") + hint}
    finally:
        if proc.poll() is None:
            proc.kill()
