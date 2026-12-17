# keystone package

| Path | Purpose |
| --- | --- |
| `models.py` | Pydantic models of the ontology (eight layers). Reference checks on load, `lint()` for warnings. |
| `catalog.py` | Metadata graph: typed assets and edges, merge across sources, lineage walks. |
| `naming.py` | Slugs, concept names (prefix/suffix stripping, synonyms, singular), metric ids, layers. |
| `loader.py` | Load and dump Keystone YAML (YAML 1.2 booleans, compact style). |
| `semantic.py` | Join trees and dimensions derived from an ontology; shared by compilers and serving. |
| `serving.py` | What agents call: `resolve_term`, `describe`, `traverse`, `get_metric`, `compile_query`, `answer`, `report_gap`, `run_golden`. |
| `governance.py` | Governance assessment of a catalog (and ontology): stats and findings. |
| `cli.py` | The `keystone` command. |
| `discovery/` | Read-only readers that fill a `Catalog`. |
| `inference/` | Turn a `Catalog` into a draft `Ontology`. |
| `review/` | Review queue, certification, conflict resolution. |
| `compilers/` | One ontology (or catalog) in, one native format out. |
| `mcp/` | MCP server for agents. |
