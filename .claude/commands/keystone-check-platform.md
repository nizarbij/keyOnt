---
description: Check what Keystone read of the project's platform (CI/CD, infrastructure as code, Kubernetes, security, data pipelines) and report what is missing
argument-hint: <project folder to check>
---
Read `.github/prompts/keystone-check-platform.prompt.md` (the same instructions GitHub Copilot uses) and follow them, skipping its front matter.

The argument is: $ARGUMENTS

The Keystone tools it names are those of the `keystone` MCP server (`mcp__keystone__<tool>`), declared in `.mcp.json`. If they are not available, say so and tell the user to approve the server (`/mcp`) and restart Claude Code; do not answer from the project files instead.
