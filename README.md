# Keystone

Plug-and-play ontology for analytics. Keystone connects read-only to what a data team already
has (dbt, Power BI, Unity Catalog, data dictionaries, query history), builds a **metadata graph**
of it (owners, tags, PII, tests, table and column lineage), drafts a **business ontology** from
that graph with evidence and confidence on every item, and compiles the certified result into
Databricks, OSI, OWL/SHACL and OpenLineage. Agents use it through an MCP server.

- Product proposal: [docs/proposal.md](docs/proposal.md)
- Clickable prototype: open [prototype/index.html](prototype/index.html) in a browser
- Project context, design rules, roadmap: [CLAUDE.md](CLAUDE.md)

## Quick start

```
python -m venv .venv && .venv/Scripts/activate      # Windows; source .venv/bin/activate elsewhere
pip install -e ".[dev]"
pytest

keystone discover examples/sample_project -o draft.yaml --catalog catalog.json --report governance.md
keystone review draft.yaml                           # queue: conflicts first, then by impact
keystone review draft.yaml --resolve active_customers --pick 0 --by "Head of credit risk analytics"
keystone review draft.yaml --certify-above 0.75
keystone golden draft.yaml                           # exit 1 unless every golden question passes
keystone ask draft.yaml "What is the 30+ day delinquency rate on mortgages by branch region?"
keystone compile draft.yaml --target databricks -o out/      # Metric Views, comments and tags, Pages
keystone compile draft.yaml --target owl -o out/             # OWL + SKOS + SHACL (Turtle)
keystone compile draft.yaml --target osi -o out/
keystone lineage catalog.json lending.bronze.core_loans --down   # impact analysis
keystone lineage catalog.json --export out/                       # OpenLineage, JSON graph, Mermaid
keystone report catalog.json --ontology draft.yaml               # governance assessment
keystone serve draft.yaml                                        # MCP server for agents (stdio)
keystone uc-export-sql lending        # read-only SQL a customer can run themselves for discovery
keystone uc-export --url https://<workspace> --catalog lending     # live Unity Catalog (REST, read-only)
keystone sql-export --server <host> --database dw --user reader    # live Synapse / Azure SQL / SQL Server
```

## Web app

```
pip install -e ".[app]"
keystone app --open                 # http://127.0.0.1:8765, projects kept in ./keystone-workspace
```

Connect a project (a folder on the machine, or uploaded files and zip archives), then:

| Screen | What it is for |
| --- | --- |
| Overview | what discovery read, counts, certification progress, golden questions, governance summary |
| Ontology | concept graph (neighbourhood view on large models) and concept / metric details with evidence |
| Review | the queue: certify, reject, resolve conflicting definitions side by side, bulk certify |
| Governance | coverage figures and ranked findings |
| Lineage | upstream lineage and downstream impact of any table, column, measure or dashboard |
| Ask | answer a question the way an agent would; golden questions; knowledge gaps |
| Publish | generated Databricks, OSI, OWL/SHACL and lineage files, downloadable |
| Activity | audit trail: every discovery run and review decision, with the reviewer's name |

Off localhost the app does not read server folders unless `--allow-path` names them (uploads only).
There is no login yet: run it locally or behind your own authentication.

## What a customer gets from one discovery run

| Output | Contents |
| --- | --- |
| `draft.yaml` | Concepts (clustered tables, identity key, match attributes, bindings with grain), properties (types, enums, units, PII, FR/EN labels), relationships with join keys, metrics translated from DAX to SQL, conflicts, constraints from tests. Every item cites its sources. |
| Inputs read | dbt (incl. Semantic Layer), Power BI (TMDL, model.bim, RLS), Databricks metric views and Unity Catalog (export, REST), Snowflake semantic models and views, SQL DDL (Synapse, Snowflake, Databricks), live SQL Server family, and business files in CSV, Excel, JSON or YAML (glossaries, dictionaries, inventories, lineage sheets, query logs). |
| `catalog.json` | The metadata graph: every table, column, measure, test, dashboard and glossary term, with owners, tags, classifications, descriptions per source, and lineage edges (table and column). |
| `governance.md` | Coverage numbers (documentation, ownership, tested keys, lineage) and ranked findings: untagged or unpropagated PII, broken measure bindings, conflicting definitions, missing owners. |

## Structure

```
docs/          proposal
prototype/     clickable HTML demo
schema/        JSON Schema of the Keystone YAML format (generated: keystone schema)
examples/      reference ontology + sample project (dbt, Power BI, UC export, dictionary, query log)
src/keystone/  catalog, discovery, inference, review, serving, compilers, governance, mcp, cli
tests/         pytest suite (no network)
```

## Status

Phase 1 plug-in MVP built and tested on the sample project. Not yet run against a real customer
project; vendor output formats (Metric View YAML, OSI, OpenLineage facets) are best-effort
sketches to validate against current vendor docs. See `CLAUDE.md` for what is next.
