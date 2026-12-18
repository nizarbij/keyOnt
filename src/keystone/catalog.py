"""The metadata graph: every asset discovery found, and how assets relate.

This is the governance and lineage backbone. The ontology is inferred from it, but the
catalog is also an output on its own (`catalog.json`): owners, tags, classifications,
tests, descriptions per source, table and column lineage, BI usage.

Asset ids are typed and fully qualified:
  table:lending.gold.dim_client
  column:lending.gold.dim_client.segment
  measure:LendingKPIs.Active Clients
  semantic_model:LendingKPIs
  dashboard:lending_kpis
  test:lending.gold.dim_client.client_golden_id.unique
  term:Customer
  platform:k8s/deployment/frontend
"""
from __future__ import annotations

import json
from collections import deque
from enum import Enum
from pathlib import Path
from typing import Any, Iterable

from pydantic import BaseModel, ConfigDict, PrivateAttr

from .models import Evidence
from .naming import LAYER_RANK


class AssetKind(str, Enum):
    table = "table"
    column = "column"
    measure = "measure"
    semantic_model = "semantic_model"
    dashboard = "dashboard"
    test = "test"
    term = "term"
    policy = "policy"
    question = "question"  # a verified business question (Snowflake verified query, saved query)
    document = "document"  # a passage of a business document (Markdown, text, Word): knowledge snippet
    platform = "platform"  # CI/CD pipeline, cloud resource, Kubernetes object, container (properties.category)


class EdgeKind(str, Enum):
    contains = "contains"          # table -> column, semantic_model -> measure
    derives_from = "derives_from"  # lineage, downstream -> upstream (table or column)
    references = "references"      # foreign key, column -> column
    tests = "tests"                # test -> column or table
    uses = "uses"                  # measure / dashboard / semantic_model -> column, table, measure
    joins_with = "joins_with"      # observed in query history, column -> column
    describes = "describes"        # glossary term -> table or column
    secures = "secures"            # access policy (row-level security role, masking, network policy) -> what it protects
    depends_on = "depends_on"      # platform: resource -> resource it references, service -> workload
    deploys = "deploys"            # platform: CI/CD pipeline -> what the files it names define


LINEAGE_EDGES = (EdgeKind.derives_from, EdgeKind.uses)


class Asset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    kind: AssetKind
    name: str
    parent: str | None = None
    description: str | None = None
    descriptions: dict[str, str] = {}
    layer: str | None = None
    sources: list[str] = []
    data_type: str | None = None
    owner: str | None = None
    tags: list[str] = []
    classification: list[str] = []
    properties: dict[str, Any] = {}
    evidence: list[Evidence] = []


class Edge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    src: str
    dst: str
    kind: EdgeKind
    properties: dict[str, Any] = {}
    evidence: list[Evidence] = []


def table_id(fqn: str) -> str:
    return f"table:{fqn.lower()}"


def column_id(table_fqn: str, column: str) -> str:
    return f"column:{table_fqn.lower()}.{column.lower()}"


def fqn(asset_id: str) -> str:
    return asset_id.split(":", 1)[1]


class Catalog(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assets: dict[str, Asset] = {}
    edges: list[Edge] = []
    _index: dict[tuple[str, str, str], Edge] | None = PrivateAttr(None)
    _out: dict[str, list[Edge]] = PrivateAttr(default_factory=dict)
    _in: dict[str, list[Edge]] = PrivateAttr(default_factory=dict)

    # --- building ---------------------------------------------------------------------

    def add(self, asset: Asset, source: str | None = None) -> Asset:
        """Add an asset, or merge it into the existing one with the same id."""
        if source and source not in asset.sources:
            asset.sources.append(source)
        if source and asset.description:
            asset.descriptions.setdefault(source, asset.description)
        cur = self.assets.get(asset.id)
        if cur is None:
            self.assets[asset.id] = asset
            return asset
        cur.description = cur.description or asset.description
        for k, v in asset.descriptions.items():
            cur.descriptions.setdefault(k, v)
        cur.layer = cur.layer or asset.layer
        cur.data_type = cur.data_type or asset.data_type
        cur.owner = cur.owner or asset.owner
        cur.parent = cur.parent or asset.parent
        _union(cur.sources, asset.sources)
        _union(cur.tags, asset.tags)
        _union(cur.classification, asset.classification)
        for k, v in asset.properties.items():
            cur.properties.setdefault(k, v)
        cur.evidence.extend(e for e in asset.evidence if e not in cur.evidence)
        return cur

    def add_table(self, table_fqn: str, source: str, **fields: Any) -> Asset:
        return self.add(Asset(id=table_id(table_fqn), kind=AssetKind.table,
                              name=table_fqn.split(".")[-1], **fields), source)

    def add_column(self, table_fqn: str, column: str, source: str, **fields: Any) -> Asset:
        tid = table_id(table_fqn)
        col = self.add(Asset(id=column_id(table_fqn, column), kind=AssetKind.column, name=column.lower(),
                             parent=tid, **fields), source)
        self.link(tid, col.id, EdgeKind.contains)
        return col

    def link(self, src: str, dst: str, kind: EdgeKind, evidence: Evidence | None = None,
             **properties: Any) -> Edge:
        """Add an edge, or merge evidence into an existing identical edge. `count` adds up."""
        self._ensure_index()
        e = self._index.get((src, dst, kind.value))  # type: ignore[union-attr]
        if e is not None:
            if evidence and evidence not in e.evidence:
                e.evidence.append(evidence)
            for k, v in properties.items():
                if k == "count":
                    e.properties["count"] = e.properties.get("count", 0) + v
                else:
                    e.properties.setdefault(k, v)
            return e
        edge = Edge(src=src, dst=dst, kind=kind, properties=properties,
                    evidence=[evidence] if evidence else [])
        self.edges.append(edge)
        self._register(edge)
        return edge

    def _register(self, e: Edge) -> None:
        self._index[(e.src, e.dst, e.kind.value)] = e  # type: ignore[index]
        self._out.setdefault(e.src, []).append(e)
        self._in.setdefault(e.dst, []).append(e)

    def _ensure_index(self) -> None:
        if self._index is None:
            self._index, self._out, self._in = {}, {}, {}
            for e in self.edges:
                self._register(e)

    # --- lookup -------------------------------------------------------------------------

    def of_kind(self, kind: AssetKind) -> list[Asset]:
        return [a for a in self.assets.values() if a.kind == kind]

    def tables(self) -> list[Asset]:
        return sorted(self.of_kind(AssetKind.table), key=lambda a: (LAYER_RANK.get(a.layer, 3), a.id))

    def edges_from(self, src: str, kind: EdgeKind | None = None) -> list[Edge]:
        self._ensure_index()
        return [e for e in self._out.get(src, []) if kind is None or e.kind == kind]

    def edges_to(self, dst: str, kind: EdgeKind | None = None) -> list[Edge]:
        self._ensure_index()
        return [e for e in self._in.get(dst, []) if kind is None or e.kind == kind]

    def columns_of(self, tid: str) -> list[Asset]:
        return [self.assets[e.dst] for e in self.edges_from(tid, EdgeKind.contains) if e.dst in self.assets]

    def column(self, tid: str, name: str) -> Asset | None:
        return self.assets.get(f"column:{fqn(tid)}.{name.lower()}")

    def tests_on(self, asset_id: str) -> set[str]:
        """Test names attached to a column or table: {'unique', 'not_null', ...}."""
        return {self.assets[e.src].properties.get("test_name", "") for e in self.edges_to(asset_id, EdgeKind.tests)
                if e.src in self.assets}

    def edges_of(self, kind: EdgeKind) -> list[Edge]:
        return [e for e in self.edges if e.kind == kind]

    def resolve_table(self, name: str) -> str | None:
        """Resolve 'dim_client', 'gold.dim_client' or a full name to a table id.

        Ambiguous short names resolve to the gold-most table; unknown names return None.
        """
        name = name.strip().strip("`\"[]").lower()
        exact = table_id(name)
        if exact in self.assets:
            return exact
        matches = [a for a in self.of_kind(AssetKind.table) if fqn(a.id).endswith("." + name)]
        if not matches:
            return None
        matches.sort(key=lambda a: (LAYER_RANK.get(a.layer, 3), a.id))
        return matches[0].id

    # --- lineage ------------------------------------------------------------------------

    def upstream(self, asset_id: str, depth: int = 50) -> list[tuple[int, str]]:
        """Everything the asset is derived from or uses, nearest first."""
        return self._walk(asset_id, depth, forward=True)

    def downstream(self, asset_id: str, depth: int = 50) -> list[tuple[int, str]]:
        """Everything derived from or using the asset (impact analysis), nearest first."""
        return self._walk(asset_id, depth, forward=False)

    def _walk(self, start: str, depth: int, forward: bool) -> list[tuple[int, str]]:
        adj: dict[str, list[str]] = {}
        for e in self.edges:
            if e.kind in LINEAGE_EDGES:
                a, b = (e.src, e.dst) if forward else (e.dst, e.src)
                adj.setdefault(a, []).append(b)
        # A table's lineage includes its columns' lineage, and vice versa for impact.
        starts = [start]
        if start.startswith("table:"):
            starts += [c.id for c in self.columns_of(start)]
        seen = set(starts)
        out: list[tuple[int, str]] = []
        queue = deque((s, 0) for s in starts)
        while queue:
            node, d = queue.popleft()
            if d >= depth:
                continue
            parent = self.assets[node].parent if node in self.assets else None
            if parent and parent not in seen and not forward:
                # A column's consumers include its table's consumers; walk through, do not list.
                seen.add(parent)
                queue.append((parent, d))
            for nxt in adj.get(node, []):
                if nxt not in seen:
                    seen.add(nxt)
                    out.append((d + 1, nxt))
                    queue.append((nxt, d + 1))
        return out

    # --- persistence --------------------------------------------------------------------

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.model_dump_json(indent=2, exclude_defaults=True), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> Catalog:
        return cls.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))


def _union(target: list, items: Iterable) -> None:
    for i in items:
        if i not in target:
            target.append(i)
