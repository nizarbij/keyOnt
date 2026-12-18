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
