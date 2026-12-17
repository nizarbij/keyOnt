"""Governance assessment of a discovered project: coverage numbers and ranked findings.

Answers what a data governance office asks first: what do we have, who owns it, is it
documented and tested, where is personal data and does its classification follow the
lineage, and which definitions disagree.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .catalog import Asset, AssetKind, Catalog, EdgeKind, fqn
from .inference.concepts import is_pii
from .models import Ontology, Status

_ORDER = {"high": 0, "medium": 1, "low": 2}


@dataclass
class Finding:
    severity: str
    category: str
    asset: str
    message: str


@dataclass
class Assessment:
    stats: dict[str, str | int] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)

    def add(self, severity: str, category: str, asset: str, message: str) -> None:
        self.findings.append(Finding(severity, category, asset, message))


def _pct(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}% ({part}/{whole})" if whole else "n/a"


def _tagged_pii(col: Asset) -> bool:
    return any("pii" in t.lower() or "class" in t.lower() for t in col.tags)


def _policies(catalog: Catalog) -> str:
    policies = catalog.of_kind(AssetKind.policy)
    secured = sorted({fqn(e.dst).split(".")[-1] for p in policies for e in catalog.edges_from(p.id, EdgeKind.secures)
                      if e.dst.startswith("table:")})
    return f"{len(policies)}" + (f" on {', '.join(secured[:8])}" if secured else "")


def assess(catalog: Catalog, ontology: Ontology | None = None) -> Assessment:
    a = Assessment()
    tables = catalog.of_kind(AssetKind.table)
    gold = [t for t in tables if t.layer == "gold"]
    cols = catalog.of_kind(AssetKind.column)
    gold_cols = [c for t in gold for c in catalog.columns_of(t.id)]
    derived = {e.src for e in catalog.edges_of(EdgeKind.derives_from)}
    pii = [c for c in cols if is_pii(c)]

    by_layer = {layer: sum(t.layer == layer for t in tables) for layer in ("bronze", "silver", "gold")}
    a.stats = {
        "Tables": f"{len(tables)} (bronze {by_layer['bronze']}, silver {by_layer['silver']}, gold {by_layer['gold']})",
        "Columns": len(cols),
        "BI measures": len(catalog.of_kind(AssetKind.measure)),
        "Data tests": len(catalog.of_kind(AssetKind.test)),
        "Dashboards and BI models": len(catalog.of_kind(AssetKind.dashboard)) + len(catalog.of_kind(AssetKind.semantic_model)),
        "Glossary terms": len(catalog.of_kind(AssetKind.term)),
        "Gold columns documented": _pct(sum(bool(c.description) for c in gold_cols), len(gold_cols)),
        "Tables with a business owner": _pct(sum(bool(t.owner) for t in tables), len(tables)),
        "Gold tables with a tested key": _pct(
            sum(any({"unique", "not_null"} <= catalog.tests_on(c.id) or c.properties.get("primary_key")
                    for c in catalog.columns_of(t.id)) for t in gold), len(gold)),
        "Silver and gold tables with lineage": _pct(
            sum(t.id in derived for t in tables if t.layer in ("silver", "gold")),
            sum(t.layer in ("silver", "gold") for t in tables)),
        "Personal data columns": len(pii),
        "Access policies (row-level security, masking)": _policies(catalog),
    }

    for t in tables:
        if not t.owner and t.layer in ("silver", "gold"):
            a.add("medium", "ownership", fqn(t.id), "no business owner (dbt meta.owner, dictionary or exposure)")
        if t.layer in ("silver", "gold") and t.id not in derived:
            a.add("low", "lineage", fqn(t.id), "no upstream lineage found")
        if t.layer == "bronze" and "dbt" in t.sources and not t.properties.get("freshness"):
            a.add("low", "freshness", fqn(t.id), "source has no freshness check")
    for t in gold:
        undocumented = [c.name for c in catalog.columns_of(t.id) if not c.description]
        if undocumented:
            a.add("low", "documentation", fqn(t.id), f"{len(undocumented)} undocumented columns: {', '.join(undocumented)}")

    platforms = {"unity_catalog": "Unity Catalog", "sql_server": "the SQL Server catalog", "snowflake": "Snowflake"}
    for c in pii:
        platform = next((platforms[s] for s in c.sources if s in platforms), None)
        # Classified by the platform itself: a tag (Unity Catalog) or a sensitivity classification.
        if platform and not _tagged_pii(c) and not c.properties.get("catalog_classification"):
            why = ", ".join(c.classification) or "name suggests personal data"
            a.add("high", "classification", fqn(c.id), f"personal data ({why}) but no classification in {platform}")
    pii_ids = {c.id for c in pii}
    for e in catalog.edges_of(EdgeKind.derives_from):
        if e.dst in pii_ids and e.src in catalog.assets and e.src not in pii_ids and e.src.startswith("column:"):
            a.add("high", "classification", fqn(e.src),
                  f"derived from personal data {fqn(e.dst)} but not classified")

    for c in cols:
        texts = {v.strip().rstrip(".").lower() for v in c.descriptions.values()}
        if len(texts) > 1:
            a.add("low", "documentation", fqn(c.id), "descriptions differ across " + ", ".join(c.descriptions))
    for m in catalog.of_kind(AssetKind.measure):
        for u in m.properties.get("unresolved_columns", []):
            a.add("high", "binding health", m.id.split(":", 1)[1], f"uses {u}, which does not exist in the catalog")

    if ontology is not None:
        for mid, met in ontology.metrics.items():
            if met.status == Status.conflict:
                a.add("high", "definitions", f"metric {mid}", f"{len(met.alternatives)} conflicting definitions")
        for name, concept in ontology.concepts.items():
            if not concept.definition:
                a.add("medium", "definitions", f"concept {name}", "no business definition")
    a.findings.sort(key=lambda f: (_ORDER[f.severity], f.category, f.asset))
    return a


def summarized(findings: list[Finding], limit: int = 25) -> list[Finding]:
    """Collapse a category with more than `limit` findings into one line: at that scale the
    problem is systemic (no ownership convention at all), not 600 separate issues."""
    groups: dict[tuple[str, str], list[Finding]] = {}
    for f in findings:
        groups.setdefault((f.severity, f.category), []).append(f)
    out = []
    for (severity, category), items in groups.items():
        if len(items) <= limit:
            out += items
            continue
        examples = ", ".join(f"`{f.asset}`" for f in items[:3])
        out.append(Finding(severity, category, f"{len(items)} assets",
                           f"{items[0].message} (systemic: {len(items)} assets, e.g. {examples})"))
    return sorted(out, key=lambda f: (_ORDER[f.severity], f.category, f.asset))


def to_markdown(a: Assessment, title: str = "Governance assessment", limit: int = 25) -> str:
    out = [f"# {title}", "", "| Measure | Value |", "| --- | --- |"]
    out += [f"| {k} | {v} |" for k, v in a.stats.items()]
    counts = {s: sum(f.severity == s for f in a.findings) for s in _ORDER}
    out += ["", f"## Findings: {counts['high']} high, {counts['medium']} medium, {counts['low']} low", ""]
    out += ["| Severity | Category | Asset | Finding |", "| --- | --- | --- | --- |"]
    out += [f"| {f.severity} | {f.category} | {f.asset if f.asset[0].isdigit() else '`' + f.asset + '`'} "
            f"| {f.message} |" for f in summarized(a.findings, limit)]
    return "\n".join(out) + "\n"
