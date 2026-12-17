# Keystone (keyOnt)

Keystone is a plug-and-play ontology product for analytics teams. It connects read-only
to an existing data project (Git repos, catalogs, BI models, data dictionaries, query logs),
discovers its metadata into a metadata graph, infers a business ontology from it, and publishes
it natively to Databricks (Unity Catalog Metric Views, comments and tags, Pages), open formats
(OSI, OWL, SKOS, SHACL, OpenLineage) and, later, Snowflake, Azure and AWS.

Full product proposal: `docs/proposal.md`. Clickable demo of the end-to-end flow:
`prototype/index.html` (open it in a browser).

## Core ideas (do not drift from these)

- **Compile, don't federate.** One source of truth: the Keystone YAML ontology in Git.
  Every target format is generated from it by a compiler. Never hand-edit generated output.
- **Discover, don't model.** Discovery reuses what the team already built: dbt YAML and SQL,
  Power BI TMDL, Unity Catalog metadata and lineage, query history, data dictionaries.
  Humans certify; they do not author from scratch.
- **Two artifacts, two audiences.** The metadata graph (`catalog.json`) holds everything harvested,
  for governance and lineage. The ontology (`*.yaml`) holds business meaning, for review and agents.
  Column-level evidence stays in the catalog so the ontology stays reviewable.
- **Never merge conflicting definitions silently.** Two definitions of one metric become
  a `conflict` for the domain owner, never an average or a pick. Resolving keeps the loser
  as a documented note.
- **Every inferred item keeps its evidence** (source file and line, test, catalog object or
  query count) and a confidence score between 0 and 1.
- **Refuse rather than guess.** Agents get a knowledge gap or an explicit ambiguity, never an
  invented metric or a silently chosen dimension. One labelled exception: a plain count of one
  concept ("how many agencies") is answered as `derived` (distinct identity key on its primary
  binding), because the reviewed identity already defines it; any other word keeps it a gap.
- **Tested meaning.** Golden questions (business questions with expected metric and
  filters) run in CI on every change (`keystone golden` exits 1 unless all pass).
- **Read-only by default.** Discovery never copies data rows; only metadata. Writes to a
  platform happen only on an explicit publish of compiled output.

## The eight layers of the model (`src/keystone/models.py`)

1. Concepts (classes, properties, inheritance via `parent`, FR/EN labels, synonyms)
2. Identity and bindings (`identity_key`, `identity_match`, bindings with layer and grain)
3. Metrics (SQL or DAX, grain, alternatives when in conflict; OSI-compatible)
4. Rules and constraints (SHACL-style; from dbt tests and catalog keys)
5. Events and actions (state lists, governed actions with approval) - modelled, not yet executed
6. Knowledge (context notes with source and author)
7. Governance (owner, stewards, version, status: draft | certified | rejected | conflict | deprecated)
8. Serving and observability (golden questions, knowledge gaps, MCP server)

## Repository layout

```
docs/proposal.md                  product proposal
prototype/index.html              clickable demo of the full flow
schema/keystone.schema.json       JSON Schema of the YAML format (generated: keystone schema)
examples/retail_lending.yaml      hand-written reference ontology (every construct)
examples/sample_project/          fake customer project: dbt, Power BI, UC export, dictionary, query log
src/keystone/
  models.py       Pydantic ontology model: source of truth in code; reference checks + lint
  catalog.py      metadata graph: assets, typed edges, lineage walks (upstream / downstream)
  naming.py       slugs, concept names, metric ids, medallion layers, synonyms
  loader.py       YAML load (YAML 1.2 booleans) and dump (compact, review state last)
  semantic.py     join trees and dimensions shared by compilers and serving
  serving.py      resolve_term, describe, traverse, get_metric, compile_query, answer, golden runner
  governance.py   governance assessment: coverage stats and ranked findings
  cli.py          the keystone command
  discovery/      read-only readers -> Catalog: dbt, dbt_semantic, powerbi (TMDL, model.bim, RLS),
                  unity_catalog, metric_views (Databricks), snowflake (semantic models and views),
                  ddl (Synapse/T-SQL, Snowflake, Databricks DDL, masking and RLS policies),
                  unity_catalog_rest (live UC), sql_server (live Synapse / Azure SQL / SQL Server),
                  tabular + dictionary + query_history (CSV, Excel, JSON, JSON Lines, YAML)
                  documents (Markdown, text, Word passages -> knowledge snippets)
                  layouts (the project's own file layouts mapped onto Keystone fields: keystone.layouts.yml)
  inference/      Catalog -> draft Ontology (concepts, relationships, metrics, constraints, dax_to_sql,
                  snippets: document passages naming an item become its notes)
  review/         queue, certification blockers, bulk certify, conflict resolution
  compilers/      databricks, osi, owl (OWL+SKOS+SHACL), lineage (OpenLineage, graph, Mermaid)
  mcp/server.py   MCP server exposing serving.py to agents (optional dependency)
  editing.py      edit any item or the whole file (validated as a whole); rename follows references;
                  diff + carry_over keep people's edits and decisions on rediscovery
  i18n.py         language detection for bilingual definitions (en / fr)
  discovery_agent.py  tools for the discovery agent (Copilot via MCP): list unrecognised layouts, test and
                  save a mapping; the agent sees field names and short samples, never code
  usage.py        usage log of answers (web app and MCP): health, insights, 30-day coverage, contributors
  app/            web app: workspace.py (journey: needs, plug in, discover; audit trail), server.py (FastAPI),
                  static/ (no build step; i18n.js EN/FR; vendor/ Cytoscape.js + fcose, Lucide icon sprite,
                  licences alongside; rebuild icons with scripts/build_icons.py)
tests/            pytest, no network; inputs from examples/ and tests/fixtures/
```

## Commands

```
pip install -e ".[dev]"
pytest
keystone discover examples/sample_project -o draft.yaml --catalog catalog.json --report governance.md
#   expect 5 concepts, 4 relationships, 3 metrics (1 conflict)
keystone validate examples/retail_lending.yaml
keystone compile examples/retail_lending.yaml --target osi
keystone compile examples/retail_lending.yaml --target databricks --base Loan
keystone review | golden | ask | lineage | report | serve | uc-export-sql | schema   (see --help)
```

## Lessons from real projects (see docs/real-world-tests.md)

- A concept needs identity criteria (key, unique test, dbt entity or composite grain). Keyless
  tables are reported, not modelled. Bridge tables are many-to-many relationships, not concepts.
- Never let one bad item stop a run: skip it and report it in the log or findings.
- Never silently drop part of a question (a filter, a grouping, a time offset): report it.
- Large projects need subdomains and summarised findings to be reviewable.
- Power BI measures are mostly presentation (formatting, colours, SVG): classify before translating.
- Identity comes in many forms: tests, PK, `isKey`, relationship targets, composite keys, facts.
- Name-based links only when a project declares no relationships (`link_by_name: auto`).
- Vendor formats: follow official examples (Databricks metric views use `fields:` and `rely`).
- Live exports run each catalog query on its own: a platform without a view must not stop the rest.
- In Synapse, lineage lives in stored procedures, not pipeline JSON.
- Business files can be any format; classify by headers, and report a file only when it yields metadata.

## Roadmap

- **Phase 1 (months 0-3), plug-in MVP: built.** dbt + TMDL + Unity Catalog + dictionary + query
  history discovery; concept, relationship, metric and constraint inference; DAX to SQL; review
  queue; Metric Views, governance SQL, Pages, OSI, OWL/SHACL, OpenLineage; MCP server.
  **Next:** pilot on one real project. Gate: 80% of drafts certified without edits.
  Open items: dbt `manifest.json` reader (resolves `generate_schema_name`), publishing through
  the Databricks APIs instead of SQL files, LLM-drafted definitions citing sources
  (`inference/definitions.py`), validating vendor formats against current docs.
- **Phase 2 (3-6):** Snowflake semantic views, Purview / Fabric IQ, Glue / DataZone readers and
  compilers, identity resolution, visual review UI.
- **Phase 3 (6-12):** executing governed actions, learning loop from the gap queue, drift
  detection, domain packs (banking, insurance), OWL/RDF import.

## Conventions

- Python 3.11+, Pydantic v2, PyYAML. Core has no other dependency; extras: `dev` (pytest,
  rdflib, pyshacl, mcp), `databricks`, `xlsx`, `mcp`. No network calls in tests.
- Type hints everywhere; small pure functions; readers write into a `Catalog`, never elsewhere.
- Asset ids are typed and fully qualified: `table:lending.gold.dim_client`,
  `column:lending.gold.dim_client.segment`, `measure:LendingKPIs.Active Clients`.
- Generated identifiers: concepts PascalCase (`Customer`), metrics snake_case (`active_customers`).
- Labels are bilingual where known: `{en: ..., fr: ...}`.
- Discovery recognises inputs by content, not file name; add a fixture under
  `examples/sample_project` (or `tests/fixtures`) for any new reader, and keep the expected
  sample result (5 concepts, 4 relationships, 3 metrics, 1 conflict) unless you update it everywhere.
- Personal data (classification `PII`) is never exposed as a metric dimension.
- Generated SQL/YAML for vendor targets is a best-effort sketch until validated against the
  vendor's current docs; it carries a header comment saying so.
- Run `pytest` before every commit.
