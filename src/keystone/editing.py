"""Edit any part of an ontology: one item at a time, or the whole file.

Items are addressed by section and id: ("concepts", "Customer"), ("relationships", "Customer holds Account"),
("constraints", "Loan.unique.loan_id"), ("golden_questions", "<the question>"), ("header", "").
Every edit is validated as a whole ontology, references included, so the draft on disk always loads.

People's edits are remembered (`diff`), so rediscovery keeps them instead of overwriting (`carry_over`).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

import yaml
from pydantic import ValidationError

from . import loader
from .models import Ontology

MAPS = ("concepts", "metrics", "rules", "actions", "events")
LISTS: dict[str, Callable[[dict[str, Any]], str]] = {
    "relationships": lambda r: f"{r['from']} {r['verb']} {r['to']}",
    "constraints": lambda k: f"{k['concept']}.{k['kind']}" + (f".{k['target']}" if k.get("target") else ""),
    "golden_questions": lambda q: q["ask"],
    "notes": lambda n: f"{n['about']}: {n['text'][:80]}",
    "gaps": lambda g: g["question"],
    "faq": lambda f: f["question"].get("en") or next(iter(f["question"].values())),
}
HEADER = ("domain", "version", "owner", "description", "stewards")
SECTIONS = ("header", *MAPS, *LISTS)
# Always kept on rediscovery. Notes are not: those from documents are refreshed, and notes people
# wrote are kept because every save records them as edited.
_KEPT = ("gaps", "golden_questions", "faq")
_REVIEW_STATE = ("status", "confidence", "evidence")


@dataclass
class Edit:
    ontology: Ontology
    key: str
    recertify: bool = False


def _raw(ont: Ontology) -> dict[str, Any]:
    return ont.model_dump(mode="json", by_alias=True, exclude_none=True)


def _validate(raw: dict[str, Any]) -> Ontology:
    try:
        return Ontology.model_validate(raw)
    except ValidationError as exc:
        raise ValueError(explain(exc)) from None


def explain(exc: ValidationError) -> str:
    """One line a reviewer can act on, instead of Pydantic's multi-line report."""
    parts = []
    for e in exc.errors()[:5]:
        where = ".".join(str(x) for x in e["loc"])
        msg = e["msg"].removeprefix("Value error, ").replace("\n", " ")
        parts.append(f"{where}: {msg}" if where else msg)
    return "; ".join(parts)


def _section(section: str) -> None:
    if section not in SECTIONS:
        raise ValueError(f"unknown section '{section}'; one of {', '.join(SECTIONS)}")


def _keyed(section: str, rows: list[dict[str, Any]]) -> list[str]:
    """Ids of a list section; repeats get ' #2', ' #3' so every item can be addressed."""
    seen: dict[str, int] = {}
    out = []
    for row in rows:
        k = LISTS[section](row)
        seen[k] = seen.get(k, 0) + 1
        out.append(k if seen[k] == 1 else f"{k} #{seen[k]}")
    return out


def items(ont: Ontology | dict[str, Any]) -> dict[str, Any]:
    """Every editable item as {"section/id": data}."""
    raw = _raw(ont) if isinstance(ont, Ontology) else ont
    out: dict[str, Any] = {"header/": {k: raw[k] for k in HEADER if k in raw}}
    for s in MAPS:
        out.update({f"{s}/{k}": v for k, v in raw.get(s, {}).items()})
    for s in LISTS:
        rows = raw.get(s, [])
        out.update({f"{s}/{k}": v for k, v in zip(_keyed(s, rows), rows)})
    return out


def listing(ont: Ontology, section: str) -> list[dict[str, Any]]:
    _section(section)
    out = []
    for key, data in items(ont).items():
        s, _, item_id = key.partition("/")
        if s != section:
            continue
        label = data.get("label") if isinstance(data, dict) else None
        status = data.get("status") if isinstance(data, dict) else None
        out.append({"id": item_id, "label": label, "status": status})
    return out


def get(ont: Ontology, section: str, item_id: str = "") -> Any:
    _section(section)
    key = f"{section}/{item_id}"
    found = items(ont)
    if key not in found:
        raise KeyError(f"no {section} item '{item_id}'")
    return found[key]


def to_yaml(data: Any) -> str:
    if isinstance(data, dict):
        data = loader._governed_last(dict(data)) if "status" in data else data
    return yaml.dump(data, Dumper=loader._Dumper, sort_keys=False, allow_unicode=True, width=110)


def parse_yaml(text: str) -> Any:
    try:
        return yaml.load(text, Loader=loader._Loader)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark else ""
        raise ValueError(f"not valid YAML{where}: {getattr(exc, 'problem', None) or exc}") from None


def _index(raw: dict[str, Any], section: str, item_id: str) -> int:
    ids = _keyed(section, raw.get(section, []))
    if item_id not in ids:
        raise KeyError(f"no {section} item '{item_id}'")
    return ids.index(item_id)


def _meaning(data: Any) -> Any:
    data = _prune(data)
    return {k: v for k, v in data.items() if k not in _REVIEW_STATE} if isinstance(data, dict) else data


def put(ont: Ontology, section: str, item_id: str | None, data: Any, new_id: str | None = None,
        by: str | None = None) -> Edit:
    """Create (item_id None), replace or rename one item; the result is validated as a whole ontology.

    A certified item whose meaning changes goes back to draft: it has to be certified again.
    """
    _section(section)
    raw = _raw(ont)
    data = _prune(data)
    if section == "header":
        if not isinstance(data, dict) or set(data) - set(HEADER):
            raise ValueError(f"the header takes: {', '.join(HEADER)}")
        for k in HEADER:
            raw.pop(k, None)
        raw.update(data)
        return Edit(_validate(raw), "header/")
    if section == "events":
        if not isinstance(data, list):
            raise ValueError("events are a list of event names, e.g. [opened, closed]")
    elif not isinstance(data, dict):
        raise ValueError(f"a {section} item is a mapping of fields")
    else:
        data = dict(data)
    old = None if item_id is None else get(ont, section, item_id)
    recertify = False
    if isinstance(old, dict) and old.get("status") == "certified" and data.get("status", "certified") == "certified" \
            and _meaning(old) != _meaning(data):
        data["status"] = "draft"
        recertify = True
    if old is None and isinstance(data, dict) and section not in ("notes", "gaps", "golden_questions", "faq") \
            and not data.get("evidence"):
        data["evidence"] = [{"source": "manual", "detail": f"created by {by or 'anonymous'}"}]

    if section in MAPS:
        target = (new_id if new_id is not None else item_id or "").strip()
        if not target:
            raise ValueError(f"give the {section[:-1]} a name")
        current = raw.setdefault(section, {})
        if target != item_id and target in current:
            raise ValueError(f"{section} '{target}' already exists")
        if item_id is None:
            current[target] = data
        else:
            raw[section] = {(target if k == item_id else k): (data if k == item_id else v) for k, v in current.items()}
            if target != item_id:
                _rename(raw, section, item_id, target)
        return Edit(_validate(raw), f"{section}/{target}", recertify)

    rows = raw.setdefault(section, [])
    if item_id is None:
        at = len(rows)
        rows.append(data)
    else:
        at = _index(raw, section, item_id)
        rows[at] = data
    result = _validate(raw)
    return Edit(result, f"{section}/{_keyed(section, _raw(result)[section])[at]}", recertify)


def _prune(data: Any) -> Any:
    """Drop fields left blank (a template's `owner: `), so they take their defaults."""
    if isinstance(data, dict):
        out = {k: _prune(v) for k, v in data.items()}
        return {k: v for k, v in out.items() if v is not None and v != "" and v != {}}
    if isinstance(data, list):
        return [_prune(v) for v in data if v is not None and v != ""]
    return data


def _rename(raw: dict[str, Any], section: str, old: str, new: str) -> None:
    """Follow a rename everywhere the name is referenced."""
    if section == "concepts":
        for c in raw.get("concepts", {}).values():
            if c.get("parent") == old:
                c["parent"] = new
        for r in raw.get("relationships", []):
            r["from"] = new if r["from"] == old else r["from"]
            r["to"] = new if r["to"] == old else r["to"]
        for group, field in (("metrics", "base"), ("rules", "applies_to"), ("actions", "on")):
            for x in raw.get(group, {}).values():
                if x.get(field) == old:
                    x[field] = new
        for k in raw.get("constraints", []):
            if k["concept"] == old:
                k["concept"] = new
        if old in raw.get("events", {}):
            raw["events"] = {(new if k == old else k): v for k, v in raw["events"].items()}
        for q in raw.get("golden_questions", []):
            q["expect_concepts"] = [new if c == old else c for c in q.get("expect_concepts", [])]
        for g in raw.get("gaps", []):
            g["found_concepts"] = [new if c == old else c for c in g.get("found_concepts", [])]
        kind = "concept"
    elif section == "metrics":
        for q in raw.get("golden_questions", []):
            if q.get("expect_metric") == old:
                q["expect_metric"] = new
        kind = "metric"
    else:
        return
    for n in raw.get("notes", []):
        if n.get("about") == f"{kind}:{old}":
            n["about"] = f"{kind}:{new}"
    for f in raw.get("faq", []):
        f["about"] = [f"{kind}:{new}" if a == f"{kind}:{old}" else a for a in f.get("about", [])]


_CONCEPT_REFS = {"concepts": ("parent",), "relationships": ("from", "to"), "metrics": ("base",),
                 "constraints": ("concept",), "rules": ("applies_to",), "actions": ("on",)}


def _concept_refs(raw: dict[str, Any]) -> list[tuple[str, str]]:
    """(item key, concept it points at) for every reference to a concept."""
    out = []
    for key, data in items(raw).items():
        fields = _CONCEPT_REFS.get(key.partition("/")[0], ())
        out += [(key, data[f]) for f in fields if isinstance(data, dict) and data.get(f)]
    out += [(f"events/{c}", c) for c in raw.get("events", {})]
    return out


def dependents(ont: Ontology, section: str, item_id: str) -> list[str]:
    """Items that would break if this one were deleted, as "section/id"."""
    raw = _raw(ont)
    out: list[str] = []
    if section == "concepts":
        out = [k for k, c in _concept_refs(raw) if c == item_id and k != f"concepts/{item_id}"]
    elif section == "metrics":
        out = [f"golden_questions/{q['ask']}" for q in raw.get("golden_questions", []) if q.get("expect_metric") == item_id]
    return out


def delete(ont: Ontology, section: str, item_id: str, cascade: bool = False) -> tuple[Ontology, list[str]]:
    """Remove one item. Refuses when others depend on it, unless `cascade` also removes them."""
    _section(section)
    if section == "header":
        raise ValueError("the header cannot be deleted")
    get(ont, section, item_id)
    deps = dependents(ont, section, item_id)
    if deps and not cascade:
        raise ValueError(f"{section[:-1]} '{item_id}' is used by {len(deps)} item(s): {', '.join(deps[:6])}"
                         f"{' …' if len(deps) > 6 else ''}. Delete them too, or re-point them first")
    raw = _raw(ont)
    if section == "metrics":  # a golden question keeps its question; it just no longer expects this metric
        for q in raw.get("golden_questions", []):
            if q.get("expect_metric") == item_id:
                q.pop("expect_metric")
        deps = []
    for key in sorted([f"{section}/{item_id}", *deps], key=lambda k: k.startswith("concepts/")):
        s, _, i = key.partition("/")
        if s in MAPS:
            raw.get(s, {}).pop(i, None)
        else:
            ids = _keyed(s, raw.get(s, []))
            if i in ids:
                raw[s].pop(ids.index(i))
    return _validate(raw), deps


def replace_all(text: str) -> Ontology:
    """The whole file, as edited by hand."""
    data = parse_yaml(text)
    if not isinstance(data, dict):
        raise ValueError("the ontology file is a mapping with at least a 'domain'")
    return _validate(data)


def diff(old: Ontology, new: Ontology) -> tuple[set[str], set[str]]:
    """(changed or added keys, removed keys) between two versions."""
    a, b = items(old), items(new)
    return {k for k, v in b.items() if a.get(k) != v}, set(a) - set(b)


def carry_over(new: Ontology, old: Ontology, edited: set[str], deleted: set[str]) -> tuple[Ontology, list[str]]:
    """Rediscovery: start from what discovery found now, keep what people decided.

    Kept from the previous draft: items people edited or created, every item with a review decision
    (anything not draft), gaps and golden questions. Items people deleted stay deleted; notes taken from
    documents are refreshed from the documents.
    """
    raw = _raw(new)
    before = items(old)
    log: list[str] = []
    keep = {k: v for k, v in before.items()
            if k in edited or k.partition("/")[0] in _KEPT
            or (isinstance(v, dict) and v.get("status", "draft") != "draft")}
    if "header/" in keep:
        for k in HEADER:
            raw.pop(k, None)
        raw.update(keep.pop("header/"))
    for key, data in keep.items():
        _set(raw, key, data)
    for key in deleted:
        _remove(raw, key)
    # A kept item may point at a concept discovery no longer finds: keep that concept too, or drop the item.
    old_raw = _raw(old)
    for _ in range(3):
        missing = _dangling(raw)
        if not missing:
            break
        for key, concept in missing:
            if concept in old_raw.get("concepts", {}) and f"concepts/{concept}" not in deleted:
                raw.setdefault("concepts", {})[concept] = old_raw["concepts"][concept]
            else:
                _remove(raw, key)
                log.append(f"rediscovery: dropped {key}, its concept {concept} no longer exists")
    kept = sum(1 for k in keep if k.partition("/")[0] not in _KEPT)
    if kept or deleted:
        log.insert(0, f"rediscovery: kept {kept} reviewed or edited item(s), {len(deleted)} deletion(s)")
    return _validate(raw), log


def _set(raw: dict[str, Any], key: str, data: Any) -> None:
    s, _, i = key.partition("/")
    if s in MAPS:
        raw.setdefault(s, {})[i] = data
        return
    rows = raw.setdefault(s, [])
    ids = _keyed(s, rows)
    if i in ids:
        rows[ids.index(i)] = data
    else:
        rows.append(data)


def _remove(raw: dict[str, Any], key: str) -> None:
    s, _, i = key.partition("/")
    if s in MAPS:
        raw.get(s, {}).pop(i, None)
    elif s in LISTS:
        ids = _keyed(s, raw.get(s, []))
        if i in ids:
            raw[s].pop(ids.index(i))


def _dangling(raw: dict[str, Any]) -> list[tuple[str, str]]:
    concepts = raw.get("concepts", {})
    return [(k, c) for k, c in _concept_refs(raw) if c not in concepts]
