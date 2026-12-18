---
description: Answer who may access what, on the data and on the platform, from what the repository declares (grants, roles, masks, row filters)
argument-hint: <question, or nothing for a full review>
---
Read `.github/prompts/keystone-security-review.prompt.md` (the same instructions GitHub Copilot uses) and follow them, skipping its front matter.

The argument is: $ARGUMENTS

The Keystone tools it names are those of the `keystone` MCP server (`mcp__keystone__<tool>`), declared in `.mcp.json`. If they are not available, say so and tell the user to approve the server (`/mcp`) and restart Claude Code; do not answer from the project files instead.
