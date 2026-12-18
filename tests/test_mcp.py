import asyncio
import json
import shutil

import pytest

from .conftest import REFERENCE

pytest.importorskip("mcp")


def _text(result):
    return json.loads(result.content[0].text) if result.content else result.structuredContent


def test_mcp_tools(tmp_path):
    from keystone.mcp.server import build_server
    path = tmp_path / "o.yaml"
    shutil.copy(REFERENCE, path)
    server = build_server(path)

    async def run():
        names = {t.name for t in await server.list_tools()}
        assert {"answer", "resolve_term", "describe", "traverse", "get_metric", "compile_query",
                "report_gap", "describe_platform", "who_can_access", "access_of", "security_overview",
                "platform_overview"} <= names
        a = await server.call_tool("answer", {"question": "What is the 30+ day delinquency rate on mortgages?"})
        return a, await server.call_tool("answer", {"question": "What is the churn rate?"})

    ok, gap = asyncio.run(run())
    ok, gap = _text(ok), _text(gap)
    assert ok["metric"] == "delinquency_rate_30" and ok["status"] == "certified"
    assert gap["status"] == "gap"
    assert "churn" in path.read_text(encoding="utf-8")


def test_mcp_workspace_journey(tmp_path):
    """The agent runs the whole journey on the web app's workspace: plug in, discover, open, ask."""
    from keystone.app.workspace import Workspace
    from keystone.mcp.server import build_server

    from .conftest import SAMPLE
    server = build_server(workspace=tmp_path / "ws")

    async def run():
        names = {t.name for t in await server.list_tools()}
        assert {"list_projects", "open_project", "add_git_project", "add_folder_project", "run_discovery"} <= names
        empty = _text(await server.call_tool("list_projects", {}))
        added = _text(await server.call_tool("add_folder_project", {"path": str(SAMPLE), "name": "Retail Lending"}))
        described = _text(await server.call_tool("describe", {"concept": "Customer"}))
        layouts = _text(await server.call_tool("find_unrecognised_layouts", {"folder": "retail-lending"}))
        again = _text(await server.call_tool("run_discovery", {}))
        return empty, added, described, layouts, again

    empty, added, described, layouts, again = asyncio.run(run())
    assert empty == {"open": None, "projects": []}
    assert added["project"] == "retail-lending" and added["counts"]["concepts"] == 5
    assert added["app"]["architecture"].endswith("/?project=retail-lending#architecture")
    assert described["concept"] == "Customer" or "Customer" in json.dumps(described)
    assert layouts["folder"] == str(SAMPLE.resolve())  # a project name stands for its source folder
    assert again["discovered_at"] and Workspace(tmp_path / "ws").get("retail-lending").meta()["audit"][-1]["by"] == "discovery agent (MCP)"


def test_a_project_name_wins_over_a_folder_of_that_name(tmp_path, monkeypatch):
    """The in-app agent runs inside the workspace, where a project's own folder (Keystone's files) has the
    project's name: discovery tools must read the project's source, not that folder."""
    from keystone.app.workspace import Workspace
    from keystone.mcp.server import build_server

    from .conftest import SAMPLE
    Workspace(tmp_path / "ws").create("Retail Lending", source=str(SAMPLE))
    monkeypatch.chdir(tmp_path / "ws")  # "retail-lending" is now also a folder here
    server = build_server(workspace=tmp_path / "ws")
    out = _text(asyncio.run(server.call_tool("find_unrecognised_layouts", {"folder": "retail-lending"})))
    assert out["folder"] == str(SAMPLE.resolve())
