"""The human step: a review queue ordered by impact, certification, conflict resolution.

Statuses: draft, certified, rejected, conflict, deprecated. Generation is automatic;
certification never is. Resolving a conflict keeps the losing definition as a documented
note, so agents can explain why a dashboard shows a different number.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..models import ContextNote, Ontology, Status


@dataclass
class ReviewItem:
    kind: str
    id: str
    status: Status
    confidence: float | None
    impact: int
    reasons: list[str]


def _items(ont: Ontology) -> list[tuple[str, str, Any]]:
    out: list[tuple[str, str, Any]] = [("concept", n, c) for n, c in ont.concepts.items()]
    out += [("metric", n, m) for n, m in ont.metrics.items()]
    out += [("relationship", r.id, r) for r in ont.relationships]
    out += [("constraint", k.id, k) for k in ont.constraints]
    return out


def find(ont: Ontology, item_id: str) -> tuple[str, Any]:
    kind, _, bare = item_id.partition(":") if ":" in item_id else ("", "", item_id)
    matches = [(k, obj) for k, i, obj in _items(ont) if i == bare and (not kind or k == kind)]
    if not matches:
        raise KeyError(f"no item '{item_id}'")
    if len(matches) > 1:
        raise KeyError(f"'{item_id}' is ambiguous; prefix it with its kind, e.g. metric:{bare}")
    return matches[0]


def _impact(ont: Ontology, kind: str, item_id: str) -> int:
    golden = ont.golden_questions
    if kind == "metric":
        return 1 + 3 * sum(q.expect_metric == item_id for q in golden)
    if kind == "concept":
        return (sum(m.base == item_id for m in ont.metrics.values())
                + sum(item_id in (r.from_, r.to) for r in ont.relationships)
                + 3 * sum(item_id in q.expect_concepts for q in golden))
    return 0


def subdomain_of(ont: Ontology, kind: str, obj: Any) -> str | None:
    concept = {"concept": None, "metric": "base", "relationship": "from_", "constraint": "concept"}
    if kind == "concept":
        return obj.subdomain
    ref = getattr(obj, concept[kind], None)
    return ont.concepts[ref].subdomain if ref in ont.concepts else None


def queue(ont: Ontology, subdomain: str | None = None) -> list[ReviewItem]:
    """Open items, conflicts first, then by impact, then lowest confidence first."""
    out = []
    for kind, item_id, obj in _items(ont):
        if obj.status in (Status.certified, Status.rejected, Status.deprecated):
            continue
        if subdomain and subdomain_of(ont, kind, obj) != subdomain:
            continue
        reasons = []
        if obj.status == Status.conflict:
            reasons.append(f"{len(obj.alternatives)} definitions disagree")
        if obj.confidence is not None and obj.confidence < 0.6:
            reasons.append("low confidence")
        if kind == "concept" and not obj.definition:
            reasons.append("no definition")
        if kind == "metric" and obj.language != "sql" and obj.status != Status.conflict:
            reasons.append("not translated to SQL")
        out.append(ReviewItem(kind, item_id, obj.status, obj.confidence, _impact(ont, kind, item_id), reasons))
    return sorted(out, key=lambda i: (i.status != Status.conflict, -i.impact, i.confidence or 0))


def blockers(kind: str, obj: Any) -> list[str]:
    """Why an item cannot be certified yet."""
    if obj.status == Status.conflict:
        return ["resolve the conflict first"]
    out = []
    if kind == "concept" and not obj.definition:
        out.append("add a definition")
    if kind == "metric" and obj.language != "sql":
        out.append(f"translate the {obj.language} expression to SQL")
    return out


def set_status(ont: Ontology, item_id: str, status: Status) -> Any:
    kind, obj = find(ont, item_id)
    if status == Status.certified and (why := blockers(kind, obj)):
        raise ValueError(f"cannot certify {kind} {item_id}: {'; '.join(why)}")
    obj.status = status
    return obj


def certify_above(ont: Ontology, threshold: float) -> list[str]:
    """Bulk-certify drafts at or above a confidence threshold that have no blockers."""
    done = []
    for kind, item_id, obj in _items(ont):
        if obj.status == Status.draft and (obj.confidence or 0) >= threshold and not blockers(kind, obj):
            obj.status = Status.certified
            done.append(f"{kind}:{item_id}")
    return done


def resolve_conflict(ont: Ontology, metric_id: str, pick: int, by: str | None = None,
                     description: str | None = None) -> None:
    """Keep alternative `pick` (0-based) as the certified definition; document the others."""
    metric = ont.metrics[metric_id]
    if metric.status != Status.conflict:
        raise ValueError(f"metric {metric_id} is not in conflict")
    if not 0 <= pick < len(metric.alternatives):
        raise ValueError(f"pick must be between 0 and {len(metric.alternatives) - 1}")
    chosen = metric.alternatives[pick]
    for i, alt in enumerate(metric.alternatives):
        if i != pick:
            ont.notes.append(ContextNote(
                about=f"metric:{metric_id}", source=alt.source, author=by,
                text=f"Not the certified definition: {alt.description or 'alternative'}. Expression: {alt.expr}"))
    metric.expr, metric.language = chosen.expr, chosen.language
    metric.description = description or chosen.description
    metric.alternatives = []
    metric.status = Status.certified if chosen.language == "sql" else Status.draft
    metric.confidence = 1.0
