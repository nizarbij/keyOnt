# tests

pytest, no network. Inputs come from `examples/` and `tests/fixtures/` (TMDL edge cases).

| File | Covers |
| --- | --- |
| `test_naming.py` | concept names, metric ids, singulars, layers |
| `test_models.py` | reference example, invalid references, metric rules, YAML round trip, YAML 1.2 booleans |
| `test_catalog.py` | merging, edge dedupe, table resolution, lineage walks, persistence |
| `test_discovery.py` | dbt (both test syntaxes, lineage, sources, exposures, no project file), TMDL (one-line, multi-line, fenced, quoted, descriptions), Unity Catalog (export, live with missing grants, read-only SQL), dictionary, query history |
| `test_dax.py` | DAX to SQL translations and refusals |
| `test_inference.py` | expected sample result, Customer merge and identity, PII, grain, relationship evidence, conflict, constraints |
| `test_review_serving.py` | review queue and blockers, conflict resolution, answers, gaps, French, ambiguity, golden questions before and after review |
| `test_compilers.py` | Metric View YAML, governance SQL, Pages, OSI, Turtle (rdflib), SHACL (pySHACL), OpenLineage |
| `test_governance_cli.py` | governance findings, PII propagation, the CLI end to end |
| `test_realworld.py` | regressions from public dbt projects (jaffle-shop, cal-itp) |
| `test_platforms.py` | regressions from public Power BI, Databricks, Snowflake and Synapse projects |
| `test_formats.py` | business files in CSV, TSV, Excel, JSON, JSON Lines and YAML; false positives |
| `test_mcp.py` | MCP tools through the real SDK (skipped if `mcp` is not installed) |
