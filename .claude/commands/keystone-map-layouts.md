---
description: Teach Keystone the layouts of the project's own files (ingestion configs, access matrices, house dictionaries) so discovery reads them by code
argument-hint: <project folder to discover>
---
Read `.github/prompts/keystone-map-layouts.prompt.md` (the same instructions GitHub Copilot uses) and follow them, skipping its front matter.

The argument is: $ARGUMENTS

The Keystone tools it names are those of the `keystone` MCP server (`mcp__keystone__<tool>`), declared in `.mcp.json`. If they are not available, say so and tell the user to approve the server (`/mcp`) and restart Claude Code; do not answer from the project files instead.
