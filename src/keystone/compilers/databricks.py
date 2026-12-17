"""Databricks: Unity Catalog Metric Views, governance write-back SQL, and Pages as Markdown.

- metric_views/<view>.sql: `CREATE OR REPLACE VIEW ... WITH METRICS LANGUAGE YAML`, one per base
  concept, with snowflake joins along many-to-one relationships.
- governance.sql: table and column comments from certified definitions, and `keystone.*` tags
  (concept, status, classification) so Unity Catalog search and ABAC policies can use them.
- pages/<Concept>.md: one page per concept, ready to import as Unity Catalog Pages.
"""
from __future__ import annotations

from typing import Any

import yaml

from ..models import Metric, Ontology, Status
from ..semantic import dimensions, join_tree, metric_view_name
from . import Output, header, publishable


def _sql_str(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def metric_view(ont: Ontology, base: str, metrics: dict[str, Metric], schema: str = "semantic") -> str:
    concept = ont.concepts[base]
    hops = join_tree(ont, base)
    nodes: dict[str, dict[str, Any]] = {}
    roots: list[dict[str, Any]] = []
    for h in hops:
        target = ont.concepts[h.concept]
        # Every hop is many-to-one, so the join may declare at most one match (lets the engine prune it).
        node = {"name": h.alias, "source": target.primary_table,
                "on": f"{h.parent.split('.')[-1]}.{h.on_from} = {h.alias}.{h.on_to}",
                "rely": {"at_most_one_match": True}}
        nodes[h.path] = node
        if h.parent == "source":
            roots.append(node)
        else:
            nodes[h.parent].setdefault("joins", []).append(node)

    body: dict[str, Any] = {"version": 1.1}
    if concept.definition:
        body["comment"] = concept.definition
    body["source"] = concept.primary_table
    if roots:
        body["joins"] = roots
    body["fields"] = [{"name": d.name, "expr": d.expr, **({"display_name": d.label} if d.label else {})}
                          for d in dimensions(ont, base)]
    body["measures"] = []
    for mid, m in metrics.items():
        measure: dict[str, Any] = {"name": mid, "expr": m.expr}
        if m.label and m.label.get("en"):
            measure["display_name"] = m.label["en"]
        note = m.description or ""
        if m.status != Status.certified:
            note = ("UNCERTIFIED DRAFT: verify before use. " + note).strip()
        if note:
            measure["comment"] = note
        body["measures"].append(measure)

    view = metric_view_name(ont, base, schema)
    text = yaml.safe_dump(body, sort_keys=False, allow_unicode=True, width=110)
    return (header(ont, "Databricks Metric View") +
            f"CREATE OR REPLACE VIEW {view}\nWITH METRICS\nLANGUAGE YAML\nAS $$\n{text}$$;\n")


def governance_sql(ont: Ontology) -> str:
    lines = [header(ont, "Unity Catalog comments and tags")]
    for name, c in ont.concepts.items():
        if not publishable(c.status):
            continue
        for i, b in enumerate(c.bindings):
            table = b.table  # type: ignore[union-attr]
            lines.append(f"-- {name} ({c.status.value})")
            if i == 0 and c.definition and c.status == Status.certified:
                lines.append(f"COMMENT ON TABLE {table} IS {_sql_str(c.definition)};")
            lines.append(f"ALTER TABLE {table} SET TAGS ('keystone.concept' = '{name}', "
                         f"'keystone.status' = '{c.status.value}', 'keystone.domain' = '{ont.domain}');")
            for pname, p in c.properties.items():
                if (p.binding or c.primary_table) != table:
                    continue
                column = p.column or pname
                if p.description and c.status == Status.certified:
                    lines.append(f"COMMENT ON COLUMN {table}.{column} IS {_sql_str(p.description)};")
                if p.classification:
                    lines.append(f"ALTER TABLE {table} ALTER COLUMN {column} "
                                 f"SET TAGS ('keystone.classification' = '{p.classification}');")
        lines.append("")
    return "\n".join(lines)


def page(ont: Ontology, name: str) -> str:
    c = ont.concepts[name]
    label = c.label or {}
    out = [f"# {label.get('en', name)}" + (f" / {label['fr']}" if label.get("fr") else ""), ""]
    status = "Certified" if c.status == Status.certified else "Uncertified draft: verify before use"
    out += [f"*{status}. Owner: {c.owner or ont.owner or 'unassigned'}. Domain: {ont.domain} {ont.version}.*", ""]
    out += [c.definition or "_No definition yet._", ""]
    if c.synonyms:
        out += [f"Also called: {', '.join(c.synonyms)}.", ""]
    out += ["## Where it lives", ""]
    for b in c.bindings:
        grain = f" (one row per {', '.join(b.grain)})" if b.grain else ""  # type: ignore[union-attr]
        out.append(f"- `{b.table}`{grain}")  # type: ignore[union-attr]
    if c.identity_key:
        out += ["", f"Identified by `{c.identity_key}`"
                + (f"; records are matched across systems on {', '.join(c.identity_match)}." if c.identity_match
                   else ".")]
    out += ["", "## Properties", "", "| Property | Type | Description |", "| --- | --- | --- |"]
    for pname, p in c.properties.items():
        kind = p.type.value + (f" ({', '.join(p.values)})" if p.values else "") + (f", {p.unit}" if p.unit else "")
        flag = f" **{p.classification}**" if p.classification else ""
        out.append(f"| {pname} | {kind}{flag} | {p.description or ''} |")
    rels = [r for r in ont.relationships if name in (r.from_, r.to) and publishable(r.status)]
    if rels:
        out += ["", "## Related to", ""] + [f"- {r.from_} {r.verb} {r.to} ({r.cardinality})" for r in rels]
    mets = {k: m for k, m in ont.metrics.items() if m.base == name and publishable(m.status)}
    if mets:
        out += ["", "## Metrics", ""]
        for k, m in mets.items():
            expr = f"`{m.expr}`" if m.language == "sql" else f"defined in {m.language}, not compiled to SQL yet"
            out.append(f"- **{(m.label or {}).get('en', k)}** (`{k}`, {m.status.value}): {expr}")
    notes = [n for n in ont.notes if n.about in (name, f"concept:{name}")
             or n.about in {f"metric:{k}" for k in ont.metrics if ont.metrics[k].base == name}]
    if notes:
        out += ["", "## Notes", ""] + [f"- {n.text}" + (f" (source: {n.source})" if n.source else "") for n in notes]
    if c.evidence:
        out += ["", "## Sources", ""] + [f"- {e}" for e in c.evidence]
    return "\n".join(out) + "\n"


def compile(ont: Ontology, base: str | None = None, schema: str = "semantic") -> Output:
    files: Output = {}
    bases = [base] if base else list(ont.concepts)
    for b in bases:
        if b not in ont.concepts:
            raise KeyError(f"unknown base concept {b}")
        mets = {k: m for k, m in ont.metrics.items() if m.base == b and publishable(m.status) and m.language == "sql"}
        if mets and ont.concepts[b].primary_table:
            view = metric_view_name(ont, b, schema)
            files[f"metric_views/{view.split('.')[-1]}.sql"] = metric_view(ont, b, mets, schema)
    if base is None:
        files["governance.sql"] = governance_sql(ont)
        for name, c in ont.concepts.items():
            if publishable(c.status):
                files[f"pages/{name}.md"] = page(ont, name)
    return files
