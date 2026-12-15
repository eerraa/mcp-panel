<h1 align="center">🌐 English · <a href="README.ko.md">한국어</a></h1>

# MCP Panel

MCP Panel is a Windows app for managing MCP servers across several agents. Each agent registers one `mcp-panel` gateway, and the gateway finds and calls the tools of every server you assign to that agent. Claude Code, Codex, Pi and Antigravity are connected from the app. Any other client that can register a stdio MCP server can use the gateway too.

**[Download Windows x64 ZIP (v0.0.4)](https://github.com/eerraa/mcp-panel/releases/download/v0.0.4/mcp-panel-0.0.4-windows-x64.zip)** · [Release notes and SHA-256](https://github.com/eerraa/mcp-panel/releases/tag/v0.0.4)

![MCP Panel comparing server assignments and run options across four agents](panel-example.png)

In this example, `filesystem` uses **Config A** (default 120-second call limit) in two agents and **Config B** (60 seconds) in the other two. The same letter in one row means the compared settings match. Letters in different rows are unrelated.

## What it does

- **Register once, assign anywhere.** Each agent can have its own servers, environment variables, run options and tool permissions. **Differences** shows where they diverge.
- **Agents start without the app.** The gateway reads saved tool lists at startup and connects to a server only when a call or refresh needs it.
- **Follow local app restarts.** Read a changing port, URL and optional token from the service’s [local JSON file](docs/usage.md#local-json-connections).
- **Share one OAuth login.** Pick the profiles that should use the same account. The ZIP bundles Node.js and `mcp-remote` for this.
- **Keep the model's context small.** Agents see either indexed tools or three shared tools, can filter and page large results, and you can pin frequently used read tools.

## Quick start

1. Extract the whole ZIP to a folder you will keep, and open **MCP Panel.exe**.
2. **Connect agents** → choose an agent → **Connect**.
3. **Add server** → enter a command or URL, select a local JSON connection, sign in with OAuth, or import a JSON/TOML example, and check the agents that should use it.
4. Select the server → **Manage** → **Connect & refresh** to save its tool list.
5. Reconnect MCP in your agent.

Details and caveats for each step are in the guides below.

## Documentation

| Read this | If you want to |
|---|---|
| [Install and connect](docs/install.md) | Install, connect agents, choose an exposure mode, use other clients, update or remove |
| [Use the panel](docs/usage.md) | Add and assign servers, compare settings, set permissions, share OAuth, read usage and pins |
| [Guide for agents](docs/agents.md) | Learn how an agent finds and calls tools through `mcp-panel`, and what permissions apply |
| [Tool exposure and tokens](docs/tokens.md) | Understand token costs and measure them for your profile |
| [Build and validation](docs/development.md) | Run from source, build the ZIP and run the tests |

## Before you use it

- The executables are not code-signed.
- MCP Panel does not install the servers you register. Install each server's package and runtime as its own documentation says.
- Commands and arguments run with your Windows user permissions. Register only configurations you trust.
- MCP Panel opens in Korean when the Windows display language is Korean and in English otherwise. Choose **View → Language** to override the default and restart the app.

## License

The gateway, panel and local JSON connector are implemented in Python by this project. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
