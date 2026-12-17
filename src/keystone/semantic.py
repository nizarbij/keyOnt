"""The semantic layer derived from an ontology: join paths, dimensions, metric view names.

Shared by the compilers (Metric Views, OSI) and by serving (compile_query), so an agent's
query always uses the same names the compiled model publishes.
"""
from __future__ import annotations

from dataclasses import dataclass

from .models import Ontology, PropertyType, Status
from .naming import slug

_DIMENSION_TYPES = {PropertyType.string, PropertyType.enum, PropertyType.date, PropertyType.timestamp,
                    PropertyType.boolean}


@dataclass
class Hop:
    """A join from `parent` (alias) to `concept`, following an n..1 or 1..1 relationship."""
    concept: str
    alias: str
    parent: str
    on_from: str
    on_to: str
    depth: int

    @property
    def path(self) -> str:
        return self.alias if self.parent == "source" else f"{self.parent}.{self.alias}"


@dataclass
class Dimension:
    name: str
    concept: str
    prop: str
    expr: str
    type: PropertyType
    label: str | None = None


def usable(status: Status) -> bool:
    return status in (Status.draft, Status.certified)


def join_tree(ont: Ontology, base: str, max_depth: int = 3) -> list[Hop]:
    """Breadth-first many-to-one joins from the base concept (star and snowflake schemas)."""
    hops: list[Hop] = []
    seen = {base}
    frontier = [(base, "source", 0)]
    while frontier:
        concept, alias, depth = frontier.pop(0)
        if depth >= max_depth:
            continue
        for r in ont.relationships:
            if r.join is None or not usable(r.status) or "." in r.join.from_ or "." in r.join.to:
                continue
            # Follow many-to-one links forward, and one-to-many links backward
            # ("Customer holds Account" 1..n reads as Account -> Customer n..1).
            if r.from_ == concept and r.cardinality in ("n..1", "1..1"):
                target, on_from, on_to = r.to, r.join.from_, r.join.to
            elif r.to == concept and r.cardinality == "1..n":
                target, on_from, on_to = r.from_, r.join.to, r.join.from_
            else:
                continue
            if target in seen:
                continue
            seen.add(target)
            hop = Hop(target, slug(target), alias, on_from, on_to, depth + 1)
            hops.append(hop)
            frontier.append((target, hop.path, depth + 1))
    return hops


def dimensions(ont: Ontology, base: str) -> list[Dimension]:
    """Groupable properties of the base concept and every joined concept.

    Identifiers and PII-classified properties are never exposed as dimensions. A property
    name used by two concepts (`region`) is prefixed with the concept (`branch_region`).
    """
    raw: list[tuple[str, str, str]] = [(base, "", "")]
    raw += [(h.concept, h.path, "") for h in join_tree(ont, base)]
    found: list[tuple[str, str, str, PropertyType, str | None]] = []
    for concept_name, path, _ in raw:
        concept = ont.concepts[concept_name]
        for pname, prop in concept.properties.items():
            if prop.binding or prop.type not in _DIMENSION_TYPES or (prop.classification or "").upper() == "PII":
                continue
            if pname == concept.identity_key or pname.endswith(("_id", "_key")):
                continue
            column = prop.column or pname
            found.append((concept_name, pname, f"{path}.{column}" if path else column, prop.type,
                          (prop.label or {}).get("en")))
    counts: dict[str, int] = {}
    for _, pname, *_ in found:
        counts[pname] = counts.get(pname, 0) + 1
    return [Dimension(pname if counts[pname] == 1 else f"{slug(c)}_{pname}", c, pname, expr, t, label)
            for c, pname, expr, t, label in found]


def metric_view_name(ont: Ontology, base: str, schema: str = "semantic") -> str:
    table = ont.concepts[base].primary_table or f"main.default.{slug(base)}"
    catalog = table.split(".")[0] if table.count(".") == 2 else "main"
    return f"{catalog}.{schema}.{slug(ont.domain)}_{slug(base)}_metrics"
