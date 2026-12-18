# ONTOGEN in this repository

ONTOGEN builds a company's ontology and maps its data platform from metadata. Its tools come from the
**keystone** MCP server (`.vscode/mcp.json`), which works on the projects of the ONTOGEN web app
(`keystone-workspace/`): whatever you do with them shows in the app at once, at the links they return.

When the user asks about their data, metrics, platform or access rights, use the keystone tools rather than
reading files or writing SQL yourself:

- a business question or a metric: `answer`, then `describe`, `get_metric`, `search_knowledge`;
- who may access what: `who_can_access`, `access_of`, `security_overview`;
- how the platform is built: `platform_overview`, `describe_platform`;
- a new source: `add_git_project` (a Git URL) or `add_folder_project`, then `run_discovery`; switch project
  with `list_projects` and `open_project`.

Cite the evidence the tools give (file:line). If a tool returns a gap or finds nothing, say so: never invent a
definition, a grant or a number. ONTOGEN reads metadata only, never the data, and never secret values.

Step-by-step commands: `/keystone-discover <Git URL>`, `/keystone-security-review`,
`/keystone-check-platform <project>`, `/keystone-map-layouts <project>` (`.github/prompts/`).
