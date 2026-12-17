# discovery

Read-only readers. Each writes assets and edges into a `Catalog`; none writes anywhere else.
`discover(root)` finds inputs by content, in this order: catalog exports (they own fully
qualified names), dbt, Power BI, then dictionaries and query logs (which resolve short names).

| File | Reads | Produces |
| --- | --- | --- |
| `config.py` | optional `keystone.yml` | domain, owner, default catalog, synonyms, golden questions |
| `sql_server.py` | live `sys` catalog views: Synapse dedicated pool, Azure SQL, SQL Server (`keystone sql-export`) | tables, columns, descriptions, keys, distribution, sensitivity classifications, masking and RLS policies, view and stored-procedure lineage |
| `tabular.py` + `dictionary.py` | any CSV, TSV, Excel, JSON, JSON Lines or YAML file, EN or FR headers | glossaries, dictionaries, column inventories, lineage mapping sheets (query logs via `query_history.py`) |
| `unity_catalog_rest.py` | Unity Catalog REST API (Databricks or OSS server), `keystone uc-export --url` | the same export as `unity_catalog.py`, plus formats, storage locations, volumes, view lineage |
| `unity_catalog.py` | live (DB-API cursor) or JSON export of `information_schema` and `system.access` lineage | tables, columns, comments, platform owner, tags to classification, PK/FK, table and column lineage |
| `dbt.py` | `dbt_project.yml`, every `.yml` (models, sources, exposures), every model `.sql` | tables with layer and owner, columns, tests, FK references, lineage from `ref()` and `source()`, dashboards |
| `metric_views.py` | Databricks metric views as YAML or `CREATE VIEW ... WITH METRICS` | metrics (AGG and fields inlined; window measures kept native), join relationships, fields |
| `snowflake.py` | Cortex Analyst semantic models, `CREATE SEMANTIC VIEW` (also dbt `semantic_view` models) | metrics, keys, relationships, synonyms, verified queries as golden questions |
| `ddl.py` | SQL DDL: Synapse / T-SQL, Snowflake, Databricks | tables, columns, keys, FKs, comments, MS_Description, distribution, external locations, CTAS lineage, masking and row-access policies |
| `dbt_semantic.py` | dbt Semantic Layer: column `entity:` / `dimension:`, model and top-level `metrics:`, legacy `semantic_models:` | metrics compiled to SQL (simple, ratio, derived) or kept as MetricFlow, identity from primary entities, references from foreign entities |
| `powerbi.py` | PBIP / TMDL and model.bim (TMSL) | semantic model, measures (DAX, format, line), columns, relationships, measure-to-column usage, unresolved references |
| (see `tabular.py`) | data dictionaries | glossary terms (EN/FR labels, definitions, synonyms, owner), column enrichment (unit, classification) |
| `query_history.py` | CSV or JSON export of query history | join edges with counts, table popularity |

Edge cases handled (tests in `tests/test_discovery.py`):
- dbt 1.8+ `data_tests:` with arguments under `arguments:`; older `tests:` with arguments inline.
- dbt projects without `dbt_project.yml`; custom schemas from folder `+schema` config.
- TMDL measures on one line, multi-line (continuation lines indented deeper), or fenced with
  three backticks; property lines end the expression; `///` descriptions; quoted names where
  two single quotes escape one.
- Jinja in source `database:` resolved from project `vars`; `{{ doc() }}` descriptions resolved from `{% docs %}` blocks.
- Unity Catalog grants missing on `system.access` tables: the export continues and reports it.

Not yet: dbt `manifest.json` (exact schema names when `generate_schema_name` is overridden),
Snowflake, Purview and Glue readers (Phase 2), Confluence and SharePoint glossaries.
