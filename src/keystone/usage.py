"""Agent usage: every question answered from an ontology, by any client (web app, MCP for GitHub
Copilot, Claude, Genie...). Kept as JSON Lines next to the ontology file, so the web app shows
questions asked from VS Code too.

Health follows the retrieval / citation idea: a question *retrieves* the concepts it mentions
and *cites* the governed metric it was answered with. Much retrieval with little citation means
the ontology is found but not good enough to answer from.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import Ontology, Status

FILE = "usage.jsonl"


def record(ontology_path: str | Path, answer: Any, client: str) -> None:
    """Append one answered (or refused) question. Never raises: usage must not break answers."""
    try:
        row = asdict(answer) if not isinstance(answer, dict) else dict(answer)
        event = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "client": client,
                 **{k: row.get(k) for k in ("question", "status", "metric", "concepts", "dimensions", "filters")}}
        with (Path(ontology_path).parent / FILE).open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
    except OSError:
        pass


def load(ontology_path: str | Path) -> list[dict[str, Any]]:
    path = Path(ontology_path).parent / FILE
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _subdomain(ont: Ontology, concept: str | None) -> str:
    c = ont.concepts.get(concept or "")
    return (c.subdomain if c else None) or "(none)"


def health(ont: Ontology, events: list[dict[str, Any]]) -> dict[str, Any]:
    answered = [e for e in events if e.get("metric") and e.get("status") in ("certified", "draft")]
    by_sub: dict[str, Counter] = {}
    retrieved, cited = Counter(), Counter()
    for e in events:
        subs = {_subdomain(ont, c) for c in e.get("concepts") or []}
        metric = ont.metrics.get(e.get("metric") or "")
        if metric:
            subs.add(_subdomain(ont, metric.base))
        for s in subs:
            by_sub.setdefault(s, Counter())["retrieved"] += 1
        for c in e.get("concepts") or []:
            retrieved[c] += 1
        if e in answered and metric:
            by_sub.setdefault(_subdomain(ont, metric.base), Counter())["cited"] += 1
            cited[e["metric"]] += 1
    return {
        "questions": len(events), "answered": len(answered),
        "certified_answers": sum(e.get("status") == "certified" for e in events),
        "gaps": sum(e.get("status") == "gap" for e in events),
        "status": dict(Counter(e.get("status") for e in events)),
        "clients": dict(Counter(e.get("client") for e in events)),
        "subdomains": {k: dict(v) for k, v in sorted(by_sub.items(), key=lambda kv: -kv[1]["retrieved"])},
        "top_metrics": cited.most_common(8), "top_concepts": retrieved.most_common(8),
        "recent": list(reversed(events[-25:])),
    }


def insights(ont: Ontology, events: list[dict[str, Any]], unmodelled: list[tuple[str, int]]) -> list[dict[str, Any]]:
    """Recommendations, each with the number of questions it would affect (impact)."""
    asked = Counter(c for e in events for c in e.get("concepts") or [])
    metric_hits = Counter(e.get("metric") for e in events if e.get("metric"))
    out: list[dict[str, Any]] = []
    for name, c in ont.concepts.items():
        if not c.definition and not c.definitions:
            out.append({"type": "write_definition", "item": name, "impact": asked[name]})
        missing_fr_label = bool(c.label and c.label.get("en") and not c.label.get("fr"))
        missing_fr_definition = bool(c.definitions and "fr" not in c.definitions)
        if missing_fr_label or missing_fr_definition:
            out.append({"type": "translate", "item": name, "impact": asked[name]})
        if c.status == Status.draft and asked[name]:
            out.append({"type": "certify", "item": f"concept:{name}", "impact": asked[name]})
    for mid, m in ont.metrics.items():
        if m.status == Status.conflict:
            out.append({"type": "resolve_conflict", "item": mid, "impact": metric_hits[mid]})
        elif m.status == Status.draft and metric_hits[mid]:
            out.append({"type": "certify", "item": f"metric:{mid}", "impact": metric_hits[mid]})
        if m.language != "sql" and m.status != Status.conflict:
            out.append({"type": "translate_metric", "item": mid, "impact": metric_hits[mid]})
    for g in ont.gaps:
        if g.status == "open":
            out.append({"type": "knowledge_gap", "item": g.question, "impact": g.count})
    for table, queries in unmodelled[:15]:
        out.append({"type": "add_asset", "item": table, "impact": 0, "queries": queries})
    order = {"resolve_conflict": 0, "knowledge_gap": 1, "certify": 2, "write_definition": 3,
             "translate_metric": 4, "add_asset": 5, "translate": 6}
    return sorted(out, key=lambda i: (-i["impact"], order[i["type"]]))
