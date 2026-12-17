"""Metrics from DAX measures (and dictionary definitions). Ids are normalised so
'Active Clients' and 'Active Customers' meet as `active_customers`; different expressions
under one id become a `conflict` for the domain owner, never a silent pick."""
from __future__ import annotations

import re
from collections import defaultdict

from ..catalog import Asset, AssetKind, Catalog
from ..discovery.config import ProjectConfig
from ..discovery.powerbi import dax_references, unquote
from ..models import Concept, Evidence, Metric, MetricAlternative, Status
from ..naming import metric_id, singular
from .concepts import concept_of_table
from .dax_to_sql import Translation, UnsupportedDax, translate


_ITERATED = re.compile(r"\b(?:SUMX|AVERAGEX|COUNTX|COUNTAX|MINX|MAXX|PRODUCTX|CONCATENATEX|COUNTROWS|FILTER)"
                       r"\s*\(\s*('[^']+'|[A-Za-z_][\w]*)\s*[,)]", re.I)


def _norm_expr(expr: str) -> str:
    return re.sub(r"\s+", " ", expr).strip().lower()


def _norm_id(mid: str) -> str:
    return "_".join(singular(p) for p in mid.split("_"))


def build_metrics(catalog: Catalog, concepts: dict[str, Concept], table_concept: dict[str, str],
                  config: ProjectConfig) -> tuple[dict[str, Metric], list[str]]:
    findings: list[str] = []
    measures = catalog.of_kind(AssetKind.measure)
    by_name = {(m.properties.get("model"), m.name): m for m in measures}
    cache: dict[str, Translation | None] = {}

    def translation(m: Asset) -> Translation | None:
        if m.id not in cache:
            def lookup(name: str) -> str | None:
                ref = by_name.get((m.properties.get("model"), name))
                return ref.properties.get("expression") if ref else None
            try:
                cache[m.id] = translate(m.properties["expression"], measures=lookup)
            except UnsupportedDax as exc:
                cache[m.id] = None
                findings.append(f"measure [{m.name}]: kept in DAX ({exc})")
        return cache[m.id]

    def tables_of(m: Asset, seen: set[str]) -> list[str]:
        """Where a DAX measure lives: its translated base, its home table when that is a concept,
        the table it iterates, the measures it builds on (CALCULATE([Revenue], <date filter>)), then
        the tables of its columns (a dedicated 'Measures' table holds no data)."""
        if m.id in seen:
            return []
        seen.add(m.id)
        expr = m.properties.get("expression", "")
        tr = translation(m)
        cols, refs = dax_references(expr)
        home = m.properties.get("table")
        found = [tr.base] if tr and tr.base else []
        if home and concept_of_table(catalog, table_concept, home):
            found.append(home)
        found += [unquote(t) for t in _ITERATED.findall(expr)]
        for r in refs:
            if ref := by_name.get((m.properties.get("model"), r)):
                found += tables_of(ref, seen)
        return found + [t for t, _ in cols] + ([home] if home else [])

    candidates: dict[str, list[dict]] = defaultdict(list)
    presentation = 0
    for m in sorted(measures, key=lambda a: a.id):
        expr = m.properties.get("expression", "")
        lang = m.properties.get("language", "dax")
        if m.properties.get("purpose") == "presentation":
            presentation += 1
            continue
        if lang == "dax":
            tr = translation(m)
            sql = tr.sql if tr else None
            tables = tables_of(m, set())
            base_table = next((t for t in tables if concept_of_table(catalog, table_concept, t)),
                              tables[0] if tables else None)
        else:  # dbt semantic layer: already SQL over its model's table, or metricflow
            sql = expr if lang == "sql" else None
            base_table = m.properties.get("table")
            if lang != "sql":
                findings.append(f"metric {m.name}: kept as {lang} ({m.properties.get('untranslated_reason')})")
        base = concept_of_table(catalog, table_concept, base_table) if base_table else None
        if base is None:
            findings.append(f"measure [{m.name}]: table {base_table} is not bound to any concept; skipped")
            continue
        unresolved = m.properties.get("unresolved_columns") or []
        for u in unresolved:
            findings.append(f"binding health: measure [{m.name}] uses {u}, which is not in the catalog")
        candidates[metric_id(m.name, config.synonyms)].append(
            {"asset": m, "expr": sql or expr, "language": "sql" if sql else ("dax" if lang == "dax" else lang),
             "base": base, "unresolved": unresolved})

    if presentation:
        findings.append(f"{presentation} presentation measures (formatting, colours, SVG, titles) "
                        "catalogued for lineage, not treated as metrics")
    terms = {_norm_id(metric_id(t.name, config.synonyms)): t for t in catalog.of_kind(AssetKind.term)
             if t.properties.get("kind") == "metric"}

    metrics: dict[str, Metric] = {}
    for mid, cands in sorted(candidates.items()):
        first = cands[0]
        m0: Asset = first["asset"]
        term = terms.get(_norm_id(mid))
        label = {"en": term.properties.get("label_en", m0.name) if term
                 else m0.properties.get("label") or m0.name}
        if term and term.properties.get("label_fr"):
            label["fr"] = term.properties["label_fr"]
        evidence = [ev for c in cands for ev in c["asset"].evidence]
        if term:
            evidence += term.evidence
        distinct: dict[str, dict] = {}
        for c in cands:
            distinct.setdefault(_norm_expr(c["expr"]), c)

        if len(distinct) == 1:
            confidence = (0.75 if first["language"] == "sql" else 0.45) + (0.1 if term else 0.0)
            confidence += 0.05 if m0.properties.get("model") == "dbt" else 0.0
            confidence -= 0.25 * len(first["unresolved"])
            metrics[mid] = Metric(
                label=label, description=(term.description if term else None) or m0.description,
                base=first["base"], expr=first["expr"], language=first["language"],
                format=m0.properties.get("format_string"), owner=term.owner if term else None,
                synonyms=sorted(({c["asset"].name for c in cands}
                                 | {s for c in cands for s in c["asset"].properties.get("synonyms") or []}
                                 | set(term.properties.get("synonyms", []) if term else []))
                                - {label["en"]}),
                confidence=round(max(confidence, 0.1), 2), evidence=evidence)
        else:
            alternatives = []
            for c in distinct.values():
                a: Asset = c["asset"]
                kind = a.properties.get("source_kind")
                note = (f"dbt metric {a.name}" if a.properties.get("model") == "dbt"
                        else f"metric view {a.properties.get('model')} measure {a.name}" if kind == "metric view"
                        else f"Power BI measure [{a.name}] in {a.properties.get('model')}")
                if c["unresolved"]:
                    note += f"; uses {', '.join(c['unresolved'])}, not found in the catalog"
                alternatives.append(MetricAlternative(expr=c["expr"], language=c["language"], description=note,
                                                      source=str(a.evidence[0]) if a.evidence else None,
                                                      evidence=a.evidence))
            # In a conflict the dictionary text is one more competing definition, not the answer.
            metrics[mid] = Metric(
                label=label, description=f"Data dictionary definition: {term.description}" if term else None,
                base=first["base"],
                status=Status.conflict, alternatives=alternatives, owner=term.owner if term else None,
                synonyms=sorted({c["asset"].name for c in cands} - {label["en"]}),
                confidence=0.3, evidence=evidence)
            findings.append(f"conflict: '{mid}' has {len(alternatives)} different definitions "
                            f"({', '.join('[' + c['asset'].name + ']' for c in distinct.values())})")
    return metrics, findings


