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

Step-by-step guide, in the app (**How to use**) and here: [English](src/keystone/app/guide/en.md) · [Français](src/keystone/app/guide/fr.md). Section 8 shows the app in SharePoint (Embed web part or a link) and Teams; [examples/sharepoint_embed_test.html](examples/sharepoint_embed_test.html) tries the embed locally first.

The app follows the build journey of the prototype, then serves what was built:

| Step | What it is for |
| --- | --- |
| 1 Needs | the business domain, owner, stewards and the questions the ontology must answer (they become golden questions) |
| 2 Plug in | a Git repository (HTTPS or SSH, optional token used once and never stored), a local folder, or uploaded files and zips |
| 3 Discover | what was found by type: SQL, dbt, Power BI, Excel, CSV, JSON, YAML; what each file yielded |
| 4 Infer | counts, certification progress, golden questions, governance summary |
| 5 Ontology | domain tree, interactive concept graph (Cytoscape.js; neighbourhood view on large models), editable concept and metric pages |
| Edit model | every value of the ontology in YAML: header, concepts and properties, relationships, metrics, constraints, rules, events, actions, golden questions, notes, gaps, or the whole file; create, rename (references follow) and delete (refused while other items depend on it, unless you delete those too). Each save is validated against the whole model and recorded in Activity; editing a certified item sends it back to draft |
| 6 Review | the queue: certify, reject, resolve conflicting definitions side by side, bulk certify |
| 7 Publish | generated Databricks, OSI, OWL/SHACL and lineage files, downloadable |
| Home | every project as a business domain, sized by questions in the last 30 days; company coverage (questions that needed the ontology vs used it) and top contributors |
| Domain | the domain hub: concepts, metrics, metric views, knowledge snippets, agents, certified items and other assets; description; retrieved vs cited over 30 days; review queue |
| Architecture | the whole architecture in 3D (three.js), live: platform (CI/CD, compute and VMs, Kubernetes, network, security, data services, observability), data layers (bronze, silver, gold), BI, Keystone's own steps, ontology, consumers. Orbit, fly to a floor, search, click to trace anything end to end; refreshes itself after discovery or review |
| Claude (every page) | Claude Code on the server, driving Keystone through its MCP tools only: paste a Git URL to plug in and discover it, check the platform, review the accesses, map house layouts, or ask anything; each step streams into the panel and lands in the app |
| Knowledge sources | assets by kind and file, documents read, discovery log, Refresh |
| Ask, Health, Insights | answer a question as an agent would; which items agents retrieve and cite; what to fix next |
| Governance, Lineage, Activity | coverage and findings; upstream lineage and downstream impact; the audit trail with reviewer names |

Rediscovery keeps what people did: edited, created and deleted items, review decisions, notes, gaps and golden questions survive a new discovery run; the rest is refreshed from the sources.

The interface is in English and French (switch in the sidebar, or `?lang=fr`). Concepts carry
definitions per language, and questions can be asked in either language.

### Discovery agent: your own file layouts (VS Code + Copilot)

Readers parse the standard formats with code. Files in a company's own layout (ingestion configs, access
matrices, house dictionaries) are listed under **Knowledge sources**; in Copilot Chat (Agent mode), run
`/keystone-map-layouts <project folder>` (`.github/prompts/`). Copilot sees field names and a few short example
values, never code, and maps each layout once through the MCP tools `find_unrecognised_layouts` and `map_layout`;
Keystone tests each mapping on the real files and saves it to `keystone.layouts.yml`. From then on, code reads
every such file at each discovery, with no AI.

### The platform: CI/CD, infrastructure as code, Kubernetes

Discovery also reads the platform the data runs on: GitHub Actions, Azure DevOps, GitLab CI, Jenkins and Cloud
Build pipelines (triggers, environments, tools, what they deploy); Terraform, Bicep and ARM resources with their
dependencies; Kubernetes manifests and Helm charts; Dockerfiles and Docker Compose; Data Factory, Synapse and
Fabric pipelines and Databricks jobs. Each item gets a category (CI/CD, compute, Kubernetes, network, security,
data, observability). Names, types and links only: secret values are never read. In Copilot Chat,
`/keystone-check-platform <project folder>` reviews it through the MCP tool `describe_platform`.

Discovery also reads **who may access what**: SQL grants, Unity Catalog masks, row filters and tags, Azure role
assignments (Terraform, Bicep), Databricks grants and permissions, Key Vault access policies. Agents ask through the
MCP tools `who_can_access`, `access_of`, `security_overview` and `platform_overview` (`/keystone-security-review`);
every answer cites the file and line of the grant. Claude Code uses the same server through `.mcp.json` and the
commands in `.claude/commands/`, which follow the Copilot prompts in `.github/prompts/`. Tested on
[SykamVenkata/azure-banking-risk-lakehouse](https://github.com/SykamVenkata/azure-banking-risk-lakehouse)
(Azure, Databricks, Unity Catalog, Data Factory, Power BI); see `docs/real-world-tests.md`.

### Ask from GitHub Copilot (VS Code)

`.vscode/mcp.json` registers the Keystone MCP server, so Copilot Chat in agent mode can call
`resolve_term`, `answer` and the other serving tools. Open this repository as the VS Code workspace,
start the `keystone` server from the MCP view, and point it at an ontology, for example
`keystone-workspace/<project>/draft.yaml`: questions Copilot asks then appear in that project's Health view.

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
