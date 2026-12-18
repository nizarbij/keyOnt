"""keystone command line."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import compilers, governance, loader, review, serving
from .catalog import Catalog
from .models import Ontology, Status


def _out(text: str = "") -> None:
    print(text)


def cmd_discover(a: argparse.Namespace) -> int:
    from .discovery import discover
    from .inference import infer
    d = discover(a.project)
    for line in d.log:
        _out(f"  > {line}")
    result = infer(d)
    o = result.ontology
    for f in result.findings:
        _out(f"  ! {f}")
    conflicts = sum(m.status == Status.conflict for m in o.metrics.values())
    _out(f"Draft: {len(o.concepts)} concepts, {len(o.relationships)} relationships, {len(o.metrics)} metrics "
         f"({conflicts} in conflict), {len(o.constraints)} constraints")
    loader.save(o, a.output)
    _out(f"Wrote {a.output}")
    if a.catalog:
        d.catalog.save(a.catalog)
        _out(f"Wrote {a.catalog} (metadata graph: {len(d.catalog.assets)} assets, {len(d.catalog.edges)} edges)")
    if a.report:
        Path(a.report).write_text(governance.to_markdown(governance.assess(d.catalog, o)), encoding="utf-8")
        _out(f"Wrote {a.report}")
    return 0


def cmd_validate(a: argparse.Namespace) -> int:
    try:
        o = loader.load(a.file)
    except Exception as exc:  # pydantic and YAML errors: show them, exit non-zero
        _out(f"INVALID {a.file}\n{exc}")
        return 1
    _out(f"OK {a.file}: {len(o.concepts)} concepts, {len(o.relationships)} relationships, "
         f"{len(o.metrics)} metrics, {len(o.constraints)} constraints, {len(o.golden_questions)} golden questions")
    for w in o.lint():
        _out(f"  warning: {w}")
    return 0


def cmd_compile(a: argparse.Namespace) -> int:
    o = loader.load(a.file)
    compile_fn = compilers.targets()[a.target]
    kwargs = {"base": a.base} if a.target == "databricks" else {}
    files = compile_fn(o, **kwargs)
    if not a.output:
        for name, content in files.items():
            _out(f"===== {name}\n{content}")
        return 0
    for path in compilers.write(files, a.output):
        _out(f"Wrote {path}")
    return 0


def _load_catalog(path: str) -> tuple[Catalog, Ontology | None]:
    p = Path(path)
    if p.is_dir():
        from .discovery import discover
        from .inference import infer
        d = discover(p)
        return d.catalog, infer(d).ontology
    return Catalog.load(p), None


def _resolve_asset(cat: Catalog, ref: str) -> str | None:
    if ":" in ref:
        return ref if ref in cat.assets else None
    if tid := cat.resolve_table(ref):
        return tid
    table, _, column = ref.rpartition(".")
    tid = cat.resolve_table(table) if table else None
    col = cat.column(tid, column) if tid else None
    return col.id if col else None


def cmd_lineage(a: argparse.Namespace) -> int:
    cat, _ = _load_catalog(a.catalog)
    if a.export:
        from .compilers import lineage
        for path in compilers.write(lineage.compile(cat, a.namespace), a.export):
            _out(f"Wrote {path}")
        if not a.asset:
            return 0
    if not a.asset:
        _out("Give an asset, or --export DIR")
        return 2
    asset = _resolve_asset(cat, a.asset)
    if asset is None:
        _out(f"Unknown asset {a.asset}")
        return 1
    walk = cat.downstream(asset, a.depth) if a.down else cat.upstream(asset, a.depth)
    _out(f"{'Downstream (impact)' if a.down else 'Upstream (lineage)'} of {asset}:")
    if not walk:
        _out("  (none)")
    for depth, node in walk:
        info = cat.assets.get(node)
        extra = f"  [{', '.join(info.classification)}]" if info and info.classification else ""
        owner = f"  owner: {info.owner}" if info and info.owner else ""
        _out(f"  {'  ' * (depth - 1)}{node}{extra}{owner}")
    return 0


def cmd_report(a: argparse.Namespace) -> int:
    cat, ont = _load_catalog(a.source)
    if a.ontology:
        ont = loader.load(a.ontology)
    text = governance.to_markdown(governance.assess(cat, ont))
    if a.output:
        Path(a.output).write_text(text, encoding="utf-8")
        _out(f"Wrote {a.output}")
    else:
        _out(text)
    return 0


def cmd_review(a: argparse.Namespace) -> int:
    o = loader.load(a.file)
    changed = False
    if a.resolve:
        review.resolve_conflict(o, a.resolve, a.pick, a.by, a.description)
        _out(f"Resolved {a.resolve}: kept alternative {a.pick}")
        changed = True
    for item in a.certify or []:
        review.set_status(o, item, Status.certified)
        _out(f"Certified {item}")
        changed = True
    for item in a.reject or []:
        review.set_status(o, item, Status.rejected)
        _out(f"Rejected {item}")
        changed = True
    if a.certify_above is not None:
        done = review.certify_above(o, a.certify_above)
        _out(f"Certified {len(done)} items at confidence >= {a.certify_above}")
        changed = changed or bool(done)
    if changed:
        loader.save(o, a.file, header="")
        _out(f"Saved {a.file}")
        return 0
    items = review.queue(o, a.subdomain)
    scope = f" in {a.subdomain}" if a.subdomain else ""
    _out(f"Review queue: {len(items)} open items{scope} (conflicts first, then by impact)")
    if not a.subdomain:
        counts: dict[str, int] = {}
        for c in o.concepts.values():
            counts[c.subdomain or "(none)"] = counts.get(c.subdomain or "(none)", 0) + 1
        if len(counts) > 1:
            _out("Concepts by subdomain (filter with --subdomain): "
                 + ", ".join(f"{k} {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))
    for i in items:
        conf = f"{i.confidence:.2f}" if i.confidence is not None else "  - "
        why = f"  <- {'; '.join(i.reasons)}" if i.reasons else ""
        _out(f"  [{i.status.value:9}] {conf}  {i.kind}:{i.id}{why}")
    return 0


def cmd_golden(a: argparse.Namespace) -> int:
    o = loader.load(a.file)
    results = serving.run_golden(o)
    passed = sum(r.outcome == "pass" for r in results)
    for r in results:
        _out(f"  {r.outcome.upper():8} {r.ask}" + (f"\n           {r.detail}" if r.detail else ""))
    _out(f"{passed}/{len(results)} golden questions passing")
    return 0 if passed == len(results) else 1


def cmd_ask(a: argparse.Namespace) -> int:
    o = loader.load(a.file)
    ans = serving.answer(o, a.question, log_gap=a.log_gap)
    _out(f"[{ans.status}] {ans.message}")
    if ans.metric:
        _out(f"Metric: {ans.metric}")
    if ans.concepts:
        _out(f"Concepts: {', '.join(ans.concepts)}")
    for amb in ans.ambiguities:
        _out(f"Ambiguous: {amb}")
    if ans.sql:
        _out(ans.sql)
    for s in ans.sources:
        _out(f"Source: {s}")
    if a.log_gap and ans.status == "gap":
        loader.save(o, a.file, header="")
        _out(f"Gap logged in {a.file}")
    return 0


def cmd_serve(a: argparse.Namespace) -> int:
    try:
        from .mcp.server import main as serve
    except ImportError:
        _out('The MCP server needs the optional dependency: pip install "keystone-ontology[mcp]"')
        return 1
    if not a.file and not a.workspace:
        _out("Give an ontology file, or --workspace keystone-workspace to work on the web app's projects")
        return 1
    serve(a.file, a.transport, a.workspace)
    return 0


def cmd_uc_export(a: argparse.Namespace) -> int:
    import os
    from .discovery.unity_catalog_rest import export_rest
    token = os.environ.get(a.token_env) if a.token_env else None
    data = export_rest(a.url, a.catalog or None, token)
    Path(a.output).write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    _out(f"Wrote {a.output}: {len(data['tables'])} tables, {len(data['columns'])} columns, "
         f"{len(data['keys'])} key columns, {len(data['table_lineage'])} lineage links, {len(data['volumes'])} volumes")
    for e in data["errors"]:
        _out(f"  ! {e['call']}: {e['error']}")
    return 0 if data["tables"] or not data["errors"] else 1


def cmd_sql_export(a: argparse.Namespace) -> int:
    import os
    from .discovery.sql_server import export, export_sql
    if a.print_sql:
        _out(export_sql(a.database))
        return 0
    try:
        import pytds  # pure-Python TDS driver: pip install "keystone-ontology[sqlserver]"
    except ImportError:
        _out('Needs a driver: pip install "keystone-ontology[sqlserver]" (or run --print-sql yourself)')
        return 1
    conn = pytds.connect(a.server, database=a.database, user=a.user, password=os.environ.get(a.password_env),
                         port=a.port, autocommit=True, login_timeout=30)
    try:
        data = export(conn.cursor())
    finally:
        conn.close()
    Path(a.output).write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    _out(f"Wrote {a.output}: {len(data['tables'])} tables, {len(data['columns'])} columns, "
         f"{len(data['keys'])} key columns, {len(data['table_lineage'])} lineage links, {len(data['policies'])} policies")
    for e in data["errors"]:
        _out(f"  ! {e['query']}: {e['error']}")
    return 0


def cmd_app(a: argparse.Namespace) -> int:
    try:
        from .app.server import run
    except ImportError:
        _out('The web app needs: pip install "keystone-ontology[app]"')
        return 1
    _out(f"Keystone on http://{a.host}:{a.port}  (workspace: {Path(a.workspace).resolve()})")
    if a.open:
        import threading
        import webbrowser
        threading.Timer(1.5, lambda: webbrowser.open(f"http://{a.host}:{a.port}")).start()
    run(a.workspace, a.host, a.port, [Path(p) for p in a.allow_path or []] or None)
    return 0


def cmd_uc_export_sql(a: argparse.Namespace) -> int:
    from .discovery.unity_catalog import export_sql
    _out(export_sql(a.catalog))
    return 0


def cmd_schema(a: argparse.Namespace) -> int:
    text = json.dumps(Ontology.model_json_schema(by_alias=True), indent=2) + "\n"
    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    Path(a.output).write_text(text, encoding="utf-8")
    _out(f"Wrote {a.output}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="keystone", description="Plug-and-play ontology for analytics.")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("discover", help="read a project and draft an ontology")
    s.add_argument("project")
    s.add_argument("-o", "--output", default="draft.yaml")
    s.add_argument("--catalog", help="also write the metadata graph (JSON)")
    s.add_argument("--report", help="also write a governance assessment (Markdown)")
    s.set_defaults(fn=cmd_discover)

    s = sub.add_parser("validate", help="validate a Keystone YAML file")
    s.add_argument("file")
    s.set_defaults(fn=cmd_validate)

    s = sub.add_parser("compile", help="compile an ontology to a target format")
    s.add_argument("file")
    s.add_argument("--target", required=True, choices=sorted(compilers.targets()))
    s.add_argument("--base", help="databricks: only the Metric View for this concept")
    s.add_argument("-o", "--output", help="output directory (default: print)")
    s.set_defaults(fn=cmd_compile)

    s = sub.add_parser("lineage", help="upstream lineage or downstream impact of an asset")
    s.add_argument("catalog", help="catalog.json or a project directory")
    s.add_argument("asset", nargs="?", help="table or table.column, e.g. dim_client.birth_date")
    s.add_argument("--down", action="store_true", help="downstream impact instead of upstream lineage")
    s.add_argument("--depth", type=int, default=50)
    s.add_argument("--export", help="write OpenLineage, JSON graph and Mermaid files to this directory")
    s.add_argument("--namespace", default="keystone")
    s.set_defaults(fn=cmd_lineage)

    s = sub.add_parser("report", help="governance assessment of a project or catalog")
    s.add_argument("source", help="project directory or catalog.json")
    s.add_argument("--ontology", help="ontology YAML to include definition findings")
    s.add_argument("-o", "--output")
    s.set_defaults(fn=cmd_report)

    s = sub.add_parser("review", help="show the review queue, or certify / reject / resolve")
    s.add_argument("file")
    s.add_argument("--certify", nargs="+", metavar="ID")
    s.add_argument("--reject", nargs="+", metavar="ID")
    s.add_argument("--certify-above", type=float, metavar="CONFIDENCE")
    s.add_argument("--resolve", metavar="METRIC")
    s.add_argument("--pick", type=int, default=0)
    s.add_argument("--by")
    s.add_argument("--description")
    s.add_argument("--subdomain", help="only show items of this subdomain")
    s.set_defaults(fn=cmd_review)

    s = sub.add_parser("golden", help="run the golden questions (exit 1 unless all pass)")
    s.add_argument("file")
    s.set_defaults(fn=cmd_golden)

    s = sub.add_parser("ask", help="answer a question the way an agent would")
    s.add_argument("file")
    s.add_argument("question")
    s.add_argument("--log-gap", action="store_true", help="record an unanswered question in the file")
    s.set_defaults(fn=cmd_ask)

    s = sub.add_parser("serve", help="run the MCP server for agents on an ontology file, or on the app's workspace")
    s.add_argument("file", nargs="?")
    s.add_argument("--workspace", help="the web app's workspace: the agent can add projects from Git, discover, ask")
    s.add_argument("--transport", default="stdio", choices=["stdio", "sse", "streamable-http"])
    s.set_defaults(fn=cmd_serve)

    s = sub.add_parser("uc-export", help="read-only Unity Catalog export over the REST API (Databricks or OSS)")
    s.add_argument("--url", required=True, help="workspace or server URL, e.g. https://adb-123.azuredatabricks.net")
    s.add_argument("--catalog", nargs="*", help="catalogs to export (default: all visible)")
    s.add_argument("--token-env", default="DATABRICKS_TOKEN", help="environment variable holding the token")
    s.add_argument("-o", "--output", default="uc_export.json")
    s.set_defaults(fn=cmd_uc_export)

    s = sub.add_parser("sql-export", help="read-only catalog export: Synapse dedicated pool, Azure SQL, SQL Server")
    s.add_argument("--server", default="localhost")
    s.add_argument("--port", type=int, default=1433)
    s.add_argument("--database", required=True)
    s.add_argument("--user")
    s.add_argument("--password-env", default="KEYSTONE_SQL_PASSWORD", help="environment variable holding the password")
    s.add_argument("--print-sql", action="store_true", help="print the queries to run yourself instead")
    s.add_argument("-o", "--output", default="sql_export.json")
    s.set_defaults(fn=cmd_sql_export)

    s = sub.add_parser("app", help="run the Keystone web app")
    s.add_argument("--workspace", default="keystone-workspace", help="folder holding connected projects")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--allow-path", action="append", help="server folders the app may read (required off localhost)")
    s.add_argument("--open", action="store_true", help="open the browser")
    s.set_defaults(fn=cmd_app)

    s = sub.add_parser("uc-export-sql", help="print the read-only Unity Catalog export queries")
    s.add_argument("catalog")
    s.set_defaults(fn=cmd_uc_export_sql)

    s = sub.add_parser("schema", help="write the JSON Schema of the Keystone YAML format")
    s.add_argument("-o", "--output", default="schema/keystone.schema.json")
    s.set_defaults(fn=cmd_schema)
    return p


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
