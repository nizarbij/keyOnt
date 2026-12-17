"""Typed links between concepts from foreign keys, dbt relationship tests, dbt semantic entities,
Power BI relationships and frequent joins. Agreeing sources merge their evidence and raise
confidence. Bridge tables (bridge_a_x_b) become many-to-many relationships."""
from __future__ import annotations

import re

from ..catalog import Catalog, EdgeKind, fqn, table_id
from ..discovery.config import ProjectConfig
from ..models import Concept, Evidence, Join, Relationship
from ..naming import concept_base, singular, slug, words
from .concepts import generic_key, is_bridge, link_by_name


def _verb(column: str, target: str, config: ProjectConfig) -> str:
    stem = column.lower()
    target_base = "_".join(words(target).lower().split())
    for suffix in ("_id", "_key", "_code", "_fk", "_sk"):
        stem = stem.removesuffix(suffix)
    stem = re.sub(r"^[a-z]{1,2}_(?=\w{4})", "", stem)  # TPC-style table prefixes: c_nationkey -> nationkey
    for suffix in ("key", "id", "code", "_sk"):  # CamelCase sources: ProductKey -> productkey
        base = concept_base(stem[: -len(suffix)].rstrip("_"), config.synonyms) if stem.endswith(suffix) else None
        if base is not None and base.replace("_", "") == target_base.replace("_", ""):
            stem = stem[: -len(suffix)].rstrip("_")
    if concept_base(stem, config.synonyms).replace("_", "") == target_base.replace("_", ""):
        return f"has {words(target).lower()}"
    return f"has {stem.replace('_', ' ')}"


def _bridge_verb(bridge: str, a: str, b: str) -> str:
    """bridge_data_schemas_x_products_inputs between DataSchema and Product -> 'is linked to (inputs)'."""
    name = re.sub(r"^(bridge|brg|xref|link|map)_", "", bridge)
    known = {singular(w) for w in slug(a).split("_") + slug(b).split("_")}
    rest = [w for w in re.split(r"_x_|_", name) if w and singular(w) not in known and w != "x"]
    return "is linked to" + (f" ({' '.join(rest)})" if rest else "")


def build_relationships(catalog: Catalog, concepts: dict[str, Concept], table_concept: dict[str, str],
                        config: ProjectConfig, findings: list[str] | None = None) -> list[Relationship]:
    findings = findings if findings is not None else []

    def side(col_id: str) -> tuple[str, str, str] | None:
        """(concept, table id, column), moved to the concept's primary binding when the column is there
        too, so a test pointing at a staging table and one pointing at the mart are one link."""
        col = catalog.assets.get(col_id)
        if not col or not col.parent or col.parent not in table_concept:
            return None
        concept = table_concept[col.parent]
        primary = concepts[concept].primary_table
        if primary and fqn(col.parent) != primary and catalog.column(table_id(primary), col.name):
            return concept, table_id(primary), col.name
        return concept, col.parent, col.name

    groups: dict[tuple, dict] = {}
    for e in catalog.edges_of(EdgeKind.references):
        a, b = side(e.src), side(e.dst)
        if not (a and b) or a[0] == b[0]:
            continue
        g = groups.setdefault((a, b), {"evidence": [], "queries": 0})
        g["evidence"] += [ev for ev in e.evidence if ev not in g["evidence"]]

    for e in catalog.edges_of(EdgeKind.joins_with):
        a, b = side(e.src), side(e.dst)
        if not (a and b) or a[0] == b[0]:
            continue
        count = e.properties.get("count", 1)
        key = (a, b) if (a, b) in groups else (b, a) if (b, a) in groups else None
        if key is None:
            if count < config.min_join_count:
                continue
            # A new link from queries only: the side joined on its identity key is the "one" side.
            if concepts[b[0]].identity_key == b[2]:
                key = (a, b)
            elif concepts[a[0]].identity_key == a[2]:
                key = (b, a)
            else:
                continue
            groups[key] = {"evidence": [], "queries": 0}
        groups[key]["queries"] += count
        groups[key]["evidence"].append(Evidence(source=e.evidence[0].source if e.evidence else "query history",
                                                detail=f"joined in {count} queries"))

    # Warehouses without foreign keys (Synapse dedicated pools, many lakehouses): a column named
    # exactly like another concept's key is a candidate link, marked as such and kept low-confidence.
    linked = {(a[0], a[2]) for a, _ in groups}
    keys = {c.identity_key: name for name, c in concepts.items() if c.identity_key and not generic_key(c.identity_key)}
    for name, concept in (concepts.items() if link_by_name(catalog, config) else ()):
        primary = concept.primary_table
        if not primary:
            continue
        for col in catalog.columns_of(table_id(primary)):
            if col.name == concept.identity_key or (name, col.name) in linked or not re.search(r"(id|key|code|_sk)$", col.name):
                continue
            # Exact name, or a role prefix: pickupgeographyid -> geographyid (role "pickup").
            key = col.name if col.name in keys else next(
                (k for k in sorted(keys, key=len, reverse=True) if col.name.endswith(k) and len(col.name) > len(k)), None)
            target = keys.get(key) if key else None
            if not target or target == name:
                continue
            role = col.name[: -len(key)].strip("_")
            a = (name, table_id(primary), col.name)
            b = (target, table_id(concepts[target].primary_table), key)
            detail = f"name match: {col.name} is the key of {target}" + (f" (role '{role}')" if role else "")
            groups[(a, b)] = {"evidence": [Evidence(source=fqn(col.id), detail=detail)], "queries": 0,
                              "by_name": True, "role": role}

    out: list[Relationship] = []
    for (a, b), g in groups.items():
        (from_c, from_t, from_col), (to_c, to_t, to_col) = a, b
        try:
            unique = "unique" in catalog.tests_on(f"column:{fqn(from_t)}.{from_col}")
            sources = len({(ev.detail or "").split(" ")[0] for ev in g["evidence"]})
            confidence = 0.45 if g.get("by_name") else {0: 0.4, 1: 0.6, 2: 0.8}.get(sources, 0.9)
            primary_from = concepts[from_c].primary_table == fqn(from_t)
            primary_to = concepts[to_c].primary_table == fqn(to_t)
            if g.get("role"):
                verb = f"has {g['role']} {words(to_c).lower()}"
            elif from_col == concepts[to_c].identity_key:  # the column is the target's own key
                verb = f"has {words(to_c).lower()}"
            else:
                verb = _verb(from_col, to_c, config)
            out.append(Relationship(
                **{"from": from_c}, verb=verb, to=to_c,
                cardinality="1..1" if unique else "n..1",
                join=Join(**{"from": from_col if primary_from else f"{fqn(from_t)}.{from_col}",
                             "to": to_col if primary_to else f"{fqn(to_t)}.{to_col}"}),
                confidence=round(min(confidence + (0.05 if g["queries"] else 0), 0.97), 2),
                evidence=g["evidence"]))
        except Exception as exc:  # one bad item never stops the run
            findings.append(f"relationship {from_c} -> {to_c}: skipped ({type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''})")

    for t in catalog.tables():
        if t.layer == "bronze" or not is_bridge(t, catalog):
            continue
        ends: list[tuple[str, str]] = []
        evidence = [ev for ev in t.evidence[:1]]
        for col in catalog.columns_of(t.id):
            for e in catalog.edges_from(col.id, EdgeKind.references):
                target = catalog.assets.get(e.dst)
                concept = table_concept.get(target.parent) if target and target.parent else None
                if concept and concept not in [c for c, _ in ends]:
                    ends.append((concept, col.name))
                    evidence += [ev for ev in e.evidence if ev not in evidence]
        if len(ends) < 2:
            continue
        (a, col_a), (b, col_b) = ends[:2]
        out.append(Relationship(
            **{"from": a}, verb=_bridge_verb(t.name, a, b), to=b, cardinality="n..n", via=fqn(t.id),
            join=Join(**{"from": f"{fqn(t.id)}.{col_a}", "to": f"{fqn(t.id)}.{col_b}"}),
            confidence=0.8, evidence=evidence))
    return sorted(out, key=lambda r: (r.from_, r.to, r.verb))
