**English** · [한국어](install.ko.md) · [README](../README.md)

# Install and connect

This guide covers installing MCP Panel, connecting agents and removing it. For day-to-day work in the app, see [Use the panel](usage.md).

## Windows ZIP

1. Download the [Windows x64 ZIP](https://github.com/eerraa/mcp-panel/releases/download/v0.0.3/mcp-panel-0.0.3-windows-x64.zip). The [release page](https://github.com/eerraa/mcp-panel/releases/tag/v0.0.3) lists its SHA-256.
2. Extract the whole ZIP to a folder you will keep. **MCP Panel.exe**, **mcp-panel-gateway.exe** and the `oauth` folder must stay together.
3. Open **MCP Panel.exe**.

Agents store the gateway's path when you connect them. If you move the folder later, connect the agents again.

The ZIP bundles Node.js and `mcp-remote` for shared OAuth, so you do not need Python, Node.js or npm. Servers you register may still need their own runtime, such as `uvx`, `npx` or Docker.

### Optional AppSandbox adapter

To use the local AppSandbox service, add a stdio server in MCP Panel. Set its command to the absolute path of the bundled `mcp-panel-gateway.exe` and its arguments to `["--appsandbox"]`. Keep the normal `--profile` registration in each agent. The adapter reads the service's current connection details on demand. It requires the AppSandbox service but no separate Python installation.

## Connect an agent

1. Click **Connect agents** at the top of the window.
2. Click **Connect** next to Claude Code, Codex, Pi or Antigravity.
3. Review the entry and the config file it will be written to, then click **Connect now**.
4. Reconnect MCP in the agent, or start a new session.

Connecting adds a single `mcp-panel` entry and keeps the other servers in that agent's config. If the agent has no profile yet, an empty one is created. If one exists, its servers and permissions are used. You can connect only one agent if that is all you use.

An agent session that remembers old MCP names needs a new session or an MCP reconnect. Hosts such as T3, Paseo or Orca may inject servers into agents themselves. Avoid injecting the same server twice. The host's and client's built-in tools are separate from MCP Panel.

## Choose how tools are exposed

Each agent sees its tools in one of two ways. Choose the mode for Codex and Antigravity in **Connect agents**, save, and reconnect MCP in that agent.

| Client | Recommended mode | How it works |
|---|---|---|
| Codex | Indexed tools | Each allowed tool is passed to Codex's own search index. Registered with `omit_tools_from = ["direct"]` so tools are not exposed up front. |
| Antigravity | Indexed tools | Shows tool names and caches each schema on disk. In CLI tests, token use varied widely by task. |
| Claude Code, Pi, others | Shared tools | Three tools search, describe and call. Pi registers only these three as direct tools. |

Use **Shared tools** for Codex if your Codex environment does not support tool search, or for Antigravity if it cannot use the schema cache. Only shared tools offer result filters, paging and the Context7 shortcut. With indexed tools, tool names change to `server__tool`, so check the agent's existing approval rules and skills. See [Guide for agents](agents.md) for what the agent sees in each mode and [Tool exposure and tokens](tokens.md) for cost trade-offs.

## Other clients

**Connect agents → Config for other clients** checks for the default user config files of Cursor, Windsurf, VS Code, VS Code Insiders, Claude Desktop and Gemini CLI, and shows a config snippet that connects an existing profile. Finding a file does not mean the client is installed or verified to work. MCP Panel does not edit these files. Merge the snippet yourself only if you want that client to share the profile.

### Register the gateway manually

Copy the [example profile](../profile.example.json) outside the repository and edit it. In the client, create a stdio server named `mcp-panel`.

- For the **ZIP**, use the absolute path of `mcp-panel-gateway.exe` as the command. Pass two arguments, `--profile` and the profile's absolute path.
- For a **source install**, use the absolute path of `python.exe` as the command. Add the following arguments as separate entries.

~~~text
-I
-B
-u
<absolute path of the install folder>\gateway.py
--profile
<absolute path of the profile JSON>
~~~

Add `--client codex` or `--client antigravity` to use indexed tools. For Codex, also set `omit_tools_from = ["direct"]` on the server entry. Without `--client`, the gateway uses shared tools.

### Profile format

A profile is a trusted execution configuration with an `mcpServers` object.

- **stdio** · `command` and `args`, with optional `env`, `env_vars`, `env_from` and `cwd`.
- **HTTP** · `url`. Remote addresses must use HTTPS. Loopback addresses may use HTTP. Map header names to environment variable names in `env_http_headers`, or use `bearer_token_env_var`. Do not put secret values in the profile.
- **Common fields** · `enabled`, `description`, `startup_timeout_sec`, `tool_timeout_sec`, `enabled_tools`, `disabled_tools`, `confirm_tools`, `read_tools`, `pinned_tools`. The meaning of each is in [Use the panel](usage.md#permissions-and-approval).

The gateway supports per-request JSON responses and SSE responses over Streamable HTTP. For an SSE-only HTTPS server, use **Add server → OAuth sign-in server → SSE**, which goes through the bundled adapter. Resources, prompts and server-initiated sampling are not relayed.

## Install from source and update

You need Python 3.11 or later with Tk. For OAuth from a source install, you also need Node.js and npm. Run these commands from the repository root.

~~~powershell
python -I -B install.py          # install or update
python -I -B install.py --check  # compare installed file hashes
~~~

New installs and updates work the same way. The installer replaces code and docs in `~\.agents\bin\mcp-panel` and keeps your profiles. If you edited installed files, check the conflict report first. Use `--offline` to keep the current npm modules.

Check connections or change the exposure mode from the command line. Without `--client`, the change applies to every connected agent. `--dry-run` shows the expected number of changes without saving.

~~~powershell
$panel = Join-Path $HOME '.agents\bin\mcp-panel'
python -I -B "$panel\manage.py" check
python -I -B "$panel\manage.py" optimize --client codex --dry-run
python -I -B "$panel\manage.py" common --client antigravity --dry-run
~~~

To build the ZIP yourself, see [Build and validation](development.md).

## Disconnect and remove

**Connect agents → Disconnect** removes only that agent's `mcp-panel` entry. Profiles, tool lists and OAuth logins are kept. Reconnect MCP in the agent to apply it. If you hand-edited the Codex TOML block and its format differs, MCP Panel stops instead of changing it. Edit the file yourself.

For a source install, disconnect every agent that uses it, then run `python -I -B install.py --remove`. It removes only unmodified installed files and keeps profiles, login data, npm modules and shortcuts. For the ZIP, delete the extracted folder.

## Files in your user folder

| Path under your home folder | Contents |
|---|---|
| `.agents/bin/mcp-panel` | Source install code and optional OAuth modules |
| `.agents/mcp-panel/profiles/<client>.json` | Profiles for claude, codex, pi and antigravity |
| `.agents/mcp-panel/profiles/.panel-cache` | Tool lists per profile path and server config, and usage statistics. Request arguments and results are not stored. |
| `.agents/mcp-panel/auth/<server>` | OAuth login data for that server |
| `.agents/mcp-panel/language.txt` | Display language preference (System, English or Korean) |
| `.agents/mcp-panel/local-ports.json` | Your STDIO port display settings |

Treat the `auth` folder as private to your Windows user. Keep it out of sharing, sync and Git.
