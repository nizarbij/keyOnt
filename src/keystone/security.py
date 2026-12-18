"""Questions about the platform and its real accesses, answered from the catalog (never from the data).

- `who_can_access(target)`: for a concept, table, schema, catalog or cloud resource, every principal
  that may use it and how: direct grants, grants inherited from the schema and the catalog, cloud
  roles on the storage or the vault, and the masks and row filters that limit what they see.
- `access_of(principal)`: everything one group, user or identity may do.
- `security_overview()`: principals, privileged grants, personal data and whether it is masked,
  row filters, cluster security modes, and the findings a security reviewer looks for first.
- `platform_overview(category)`: the platform by category, with the pipelines and what they deploy.

Every answer carries its evidence (file and line), so an agent can cite it.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from .catalog import Asset, AssetKind, Catalog, EdgeKind, fqn
from .discovery.platform import summary as _platform_summary
from .models import Ontology

PRIVILEGED = ("ALL PRIVILEGES", "OWNER", "OWNERSHIP", "MANAGE", "CAN MANAGE", "IS OWNER", "CONTRIBUTOR",
              "USER ACCESS ADMINISTRATOR", "KEY VAULT ADMINISTRATOR", "STORAGE BLOB DATA OWNER", "CONTROL", "DB_OWNER")


def _ev(items) -> list[str]:
    return sorted({str(e) for e in items})[:6]


def _label(a: Asset) -> str:
    if a.kind == AssetKind.table:
        return fqn(a.id)
    t = a.properties.get("type")
    return f"{a.name} ({t})" if t and a.kind == AssetKind.platform else a.name


def _members(cat: Catalog, pid: str, seen: set[str] | None = None) -> list[tuple[str, str]]:
    """Who holds a role, directly or through other roles: (member id, the role it comes through)."""
    seen = seen if seen is not None else {pid}
    out = []
    for e in cat.edges_to(pid, EdgeKind.uses):
        if e.properties.get("membership") and e.src not in seen:
            seen.add(e.src)
            out.append((e.src, cat.assets[pid].name))
            out += _members(cat, e.src, seen)
    return out


def _held_roles(cat: Catalog, pid: str, seen: set[str] | None = None) -> list[str]:
    """The roles a principal holds, directly or through other roles."""
    seen = seen if seen is not None else {pid}
    out = []
    for e in cat.edges_from(pid, EdgeKind.uses):
        if e.properties.get("membership") and e.dst not in seen:
            seen.add(e.dst)
            out.append(e.dst)
            out += _held_roles(cat, e.dst, seen)
    return out


def _roles(cat: Catalog) -> list[Asset]:
    return [a for a in cat.of_kind(AssetKind.policy) if a.properties.get("type") == "access_role"]


def _rules(cat: Catalog) -> list[Asset]:
    return [a for a in cat.of_kind(AssetKind.policy) if a.properties.get("type") != "access_role"]


def resolve(cat: Catalog, target: str, ont: Ontology | None = None) -> tuple[list[str], str]:
    """Assets a name designates: a concept (its tables), a table, a schema, a catalog, a resource."""
    text = target.strip()
    low = text.lower()
    if ont is not None:
        for name, c in ont.concepts.items():
            labels = {name.lower(), *(v.lower() for v in (c.label or {}).values()), *(s.lower() for s in c.synonyms)}
            if low in labels:
                ids = []
                for b in c.bindings:
                    tid = cat.resolve_table(b if isinstance(b, str) else b.table)
                    if tid:
                        ids.append(tid)
                return ids, f"concept {name}"
    if tid := cat.resolve_table(text):
        return [tid], "table"
    platform = [a for a in cat.of_kind(AssetKind.platform)
                if low in (a.name.lower(), fqn(a.id).lower()) or fqn(a.id).lower().endswith("/" + low)]
    if not platform:
        platform = [a for a in cat.of_kind(AssetKind.platform) if low in a.name.lower() or low in a.properties.get("type", "").lower()]
    return [a.id for a in platform[:10]], "platform"


def _upstream_tables(cat: Catalog, tid: str) -> list[str]:
    """The table, and the warehouse tables it is built from (a BI table and its gold source)."""
    out = [tid]
    for e in cat.edges_from(tid, EdgeKind.derives_from):
        if e.dst.startswith("table:") and e.dst not in out and (e.properties.get("matched_by") or tid.startswith("table:powerbi.")):
            out.append(e.dst)
    return out


def _containers(cat: Catalog, aid: str) -> list[tuple[str, str]]:
    """What an asset sits in, nearest first: (container id, how)."""
    out, seen, frontier = [], {aid}, [aid]
    while frontier:
        cur = frontier.pop(0)
        for e in cat.edges_to(cur, EdgeKind.contains):
            if e.src not in seen and e.src.startswith("platform:"):
                seen.add(e.src)
                out.append((e.src, "inherited from " + (cat.assets[e.src].properties.get("type") or "container")))
                frontier.append(e.src)
    return out


def who_can_access(cat: Catalog, target: str, ont: Ontology | None = None) -> dict[str, Any]:
    ids, what = resolve(cat, target, ont)
    if not ids:
        return {"target": target, "found": False,
                "answer": "Nothing of that name in the catalog: try a table, schema, catalog, concept or resource name."}
    objects, seen = [], set()
    for start in ids:
        for aid in (_upstream_tables(cat, start) if start.startswith("table:") else [start]):
            if aid in seen:
                continue
            seen.add(aid)
            chain = [(aid, "direct")] + _containers(cat, aid)
            grants = []
            for node, how in chain:
                for e in cat.edges_to(node, EdgeKind.secures):
                    role = cat.assets.get(e.src)
                    if role is None or role.properties.get("type") != "access_role":
                        continue
                    on = _label(cat.assets[node]) if node in cat.assets else node
                    grants.append({"principal": role.name, "principal_type": role.properties.get("principal_type"),
                                   "privileges": e.properties.get("privileges", []), "on": on,
                                   "how": how, "evidence": _ev(e.evidence)})
                    for m, via in _members(cat, e.src):  # who holds the role gets the right too
                        grants.append({"principal": cat.assets[m].name, "principal_type": cat.assets[m].properties.get("principal_type"),
                                       "privileges": e.properties.get("privileges", []), "on": on,
                                       "how": f"{how}, as member of {via}", "evidence": _ev(e.evidence)})
            limits = []
            cols = [aid] + [c.id for c in cat.columns_of(aid)] if aid.startswith("table:") else [aid]
            for rule in _rules(cat):
                hit = [c for c in cols if any(e.dst == c for e in cat.edges_from(rule.id, EdgeKind.secures))]
                if hit:
                    limits.append({"policy": rule.name, "kind": rule.properties.get("type"),
                                   "engine": rule.properties.get("engine"),
                                   "columns": sorted({fqn(c).split(".")[-1] for c in hit if c.startswith("column:")}),
                                   "exempt_or_allowed_groups": rule.properties.get("groups", []),
                                   "rule": rule.properties.get("rule"), "evidence": _ev(rule.evidence)})
            asset = cat.assets.get(aid)
            pii = [c.name for c in cat.columns_of(aid) if {"PII", "MASKED"} & set(c.classification)] if aid.startswith("table:") else []
            objects.append({"object": _label(asset) if asset else aid, "kind": asset.kind.value if asset else None,
                            "layer": asset.layer if asset else None, "grants": grants, "limits": limits,
                            "personal_data_columns": pii,
                            "matched_by_name": any(e.properties.get("matched_by") for e in cat.edges_to(aid, EdgeKind.derives_from))})
    who = sorted({g["principal"] for o in objects for g in o["grants"]})
    return {"target": target, "resolved_as": what, "found": True, "principals": who, "objects": objects,
            "note": None if who else "No grant found for it: access may be managed outside the repository "
                                     "(workspace admins, account console), which Keystone cannot see."}


def access_of(cat: Catalog, principal: str) -> dict[str, Any]:
    low = principal.strip().lower()
    roles = [r for r in _roles(cat) if r.name.lower() == low] or [r for r in _roles(cat) if low in r.name.lower()]
    named = [p for p in _rules(cat) if any(low == g.lower() for g in p.properties.get("groups", []))]
    if not roles and named:  # a group no grant names, but a mask or a row filter checks
        return {"principal": principal, "found": True, "matches": [{
            "principal": principal, "type": "group", "identity_of": None, "rights": [],
            "named_in_policies": [_effect(p, cat) for p in named],
            "note": "No grant in the repository names this group: it only changes what a mask or row filter shows."}]}
    if not roles:
        known = ", ".join(sorted(r.name for r in _roles(cat))) or "none"
        return {"principal": principal, "found": False, "answer": f"No principal of that name. Known principals: {known}."}
    out = []
    for r in roles:
        rights = []
        held = _held_roles(cat, r.id)
        for e in [x for pid in [r.id, *held] for x in cat.edges_from(pid, EdgeKind.secures)]:
            target = cat.assets.get(e.dst)
            if target is None:
                continue
            reach = []
            data_rights = set(e.properties.get("privileges", [])) - {"USE CATALOG", "USE SCHEMA", "BROWSE", "USAGE"}
            if e.dst.startswith("platform:uc/") and data_rights:  # a schema or catalog grant reaches its tables
                frontier = [e.dst]
                while frontier:
                    cur = frontier.pop()
                    for c in cat.edges_from(cur, EdgeKind.contains):
                        (reach.append(fqn(c.dst)) if c.dst.startswith("table:") else frontier.append(c.dst))
            rights.append({"on": _label(target), "kind": target.kind.value, "privileges": e.properties.get("privileges", []),
                           "through_role": cat.assets[e.src].name if e.src != r.id else None,
                           "privileged": any(p.upper() in PRIVILEGED for p in e.properties.get("privileges", [])),
                           "reaches_tables": sorted(reach)[:50], "evidence": _ev(e.evidence)})
        rules = [_effect(p, cat) for p in _rules(cat) if r.name in p.properties.get("groups", [])]
        out.append({"principal": r.name, "type": r.properties.get("principal_type"),
                    "holds_roles": [cat.assets[h].name for h in held],
                    "identity_of": _label(cat.assets[r.properties["principal_resource"]]) if r.properties.get("principal_resource") in cat.assets else None,
                    "rights": rights, "named_in_policies": rules})
    return {"principal": principal, "found": True, "matches": out}


def _effect(p: Asset, cat: Catalog) -> dict[str, Any]:
    return {"policy": p.name, "kind": p.properties.get("type"),
            "effect": "sees the masked columns in clear" if p.properties.get("type") in ("masking", "dynamic_data_masking")
            else "is named in the row filter (see the rule for which rows)",
            "on": sorted({fqn(e.dst) for e in cat.edges_from(p.id, EdgeKind.secures) if e.dst.startswith("column:")}
                         or {fqn(e.dst) for e in cat.edges_from(p.id, EdgeKind.secures)}),
            "rule": p.properties.get("rule"), "evidence": _ev(p.evidence)}


def security_overview(cat: Catalog) -> dict[str, Any]:
    roles = _roles(cat)
    privileged = [{"principal": r.name, "on": _label(cat.assets[e.dst]), "privileges": e.properties.get("privileges", []),
                   "evidence": _ev(e.evidence)}
                  for r in roles for e in cat.edges_from(r.id, EdgeKind.secures)
                  if e.dst in cat.assets and any(p.upper() in PRIVILEGED for p in e.properties.get("privileges", []))]
    sensitive = [c for c in cat.of_kind(AssetKind.column) if {"PII", "MASKED"} & set(c.classification)]
    masked = {e.dst for p in _rules(cat) if p.properties.get("type") in ("masking", "dynamic_data_masking")
              for e in cat.edges_from(p.id, EdgeKind.secures)}
    unmasked = sorted(fqn(c.id) for c in sensitive if c.id not in masked)
    clusters = [{"cluster": a.name, "security_mode": a.properties.get("data_security_mode") or "not set"}
                for a in cat.of_kind(AssetKind.platform) if a.properties.get("type") in ("job cluster", "databricks_cluster")]
    findings = []
    if unmasked:
        findings.append(f"{len(unmasked)} personal-data column(s) without a mask: " + ", ".join(unmasked[:8]))
    for c in clusters:
        if c["security_mode"] in ("not set", "NONE", "NO_ISOLATION"):
            findings.append(f"cluster {c['cluster']}: no Unity Catalog security mode (data_security_mode)")
    for p in privileged:
        findings.append(f"{p['principal']} has {', '.join(p['privileges'])} on {p['on']}")
    gold = [t for t in cat.of_kind(AssetKind.table) if t.layer == "gold" and not t.id.startswith("table:powerbi.")]
    ungoverned = [fqn(t.id) for t in gold if not any(
        e for node in [t.id] + [c for c, _ in _containers(cat, t.id)] for e in cat.edges_to(node, EdgeKind.secures))]
    if ungoverned:
        findings.append(f"{len(ungoverned)} gold table(s) with no grant in the repository: " + ", ".join(ungoverned[:6]))
    return {
        "principals": [{"name": r.name, "type": r.properties.get("principal_type"),
                        "privileges": r.properties.get("privileges", []),
                        "grants": len(cat.edges_from(r.id, EdgeKind.secures))} for r in roles],
        "masks_and_row_filters": [{"policy": p.name, "kind": p.properties.get("type"), "engine": p.properties.get("engine"),
                                   "groups": p.properties.get("groups", []),
                                   "on": sorted({fqn(e.dst) for e in cat.edges_from(p.id, EdgeKind.secures)})}
                                  for p in _rules(cat)],
        "personal_data": {"columns": len(sensitive), "masked": len(sensitive) - len(unmasked), "unmasked": unmasked[:30]},
        "clusters": clusters,
        "privileged_grants": privileged,
        "findings": findings,
    }


def platform_overview(cat: Catalog, category: str | None = None) -> dict[str, Any]:
    assets = [a for a in cat.of_kind(AssetKind.platform) if not category or a.properties.get("category") == category]
    by = Counter(a.properties.get("category", "other") for a in cat.of_kind(AssetKind.platform))
    return {**_platform_summary(cat), "by_category": dict(by.most_common()),
            "items": [{"name": a.name, "category": a.properties.get("category"), "technology": a.properties.get("technology"),
                       "type": a.properties.get("type"), "file": a.properties.get("file"),
                       **{k: sorted({cat.assets[e.dst].name for e in edges})
                          for k, edges in _group_edges(cat, a.id).items()}} for a in assets[:300]]}


def _group_edges(cat: Catalog, aid: str) -> dict[str, list]:
    out: dict[str, list] = {}
    for e in cat.edges_from(aid):
        if e.dst in cat.assets and e.kind in (EdgeKind.depends_on, EdgeKind.deploys, EdgeKind.contains, EdgeKind.uses):
            out.setdefault(e.kind.value, []).append(e)
    return out
