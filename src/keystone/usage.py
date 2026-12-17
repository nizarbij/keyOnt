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
from datetime import datetime, timedelta, timezone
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


# --- coverage over time, as in the ontology manager: did questions need the ontology, did they use it? ---

CITED = ("certified", "draft", "derived")


def recent(events: list[dict[str, Any]], days: int = 30, now: datetime | None = None) -> list[dict[str, Any]]:
    since = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    return [e for e in events if _at(e) and _at(e) >= since]  # type: ignore[operator]


def _at(e: dict[str, Any]) -> datetime | None:
    try:
        at = datetime.fromisoformat(e["at"])
        return at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError):
        return None


def needed(e: dict[str, Any]) -> bool:
    """The question touched the ontology: it named a concept or a metric of it (or was logged as a gap)."""
    return bool(e.get("concepts") or e.get("metric"))


def used(e: dict[str, Any]) -> bool:
    """The answer cited a definition of the ontology: a metric, or a count derived from a concept."""
    return e.get("status") in CITED and bool(e.get("metric") or e.get("status") == "derived")


def daily(events: list[dict[str, Any]], days: int = 30, now: datetime | None = None) -> list[dict[str, Any]]:
    """One row per day: questions asked, those that needed the ontology, those that used it."""
    today = (now or datetime.now(timezone.utc)).date()
    rows = {today - timedelta(days=i): Counter() for i in range(days - 1, -1, -1)}
    for e in events:
        at = _at(e)
        if at and at.date() in rows:
            c = rows[at.date()]
            c["asked"] += 1
            c["needed"] += needed(e)
            c["used"] += used(e)
    return [{"day": d.isoformat(), "asked": c["asked"], "needed": c["needed"], "used": c["used"]}
            for d, c in rows.items()]


def coverage(events: list[dict[str, Any]], days: int = 30, now: datetime | None = None) -> dict[str, Any]:
    window = recent(events, days, now)
    return {"days": days, "asked": len(window), "needed": sum(map(needed, window)), "used": sum(map(used, window)),
            "series": daily(window, days, now)}


def cited_items(ont: Ontology, e: dict[str, Any]) -> list[str]:
    """The ontology items an answer cited: its metric (and the metric's base concept), or the counted concept."""
    if not used(e):
        return []
    if e.get("metric") in ont.metrics:
        return [f"metric:{e['metric']}", f"concept:{ont.metrics[e['metric']].base}"]
    return [f"concept:{c}" for c in (e.get("concepts") or [])[:1] if c in ont.concepts]


def contributors(ont: Ontology, events: list[dict[str, Any]], top: int = 5) -> dict[str, Any]:
    """Owners whose content answered questions, and the most cited items."""
    owners, items = Counter(), Counter()
    for e in events:
        cited = cited_items(ont, e)
        items.update(cited[:1])
        for owner in {_owner(ont, i) for i in cited}:
            if owner:
                owners[owner] += 1
    return {"owners": owners.most_common(top), "items": items.most_common(top)}


def _owner(ont: Ontology, item: str) -> str | None:
    kind, _, name = item.partition(":")
    obj = ont.metrics.get(name) if kind == "metric" else ont.concepts.get(name)
    return (obj.owner if obj else None) or ont.owner
