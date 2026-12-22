**English** | [한국어](README.ko.md)

# MCP Panel

**Manage MCP servers for Claude Code, Codex, Pi and Antigravity in one Windows app.**

Add a server once, then choose which agents can use it. Share a documentation login across all four agents and allow only one to edit files. Compare their settings side by side and apply just the changes you need.

**[Download for Windows x64 · v0.0.5](https://github.com/eerraa/mcp-panel/releases/download/v0.0.5/mcp-panel-0.0.5-windows-x64.zip)** · [Get started](docs/start.md) · [Use the panel](docs/usage.md) · [Release notes and SHA-256](https://github.com/eerraa/mcp-panel/releases/tag/v0.0.5)

**Upgrading from the Python ZIP?** [Migrate your profiles and logins](docs/configuration.md#update-the-windows-zip) before connecting agents. The new Rust executables run directly from the installation folder, so an interrupted gateway leaves no `_MEI` runtime behind. Keep the new `data/` folder private.

## Why does the same file operation time out in one agent?

A file operation finishes in Claude Code but times out after a minute in Codex. Select `filesystem` in **Differences** to see what each agent is using.

![MCP Panel showing two call timeouts for filesystem. Claude Code and Pi allow 120 seconds, Codex and Antigravity allow 60.](panel-example.png)

In this example, Claude Code and Pi use **Config A** (120 seconds). Codex and Antigravity use **Config B** (60 seconds).

Under **Edit common settings**, select Codex and Antigravity and [change only the call timeout](docs/usage.md#differences). Both agents keep their own commands, environment variables and permissions.

## One gateway per agent

Each agent starts `mcp-panel` with its own profile. You can close the panel. The gateway loads saved tool lists at startup and connects to a server when it needs the live tools. Your CAD app can stay closed while you search documentation.

- **[Sign in once](docs/configuration.md#shared-oauth)** and choose which agents share the OAuth account.
- **[Follow a local app across restarts](docs/configuration.md#local-json-connections)** by reading its current port or URL and optional token from a JSON file.
- **[Require approval for writes](docs/configuration.md#permissions-and-approval)** while allowing reads. Declining a request stops that tool call.
- **[Control what reaches the model](docs/tokens.md)** with indexed tools in Codex and Antigravity or three shared tools for search, inspection and execution in Claude Code and Pi.
- **[Check usage](docs/usage.md#usage)** by server and agent. See errors and response times, and find frequent reads worth pinning in shared mode.

## Before you connect

Extract the entire ZIP to a permanent folder. The ZIP includes the gateway and the shared OAuth runtime. The executables are unsigned. Individual servers may require `uvx`, `npx` or Docker. Check commands before you run them with your Windows account's permissions.

Existing MCP entries stay in place. Avoid registering the same server through both the panel and a host. For other stdio clients, [register a gateway profile manually](docs/configuration.md#other-clients).

**[Try the Time server](docs/start.md#try-the-time-server)** and ask your agent for the current time in Seoul.

## Guides

[Server configuration](docs/configuration.md) · [Troubleshooting](docs/troubleshooting.md) · [Guide for agents](docs/agents.md) · [Build and test](docs/development.md)

## License

MCP Panel is licensed under the [Apache License 2.0](LICENSE). Node.js, `mcp-remote` and other bundled components retain their own licenses. See [NOTICE](NOTICE).
