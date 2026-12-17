"""dbt reader: models, columns, tests, sources, exposures, owners, and table lineage.

Reads the raw project (YAML and SQL files); no `dbt compile` and no warehouse access needed.
Handles dbt 1.8+ `data_tests:` with `arguments:` and older `tests:` with arguments inline.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from ..catalog import Asset, AssetKind, Catalog, EdgeKind, column_id, table_id
from ..models import Evidence
from ..naming import infer_layer
from ._yaml import line_of, load_yaml
from .dbt_semantic import read_semantic

SOURCE = "dbt"
_REF = re.compile(r"""\bref\(\s*(['"])([^'"]+)\1(?:\s*,\s*(['"])([^'"]+)\3)?""")
_SRC = re.compile(r"""\bsource\(\s*['"]([^'"]+)['"]\s*,\s*['"]([^'"]+)['"]\s*\)""")
_CONFIG = re.compile(r"\{\{\s*config\((.*?)\)\s*\}\}", re.S)
_KWARG = re.compile(r"""(\w+)\s*=\s*['"]([^'"]*)['"]""")
_CONFIG_KEYS = {"schema", "database", "alias", "materialized", "tags", "meta", "docs", "enabled",
                "persist_docs", "group", "contract", "access"}
_PII_WORDS = {"pii", "personal", "sensitive", "confidential", "restricted"}


@dataclass
class _Model:
    name: str
    folder: tuple[str, ...] = ()
    sql: Path | None = None
    yml: dict | None = None
    yml_path: Path | None = None
    refs: list[str] = field(default_factory=list)
    sources: list[tuple[str, str]] = field(default_factory=list)
    config: dict[str, Any] = field(default_factory=dict)


def read_dbt(root: Path, catalog: Catalog, default_database: str | None = None,
             exclude: tuple[str, ...] = ("target", "dbt_packages"), log: list[str] | None = None) -> int:
    """Read every dbt project under `root` into the catalog. Returns the number of models.
    Malformed entries are skipped and reported in `log`; they never stop the run."""
    count = 0
    log = log if log is not None else []
    for project_root, project in _projects(root, exclude):
        count += _read_project(root, project_root, project, catalog, default_database, exclude, log)
    return count


def _projects(root: Path, exclude) -> Iterator[tuple[Path, dict]]:
    found = [p for p in root.rglob("dbt_project.yml") if not _excluded(p, root, exclude)]
    if found:
        for p in found:
            yield p.parent, dict(load_yaml(p) or {})
        return
    # No dbt_project.yml: treat every folder holding a `models/` directory as a project.
    for models_dir in sorted(root.rglob("models")):
        if models_dir.is_dir() and not _excluded(models_dir, root, exclude):
            if not any(parent.name == "models" for parent in models_dir.parents):
                yield models_dir.parent, {"name": models_dir.parent.name}


def _excluded(path: Path, root: Path, exclude) -> bool:
    return any(part in exclude for part in path.relative_to(root).parts)


def _read_project(root: Path, project_root: Path, project: dict, catalog: Catalog,
                  default_database: str | None, exclude, log: list[str]) -> int:
    name = project.get("name", project_root.name)
    model_dirs = [project_root / p for p in project.get("model-paths", ["models"])]
    folder_cfg = (project.get("models") or {}).get(name, {})
    database = default_database or name
    rel = lambda p: p.relative_to(root).as_posix()  # noqa: E731

    models: dict[str, _Model] = {}
    sources: dict[tuple[str, str], str] = {}
    yml_files: list[tuple[Path, Path, dict]] = []

    for mdir in model_dirs:
        if not mdir.exists():
            continue
        for sql in mdir.rglob("*.sql"):
            if _excluded(sql, root, exclude):
                continue
            m = models.setdefault(sql.stem, _Model(sql.stem))
            m.folder = sql.parent.relative_to(mdir).parts
            m.sql = sql
            text = sql.read_text(encoding="utf-8", errors="replace")
            m.refs = [g[3] or g[1] for g in _REF.findall(text)]
            m.sources = _SRC.findall(text)
            for cfg in _CONFIG.findall(text):
                m.config.update(_KWARG.findall(cfg))
        for yml in [*mdir.rglob("*.yml"), *mdir.rglob("*.yaml")]:
            if _excluded(yml, root, exclude):
                continue
            data = load_yaml(yml)
            if isinstance(data, dict):
                for key in ("models", "sources", "exposures", "semantic_models", "metrics"):
                    if key in data:
                        good = [x for x in data[key] or [] if isinstance(x, dict) and x.get("name")]
                        if len(good) != len(data[key] or []):
                            log.append(f"dbt: skipped {len(data[key]) - len(good)} malformed {key} in {rel(yml)}")
                        data[key] = good
                yml_files.append((mdir, yml, data))

    # Doc blocks: descriptions written as {{ doc("name") }} with the text in a .md file.
    docs = {}
    for md in project_root.rglob("*.md"):
        if not _excluded(md, root, exclude):
            docs.update((k, v.strip()) for k, v in _DOCS.findall(md.read_text(encoding="utf-8", errors="replace")))
    if docs:
        for _, _, data in yml_files:
            _resolve_docs(data, docs)

    # Pass 1: names -> fully qualified names.
    for mdir, yml, data in yml_files:
        for spec in data.get("models") or []:
            m = models.setdefault(spec["name"], _Model(spec["name"]))
            m.yml, m.yml_path = spec, yml
            if m.sql is None:
                m.folder = yml.parent.relative_to(mdir).parts
        for src in data.get("sources") or []:
            for t in src.get("tables") or []:
                db = _render(src.get("database"), project.get("vars") or {}) or database
                schema = _render(src.get("schema"), project.get("vars") or {}) or src["name"]
                sources[(src["name"], t["name"])] = f"{db}.{schema}.{t.get('identifier') or t['name']}".lower()

    fqns: dict[str, str] = {}
    for m in models.values():
        cfg = _folder_config(folder_cfg, m.folder)
        cfg.update((m.yml or {}).get("config") or {})
        cfg.update(m.config)
        m.config = cfg
        # Custom schema as configured; else the top model folder. Teams that keep dbt's default
        # `<target>_<custom>` naming should set `schema` in dbt_project.yml or keystone.yml.
        schema = cfg.get("schema") or (m.folder[0] if m.folder else "default")
        fqns[m.name] = f"{cfg.get('database') or database}.{schema}.{cfg.get('alias') or m.name}".lower()

    # Pass 2: sources.
    for mdir, yml, data in yml_files:
        for src in data.get("sources") or []:
            for t in src.get("tables") or []:
                tfqn = sources[(src["name"], t["name"])]
                meta = {**(src.get("meta") or {}), **(t.get("meta") or {})}
                catalog.add_table(
                    tfqn, SOURCE, layer=infer_layer((), tfqn.split(".")[1], t["name"]) or "bronze",
                    description=t.get("description") or src.get("description"),
                    owner=_owner(meta), tags=[*(src.get("tags") or []), *(t.get("tags") or [])],
                    classification=_classes(meta, t.get("tags")),
                    properties={k: v for k, v in {
                        "dbt_source": f"{src['name']}.{t['name']}",
                        "loaded_at_field": t.get("loaded_at_field") or src.get("loaded_at_field"),
                        "freshness": t.get("freshness") or src.get("freshness"),
                    }.items() if v},
                    evidence=[Evidence(source=rel(yml), line=line_of(t), detail="dbt source")])
                _columns(catalog, tfqn, t, rel(yml), fqns, sources)

    # Pass 3: models, columns, tests, lineage.
    for m in models.values():
        try:
            _read_model(m, fqns[m.name], catalog, rel, fqns, sources)
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            log.append(f"dbt: skipped model {m.name} ({type(exc).__name__}: {exc})")

    try:
        n = read_semantic(yml_files, fqns, catalog, rel)
        if n:
            log.append(f"dbt semantic layer: {n} metrics")
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        log.append(f"dbt semantic layer: skipped ({type(exc).__name__}: {exc})")

    # Exposures: dashboards and apps downstream of the models.
    _read_exposures(yml_files, catalog, rel, fqns, sources)
    return len(models)


def _read_model(m: _Model, tfqn: str, catalog: Catalog, rel, fqns: dict, sources: dict) -> None:
    spec = m.yml or {}
    meta = {**(m.config.get("meta") or {}), **(spec.get("meta") or {})}
    evidence = []
    if m.yml_path:
        evidence.append(Evidence(source=rel(m.yml_path), line=line_of(spec), detail="dbt model"))
    if m.sql:
        evidence.append(Evidence(source=rel(m.sql), detail="dbt model SQL"))
    tags = [*(spec.get("tags") or []), *_as_list(m.config.get("tags"))]
    catalog.add_table(
        tfqn, SOURCE, layer=infer_layer(m.folder, tfqn.split(".")[1], m.name),
        description=spec.get("description"), owner=_owner(meta) or m.config.get("group"),
        tags=tags, classification=_classes(meta, tags),
        properties={k: v for k, v in {"dbt_model": m.name, "dbt_folder": "/".join(m.folder),
                                      "materialized": m.config.get("materialized")}.items() if v},
        evidence=evidence)
    if m.yml:
        _columns(catalog, tfqn, spec, rel(m.yml_path), fqns, sources)
    tid = table_id(tfqn)
    for ref in m.refs:
        if ref in fqns:
            catalog.link(tid, table_id(fqns[ref]), EdgeKind.derives_from,
                         Evidence(source=rel(m.sql), detail=f"ref('{ref}')"))
    for src_name, tbl in m.sources:
        if (src_name, tbl) in sources:
            catalog.link(tid, table_id(sources[(src_name, tbl)]), EdgeKind.derives_from,
                         Evidence(source=rel(m.sql), detail=f"source('{src_name}', '{tbl}')"))


def _read_exposures(yml_files: list, catalog: Catalog, rel, fqns: dict, sources: dict) -> None:
    for mdir, yml, data in yml_files:
        for exp in data.get("exposures") or []:
            owner = exp.get("owner") or {}
            dash = catalog.add(Asset(
                id=f"dashboard:{exp['name']}", kind=AssetKind.dashboard, name=exp.get("label") or exp["name"],
                description=exp.get("description"), owner=owner.get("name") or owner.get("email"),
                properties={k: v for k, v in {"type": exp.get("type"), "url": exp.get("url"),
                                              "maturity": exp.get("maturity")}.items() if v},
                evidence=[Evidence(source=rel(yml), line=line_of(exp), detail="dbt exposure")]), SOURCE)
            for dep in exp.get("depends_on") or []:
                target = _resolve_dep(dep, fqns, sources)
                if target:
                    catalog.link(dash.id, table_id(target), EdgeKind.uses,
                                 Evidence(source=rel(yml), line=line_of(exp), detail=dep))


def _columns(catalog: Catalog, tfqn: str, spec: dict, path: str, fqns: dict, sources: dict) -> None:
    tid = table_id(tfqn)
    for col in spec.get("columns") or []:
        meta = {**((col.get("config") or {}).get("meta") or {}), **(col.get("meta") or {})}
        tags = [*(col.get("tags") or []), *_as_list((col.get("config") or {}).get("tags"))]
        line = line_of(col)
        c = catalog.add_column(
            tfqn, col["name"], SOURCE, description=col.get("description"), data_type=col.get("data_type"),
            tags=tags, classification=_classes(meta, tags),
            properties={k: v for k, v in meta.items() if k not in ("pii", "classification", "owner")},
            evidence=[Evidence(source=path, line=line, detail="dbt column")])
        for name, args in _tests(col):
            _add_test(catalog, c.id, f"{tfqn}.{col['name']}".lower(), name, args, path, line, fqns, sources)
    for name, args in _tests(spec):
        _add_test(catalog, tid, tfqn, name, args, path, line_of(spec), fqns, sources)


def _add_test(catalog: Catalog, target: str, base: str, name: str, args: dict, path: str,
              line: int | None, fqns: dict, sources: dict) -> None:
    short = name.split(".")[-1]
    test = catalog.add(Asset(
        id=f"test:{base}.{short}", kind=AssetKind.test, name=short,
        properties={"test_name": short, "package_test": name, **({"args": args} if args else {})},
        evidence=[Evidence(source=path, line=line, detail=f"dbt test {name}")]), SOURCE)
    catalog.link(test.id, target, EdgeKind.tests)
    if short == "relationships" and target.startswith("column:"):
        to = _resolve_dep(str(args.get("to", "")), fqns, sources)
        field_ = args.get("field")
        if to and field_:
            catalog.add_column(to, field_, SOURCE)
            catalog.link(target, column_id(to, field_), EdgeKind.references,
                         Evidence(source=path, line=line, detail="dbt relationships test"))


def _tests(spec: dict) -> Iterator[tuple[str, dict]]:
    for t in [*(spec.get("data_tests") or []), *(spec.get("tests") or [])]:
        if isinstance(t, str):
            yield t, {}
        elif isinstance(t, dict):
            for name, raw in t.items():
                raw = dict(raw or {}) if isinstance(raw, dict) else {}
                args = {**{k: v for k, v in raw.items() if k not in ("arguments", "config", "name")},
                        **dict(raw.get("arguments") or {})}
                yield name, args


def _resolve_dep(dep: str, fqns: dict, sources: dict) -> str | None:
    m = _REF.search(dep)
    if m:
        return fqns.get(m.group(4) or m.group(2))
    s = _SRC.search(dep)
    if s:
        return sources.get((s.group(1), s.group(2)))
    return None


def _folder_config(cfg: dict, folder: tuple[str, ...]) -> dict:
    out: dict[str, Any] = {}
    node: Any = cfg
    for part in (None, *folder):
        if part is not None:
            node = node.get(part) if isinstance(node, dict) else None
        if not isinstance(node, dict):
            break
        for k, v in node.items():
            if k.startswith("+"):
                out[k[1:]] = v
            elif k in _CONFIG_KEYS:
                out[k] = v
    return out


_VAR = re.compile(r"""\bvar\(\s*['"]([^'"]+)['"]""")
_DOCS = re.compile(r"\{%-?\s*docs\s+(\w+)\s*-?%\}(.*?)\{%-?\s*enddocs\s*-?%\}", re.S)
_DOC_REF = re.compile(r"""\{\{\s*doc\(\s*['"](\w+)['"]\s*\)\s*\}\}""")


def _resolve_docs(obj: Any, docs: dict[str, str]) -> None:
    """Replace {{ doc("x") }} in every description, in place. Unknown blocks are left as they are."""
    items = obj.items() if isinstance(obj, dict) else enumerate(obj) if isinstance(obj, list) else []
    for k, v in list(items):
        if k == "description" and isinstance(v, str) and "{{" in v:
            obj[k] = _DOC_REF.sub(lambda m: docs.get(m.group(1), m.group(0)), v).strip()
        elif isinstance(v, (dict, list)):
            _resolve_docs(v, docs)


def _render(value: Any, variables: dict) -> str | None:
    """Resolve `{{ var('x') }}` / `{{ env_var('X', var('x')) }}` from project vars (case-insensitive).
    Unresolvable Jinja returns None so the caller falls back to its default; nothing is guessed."""
    if not value:
        return None
    value = str(value)
    if "{{" not in value:
        return value
    lowered = {str(k).lower(): v for k, v in variables.items()}
    for name in _VAR.findall(value):
        found = lowered.get(name.lower())
        if found and "{{" not in str(found):
            return str(found)
    return None


def _owner(meta: dict) -> str | None:
    owner = meta.get("owner")
    if isinstance(owner, dict):
        return owner.get("name") or owner.get("email")
    return owner


def _classes(meta: dict, tags: Any = None) -> list[str]:
    out = []
    if meta.get("pii") in (True, "true", "yes"):
        out.append("PII")
    if meta.get("classification"):
        out.append(str(meta["classification"]))
    out += [str(t).upper() for t in _as_list(tags) if str(t).lower() in _PII_WORDS and str(t).upper() not in out]
    return list(dict.fromkeys(out))


def _as_list(v: Any) -> list:
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]
