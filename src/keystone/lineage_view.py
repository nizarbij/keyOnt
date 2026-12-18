"""The lineage of one asset, both ways and end to end, for the Lineage view's graph.

Upstream and downstream through derives_from and uses (a BI measure uses a table), then on into the
ontology: a table feeds the concepts bound to it, a concept the metrics defined on it. Columns fold into
their tables unless asked for. Each node has a level: negative upstream, 0 the asset, positive downstream,
so the view draws the flow left to right.
"""
from __future__ import annotations

from collections import deque
from typing import Any

from .catalog import AssetKind, Catalog, EdgeKind, fqn
from .models import Ontology
from .tech import icon_of_source

MAX_NODES = 400
MAX_METRICS = 12  # per concept, so one busy concept does not hide the rest


def graph(cat: Catalog, ont: Ontology, asset: str, depth: int = 8, columns: bool = False) -> dict[str, Any]:
    def node_of(aid: str) -> str:
        a = cat.assets.get(aid)
        if a is not None and a.kind == AssetKind.column and not columns and a.parent:
            return a.parent
        return aid

    # data flows from upstream to downstream: (upstream, downstream) pairs
    flows: set[tuple[str, str]] = set()
    for e in cat.edges:
        if e.kind in (EdgeKind.derives_from, EdgeKind.uses):
            down, up = node_of(e.src), node_of(e.dst)
            if up != down:
                flows.add((up, down))
    bound: dict[str, list[str]] = {}  # table -> concepts
    for name, c in ont.concepts.items():
        for b in c.bindings:
            if tid := cat.resolve_table(b if isinstance(b, str) else b.table):
                flows.add((tid, f"concept:{name}"))
                bound.setdefault(tid, []).append(name)
    per_concept: dict[str, int] = {}
    for key, m in ont.metrics.items():
        if m.base in ont.concepts and per_concept.get(m.base, 0) < MAX_METRICS:
            flows.add((f"concept:{m.base}", f"metric:{key}"))
            per_concept[m.base] = per_concept.get(m.base, 0) + 1

    ups: dict[str, set[str]] = {}
    downs: dict[str, set[str]] = {}
    for up, down in flows:
        ups.setdefault(down, set()).add(up)
        downs.setdefault(up, set()).add(down)

    start = node_of(asset)
    known = start in cat.assets or (start.startswith("concept:") and start[8:] in ont.concepts) or \
        (start.startswith("metric:") and start[7:] in ont.metrics)
    if not known:
        raise KeyError(f"no asset {asset}")
    level = {start: 0}
    for sign, nexts in ((-1, ups), (1, downs)):
        queue = deque([start])
        seen = {start}
        while queue and len(level) < MAX_NODES:
            cur = queue.popleft()
            d = abs(level[cur])
            if d >= depth:
                continue
            for nxt in sorted(nexts.get(cur, ())):
                if nxt in seen:
                    continue
                seen.add(nxt)
                level.setdefault(nxt, sign * (d + 1))
                queue.append(nxt)

    def card(nid: str) -> dict[str, Any]:
        if nid.startswith("concept:"):
            c = ont.concepts[nid[8:]]
            return {"id": nid, "label": (c.label or {}).get("en", nid[8:]), "kind": "concept", "status": c.status.value,
                    "description": c.definition}
        if nid.startswith("metric:"):
            m = ont.metrics[nid[7:]]
            return {"id": nid, "label": (m.label or {}).get("en", nid[7:]), "kind": "metric", "status": m.status.value,
                    "description": m.description}
        a = cat.assets.get(nid)
        if a is None:
            return {"id": nid, "label": nid.split(":", 1)[-1], "kind": nid.split(":", 1)[0]}
        icon = icon_of_source(a.sources, a.id)
        return {"id": nid, "label": a.properties.get("original_name") or a.name, "kind": a.kind.value,
                "layer": a.layer, "fqn": fqn(a.id), "description": a.description, "owner": a.owner,
                "classification": a.classification, **({"icon": icon[0], "service": icon[1]} if icon else {})}

    nodes = [{**card(n), "level": lv} for n, lv in level.items()]
    edges = []
    for up, down in sorted(flows):
        if up in level and down in level and level[up] < level[down]:
            evidence = [str(v) for e in cat.edges_from(down, EdgeKind.derives_from) if node_of(e.dst) == up for v in e.evidence][:3]
            edges.append({"from": up, "to": down, "evidence": evidence})
    return {"asset": start, "nodes": nodes, "edges": edges, "truncated": len(level) >= MAX_NODES}
