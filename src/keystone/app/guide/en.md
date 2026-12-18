# How to use ONTOGEN

> ONTOGEN builds your company's ontology from what your teams already have: SQL and dbt code, Power BI models, catalog exports, Excel and CSV dictionaries, JSON and YAML files, and business documents. It reads **metadata only**: it never copies or reads data rows.

The ontology is the shared meaning of your data: business **concepts** (Customer, Loan, Branch), their **relationships**, governed **metrics** (Delinquency 30+), the **tables** behind them, and the **definitions**, in English and French. People review and certify it; agents (GitHub Copilot, Claude, Genie) use it to answer questions without guessing.

## 1. Start

1. In a terminal, from the `keyOnt` folder: `.venv\Scripts\keystone app --open`
2. The app opens at `http://127.0.0.1:8765`. Projects are saved in `keyOnt\keystone-workspace`.
3. Bottom left: choose **EN** or **FR**. Top right: type your name in **Reviewer**. Every decision is recorded under it in **Activity**.

There is no login yet: run the app on your machine, or behind your company's authentication.

## 2. Build a domain, step by step

One project is one business domain (retail lending, payments, HR…). The left menu follows the steps; a check mark shows the steps already done.

| Step | What you do |
| --- | --- |
| 1 Business needs | Name the domain, its owner (the person who certifies definitions) and the questions the business asks. Each question becomes a **golden question**: a test the ontology must pass. |
| 2 Plug in | Choose where the team's files are: a **Git repository** (URL, optional branch, read-only token for private repositories, used once and never stored), a **local folder**, or **uploaded files** (zip archives, exports, workbooks). |
| 3 Discover | Click **Run discovery**. ONTOGEN reads every file and shows what it recognised, by type. |
| 4 Infer | The draft ontology: counts, certification progress, golden questions, governance summary. |
| 5 Ontology | The domain tree on the left, the interactive graph in the middle, the page of the selected concept on the right. Click a concept to open it, double-click to centre on it, hover to see its links. |
| 6 Edit model | Change any value: one item at a time, or the whole file (YAML). See section 4. |
| 7 Review | The queue of items to check, most important first. **Certify**, **Reject**, resolve conflicting definitions side by side, or certify in bulk everything above a confidence level. |
| 8 Publish | Download what was built: Databricks metric views, OSI semantic model, OWL/SHACL, lineage (OpenLineage, Mermaid). |

## 3. Every day

### Choose your AI agent

Discovery and questions are run by the AI agent you choose, on **your own subscription**: no API key is ever used.
Pick it at the top of **Discover** or **Ask**; the choice is kept in your browser.

| Agent | Uses | Sign in once, in a terminal on the machine that runs ONTOGEN |
| --- | --- | --- |
| Claude | your Claude plan (Pro, Max) | `claude` |
| GitHub Copilot | your Copilot plan; choose the model in **Model**: `auto`, or a GPT, Claude or Gemini model Copilot offers | `copilot`, then `/login` |
| ChatGPT (Codex) | your ChatGPT plan | `codex login`, “Sign in with ChatGPT” |
| Gemini | your Google account | `gemini`, “Login with Google” |

Install the ones you want with npm: `@anthropic-ai/claude-code`, `@github/copilot`, `@openai/codex`, `@google/gemini-cli`.
Each agent gets the same instructions and only ONTOGEN's tools (no files, shell or web). ONTOGEN removes every
API key from what an agent receives and refuses a run that would use one (Codex signed in with a key, a
Copilot "bring your own key" provider). Usage counts against your plan: keep paid overage (Claude extra usage,
Copilot additional premium requests) off in your account settings to be sure nothing is ever charged.
The raw output of each agent's last run is kept in `keystone-workspace/.agent-logs/`.

**In VS Code**, GitHub Copilot Chat uses the same ONTOGEN tools through `.vscode/mcp.json`, with Copilot's own
model picker; `.github/copilot-instructions.md` tells it to rely on them. Start the **keystone** server
(**MCP: List Servers**), open Copilot Chat in **Agent** mode, pick any model, and ask or run `/keystone-discover <Git URL>`.

### Claude, inside the app

The **Claude** button at the top of every page opens a panel where Claude does the work in the app itself, without VS Code:

- Paste a Git URL and click **Discover**: Claude plugs the repository in, runs discovery, maps the files in house layouts, runs discovery again, checks the platform and the accesses, and reports. The project appears in the app as it goes.
- **Check the platform**, **Security review**, **Map house layouts**: the same on the open project.
- Or ask anything: *"Who can see customer names?"*, *"What does the CI deploy?"*, *"Discover https://github.com/…"*. Each step Claude takes shows in the panel (✓ when done); answers cite the files and lines. **Stop** interrupts, **+** starts a new conversation.

Claude works only through ONTOGEN's tools: it has no access to files, the shell or the web, and like the other agents it reads metadata, never data. It runs on the server that runs ONTOGEN, as Claude Code, on the Claude subscription signed in there: install it (`npm i -g @anthropic-ai/claude-code`) and sign in once with `claude` (Pro or Max). ONTOGEN never gives Claude Code an API key: it removes any key from what Claude Code receives, and stops a run before its first request if Claude Code would still use one (for example an `apiKeyHelper` setting). Usage counts against your plan's limits; nothing is billed per token, unless you turned on paid extra usage in your Claude account settings. The panel is available when the app runs on your machine; set `KEYSTONE_AGENT=off` to remove it. Claude runs on Sonnet, which uses much less of your plan than Opus; set `KEYSTONE_AGENT_MODEL=opus` to change it. When the plan's usage limit is reached, the page says so and when it resets; **Code only** still discovers meanwhile.


- **Home**: every domain of the company as a circle, sized by the questions it answered in the last 30 days. Draft domains are not published yet. On the right, **Coverage**: how many questions needed the ontology and how many used it, day by day, and the **top contributors** (owners whose definitions answer questions).
- **Domain**: the domain at the centre, with its concepts, metrics, metric views, knowledge snippets, agents, certified items and other assets around it. Click a spoke to see the list. On the right: the description (click **Edit** to write it), questions that *retrieved* this domain versus those that *cited* it, and the review queue.
- **Ask**: ask a question as an agent would, in English or French. The answer shows its status (below), the SQL, and its sources.
- **FAQ**: the questions your team keeps asking about the data, with answers written by people who know, in English and/or French. **Add a question**, link it to the concepts and metrics it concerns, save it as a draft or certify it. Questions ONTOGEN could not answer wait on the right: **Answer** one and it is closed. From **Ask**, a refused question has an **Answer it in the FAQ** button. Agents get FAQ answers with the definitions, marked certified or draft.
- **Architecture**: the whole architecture in 3D, end to end, as the floors of a building: **Platform** (CI/CD, compute and VMs, Kubernetes, network, security and identity, data services, observability), **Data layers** (bronze, silver, gold), **BI and semantic models**, **ONTOGEN** (discovery → catalog → inference → review), **Ontology** and **Consumers** (Copilot agents through MCP, the web app, SharePoint and Teams, published outputs). Lines show what deploys, feeds, depends on, secures or is bound to what; moving dots show the direction.
  - Drag to turn, right-drag to move, scroll to zoom. Click a floor's name, or press **1** to **6**, to fly to it; **0** for the overview.
  - Each node shows the icon of its technology and service (Azure, AWS and Google Cloud architecture icons, data and AI tool logos). The **Technologies and services** list on the left counts them; click one to light up everything that uses it. **Icons** hides them.
  - Click anything: the panel on the right shows what it is and its connections, and **Trace** lights up everything upstream and downstream of it, across floors (a pipeline to the tables it deploys, a table to its concepts, a concept to the agents that use it). **Open the concept**, **Open the metric** or **Trace lineage** leads to the detailed page.
  - **/** finds a table, concept, pipeline or resource by name. The switches on the left hide or show a floor.
  - The view is **live**: it checks every 10 seconds and redraws itself after a discovery or a review. Add `&node=<id>` to the link to open it on one item, for example `?project=retail-lending&node=concept:Customer#architecture`.
- **Health**: which concepts and metrics agents look up, and which they actually cite.
- **Insights**: what to fix next, ranked by the number of questions it would help.
- **Governance**: coverage figures (owners, definitions, personal data, tests) and findings.
- **Lineage**: click the search box to list everything you can trace (concepts, metrics, tables, BI models and measures; type two letters to find columns too), pick one, and the graph shows its lineage end to end, left to right: sources, bronze, silver, gold, BI, concepts, metrics. Hover a box to light its path, click it to follow its own lineage, double-click a concept or metric to open it. **See in 3D** shows the same item in **Architecture**.
- **Knowledge sources**: every asset discovery found, by kind and file, the documents read, and the discovery log. **Refresh** runs discovery again.
- **Activity**: who did what, and when.

## 4. Edit anything

- On a concept page, **Edit** opens a short form: names and definitions in English and French, synonyms, owner, subdomain.
- **All fields** (on a concept or metric page), or the **Edit model** step, opens the item in YAML. Every section is there: header, concepts and their properties, relationships, metrics, constraints, rules, events, actions, golden questions, notes, knowledge gaps. **+** creates an item; **Whole file (YAML)** edits everything at once.
- Tab indents, **Ctrl+S** saves.
- Each save is checked against the whole model: a relationship to a concept that does not exist is refused, with the reason.
- **Renaming** a concept or a metric updates every reference to it.
- **Deleting** an item others depend on lists them first, and asks before deleting them too.
- Changing a **certified** item sends it back to draft: it must be certified again.
- **Your work is kept when discovery runs again**: edits, created and deleted items, review decisions, golden questions and knowledge gaps. Snippets taken from documents are refreshed from the documents.

## 5. Answer statuses

| Status | Meaning |
| --- | --- |
| certified | Answered with a certified metric: safe to use. |
| draft | Answered with a metric not certified yet: check it first. |
| derived | A plain count of one concept ("how many branches"), from its identity key. Not a governed metric: certify one if the word should mean something narrower (active, open…). |
| conflict | Several definitions exist; the owner must choose one in **Review**. |
| not compiled | The metric is defined in DAX or another language ONTOGEN has not translated to SQL yet. |
| gap | Nothing governed answers the question. ONTOGEN does not guess: the question is logged for the domain owner. |

ONTOGEN answers with the **definition and the SQL**, not the number: it never reads your data. Run the SQL in your warehouse (Databricks, Snowflake, SQL Server…), or let an agent with database access run it.

## 6. Ask from GitHub Copilot in VS Code

Copilot understands the question; ONTOGEN gives it the governed meaning.

1. Open the folder that contains `keyOnt` in VS Code. The file `.vscode/mcp.json` declares the **keystone** server.
2. Open `.vscode/mcp.json` and click **Start** above `"keystone"`, or press **Ctrl+Shift+P** and run **MCP: List Servers** › **keystone** › **Start Server**.
3. Trust the server when asked. Then give the ontology to use, relative to `keyOnt`: press Enter for the demo (`examples/retail_lending.yaml`) or type a project's file, for example `keystone-workspace/retail-lending/draft.yaml`.
4. Open Copilot Chat (**Ctrl+Alt+I**), choose **Agent** mode, and in the tools menu make sure **keystone** is ticked.
5. Ask, in English or French: *"Using ONTOGEN, what is the 30-day delinquency rate by product?"*. Allow the tool the first time.

Copilot can call: `answer`, `resolve_term`, `describe`, `search_knowledge`, `get_metric`, `compile_query`, `traverse`, `report_gap`, for the platform and its accesses `platform_overview`, `who_can_access`, `access_of` and `security_overview`, and for discovery `find_unrecognised_layouts`, `map_layout` and `describe_platform` (section 7). Edits made in the app are seen at the next question; questions asked from Copilot appear in the project's **Health** view, marked *mcp*. If something fails: **MCP: List Servers** › **keystone** › **Show Output**.

### Questions about the platform and who may access what

Serve a project of the app (`keystone-workspace/<project>/draft.yaml`): its `catalog.json` holds the platform and the accesses. Then ask, for example:

- *"Who can see customer names?"*: every group that may read the table behind the **Customer** concept, whether the right is granted on the table or inherited from its schema or catalog, the mask on the name columns and the group that sees them in clear (`who_can_access`).
- *"What can the Data Factory do?"*: the cloud roles of its managed identity, on which storage account or key vault (`access_of`).
- *"Run a security review"*: privileged grants, personal data without a mask, gold tables nobody is granted, clusters without a Unity Catalog security mode (`security_overview`). In Copilot, `/keystone-security-review`.

Each answer cites the file and line of the grant. ONTOGEN shows what the repository declares: group membership and rights given by hand in a console are not in it.

### The whole journey from Claude Code (or Copilot)

The **keystone** server works on the app's projects (`keystone-workspace`), so what the agent does shows in the app at once, at the links it gives. In Claude Code, opened in the `keyOnt` folder:

1. `/keystone-discover https://github.com/<owner>/<repo>`: the agent plugs the repository in, runs discovery, maps the files in house layouts, checks the platform and the accesses, and reports with the links to the project in the app (Domain, Architecture, Review).
2. Then ask in plain words: *"Who can see customer names?"*, *"What is the NPL ratio?"*, *"Which pipelines deploy the data layer?"*. Switch project with *"open the project banking-risk"*; *"run discovery again"* refreshes it, keeping people's edits and decisions.

The tools behind it: `list_projects`, `open_project`, `add_git_project`, `add_folder_project`, `run_discovery`, then the question tools. Copilot uses the same server (`.vscode/mcp.json`) and the same command, `/keystone-discover`.

### The same with Claude Code

The file `.mcp.json` at the root of `keyOnt` declares the same **keystone** server for Claude Code, on the app's workspace (`keystone-workspace`; set `KEYSTONE_WORKSPACE` for another one). It opens the project discovered last. Open Claude Code in the `keyOnt` folder, approve the server once (`/mcp` shows it), then ask in plain words, or run `/keystone-discover <Git URL>`, `/keystone-security-review`, `/keystone-check-platform <project>` or `/keystone-map-layouts <project>`: they follow the same instructions as Copilot's (`.github/prompts/`).

## 7. What ONTOGEN reads

- **dbt**: models, sources, tests, documentation, semantic layer (metrics, entities).
- **SQL code**: DDL for Synapse / SQL Server (T-SQL), Snowflake and Databricks, including comments, masking and row-level security policies, and lineage from `CREATE TABLE … AS SELECT`. Live catalog exports add view and stored-procedure lineage.
- **Power BI**: TMDL and model.bim (tables, relationships, measures, security roles).
- **Catalogs**: Unity Catalog exports or REST API, SQL Server / Synapse catalog exports (`keystone sql-export`), Snowflake semantic models and views, Databricks metric views.
- **Business files**: Excel, CSV, JSON, JSON Lines and YAML: glossaries and data dictionaries, column inventories, lineage sheets, query logs. Column headers can be in English or French.
- **Documents**: Markdown, text and Word files. Passages that name a concept or a metric become its **knowledge snippets**, with file and line.
- **Access rights (RBAC)**: role or group, table / schema / column, privilege. Each role becomes an access policy in **Governance**.
- **Access**: SQL `GRANT` and `DENY` (Unity Catalog, Snowflake, SQL Server, PostgreSQL) on tables, schemas, catalogs, external locations and storage credentials; Databricks column masks, row filters and tags (with the groups each mask or filter checks); Azure role assignments (Terraform and Bicep), Databricks grants and permissions, Key Vault access policies, and the permissions of Databricks Asset Bundles. A group, user or managed identity becomes a principal with its privileges; Power BI tables imported from files are matched by name to the warehouse table they copy, so the rights on the warehouse answer for the report too.
- **The platform**: CI/CD pipelines (GitHub Actions, Azure DevOps, GitLab CI, Jenkins, Cloud Build) with their triggers, environments, the tools they run and the files they deploy; infrastructure as code (Terraform, Bicep, ARM templates) with the dependencies between resources; Kubernetes manifests (workloads, services, ingresses, network policies, RBAC) and Helm charts; Dockerfiles and Docker Compose; data pipelines (Data Factory, Synapse, Fabric), Databricks jobs and Asset Bundles (jobs, clusters and their security mode, targets). A pipeline that only checks the code (format, validate, test) is marked as *validating*, not deploying. Each item gets a category: CI/CD, compute, Kubernetes, network, security, data services, observability. Only names, types and links are kept: passwords, connection strings and secret values are never read.

### Check the platform with Copilot

In Copilot Chat (**Agent** mode, **keystone** server started), run `/keystone-check-platform C:\data\my-project`. Copilot calls `describe_platform` and reports, per category, what ONTOGEN found: pipelines and what they deploy, clusters and VMs, security (network policies, key vaults, firewalls, identities), the medallion layers. It lists what looks missing, such as a pipeline that deploys nothing ONTOGEN knows, or a cluster without a network policy.

### Your own file layouts: the discovery agent

Every company also has files in its own layout: ingestion configs, access matrices, dictionaries with house headers. Discovery lists the layouts it does not recognise under **Knowledge sources** › **Files in your own layouts**. GitHub Copilot maps each one once, then ONTOGEN reads every file with that layout by code:

1. In VS Code, open Copilot Chat in **Agent** mode with the **keystone** server started (section 6).
2. Run the command shown in the app, for example `/keystone-map-layouts C:\data\my-project`.
3. Copilot sees only field names and a few shortened example values, never whole files and never code. It decides what each layout is (lineage, access, dictionary, schema, query log, or ignore) and maps its fields. ONTOGEN tests each mapping on the real files and saves it only if it reads something.
4. The mappings are saved in `keystone.layouts.yml` at the root of the project: review it, keep it in Git. Then click **Refresh**.

From then on discovery needs no AI: the same layouts are read by code at every run, whatever the volume of files. You can also write `keystone.layouts.yml` by hand.

## 8. Show it in SharePoint or Teams

The business team opens SharePoint or Teams and works in ONTOGEN there. SharePoint pages are HTTPS, so ONTOGEN must be reachable over **HTTPS**: in production, hosted by IT behind the company login; for a test, through a tunnel from your machine (below).

**Open a page on a domain or a view.** Add to the address `?project=<project>&lang=fr` (or `en`) and a view after `#`: `home`, `domain`, `ask`, `faq`, `health`, `insights`, `governance`, `lineage`, `sources`, `guide`. Example: `https://…/?project=retail-lending&lang=fr#faq`. One SharePoint page per domain is a good start.

**Try the embed first, without SharePoint.** With the app running, open `examples/sharepoint_embed_test.html` in your browser: ONTOGEN in an iframe, at the width of a SharePoint full-width section. Change its `src` to try another project, language or view.

**Test from your machine (HTTPS tunnel in VS Code)**

`http://127.0.0.1:8765` cannot be shown in SharePoint: it is not HTTPS, and only your machine knows it. A tunnel gives the running app a private HTTPS address.

1. Start the app (section 1).
2. In VS Code, open the **Ports** tab (next to Terminal) › **Forward a Port** › `8765`. Sign in with GitHub or Microsoft when asked.
3. Copy the **Forwarded Address**, for example `https://abc123-8765.euw.devtunnels.ms`. Open it once in Edge and click **Continue** on the tunnel notice: you should see ONTOGEN.
4. Keep the tunnel **private**: only you, signed in, can open it. Your computer must stay on with the app running.

**SharePoint: Embed web part**

1. A site owner allows the address, once: **Settings** › **Site information** › **View all site settings** › **HTML Field Security** (under Site Collection Administration) › *Allow contributors to insert iframes from the following domains* › add the host name of the tunnel or server (`abc123-8765.euw.devtunnels.ms`; if it is not accepted, `devtunnels.ms`) › **OK**. Shortcut: `https://<tenant>.sharepoint.com/sites/<site>/_layouts/15/HtmlFieldSecurity.aspx`.
2. On the page: **Edit** › **+** › **Embed** in a **full-width section**, so the app has room. Paste the code below with your address, then **Republish** the page.

`<iframe src="https://…/?project=retail-lending&lang=fr#domain" width="100%" height="900" style="border:0"></iframe>`

If something goes wrong:

- *Embedding is not allowed*: the domain is not in HTML Field Security yet (step 1), or the change has not reached the site yet.
- *A sign-in or tunnel error in the frame*: open the tunnel address once in a normal tab (tunnel step 3), then reload the SharePoint page.
- *Dev tunnels or HTML Field Security are blocked by IT*: use a link (below), and ask IT to host ONTOGEN.

**Without an administrator: a link.** A **Button** or **Quick links** web part, or the site navigation, pointing to the same address. ONTOGEN opens in a new tab.

**Teams.** In a channel: **+** (Add a tab) › **SharePoint** › choose the page with the Embed web part. Teams shows the same page, so it needs no other setting.

**Before the business team uses it:** the test tunnel is for you; colleagues cannot open it. Making it **public** would let anyone with the link read and change the ontology, because ONTOGEN has no login yet: the **Reviewer** name is typed, not checked. For a team, have IT host ONTOGEN behind the company login (Microsoft Entra ID): the address is then permanent, and the reviewer is the person signed in.

## 9. Good to know

- The ontology of a project is the file `keystone-workspace/<project>/draft.yaml`: readable, and ready to keep in Git.
- `keystone golden <file>` runs the golden questions and fails unless all pass: use it in CI before publishing.
- ONTOGEN refuses rather than guesses: a question it cannot answer from governed definitions is a knowledge gap, never an invented number.
