---
description: The whole Keystone journey from a Git URL or a folder - plug in, discover, map the house layouts, check the platform and the accesses - with every result in the web app
argument-hint: <Git URL or folder> [project name]
---
Read `.github/prompts/keystone-discover.prompt.md` (the same instructions GitHub Copilot uses) and follow them, skipping its front matter.

The argument is: $ARGUMENTS

The Keystone tools it names are those of the `keystone` MCP server (`mcp__keystone__<tool>`), declared in `.mcp.json`. If they are not available, say so and tell the user to approve the server (`/mcp`) and restart Claude Code; do not answer from the project files instead.
