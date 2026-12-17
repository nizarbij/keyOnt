# examples (sample data, fictional bank)

- `retail_lending.yaml`: hand-written reference ontology in the Keystone format. Shows every
  construct: bilingual labels, identity and match keys, bindings with grain, PII, relationships
  with join keys, a certified metric, a metric in conflict, constraints, a rule, events, an
  action needing approval, a context note and golden questions (one meant to be refused).
- `sample_project/`: a small fake customer project to run discovery on.
  - `keystone.yml`: plug-in config (domain, owner, default catalog, golden questions).
  - `dbt/`: project file, sources (bronze), 7 models with SQL and YAML, tests in old and new
    syntax, an exposure (dashboard).
  - `powerbi/LendingKPIs.SemanticModel/`: TMDL with one-line and multi-line measures, and two
    measures (`Active Clients`, `Active Customers`) that define the same metric differently.
  - `unity_catalog/lending_export.json`: what the `keystone uc-export-sql` queries return:
    tables, columns, tags, keys, table and column lineage.
  - `dictionary/data_dictionary.csv`: business terms with FR labels, synonyms, units, owners.
  - `query_history/query_history.csv`: queries with counts.

Expected discovery result: 5 concepts (Customer merges 3 tables), 4 relationships,
3 metrics, 1 conflict. Planted governance issues the report must find: PII without a catalog
tag (`email`, `sin`, bronze `birth_date`), a measure using a column that does not exist
(`last_login_date`), silver tables without an owner.
