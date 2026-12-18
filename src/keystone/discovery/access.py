"""Who may do what on what, in one shape whatever the source.

Sources: SQL `GRANT` (Unity Catalog, Snowflake, SQL Server, PostgreSQL), infrastructure as code (Azure
role assignments, Databricks grants and permissions, Key Vault access policies) and access matrices.

A principal (group, user, service principal, managed identity) is an access policy
`policy:role:<slug>`; it `secures` each thing it was granted, and the edge carries the privileges.
Unity Catalog containers (catalogs, schemas, external locations, storage credentials) are platform
assets, so a grant on a schema reaches its tables when someone asks who can read a table.
"""
from __future__ import annotations

import re
from typing import Any

from ..catalog import Asset, AssetKind, Catalog, EdgeKind, fqn
from ..models import Evidence
from ..naming import slug

SOURCE = "access"
# Unity Catalog securables that are not tables: id prefix, category in the platform, label
SECURABLES = {"catalog": ("data", "catalog"), "schema": ("data", "schema"), "database": ("data", "schema"),
              "external location": ("data", "external location"), "storage credential": ("security", "storage credential"),
              "volume": ("data", "volume"), "warehouse": ("compute", "SQL warehouse"), "share": ("data", "share"),
              "metastore": ("data", "metastore"), "connection": ("data", "connection"), "function": ("security", "function"),
              "account": ("security", "account"), "resource monitor": ("observability", "resource monitor"),
              "integration": ("security", "integration")}
_GROUP_CHECK = re.compile(r"""(?:is_account_group_member|is_member|is_role_in_session|is_rolemember|is_database_role_in_session)\s*\(\s*['"]([^'"]+)['"]"""
                          r"""|current_role\s*\(\s*\)\s*(?:=|in)\s*\(?\s*['"]([^'"]+)['"]""", re.I)


def principal(catalog: Catalog, name: str, kind: str, ev: Evidence | None, **properties: Any) -> str:
    """The access policy of a group, user, service principal or managed identity."""
    pid = f"policy:role:{slug(name)}"
    catalog.add(Asset(id=pid, kind=AssetKind.policy, name=name,
                      properties={"type": "access_role", "principal_type": kind,
                                  **{k: v for k, v in properties.items() if v is not None}},
                      evidence=[ev] if ev else []), SOURCE)
    return pid


def grant(catalog: Catalog, pid: str, target: str, privileges: list[str], ev: Evidence | None, **properties: Any) -> None:
    privileges = [p.strip().upper().replace("_", " ") if p.isupper() or "_" in p else p.strip() for p in privileges if p.strip()]
    edge = catalog.link(pid, target, EdgeKind.secures, ev, **properties)
    edge.properties["privileges"] = sorted(set(edge.properties.get("privileges", [])) | set(privileges))
    policy = catalog.assets[pid]
    policy.properties["privileges"] = sorted(set(policy.properties.get("privileges", [])) | set(privileges))


def securable(catalog: Catalog, kind: str, name: str, ev: Evidence | None, technology: str = "Unity Catalog",
              label: str | None = None, **properties: Any) -> str:
    """A container access is granted on (catalog, schema, external location...) as a platform asset. Its id
    follows the kind (a Snowflake database is a catalog, so its schemas and tables nest the same way)."""
    kind = re.sub(r"\s+", " ", kind.lower())
    category, default = SECURABLES.get(kind, ("data", kind))
    aid = f"platform:uc/{default.replace(' ', '-')}/{name.lower()}"
    catalog.add(Asset(id=aid, kind=AssetKind.platform, name=name,
                      properties={"category": category, "technology": technology, "type": label or default,
                                  "file": ev.source if ev else None,
                                  **{k: v for k, v in properties.items() if v not in (None, "")}},
                      evidence=[ev] if ev else []), SOURCE)
    return aid


def member(catalog: Catalog, who: str, role: str, ev: Evidence | None) -> None:
    """`who` (a user or a role) holds `role`: it gets everything granted to the role."""
    catalog.link(who, role, EdgeKind.uses, ev, membership=True)


def groups_in(rule: str) -> list[str]:
    """Groups a mask or row filter checks: is_account_group_member('pii-readers'), CURRENT_ROLE() = 'X'."""
    return sorted({a or b for a, b in _GROUP_CHECK.findall(rule)})


def link_containers(catalog: Catalog) -> None:
    """Catalogs contain their schemas, schemas their tables: so access is inherited when asked."""
    schemas = {fqn(a.id).split("/", 2)[-1]: a.id for a in catalog.of_kind(AssetKind.platform)
               if a.id.startswith("platform:uc/schema/")}
    catalogs = {fqn(a.id).split("/", 2)[-1]: a.id for a in catalog.of_kind(AssetKind.platform)
                if a.id.startswith("platform:uc/catalog/")}
    for name, sid in schemas.items():
        if "." in name and name.split(".")[0] in catalogs:
            catalog.link(catalogs[name.split(".")[0]], sid, EdgeKind.contains)
    if not schemas:
        return
    for t in catalog.of_kind(AssetKind.table):
        parent = ".".join(fqn(t.id).split(".")[:2])
        if parent in schemas:
            catalog.link(schemas[parent], t.id, EdgeKind.contains)
