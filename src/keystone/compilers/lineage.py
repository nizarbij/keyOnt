"""Lineage from the metadata graph: OpenLineage static events, a JSON graph, a Mermaid diagram.

OpenLineage JobEvents (static lineage, no run) can be sent to Marquez, DataHub, Purview or any
OpenLineage consumer. Facet versions are best-effort: check the consumer's supported spec.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from ..catalog import AssetKind, Catalog, EdgeKind, fqn
from . import Output

PRODUCER = "https://github.com/keystone-ontology/keystone"
_SPEC = "https://openlineage.io/spec"
_NODE_KINDS = (AssetKind.table, AssetKind.semantic_model, AssetKind.dashboard)


def _dataset(namespace: str, tid: str) -> dict:
    return {"namespace": namespace, "name": fqn(tid)}


def openlineage(catalog: Catalog, namespace: str) -> list[dict]:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    upstream: dict[str, list[str]] = {}
    for e in catalog.edges_of(EdgeKind.derives_from):
        if e.src.startswith("table:"):
            upstream.setdefault(e.src, []).append(e.dst)
    col_inputs: dict[str, dict[str, list[dict]]] = {}
    for e in catalog.edges_of(EdgeKind.derives_from):
        if e.src.startswith("column:") and e.src in catalog.assets and e.dst in catalog.assets:
            dst, src = catalog.assets[e.src], catalog.assets[e.dst]
            col_inputs.setdefault(dst.parent or "", {}).setdefault(dst.name, []).append(
                {**_dataset(namespace, src.parent or ""), "field": src.name})
    events = []
    for tid, ups in sorted(upstream.items()):
        table = catalog.assets.get(tid)
        if table is None:
            continue
        facets: dict = {"schema": {
            "_producer": PRODUCER, "_schemaURL": f"{_SPEC}/facets/1-1-1/SchemaDatasetFacet.json#/$defs/SchemaDatasetFacet",
            "fields": [{k: v for k, v in {"name": c.name, "type": c.data_type, "description": c.description}.items() if v}
                       for c in catalog.columns_of(tid)]}}
        if table.description:
            facets["documentation"] = {
                "_producer": PRODUCER, "description": table.description,
                "_schemaURL": f"{_SPEC}/facets/1-0-1/DocumentationDatasetFacet.json#/$defs/DocumentationDatasetFacet"}
        if table.owner:
            facets["ownership"] = {
                "_producer": PRODUCER, "owners": [{"name": table.owner, "type": "business"}],
                "_schemaURL": f"{_SPEC}/facets/1-0-1/OwnershipDatasetFacet.json#/$defs/OwnershipDatasetFacet"}
        if tid in col_inputs:
            facets["columnLineage"] = {
                "_producer": PRODUCER, "fields": {k: {"inputFields": v} for k, v in col_inputs[tid].items()},
                "_schemaURL": f"{_SPEC}/facets/1-2-0/ColumnLineageDatasetFacet.json#/$defs/ColumnLineageDatasetFacet"}
        events.append({
            "eventTime": now, "producer": PRODUCER, "schemaURL": f"{_SPEC}/2-0-2/OpenLineage.json#/$defs/JobEvent",
            "job": {"namespace": namespace, "name": table.properties.get("dbt_model", fqn(tid))},
            "inputs": [_dataset(namespace, u) for u in sorted(ups)],
            "outputs": [{**_dataset(namespace, tid), "facets": facets}]})
    return events


def graph(catalog: Catalog) -> dict:
    nodes = [{k: v for k, v in {
        "id": a.id, "kind": a.kind.value, "name": a.name, "layer": a.layer, "owner": a.owner,
        "classification": a.classification or None, "sources": a.sources}.items() if v}
        for a in catalog.assets.values() if a.kind in _NODE_KINDS]
    ids = {n["id"] for n in nodes}
    edges = [{"from": e.dst, "to": e.src, "kind": e.kind.value, "evidence": [str(x) for x in e.evidence]}
             for e in catalog.edges if e.kind in (EdgeKind.derives_from, EdgeKind.uses)
             and e.src in ids and e.dst in ids]
    return {"nodes": nodes, "edges": edges}


def mermaid(catalog: Catalog) -> str:
    g = graph(catalog)
    key = {n["id"]: f"n{i}" for i, n in enumerate(g["nodes"])}
    lines = ["flowchart LR"]
    for layer in ("bronze", "silver", "gold", None):
        members = [n for n in g["nodes"] if n.get("layer") == layer and n["kind"] == "table"]
        if not members:
            continue
        lines.append(f"  subgraph {layer or 'other'}")
        lines += [f'    {key[n["id"]]}["{n["name"]}"]' for n in members]
        lines.append("  end")
    for n in g["nodes"]:
        if n["kind"] != "table":
            lines.append(f'  {key[n["id"]]}(["{n["name"]} ({n["kind"].replace("_", " ")})"])')
    lines += [f'  {key[e["from"]]} --> {key[e["to"]]}' for e in g["edges"]]
    return "\n".join(lines) + "\n"


def compile(catalog: Catalog, namespace: str = "keystone") -> Output:
    return {
        "lineage/openlineage.json": json.dumps(openlineage(catalog, namespace), indent=2) + "\n",
        "lineage/graph.json": json.dumps(graph(catalog), indent=2) + "\n",
        "lineage/lineage.mmd": mermaid(catalog),
    }
