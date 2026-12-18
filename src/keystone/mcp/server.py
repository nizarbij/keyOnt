"""MCP server: any agent (Genie, Copilot, Cortex, Claude, custom) answers from one ontology.

Run: `keystone serve examples/retail_lending.yaml` (stdio) for one ontology, or
`keystone serve --workspace keystone-workspace` for the web app's projects: the agent then also adds
projects from a Git URL or a folder, runs discovery and asks questions, and every result shows in the app.
Requires the optional dependency: pip install "keystone-ontology[mcp]". Works with the MCP
Python SDK 2.x (MCPServer) and 1.x (FastMCP).
"""
from __future__ import annotations

import os
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .. import discovery_agent, loader, security, serving, usage
from ..catalog import Catalog

INSTRUCTIONS = (
    "Answer business questions only through these tools. Call `answer` first. If it returns "
    "status 'gap', say no governed definition exists; never write SQL against raw tables. "
    "If status is 'draft', tell the user the metric is not certified yet. Always cite the metric and sources. "
    "For questions about the platform (CI/CD, infrastructure, Kubernetes, data services) or about who may access "
    "what, use platform_overview, who_can_access, access_of and security_overview, and cite their evidence "
    "(file:line). They show what the repository declares; access granted by hand in a console is not in it."
)
WORKSPACE_INSTRUCTIONS = (
    " This server works on the web app's projects. Start with list_projects; open_project chooses the project "
    "the other tools answer from. add_git_project or add_folder_project plugs in a new source and runs discovery; "
    "run_discovery runs it again. Give the user the app links each of these returns."
)
APP_URL = os.environ.get("KEYSTONE_APP_URL", "http://127.0.0.1:8765").rstrip("/")


def links(project: str) -> dict[str, str]:
    """Where the web app shows a project (start it with `keystone app` if the page does not open)."""
    base = f"{APP_URL}/?project={project}"
    return {"domain": f"{base}#domain", "architecture": f"{base}#architecture", "sources": f"{base}#sources",
            "review": f"{base}#review"}


def _server_class():
    try:
        from mcp.server.mcpserver import MCPServer  # SDK 2.x
        return MCPServer
    except ImportError:
        from mcp.server.fastmcp import FastMCP  # SDK 1.x
        return FastMCP


def build_server(ontology_path: str | Path | None = None, workspace: str | Path | None = None):
    """One ontology file, or a web app workspace (`workspace`) whose projects the agent can create,
    discover and open. Both read the files as they are on disk, so the app and the agent agree."""
    ws = None
    if workspace is not None:
        from ..app.workspace import Workspace
        ws = Workspace(workspace)
    state: dict[str, Any] = {"path": Path(ontology_path) if ontology_path else None, "project": None}
    if ws is not None and state["path"] is None:
        done = [p for p in ws.projects() if p.get("discovered_at")]
        if done:  # start on the project discovered last
            latest = max(done, key=lambda p: p["discovered_at"])
            state.update(project=latest["name"], path=ws.get(latest["name"]).draft)
    cache: dict[str, tuple[float, Any]] = {}

    def _load(file: Path, load):
        mtime = file.stat().st_mtime
        hit = cache.get(str(file))
        if hit is None or hit[0] != mtime:
            cache[str(file)] = (mtime, load(file))
        return cache[str(file)][1]

    def ontology_file() -> Path:
        if state["path"] is None or not state["path"].exists():
            raise ValueError("No project is open: call list_projects, then open_project, or add_git_project "
                             "to plug in a repository.")
        return state["path"]

    def current():
        """The ontology as it is now on disk: decisions made in the web app reach agents at once."""
        return _load(ontology_file(), loader.load)

    def catalog() -> Catalog | None:
        """The metadata graph next to the ontology (a web app project): platform and accesses."""
        file = ontology_file().parent / "catalog.json"
        return _load(file, Catalog.load) if file.exists() else None

    no_catalog = {"found": False, "answer": "No catalog.json next to the ontology: open a project of the web app "
                                            "(keystone serve --workspace) to ask about the platform and accesses."}

    def folder_of(folder: str) -> str:
        """A project name of the workspace, or a folder: the folder discovery reads."""
        if ws is not None:  # a project name wins: its own folder holds Keystone's files, not the source
            try:
                return str(ws.source_dir(ws.get(folder)))
            except KeyError:
                pass
        return folder

    def project_report(name: str) -> dict[str, Any]:
        p = ws.get(name)
        meta = p.meta()
        return {"project": p.name, "source": meta.get("source"), "discovered_at": meta.get("discovered_at"),
                "counts": meta.get("counts", {}), "discovery_log": meta.get("log", []),
                "findings": (meta.get("findings") or [])[:15],
                "unrecognised_layouts": len(meta.get("unrecognised") or []), "app": links(p.name)}

    if state["path"] is not None:
        current()  # fail at startup, not on the first question, if the file is invalid
    server = _server_class()(name="keystone", instructions=INSTRUCTIONS + (WORKSPACE_INSTRUCTIONS if ws else ""))

    @server.tool()
    def answer(question: str) -> dict[str, Any]:
        """Answer a business question from governed definitions: metric, status, SQL, sources.
        Unanswerable questions are logged as knowledge gaps instead of guessed."""
        result = serving.answer(current(), question)
        usage.record(ontology_file(), result, "mcp")  # shows in the web app's Health view
        if result.status == "gap":
            loader.save(current(), ontology_file(), header="")
        return asdict(result)

    @server.tool()
    def resolve_term(text: str) -> dict[str, Any]:
        """Map a phrase (English or French, synonyms) to metrics, concepts, filter values and dimensions."""
        return asdict(serving.resolve_term(current(), text))

    @server.tool()
    def describe(concept: str) -> dict[str, Any]:
        """Definition, owner, identity, bindings, properties, relationships and metrics of a concept."""
        return serving.describe(current(), concept)

    @server.tool()
    def search_knowledge(text: str, limit: int = 8) -> list[dict[str, Any]]:
        """FAQ answers, definitions, notes and document passages that mention these words, with sources."""
        return serving.search(current(), text, limit)

    @server.tool()
    def traverse(concept: str, max_depth: int = 3) -> list[dict[str, Any]]:
        """Concepts reachable from `concept` through many-to-one relationships, with join keys."""
        return serving.traverse(current(), concept, max_depth)

    @server.tool()
    def get_metric(metric: str, certified_only: bool = True) -> dict[str, Any]:
        """A metric's definition, status, base concept, valid dimensions and owner."""
        return serving.get_metric(current(), metric, certified_only)

    @server.tool()
    def compile_query(metric: str, dimensions: list[str] | None = None,
                      filters: dict[str, str] | None = None) -> dict[str, Any]:
        """SQL against the metric's published Metric View. Ambiguous dimensions are reported, not guessed."""
        sql, ambiguities = serving.compile_query(current(), metric, dimensions, filters)
        return {"sql": sql, "ambiguities": ambiguities}

    # --- the platform and who may access what ----------------------------------------------------

    @server.tool()
    def who_can_access(target: str) -> dict[str, Any]:
        """Who may use a concept, table, schema, catalog or cloud resource, and how: direct grants, grants
        inherited from its schema and catalog, cloud roles, and the masks and row filters that limit what
        each one sees. Every grant cites its file and line."""
        cat = catalog()
        return security.who_can_access(cat, target, current()) if cat else no_catalog

    @server.tool()
    def access_of(principal: str) -> dict[str, Any]:
        """Everything one group, user, service principal or managed identity may do, the tables a schema or
        catalog grant reaches, and the masks or row filters that name it."""
        cat = catalog()
        return security.access_of(cat, principal) if cat else no_catalog

    @server.tool()
    def security_overview() -> dict[str, Any]:
        """Principals and their privileges, privileged grants, personal data and whether it is masked, row
        filters, cluster security modes, and findings for a security review."""
        cat = catalog()
        return security.security_overview(cat) if cat else no_catalog

    @server.tool()
    def platform_overview(category: str | None = None) -> dict[str, Any]:
        """The platform the data runs on: CI/CD pipelines and what they deploy, compute and clusters,
        Kubernetes, network, security, data services, observability. Optionally one category."""
        cat = catalog()
        return security.platform_overview(cat, category) if cat else no_catalog

    # --- discovery agent: teach Keystone the layouts of the company's own files ---------------------

    @server.tool()
    def find_unrecognised_layouts(folder: str, include_values: bool = True) -> dict[str, Any]:
        """`folder`: a project name of the workspace, or a folder. Run discovery on it (read-only, no AI) and list the file layouts no reader
        recognised: their field names, a few example values and the files sharing them, with the kinds
        and Keystone fields they can be mapped onto. Set include_values false to see field names only."""
        return discovery_agent.inspect(folder_of(folder), include_values)

    @server.tool()
    def describe_platform(folder: str) -> dict[str, Any]:
        """The platform of a project (its name in the workspace, or a folder), read by code (read-only): CI/CD pipelines (GitHub Actions,
        Azure DevOps, GitLab, Jenkins, Cloud Build) with their triggers and tools, infrastructure as code
        (Terraform, Bicep, ARM), Kubernetes objects and Helm charts, containers, and data pipelines (Data
        Factory, Synapse, Fabric, Databricks jobs). Each item has a category (cicd, compute, kubernetes,
        network, security, data, observability) and what it depends on, deploys or secures."""
        return discovery_agent.platform(folder_of(folder))

    @server.tool()
    def map_layout(folder: str, signature: str, kind: str, fields: dict[str, str],
                   note: str | None = None) -> dict[str, Any]:
        """Map one unrecognised layout: kind (inventory, glossary, lineage, access, query_history, ignore)
        and fields {keystone_field: field name in the file}. Keystone applies it to every file with that
        layout, reports what it yields, and saves it to keystone.layouts.yml only if it yields something."""
        return discovery_agent.map_layout(folder_of(folder), signature, kind, fields, note, by="discovery agent (MCP)")

    @server.tool()
    def report_gap(question: str, reason: str) -> dict[str, Any]:
        """Log a question the ontology could not answer, for the domain owner's queue."""
        gap = serving.report_gap(current(), question, [], reason)
        loader.save(current(), ontology_file(), header="")
        return gap.model_dump()

    if ws is not None:
        _workspace_tools(server, ws, state, project_report)
    return server


def _workspace_tools(server, ws, state: dict[str, Any], project_report) -> None:
    """The whole journey from the agent: plug in a source, discover, open, rediscover."""

    def opened(name: str) -> None:
        state.update(project=ws.get(name).name, path=ws.get(name).draft)

    @server.tool()
    def list_projects() -> dict[str, Any]:
        """The web app's projects: source, last discovery, counts, and which one is open."""
        return {"open": state["project"],
                "projects": [{**p, "app": links(p["name"])} for p in ws.projects()]}

    @server.tool()
    def open_project(project: str) -> dict[str, Any]:
        """Choose the project the question tools answer from."""
        opened(project)
        return project_report(project)

    @server.tool()
    def add_git_project(url: str, name: str | None = None, branch: str | None = None) -> dict[str, Any]:
        """Plug in a Git repository (https URL; public, or reachable with the machine's Git credentials),
        run discovery and inference, and open the project. Re-run on an existing project to pull it again.
        Returns the discovery log, the counts and the app links."""
        name = name or re.sub(r"\.git$", "", url.rstrip("/").rsplit("/", 1)[-1])
        ws.create(name, git=url, branch=branch, by="discovery agent (MCP)")
        opened(name)
        return project_report(name)

    @server.tool()
    def add_folder_project(path: str, name: str | None = None) -> dict[str, Any]:
        """Plug in a folder on this machine (read in place, never modified), run discovery, open the project."""
        name = name or Path(path).expanduser().resolve().name
        ws.create(name, source=path, by="discovery agent (MCP)")
        opened(name)
        return project_report(name)

    @server.tool()
    def run_discovery(project: str | None = None) -> dict[str, Any]:
        """Run discovery again on a project (after mapping layouts, or when the source changed). Edits, review
        decisions and created items are kept."""
        name = project or state["project"]
        if not name:
            raise ValueError("No project is open: give its name, or call list_projects.")
        ws.discover(name, by="discovery agent (MCP)")
        opened(name)
        return project_report(name)


def main(ontology_path: str | None = None, transport: str = "stdio", workspace: str | None = None) -> None:
    build_server(ontology_path, workspace).run(transport=transport)  # type: ignore[arg-type]
