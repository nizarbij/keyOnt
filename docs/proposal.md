# Keystone: a complete ontology platform for analytics

Dec 16, 2026 · @Niz Bij

## Executive summary

Build Keystone as a plug-in. It connects read-only to an existing data project: its Git repositories, catalogs, data dictionaries and BI models. A discovery agent then generates the business ontology from that metadata, in Databricks’ own format (domains, Pages, Metric Views), and publishes the same model to Snowflake, Azure and AWS. Setup is one connection, not a modeling project; people only certify what the agent drafted.

Databricks Ontology Manager (GA, 16 Dec 2026) is a strong context catalog for Genie agents. Its domains, pages, learned snippets and health metrics are the best feedback loop on the market. But it is still a governed knowledge base more than a formal ontology. Relationships, actions, OWL/RDF import-export and drift detection are roadmap items, and everything lives inside Unity Catalog.

Keystone’s bet is **compile, don’t federate**:

- One source of truth in Git (YAML that maps cleanly to OWL, SHACL, SKOS and OSI).
- Compilers emit Databricks Metric Views, Snowflake semantic views, Power BI models, dbt semantic models and OSI YAML from that source.
- Every change is tested in CI against golden business questions before it reaches an agent.
- A learning loop, as in Databricks, proposes new concepts from usage, but a human curator promotes them into the typed model.

The target buyer is a regulated enterprise with a mixed stack (Synapse or Fabric, Databricks, Snowflake, Power BI). That is exactly where each vendor’s native ontology stops at its own walls.

## Plug-and-play: the discovery agent

Installing Keystone takes two credentials: a read-only service account on the data platform and a token on the Git host. The agent then turns the project’s existing metadata into a draft ontology, with every concept traced back to the files and tables it came from.

*Diagram: One connection in, a draft ontology out on every platform (Discovery agent · 4 kinds of input, 5 targets)*

Nothing is modeled by hand. The agent reuses what the project already contains, and each merge to Git keeps the ontology in sync.

### What the agent reads

| Source | Examples | What it extracts |
| --- | --- | --- |
| Git: transformation code | dbt models, schema.yml, SQL and DDL scripts, notebooks | Entities, keys, joins, column descriptions, tests |
| Git: pipelines and infrastructure | Synapse and ADF pipeline JSON, Databricks jobs, Terraform, Bicep | Lineage, medallion layers, ownership |
| Git: BI projects | Power BI PBIP and TMDL files, LookML | Measures, relationships, hierarchies, display names |
| Catalogs | Unity Catalog, Microsoft Purview, AWS Glue, Snowflake information schema | Tables, comments, tags, classifications, lineage, existing glossaries |
| Query history | Databricks, Synapse and Snowflake query logs | Frequent joins (relationships), common filters (dimensions), popular tables (authority) |
| Dictionaries and docs | Excel or CSV data dictionaries, README files, Confluence and SharePoint glossaries | Business definitions, synonyms, FR and EN labels |

### How it builds the ontology

1. **Metadata graph.** Every table, column, file, job, measure and query becomes a node, with lineage as edges.
2. **Concepts.** Tables that describe the same thing (dim\_client, crm\_customer, client\_master) are clustered into one concept, Customer, using names, keys, lineage and embeddings. Gold-layer assets rank first.
3. **Relationships.** Foreign keys, dbt relationship tests, Power BI relationships and frequent joins become typed links; data profiling estimates cardinality.
4. **Metrics.** DAX measures, dbt metrics and existing Metric Views are translated to one SQL form. Two different definitions of the same metric are flagged as a conflict, never merged silently.
5. **Rules and definitions.** dbt tests become constraints (not\_null, unique, accepted values). An LLM drafts each Page from comments, README files and dictionaries, and cites the source file for every sentence.
6. **Confidence and review.** Each element gets a confidence score. High-confidence items publish as draft context; low-confidence items and conflicts go to the domain owner’s review queue.

### Where it plugs in

| Platform | Installs as | Writes to |
| --- | --- | --- |
| Databricks | Databricks App from the Marketplace | Domains, Pages, Metric Views, table and column comments, tags |
| Snowflake | Snowflake Native App | Semantic views, object tags, comments |
| Azure (Synapse, Fabric) | Azure Marketplace managed application | Purview glossary terms; Fabric IQ ontology items (Fabric IQ is still in preview) |
| AWS | AWS Marketplace container | Glue Data Catalog descriptions; DataZone business glossary |
| Any Git host | GitHub App or Azure DevOps extension | Keystone YAML and OSI files, as a pull request |

### Two honest limits

Databricks has not shipped ontology import yet: OWL, RDF, OKF and Ossie import is on its roadmap. Until then, Keystone writes through objects that already have APIs: domains, Pages, which Databricks says can be created through APIs or bulk-imported from glossaries, and Metric Views. When import ships, it becomes one more target.

Generation can be fully automatic, but certification should not be. Drafts publish as uncertified context that agents can already use. A domain owner then certifies each metric with one click, because a wrong metric definition would spread to every agent and dashboard.

## What Databricks Ontology Manager does and where it stops

Ontology Manager is the control plane for Unity Ontology inside Unity Catalog ([Databricks blog](https://www.databricks.com/blog/introducing-ontology-manager-control-plane-your-enterprise-ontology)). It is strongest on context capture and feedback, and weakest on formal semantics and operations.

| Capability | Ontology Manager today | Keystone |
| --- | --- | --- |
| Domains and subdomains, Pages for definitions | GA, built by hand or drafted by Genie Code | Yes, as Git-versioned concept files |
| Learned knowledge (Ontology Snippets) with OntoRank authority score | GA, linked to source asset and author | Yes, plus a promotion path into the typed model |
| Curator permissions per domain; snippets inherit source ACLs | GA | Yes, plus attribute-level policy and PII classes |
| Health metrics: retrieval versus citation per domain | GA | Yes, plus golden-question accuracy per domain |
| Insights: domains to create, assets to add, assets to share | GA | Yes |
| Knowledge-gap queue routed to experts | Upcoming | Day one |
| BI connectors | Power BI GA; Tableau, Sigma, Looker planned | Harvest from all, and compile back into them |
| Typed classes, properties, cardinality, inheritance | Not described | Core of the model |
| Graph view of relationships | Roadmap | Core of the UI |
| Actions (for example approve a refund) | Roadmap | Kinetic layer with approvals and audit |
| Constraints and rules (SHACL-style) | Not described | Validated in CI and at query time |
| Entity resolution and golden identifiers | Not described | Identity layer |
| Import and export in OWL, RDF, OKF, Ossie | Roadmap; import not yet available | Native: the source format compiles to all of them |
| Drift detection against customer question sets | Roadmap | Golden-question CI from the first release |
| Runs outside Databricks | Lightweight UI in Unity Catalog OSS | Platform-neutral by design |

Two ideas are worth copying directly: measuring the gap between what an agent retrieves and what it cites, and estimating the monthly conversations each recommendation would affect. Keystone keeps both and adds what is missing underneath them: a typed model that a machine can validate.

## Market landscape

Every major vendor now ships part of an ontology, and each one covers a different slice inside its own platform. None combines formal semantics, metrics, actions, a learning loop and test-driven quality across platforms.

| Offer | What it models | Strength | Limit |
| --- | --- | --- | --- |
| [Palantir Foundry Ontology](https://palantir.com/docs/foundry/ontology) | Objects, properties, links (semantic) plus actions and functions (kinetic) | Most complete operational ontology; actions write decisions back as transactions | Proprietary, costly, data must live in Foundry |
| [Microsoft Fabric IQ Ontology](https://learn.microsoft.com/fabric/iq/overview) | Entity types, properties, relationships, rules via Activator; Graph and Plan items | Business rules and writeback with approvals; graph exploration | Still in preview; bound to OneLake |
| [Snowflake semantic views](https://atlan.com/know/snowflake/snowflake-semantic-views/) + [OSI](https://www.snowflake.com/en/blog/open-semantic-interchanges-specs-finalized/) | Tables, relationships, facts, dimensions, metrics; OSI is an open Apache 2 YAML spec | Metric governance and an open interchange standard | No kinetics, no formal class model, warehouse-bounded |
| [Databricks Ontology Manager](https://www.databricks.com/blog/introducing-ontology-manager-control-plane-your-enterprise-ontology) | Domains, Pages, learned Snippets, Metric Views | Learning loop and health telemetry for agents | Formal model, actions and standards export still on the roadmap |

The white space is a neutral layer that speaks all four dialects. OSI already gives an open target for metrics; OWL, SHACL and SKOS give open targets for concepts, constraints and vocabularies. Keystone sits above them and compiles down.

## The proposal: eight layers that cover every aspect of an ontology

Keystone splits a complete ontology into eight layers that are authored together and released together. Layers 1 to 4 are the semantic core that every vendor partly covers. Layers 5 to 8 are what turns it into an operating system for analytics and agents.

*Diagram: Eight layers from one Git source, compiled to every engine (Keystone layers · 8 layers, 1 source)*

Read it top to bottom: each layer refers only to the ones above it, so a metric can only use bound concepts, and an action can only touch entities the model defines.

## Ontology meta-model

Keystone has twelve core constructs, and each one maps to an existing open standard, so nothing is locked in. The model is authored in YAML and validated against a JSON Schema. A compiler then turns it into each target format.

| Construct | What it captures | Open standard it maps to | Banking example |
| --- | --- | --- | --- |
| Concept | A business thing, with inheritance | OWL Class | Customer, with subtypes Individual and Business |
| Property | A typed attribute with unit and classification | OWL DatatypeProperty | Customer.segment (enum), Loan.principal (CAD) |
| Relationship | A typed link with cardinality and direction | OWL ObjectProperty | Customer holds Account (1..n) |
| Identity | How records from several systems resolve to one entity | Matching rules plus a golden key | One client ID across core banking, CRM and cards |
| Vocabulary | Controlled lists, hierarchies, synonyms, FR and EN labels | SKOS ConceptScheme | Product hierarchy; “compte chèques” = “chequing account” |
| Metric | A measure with grain, filters, time logic and owner | OSI metric | Net interest margin, 30+ days delinquency rate |
| Constraint | What must hold true in the data | SHACL shape | Each Account has exactly one primary owner |
| Rule | Derived facts and classifications | SHACL rules or SQL | Active customer = a transaction in the last 90 days |
| Event | A state change on a concept, with a timestamp | State machine | LoanApplied, LoanApproved, LoanDisbursed |
| Action | A governed operation with inputs, preconditions and approvals | Typed function plus policy | Freeze card; escalate to collections |
| Binding | Where a concept or property lives physically | R2RML-style mapping | Customer to gold.dim\_client in Synapse and in Snowflake |
| Context note | Prose knowledge with source, author and authority | Page or Snippet with provenance | “Q4 figures exclude the acquired portfolio” |

A thirteenth artefact, the **golden question**, is the test unit: a business question, its expected concepts and metric, and its expected result on a frozen snapshot. Golden questions run in CI on every change and in production as drift checks.

## Reference architecture

Keystone does not move data. It reads metadata from the existing platforms, keeps the ontology in Git, and pushes compiled models back into the engines that already hold the data.

*Diagram: One Git source feeds every engine and every agent (Keystone reference architecture · sources to agents)*

The loop on the right is the learning engine: agent usage, unanswered questions and drift results flow back to the harvesters, which turn them into ranked proposals for curators.

## Governance, lifecycle and quality

The ontology is treated like production code: every change goes through a pull request, a test run and a named approver. Business curators work in a visual editor that writes the same Git files, so they never touch YAML.

1. **Propose.** A curator, an engineer or the AI modeling agent opens a change. Harvesters raise proposals from Power BI models, query logs, dbt projects and documents.
2. **Review.** The domain owner approves. Impact analysis lists every metric, dashboard, agent and action the change touches.
3. **Test.** CI validates the schema and SHACL shapes on sample data, checks that every binding resolves, and runs the golden questions.
4. **Publish.** Compilers deploy to each target engine with a semantic version. Breaking changes need a deprecation window.
5. **Observe.** Telemetry records which concepts agents retrieved, cited and got right.
6. **Retire.** Deprecated concepts keep their aliases until no consumer uses them.

Security follows the data: a concept or snippet is visible only if the reader can read its bound sources. Properties carry classification tags (PII, confidential) that drive masking in every compiled target. For a bank, each regulatory metric also carries lineage back to source columns, which supports BCBS 239 reporting and Québec’s Law 25 privacy obligations.

| Quality measure | What it tells you | Target for a domain to be “certified” |
| --- | --- | --- |
| Golden-question accuracy | Share of test questions answered with the right number | At least 90% |
| Citation rate | Share of agent answers that cite a governed concept or metric | Rising month over month |
| Retrieval-to-citation gap | Content found but not used: a sign of weak definitions | Falling |
| Binding health | Share of bindings that resolve to live columns | 100% |
| Constraint pass rate | Share of SHACL checks passing on current data | Above the agreed threshold per shape |
| Coverage | Share of frequent question terms that map to a concept | Rising |
| Freshness | Days since the domain owner last reviewed it | Under 90 days |

The certification targets above are proposed starting points to tune with each domain owner.

## Agent interface

Agents reach Keystone through one MCP server, so Genie, Copilot, Cortex, Claude or a custom agent all get the same governed answers. Each answer follows a fixed contract: the concepts and metric versions used, the compiled query, the bindings hit, citations, and a confidence flag.

| MCP tool | What it does | Guardrail |
| --- | --- | --- |
| resolve\_term | Maps a phrase (FR or EN, synonyms) to concepts, metrics or values | Returns ambiguity instead of guessing |
| describe | Returns a concept’s definition, properties, relationships and owner | Filtered by the caller’s access |
| traverse | Walks relationships (Customer to Account to Transaction) | Cardinality and path limits |
| get\_metric | Returns a metric’s definition, grain, valid dimensions and version | Only certified metrics unless asked |
| compile\_query | Turns concepts and metrics into SQL for the right engine | Uses bindings, never raw table guessing |
| check\_answer | Validates a result against constraints and known ranges | Flags results outside expected bounds |
| list\_actions | Lists actions available on an entity and their preconditions | Only actions the caller may run |
| request\_action | Submits an action for approval or execution | Human approval for any action marked sensitive; full audit |
| report\_gap | Logs a question the ontology could not answer | Feeds the knowledge-gap queue |

The gap log closes the loop: unanswered questions become proposals in the governance flow, ranked by how many conversations they affect.

## Worked example: retail banking domain

One domain file shows every layer working together. A business author edits it in the visual editor. CI then compiles it into a Databricks Metric View, a Snowflake semantic view, an OSI file and an OWL/SHACL graph.

```yaml
domain: retail_banking
version: 1.4.0
owner: finance-data@bank.example

concepts:
  Customer:
    label: { en: Customer, fr: Client }
    identity: { key: client_golden_id, match: [sin_hash, email, phone] }
    properties:
      segment: { type: enum, vocabulary: customer_segments }
      birth_date: { type: date, classification: PII }
    bindings:
      synapse: gold.dim_client
      snowflake: ANALYTICS.CORE.DIM_CLIENT
  Account:
    properties:
      balance: { type: decimal, unit: CAD }
    relationships:
      owned_by: { target: Customer, cardinality: "1..n", primary: exactly_one }

rules:
  active_customer:
    applies_to: Customer
    definition: has Transaction in last 90 days

constraints:
  account_has_primary_owner:
    shape: Account.owned_by[primary] count == 1
    severity: error

metrics:
  delinquency_rate_30:
    label: { en: 30+ day delinquency rate, fr: Taux de retard 30 jours+ }
    numerator: sum(Loan.balance where days_past_due >= 30)
    denominator: sum(Loan.balance)
    grain: [month, product, region]
    certified: true

events:
  Loan: [Applied, Approved, Disbursed, Delinquent, ChargedOff]

actions:
  freeze_card:
    on: Card
    inputs: [reason]
    precondition: Card.status == active
    approval: fraud_team

golden_questions:
  - ask: "What was the 30+ day delinquency rate on mortgages in Q3?"
    expect: { metric: delinquency_rate_30, filter: { product: mortgage } }
```

From this one file, an agent can answer the Q3 question with a certified metric, refuse to show birth dates to a user without PII access, flag accounts that break the primary-owner constraint, and propose freezing a card while still waiting for the fraud team’s approval.

## MVP roadmap and tech stack

The MVP proves one claim in three months: pointed at a real project’s Git repository and Unity Catalog, the agent drafts an ontology that domain owners certify with few edits. Everything else waits until that gate is met.

*Diagram: Plug-in MVP in 3 months, multi-platform in 6, operational in 12 (Keystone roadmap · 3 phases, 2 gates)*

Phase 1 deliberately skips actions and the learning loop. Those are where vendors are heading next, so Keystone’s early edge has to be portability and tested meaning.

| Component | Proposed choice | Why |
| --- | --- | --- |
| Authoring format | YAML validated by JSON Schema | Readable in pull requests; maps to OWL, SHACL, SKOS and OSI |
| Core and compilers | Python with Pydantic, rdflib, pySHACL | Mature open-source semantic web libraries |
| Graph and registry | PostgreSQL with Apache AGE, or Neo4j | Relationship traversal plus relational metadata |
| Semantic search | pgvector in the same PostgreSQL | One database to run; supports FR and EN embeddings |
| Agent interface | MCP server (Python or TypeScript SDK) | Works with Genie, Copilot, Cortex and Claude alike |
| Visual editor | React with React Flow | Graph editing that writes back to Git |
| CI | GitHub Actions or Azure DevOps pipelines | Golden questions and constraints run on every pull request |
| Hosting | Azure container apps, deployable in the client tenant | Data never leaves the client; fits bank security reviews |

## Differentiation, risks and open questions

Keystone wins on neutrality and rigor: it is the only design that is typed, tested and portable at the same time. Its biggest risk is that the platforms close their own gaps faster than an independent tool can win adoption.

**Why it is different**

- **Ontology as code.** Git, pull requests, semantic versions and CI. In effect, dbt for ontologies.
- **Compile to every engine.** Define once and emit Metric Views, semantic views, Power BI, dbt and OSI, so no team has to rebuild its logic.
- **Tested meaning.** Golden questions and SHACL constraints give a number for “is the ontology right?”, not only “is it used?”.
- **Semantics plus kinetics.** Concepts, metrics, events and governed actions live in one model, as in Palantir, but on open standards.
- **Bilingual by default.** FR and EN labels and synonyms are first-class, which suits Québec and Moroccan markets.

**Risks and mitigations**

| Risk | Mitigation |
| --- | --- |
| Databricks ships graph view, actions and OWL import in 2027 | Position Keystone as the cross-platform authoring layer that feeds Unity Ontology, not as a rival to it |
| Modeling effort scares business teams (cold start) | Harvest Power BI models, dbt projects and query logs first; the AI agent proposes a draft domain in days |
| Compilers drift as vendor formats change | Target OSI first; keep each compiler small and contract-tested |
| Agents still answer wrong despite the model | Golden-question gate before release; check\_answer at runtime |
| Too broad for one founder to build | MVP covers concepts, bindings, metrics, golden questions and MCP only |

**Open questions**

- Product or accelerator: open-core SaaS, or a consulting accelerator sold with delivery work?
- Which first target engine: Databricks Metric Views, or Snowflake plus OSI?
- Which first domain pack: retail banking, insurance claims, or fleet and vehicles (reusing CARFAI’s model)?

## Sources

- [Introducing Ontology Manager, Databricks blog](https://www.databricks.com/blog/introducing-ontology-manager-control-plane-your-enterprise-ontology)
- [Palantir Foundry Ontology documentation](https://palantir.com/docs/foundry/ontology)
- [Palantir: Why create an Ontology?](https://www.palantir.com/docs/foundry/ontology/why-ontology)
- [Microsoft Fabric IQ overview](https://learn.microsoft.com/fabric/iq/overview)
- [Snowflake: OSI specification now live](https://www.snowflake.com/en/blog/open-semantic-interchanges-specs-finalized/)
- [Atlan: Snowflake semantic views guide](https://atlan.com/know/snowflake/snowflake-semantic-views/)

* [Databricks: Unity Catalog Pages](https://docs.databricks.com/aws/en/uc-semantics/pages)
* [Databricks: What’s new in Unity Catalog, Data + AI Summit 2026](https://www.databricks.com/blog/whats-new-unity-catalog-data-ai-summit-2026)
