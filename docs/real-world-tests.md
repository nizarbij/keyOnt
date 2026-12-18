# Real-world test runs

Keystone run against public dbt projects to find what the sample project could not.
Each problem found has a regression test in `tests/test_realworld.py`, with small hand-written
fixtures in `tests/fixtures/realworld/` (regenerate with `python tests/fixtures/make_realworld.py`).

## Projects (16 Dec 2026)

| Project | Size | Result after fixes |
| --- | --- | --- |
| [dbt-labs/jaffle-shop](https://github.com/dbt-labs/jaffle-shop) | 13 models, 26 tests, dbt Semantic Layer (current spec) | 6 concepts, 4 relationships, 23 metrics (20 compiled to SQL, 3 kept as MetricFlow), 1 s |
| [cal-itp/data-infra](https://github.com/cal-itp/data-infra) `warehouse/` | 631 models, 1,287 tests, 849 tables, 7,347 columns | 243 concepts in 11 subdomains, 115 relationships (12 many-to-many), 1,013 constraints, about 8 s |

`dcaribou/transfermarkt-datasets` could not be checked out on Windows (file names NTFS rejects).

## What broke, and the fix

| Found in | Problem | Fix |
| --- | --- | --- |
| cal-itp | `accepted_range` with date bounds (`DATE'2021-04-16'`) crashed the whole run | bounds accept literals; one bad item is skipped and reported, never fatal |
| cal-itp | malformed YAML entries (strings in `models:`) | skipped with a log line |
| jaffle-shop | metrics defined in the dbt Semantic Layer were ignored (0 metrics) | new reader `discovery/dbt_semantic.py`, current and legacy specs |
| jaffle-shop | `metricflow_time_spine` became a concept | time spines excluded; `exclude_tables` in `keystone.yml` |
| jaffle-shop | a test pointing at a staging table duplicated a relationship | relationship ends move to the concept's primary binding |
| cal-itp | bridge tables (`bridge_a_x_b`) became concepts | they become `n..n` relationships with `via:` |
| cal-itp | 147 concepts had no identity: keys tested `unique` only, composite keys, keys named `key` | identity rules: PK, unique+not_null, dbt entity, unique, composite grain, name |
| cal-itp | aggregates and reports without any key became concepts | not modelled; listed as a finding ("add a key to model this") |
| cal-itp | 348 concepts in one flat list | subdomains from `mart_<x>` schemas and folders; `keystone review --subdomain` |
| cal-itp | `time_series` singularised to `TimeSery` | invariant plurals |
| cal-itp | source databases written as Jinja (`{{ env_var(..., var(...)) }}`) | resolved from project `vars`, else the default catalog |
| cal-itp | descriptions as doc blocks (`{{ doc("x") }}`) | `{% docs %}` blocks from `.md` files resolved |
| cal-itp | 1,044 governance findings, 631 of them "no owner" | categories above 25 items collapse into one systemic finding |
| jaffle-shop | domain from folder `jaffle-shop` gave invalid SQL view names | domains slugged |
| jaffle-shop | "food revenue %" matched `food_revenue` | `%` and "percent" match `pct` |
| jaffle-shop | "revenue growth month over month" answered with `revenue` | metrics ranked by question coverage; partial matches need two words |
| jaffle-shop | "new customer orders" filtered on "new" twice | filters already expressed by the metric's name are dropped |
| jaffle-shop | a metric not compiled to SQL could be answered | status `uncompiled`, no SQL |
| fixture | a grouping not reachable from the metric was silently dropped | reported as an ambiguity, never dropped |

## Still open

- Aggregates with a declared composite grain (`CapitalExpensesByMode`) are still concepts; a
  curator should decide, or list them in `exclude_tables`.
- Cumulative, conversion and time-offset metrics stay in MetricFlow form.
- cal-itp declares no owners in dbt `meta`; ownership lives in its `+labels`. Reading custom
  label conventions is a per-customer setting to add.
- No Power BI or Unity Catalog in these projects: covered in the second round below.

## Second round: Power BI, Databricks, Snowflake, Synapse (16 Dec 2026)

Regression tests in `tests/test_platforms.py`, fixtures from `tests/fixtures/make_platforms.py`.

| Platform | Project | Result after fixes |
| --- | --- | --- |
| Power BI (TMDL) | [RuiRomano/pbip-demo-agentic](https://github.com/RuiRomano/pbip-demo-agentic) | 4 concepts (Sale as a fact), role-playing order / delivery dates, 15 metrics (10 in SQL), 2 RLS roles |
| Power BI (TMDL) | [gusbavia/city-sustainability-scorecard](https://github.com/gusbavia/city-sustainability-scorecard) | 223 measures: 117 presentation, 106 metrics |
| Power BI (model.bim) | [data-goblin/powerbi-macguyver-toolbox](https://github.com/data-goblin/powerbi-macguyver-toolbox) | 57 models, 2,452 measures (1,054 presentation); 54% of business metrics to SQL |
| Databricks metric views | [databricks-solutions/uc-semantics-patterns](https://github.com/databricks-solutions/uc-semantics-patterns) | 15 views, 92 measures, 62 metrics (20 SQL, 42 kept native: windows), 6 relationships |
| Snowflake | [Snowflake-Labs/sfguide-getting-started-with-cortex-analyst](https://github.com/Snowflake-Labs/sfguide-getting-started-with-cortex-analyst) | 3 concepts (composite grain), 4 metrics with synonyms, 2 verified queries as golden questions |
| Snowflake | [Snowflake-Labs/dbt_semantic_view](https://github.com/Snowflake-Labs/dbt_semantic_view) | 8 semantic views parsed, 9 metrics (toy tables: no concepts, correctly) |
| Synapse | [Azure-Samples/Synapse](https://github.com/Azure-Samples/Synapse) | 38 tables, 558 columns; NYC taxi and Contoso star schemas recovered without any FK |
| Synapse workspace | [ragsragsrags/WideWorldImportersELT_AzureSynapseAnalytics](https://github.com/ragsragsrags/WideWorldImportersELT_AzureSynapseAnalytics) | not read: see below |

| Found in | Problem | Fix |
| --- | --- | --- |
| macguyver toolbox | `model.bim` (TMSL JSON) not read | `parse_bim` |
| pbip demo | row-level security roles ignored | roles read (TMDL and bim) as `policy` assets that `secure` tables |
| pbip demo | snippet folder read as a model; real model inside a hidden folder | a model root holds `model.tmdl` / `database.tmdl` or is `*.SemanticModel` |
| all Power BI | only 18% of DAX translated: most measures were formatting, colours, SVG | measures classified `metric` / `presentation`; VAR/RETURN, SWITCH, NOT, ISBLANK, IN, == |
| pbip demo | `CALCULATE([Sales Amount], filter)` dropped the filter | referenced measures re-translated from DAX under the filter |
| pbip demo | Power BI-only model gave 0 concepts | identity from `isKey` and relationship targets; keyless tables that reference others are fact concepts |
| pbip demo | "sales last year" answered with plain sales; "this quarter" ignored | time comparisons are tokens (picks `Sales Amount (LY)`); period filters reported |
| uc-semantics-patterns | compiler wrote `dimensions:`; official v1.1 files use `fields:` and `rely` | compiler follows the official files |
| uc-semantics-patterns | existing metric views not read | new reader; `AGG()` and field names inlined; window measures kept native |
| cortex analyst | Snowflake semantic models and semantic views not read | new reader; verified queries become golden questions |
| cortex analyst | "lowest daily revenue" answered with the total | analytical intents (lowest, top, cumulative, rank) flagged |
| Synapse | bracketed T-SQL types, external tables, CTAS, MS_Description | DDL reader handles them; CTAS read as lineage |
| Synapse | no foreign keys: star schemas invisible, facts dropped | name-based links (role-aware: pickup / dropoff), confidence 0.45, labelled |
| cal-itp | name links on a project with declared tests: 283 false links (`_key`, `ntd_id`) | `link_by_name: auto` only when a project declares no relationships |
| cal-itp | a column named `key` crashed naming; IndexError escaped isolation | fixed; any exception on one item is skipped and reported |

Product findings:
- Synapse pipelines in this workspace are metadata-driven (generic datasets, ForEach over a
  config file, stored procedures): the pipeline JSON holds almost no lineage. The proposal's
  "pipeline JSON gives lineage" holds only for static pipelines; plan on Purview or runtime
  OpenLineage for Synapse, or parse the stored procedures.

## Live Unity Catalog (unitycatalog/unitycatalog:v0.8.0 in Docker)

New `keystone uc-export --url <server or workspace>`: read-only GETs on `/api/2.1/unity-catalog`
(the same API as Databricks), written in the export format discovery already reads.
Run against the official sample catalog plus a `lending` schema created for the test:
7 tables, 19 columns, 2 volumes, view lineage; 2 personal-data findings on live data.

| Found | Fix |
| --- | --- |
| `view_dependencies` comes back empty from the server | lineage parsed from `view_definition`, labelled as parsed |
| No constraints in the OSS server: `dim_client` had no key | a non-nullable column documented as an identifier is a key (labelled) |
| Verb "has client golden" for a column that is the target's own key | verb "has customer" |
| View `v_client_balance` named `VCustomerBalance` | `v_` / `vw_` prefixes stripped for views only |

Not covered by the OSS server: tags, Databricks system lineage tables (`information_schema`
and `system.access` export from `keystone uc-export-sql` covers them on Databricks).

## Live SQL Server family (SQL Server 2022 Developer in Docker; same `sys` views as Synapse dedicated)

New `keystone sql-export --server --database --user` (driver: `pip install "keystone-ontology[sqlserver]"`)
or `--print-sql` for a customer to run the queries themselves. Each query runs on its own:
on SQL Server the Synapse-only `pdw_` distribution views fail and are reported, nothing else stops.
Test database: the NYC taxi star schema with PKs (one composite), one FK, MS_Description,
dynamic data masking, a row-level security policy, a view, a sensitivity classification and a
stored procedure loading the fact from staging.

| Found | Fix |
| --- | --- |
| Stored procedures do the loads in Synapse ELT: no lineage from pipeline JSON | written tables (INSERT, UPDATE, MERGE, SELECT INTO, CTAS) derive from read tables |
| `TRUNCATE TABLE stg.x` made the staging table a target and removed it as a source | TRUNCATE is cleanup, not lineage |
| Sensitivity classifications ignored | `sys.sensitivity_classifications` read; personal information types mean PII |
| PII finding named Unity Catalog for a SQL Server column | names the platform; platform classifications count as classified |
| Composite primary key read as two keys | kept as the binding grain |

Not tested live: a real Synapse dedicated pool (billed Azure resource); its specific views
(`sys.pdw_table_distribution_properties`) are in the export and tested offline.

## Business files in any format (`discovery/tabular.py`)

Glossaries, data dictionaries, column inventories, lineage mapping sheets and query logs are
read from CSV / TSV (any delimiter), Excel (every sheet, title rows skipped), JSON, JSON Lines
and YAML, with English or French headers. Checked on all real repositories above for false
positives: GitHub workflow YAML was read as a glossary (hidden tooling folders now skipped),
Snowflake verified queries were read twice (semantic models are structured files), and configs
whose headers look like lineage sheets but yield nothing are no longer reported. A missing Excel
library is reported instead of silently skipping workbooks.

## Power BI on a SQL star schema (17 Dec 2026)

Through the app's Git plug-in: [amirator/ksa-banking-kpi-powerbi](https://github.com/amirator/ksa-banking-kpi-powerbi)
(Saudi banking KPIs: TMDL, 57 DAX measures, DuckDB SQL star schema) and
[marwan290/retail-basket-powerbi-analytics](https://github.com/marwan290/retail-basket-powerbi-analytics)
(SQL Server star schema, TMDL with a `_Measures` table).

| What broke | Fix |
| --- | --- |
| Banking: 57 measures gave 0 metrics. Keyless facts (month, series, value) were read as many-to-many link tables | a table with amounts (a column a measure aggregates, or decimal / floating point) is a fact, not a link table |
| `CREATE TABLE x AS [WITH ...] SELECT` gave no columns; CTE names (`bounds`, `s`) and `read_csv(...)` became tables | output columns read from the SELECT list; CTEs and table functions are not lineage sources |
| Two data CSVs read as query logs: their `statement` column is a financial statement (Assets, Liabilities) | a query log needs SQL in its statement column |
| Power BI names imported tables `schema table`: concepts `DwDimProduct`, `DwFactOrder` | the schema word is dropped when the table name has underscores: `Product`, `Order`, bound with the SQL table |
| Auto date/time tables (`LocalDateTable_<guid>`) became concepts | excluded, with tables that only hold measures |
| Measures on `_Measures` skipped or bound to Date (`CALCULATE([Total Revenue], SAMEPERIODLASTYEAR(...))`) | bound to the table they iterate, then to the measures they build on, then to their columns |

Result: banking 6 concepts, 6 relationships, 57 metrics (was 3, 3, 0); retail 8 concepts named like the
business (Order, Product, User…), each bound to its Power BI and SQL tables, 19 metrics (was 9).
jaffle-shop, Contoso PBIP, cal-itp and the house-format demo give the same ontology as before.

## A SQL Server warehouse kept as scripts (17 Dec 2026)

[DataWithBaraa/sql-data-warehouse-project](https://github.com/DataWithBaraa/sql-data-warehouse-project):
bronze / silver / gold schemas, load procedures, the gold star schema as views, a Markdown data
catalog, the source CSV extracts in the repo. Discovery found 12 tables, the ontology one wrong concept.

| What broke | Fix |
| --- | --- |
| `CREATE VIEW` not read: the gold star schema (dim_customers, dim_products, fact_sales) was invisible | views read: columns from the SELECT list, lineage from FROM / JOIN |
| Load procedures in `.sql` files ignored; live exports paired every written table with every read one | `CREATE PROCEDURE` read; each written table derives from what its own statement reads |
| Schema names `bronze` / `silver` / `gold` did not set the layer | layer from the schema name, then the table name |
| Silver copies of source tables became concepts (`PxCatG1v2`, keyed by a column named `id`) | with a gold layer, silver tables without real key evidence stay in the lineage; tested ones (dbt staging) stay concepts |
| Dimensions with both `customer_id` and `customer_key`: the source id won, facts did not link | the warehouse key (`_key`) wins: Sale links to Customer and Product |
| `data_catalog.md` ignored (Markdown tables are skipped as documents) | Markdown data catalogs read: a heading names the table, 'Purpose:' describes it, the pipe table its columns and types |
| Source CSV extracts reported as house layouts: their sample rows would have gone to Copilot | a file whose columns are those of a known table is data: skipped, never sampled |

Result: Customer, Product, Sale; Sale → Customer, Sale → Product; definitions, column descriptions and
types from the catalog; lineage bronze → silver → gold. jaffle-shop, jaffle-sl-template and Contoso are
unchanged; cal-itp keeps 240 of 255 concepts (15 untested staging-only tables are now lineage).

## Platform and accesses: an Azure banking lakehouse (18 Dec 2026)

[SykamVenkata/azure-banking-risk-lakehouse](https://github.com/SykamVenkata/azure-banking-risk-lakehouse):
Terraform on Azure (ADLS, Databricks, access connector, Key Vault, Data Factory, Azure OpenAI, Log
Analytics, role assignments), a Databricks Asset Bundle, Unity Catalog SQL (grants, PII masks, row filters,
tags), a Data Factory pipeline, data contracts, a metrics catalog, a Power BI project, GitHub Actions.
Also run for the platform alone: GoogleCloudPlatform/microservices-demo (Kubernetes, Helm, Terraform),
Azure-Samples/modern-data-warehouse-dataops (Bicep, Azure DevOps, Data Factory, Terraform for Fabric).

| What was missing | Fix |
| --- | --- |
| `GRANT ... ON CATALOG / SCHEMA / EXTERNAL LOCATION` not read; `USE CATALOG banking` ignored | grants read for SQL (Unity Catalog, Snowflake, SQL Server, PostgreSQL); catalogs, schemas, external locations and storage credentials become platform assets that contain their tables, so rights are inherited |
| Databricks `SET MASK`, `SET ROW FILTER`, `SET TAGS` not read | masks and row filters become policies with the groups their function checks (`is_account_group_member('pii-readers')`); `pii` tags mark personal data |
| Azure role assignments were resources, not rights | principal (managed identity of the Data Factory, a group, a variable), role and scope read from Terraform and Bicep; also Databricks grants and permissions, Key Vault access policies |
| `databricks.yml` read as a glossary | Asset Bundles read: jobs, tasks, job clusters with their `data_security_mode`, targets, permissions |
| Power BI tables imported from CSV had no link to the gold tables | matched by name (DimCustomer to banking.gold.dim_customer), marked as such |
| A CI that only runs `terraform validate` counted as deploying 18 resources | pipelines without a deploying command are marked *validates* |

Result: 26 platform items, 5 principals, 12 grants, a PII mask and a row filter; "who can see customer
names" answers bi-analysts, risk-analysts and data-engineers (inherited from the gold schema and the
catalog), names masked unless pii-readers, each with file and line. Not read yet: `metrics/metrics.yml`
(SQL definitions of the Power BI measures, so NPL ratio stays "DAX, not compiled") and the data contracts.
