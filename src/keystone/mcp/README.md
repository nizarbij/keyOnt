# mcp

MCP server so Genie, Copilot, Cortex, Claude or a custom agent all answer from the same
ontology. `keystone serve FILE` (stdio, or `--transport streamable-http`). Needs
`pip install "keystone-ontology[mcp]"`; supports MCP Python SDK 2.x and 1.x.

Tools: `answer`, `resolve_term`, `describe`, `traverse`, `get_metric`, `compile_query`,
`report_gap`. Unanswerable questions are saved to the ontology's `gaps` for the owner's queue.

Not yet: `check_answer`, `list_actions`, `request_action` (Phase 3), caller-based access filtering.
