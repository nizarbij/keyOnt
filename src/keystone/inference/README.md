# inference

From the metadata graph to a draft ontology. Every item carries evidence and a confidence.

| File | Does |
| --- | --- |
| `concepts.py` | Clusters silver and gold tables into concepts (strip `dim_`, `fct_`, `crm_`, `core_`, `_monthly`, `_master`...; synonyms `client` to `customer`; singular; PascalCase). Gold ranks first. Identity key from `unique` + `not_null` tests or a primary key, else `<concept>_id`. Identity-match attributes (email, SIN) from secondary bindings. Snapshot tables get a grain (`[loan_id, snapshot_month]`). Properties with types, enums from `accepted_values`, units, PII, FR labels. Definitions from the dictionary, else table descriptions. |
| `relationships.py` | Links from FK constraints, dbt `relationships` tests, Power BI relationships and frequent joins. Agreeing sources merge evidence and raise confidence. Joins between two bindings of one concept count as identity evidence instead. |
| `metrics.py` | Metrics from DAX measures, ids normalised (`Active Clients` and `Active Customers` both become `active_customers`). Different expressions under one id make a `conflict`. Flags measures that use columns missing from the catalog. Dictionary metric terms add labels and owners. |
| `constraints.py` | dbt tests and catalog primary keys become constraints. |
| `dax_to_sql.py` | Parser for the common DAX subset; unsupported DAX raises and the metric stays `language: dax`. |

Not yet: `definitions.py` (LLM-drafted definitions from comments, READMEs and dictionaries, citing sources).
