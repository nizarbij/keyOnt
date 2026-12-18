"""MCP server: any agent (Genie, Copilot, Cortex, Claude, custom) answers from one ontology.

Run: `keystone serve examples/retail_lending.yaml` (stdio), or add it to an MCP client config.
Requires the optional dependency: pip install "keystone-ontology[mcp]". Works with the MCP
Python SDK 2.x (MCPServer) and 1.x (FastMCP).
"""
from __future__ import annotations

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


def _server_class():
    try:
        from mcp.server.mcpserver import MCPServer  # SDK 2.x
        return MCPServer
    except ImportError:
        from mcp.server.fastmcp import FastMCP  # SDK 1.x
        return FastMCP


def build_server(ontology_path: str | Path):
    path = Path(ontology_path)
    loaded = {"mtime": None, "ont": None}

    def current():
        """The ontology as it is now on disk: decisions made in the web app reach agents at once."""
        mtime = path.stat().st_mtime
        if loaded["mtime"] != mtime:
            loaded.update(mtime=mtime, ont=loader.load(path))
        return loaded["ont"]

    catalog_path = path.parent / "catalog.json"
    cat_loaded = {"mtime": None, "cat": None}

    def catalog() -> Catalog | None:
        """The metadata graph next to the ontology (a web app project): platform and accesses."""
        if not catalog_path.exists():
            return None
        mtime = catalog_path.stat().st_mtime
        if cat_loaded["mtime"] != mtime:
            cat_loaded.update(mtime=mtime, cat=Catalog.load(catalog_path))
        return cat_loaded["cat"]

    no_catalog = {"found": False, "answer": f"No catalog.json next to {path.name}: serve a web app project's draft.yaml "
                                            "(keystone-workspace/<project>/draft.yaml) to ask about the platform and accesses."}

    current()  # fail at startup, not on the first question, if the file is invalid
    server = _server_class()(name="keystone", instructions=INSTRUCTIONS)

    @server.tool()
    def answer(question: str) -> dict[str, Any]:
        """Answer a business question from governed definitions: metric, status, SQL, sources.
        Unanswerable questions are logged as knowledge gaps instead of guessed."""
        result = serving.answer(current(), question)
        usage.record(path, result, "mcp")  # shows in the web app's Health view
        if result.status == "gap":
            loader.save(current(), path, header="")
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
        """Run discovery on a project folder (read-only, no AI) and list the file layouts no reader
        recognised: their field names, a few example values and the files sharing them, with the kinds
        and Keystone fields they can be mapped onto. Set include_values false to see field names only."""
        return discovery_agent.inspect(folder, include_values)

    @server.tool()
    def describe_platform(folder: str) -> dict[str, Any]:
        """The platform of a project folder, read by code (read-only): CI/CD pipelines (GitHub Actions,
        Azure DevOps, GitLab, Jenkins, Cloud Build) with their triggers and tools, infrastructure as code
        (Terraform, Bicep, ARM), Kubernetes objects and Helm charts, containers, and data pipelines (Data
        Factory, Synapse, Fabric, Databricks jobs). Each item has a category (cicd, compute, kubernetes,
        network, security, data, observability) and what it depends on, deploys or secures."""
        return discovery_agent.platform(folder)

    @server.tool()
    def map_layout(folder: str, signature: str, kind: str, fields: dict[str, str],
                   note: str | None = None) -> dict[str, Any]:
        """Map one unrecognised layout: kind (inventory, glossary, lineage, access, query_history, ignore)
        and fields {keystone_field: field name in the file}. Keystone applies it to every file with that
        layout, reports what it yields, and saves it to keystone.layouts.yml only if it yields something."""
        return discovery_agent.map_layout(folder, signature, kind, fields, note, by="discovery agent (MCP)")

    @server.tool()
    def report_gap(question: str, reason: str) -> dict[str, Any]:
        """Log a question the ontology could not answer, for the domain owner's queue."""
        gap = serving.report_gap(current(), question, [], reason)
        loader.save(current(), path, header="")
        return gap.model_dump()

    return server


def main(ontology_path: str, transport: str = "stdio") -> None:
    build_server(ontology_path).run(transport=transport)  # type: ignore[arg-type]
