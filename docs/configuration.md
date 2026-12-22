**English** | [한국어](configuration.ko.md)

[MCP Panel](../README.md) · [Start](start.md) · [Usage](usage.md) · **Configuration** · [Troubleshooting](troubleshooting.md)

# Configure servers and profiles

A profile records the servers, connection details and permissions for one agent. The running gateway uses that profile even when the panel is closed. To connect an agent for the first time, follow [Get started](start.md).

## Choose a connection

Choose **Add server**, select the agents and give the server a unique name in each profile.

- **Local (STDIO)** runs an executable with arguments. **Remote URL (HTTP)** uses HTTPS or loopback HTTP, with optional headers mapped from environment variables.
- **Local JSON** reads a changing address and optional credentials from the service’s file.
- **OAuth sign-in** supports Streamable HTTP or SSE over HTTPS. See [Shared OAuth](#shared-oauth).
- **Paste JSON · TOML** accepts a trusted example or a local file. It recognizes `mcpServers`, `servers`, `mcp_servers`, `mcp` and single JSON entries with a `name`. Review the source arguments and select one or more entries in the preview. The source file stays unchanged.

Imports recognize `${VAR}`, `${env:VAR}` and `{env:VAR}` references in environment variables and headers, Bearer headers and Codex’s `bearer_token_env_var`. The importer skips entries with literal environment values or headers, interactive prompts, URL queries or unsupported options. Review these entries manually.

New imports are off by default. Selecting **Turn on and load tool lists after adding** runs the selected servers immediately after saving. Otherwise, review the settings, switch on the server, click **Refresh all tools** and reconnect MCP.

## Local JSON connections

Choose **Add server → Local JSON** for a local Streamable HTTP service. Give it a name and select the agents. Use a trusted local UTF-8 JSON file of up to 64 KiB. You can enter the absolute path while the service is off. For safety, importing a sample cannot select a local connection file.

1. Under **Address in the file**, select **Port field** and enter a JSON pointer such as `/runtime/port`. The gateway uses `http://127.0.0.1` with that port and the path you enter (default `/mcp`). Alternatively, choose **URL field** and enter a pointer such as `/server/url`. Only HTTP or HTTPS on `127.0.0.1`, `localhost` or `[::1]` is supported. Omit user info, queries and fragments.
2. Under **Authentication**, choose no authentication, Bearer or a custom header. For either authenticated mode, enter a pointer such as `/auth/key`. A custom header such as `X-API-Key` gets the raw value. Never paste the token. Use `~1` for a slash and `~0` for a tilde in a field name.
3. Save, start the service and **Refresh all tools**. The gateway checks the file before sending requests and starts a new session when the address or token changes. It never replays a tool call. If the file changes during approval, refresh the list and review the action again.

Example profile entry for a service that publishes a port and a Bearer token in nested fields

~~~json
{"connection_file":{"path":"C:/ProgramData/Example/service.json","port":"/runtime/port","token":"/auth/key"}}
~~~

For AppSandbox, choose `C:\ProgramData\AppSandbox\host.json`, **URL field** `/mcpEndpoint` and **Bearer** `/token`. This replaces the v0.0.3 `--appsandbox` command. When upgrading, record any custom permissions and timeouts, replace the old stdio entry with this connection and restore those settings. Keep the agent's gateway registration.

## Shared OAuth

1. Choose **Add server → OAuth sign-in**, enter a name and HTTPS MCP URL, choose Streamable HTTP or SSE and select the agents that share the account.
2. Click **Add OAuth server**.
3. Click **Refresh all tools** and approve the sign-in in your browser.

Select only agents that should have that account's permissions from the start. If the server name list changed, reconnect the existing agents.

All profiles use the same local OAuth store for the same provider name, including after a new login or re-approval. Context7 OAuth is independent of the Codex model login. The pinned [mcp-remote](https://github.com/punkpeye/mcp-remote) version handles token refresh and browser approval. Servers that require client pre-registration may need extra setup.

**Shared OAuth sign-in** shows which profiles share the login and whether a login file exists. A file existing does not mean the login is valid.

- **Sign in again** signs in to a separate folder, checks the tool list and login file, then switches all shared profiles together. Disabled states and per-profile permissions are kept. If a profile changes during the process, the switch stops.
- **Turn off everywhere** disables the server in every linked profile.

Both actions keep the previous login file and the provider's approval. To give another profile the existing account, use **Apply assignment**.

To revoke access, disconnect the app in the provider's account. Turning a server off blocks later requests from that profile only. Other profiles and the provider approval are unaffected.

## Permissions and approval

Set these in **Tools & permissions**. They apply to search, describe and call in both exposure modes. Changes do not stop work already in progress.

| Setting | Profile key | Meaning |
|---|---|---|
| Allowlist | `enabled_tools` | Only these tools run. An empty list blocks all tools. |
| Blocklist | `disabled_tools` | Overrides the allow list. |
| Tools to confirm on every call | `confirm_tools` | Comma-separated names, or `*` for all. Default: none. |
| Read-only tools for filtering and paging | `read_tools` | Tools you have checked are read-only. Allows result filters and paging. |
| Read tools to pin | `pinned_tools` | Shared tools mode only. See [Pins](usage.md#pins). |

When a confirmation is required, a window shows the server and tool name. Use **Show arguments** if needed. If you close the window or wait 90 seconds, the gateway does not send the tool call. It may have connected and read the tool list before asking.

The agent's own approval in shared tools mode applies to `call_tool` as a whole, not to each downstream tool. Avoid auto-approving `call_tool` for a profile that includes risky tools.

The reviewed reads include AppSandbox `api_version`, Fusion `fusion_mcp_read`, BRW `catalog`, and Context7 `resolve-library-id` and `query-docs`. They are recognized only when name, description and schema fingerprint match. Add other tools to `read_tools` only after confirming they are actually read-only.

## Choose how tools are exposed

Each agent sees its tools in one of two ways. Choose the mode for Codex and Antigravity in **Agents → Tool exposure**, then reconnect MCP in that agent.

| Client | Recommended mode | How it works |
|---|---|---|
| Codex | Indexed tools | Each allowed tool is passed to Codex's own search index. Registered with `omit_tools_from = ["direct"]` so tools are not exposed up front. |
| Antigravity | Indexed tools | Shows tool names and caches each schema on disk. In CLI tests, token use varied widely by task. |
| Claude Code, Pi, others | Shared tools | Three tools search, describe and call. Pi registers only these three as direct tools. |

Use **Shared tools** for Codex if your Codex environment does not support tool search, or for Antigravity if it cannot use the schema cache. Only shared tools offer result filters, paging and the Context7 shortcut. With indexed tools, tool names change to `server__tool`, so check the agent's existing approval rules and skills. See [Guide for agents](agents.md) for what the agent sees in each mode and [Tool exposure and tokens](tokens.md) for cost trade-offs.

## Other clients

**Agents → Settings for other clients** checks for the default user config files of Cursor, Windsurf, VS Code, VS Code Insiders, Claude Desktop and Gemini CLI, and shows a config snippet that connects an existing profile. Finding a file does not mean the client is installed or verified to work. MCP Panel does not edit these files. Merge the snippet yourself only if you want that client to share the profile.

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

## Profile format

A profile is a trusted execution configuration with an `mcpServers` object.

- **stdio** · `command` and `args`, with optional `env`, `env_vars`, `env_from` and `cwd`.
- **Local JSON** · `connection_file` for local services with changing addresses or tokens. See [Local JSON connections](#local-json-connections).
- **HTTP** · `url`. Remote addresses must use HTTPS. Loopback addresses may use HTTP. Map header names to environment variable names in `env_http_headers`, or use `bearer_token_env_var`. Do not put secret values in the profile.
- **Common fields** · `enabled`, `description`, `startup_timeout_sec`, `tool_timeout_sec`, `enabled_tools`, `disabled_tools`, `confirm_tools`, `read_tools`, `pinned_tools`. See [Permissions and approval](#permissions-and-approval).

The gateway supports per-request JSON responses and SSE responses over Streamable HTTP. For an SSE-only HTTPS server, use **Add server → OAuth sign-in → SSE only**, which goes through the bundled adapter. Resources, prompts and server-initiated sampling are not relayed.

## Files in the portable folder

The Rust executables resolve the following paths from their own folder, independent of the working directory. The installation must be writable. If storage is unavailable, the panel reports a failure and does not redirect writes to the user profile.

| Relative path | Contents |
|---|---|
| `data/profiles/<client>.json` | The claude, codex, pi and antigravity profiles |
| `data/auth/<scope>/` | Shared OAuth login files. Managed adapter paths start with `@mcp-panel/` and resolve at launch. |
| `data/cache/` | One current catalog and up to 12 recent status entries per server and profile |
| `data/usage/` | SQLite daily totals and optional token estimates. Tool arguments and results are excluded. |
| `data/language.txt`, `data/local-ports.json` | Language preference and STDIO port display settings |
| `data/migration.json` | Original registration paths and comparison hashes for recovery after an import |

A newly created `data/` on NTFS grants access to the current Windows account, administrators and SYSTEM. Use a trusted installation folder. Keep profiles, authentication data and backups out of shared drives, sync and Git. The four agents still use their own settings files. Moving the app cannot move Windows, browser or external server caches. A manually supplied profile outside the portable layout uses `.panel-cache` next to that profile.

The previous Python ZIP and source installation use `~/.agents/mcp-panel/` for profiles, login data and preferences, with `profiles/.panel-cache/` for catalogs and statistics. The Python installer keeps code in `~/.agents/bin/mcp-panel/`.

## Update the Windows ZIP

Close the panel and finish active agent sessions before a planned update. Back up the installation and the affected agent settings privately. Check the [new ZIP](start.md). For a Rust update, keep the existing `data/` and replace the program files and complete `oauth/` directory. Never overwrite `data/` with a blank directory.

### First migration from the Windows Python ZIP

Extract the native edition to its permanent location. Leave the old home folder intact. Run this in PowerShell in the new installation directory before creating new profiles.

~~~powershell
& '.\MCP Panel.exe' --migrate --dry-run 2>&1 | Out-Host
~~~

Check the profile, registration and login counts. If the paths and counts are correct, run the import once.

~~~powershell
& '.\MCP Panel.exe' --migrate 2>&1 | Out-Host
~~~

The import copies supported profiles, current catalogs, recent events, usage and referenced login stores. It updates managed agent entries while retaining unrelated settings and custom options. A nonempty destination, conflicting registrations or linked source files can stop the import. Existing sessions keep using their original profile until they reconnect. The original home data stays available for recovery. Changes to the two copies do not sync.

### Move or recover

Run these options with `MCP Panel.exe` in the same way. Check the output with `--dry-run` first, then omit it to save.

- **`--relink`** updates managed Rust registrations after moving the full folder, including `data/`. Check manually entered server paths separately.
- **`--resume-migration`** completes outstanding registrations if the data was installed but registration updates were interrupted. It checks for edits since the import.
- **`--restore-registrations`** restores the recorded Python registrations. Use it before restoring the old executables and their matching runtime at the original location. This operation leaves both data copies in place. If an agent entry has changed independently, review it first.

For Python source installations, use [the source installer](development.md#install-from-source-and-update).

## Disconnect and remove

**Agents → Disconnect** removes only that agent's `mcp-panel` entry. Profiles, tool lists and OAuth logins are kept. Reconnect MCP in the agent to apply it. If you hand-edited the Codex TOML block and its format differs, MCP Panel stops instead of changing it. Edit the file yourself.

Disconnect all agents using this installation. For a source install, run `python -I -B install.py --remove`. It removes only unmodified installed files and keeps profiles, login data, npm modules and shortcuts. Before removing an extracted ZIP folder, back up any `data/` you want to keep. Deleting the folder also removes the portable profiles and logins.
