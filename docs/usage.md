**English** · [한국어](usage.ko.md) · [README](../README.md)

# Use the panel

This guide covers the MCP Panel window after at least one agent is connected. To install or connect agents, see [Install and connect](install.md).

## Main window

Each row is a server and each column is an agent. Under each column title you can see the agent's exposure mode and how many servers it has. Select a row to see the details panel for that server.

| Key | Action |
|---|---|
| Ctrl+1 to Ctrl+4 | Switch between All, **Differences**, Partial, Disabled |
| Ctrl+F / Esc | Search by server name, host or transport / clear search |
| F5 | Refresh |
| Ctrl+N / Ctrl+I | **Add server** / import JSON or TOML |
| Enter or double-click | Edit the selected server (Ctrl+S saves in the editor) |
| Right-click | Server menu for that row |

When the window is narrow, the details panel moves below the list. Click an agent name in the table header to see its connection and exposure mode. **Help** in the menu bar lists the basic steps and shortcuts.

Choose **View → Language** to select System, English or 한국어. System uses Korean when Windows displays Korean and English otherwise. Restart when prompted, or reopen the app later. If a dialog is open, the change takes effect the next time you start the app.

### What to check separately

- Only global (user-level) agent settings are compared.
- Port status and saved tool counts do not mean a login is valid or a server is running.
- An external installer that rewrites an agent's config can register a server twice. The comparison marks duplicates. Check that agent's own config file.

## Add a server

**Add server** offers four ways in. Each asks which connected agents should use the server. A name that is already registered cannot be added again.

- **Enter a command or URL.** A stdio executable with a JSON array of arguments, or an HTTPS or loopback HTTP URL with headers mapped from environment variables.
- **Local JSON connection.** Read a changing HTTP address and optional credentials from the service's own file.
- **OAuth sign-in server.** An HTTPS MCP URL using Streamable HTTP or SSE. See [Shared OAuth](#shared-oauth).
- **Import JSON · TOML sample.** Paste a trusted example or open a file. Supports `mcpServers`, `servers`, `mcp_servers`, `mcp`, and a single JSON server with `name`. You pick one server and it is added turned off. Nothing is installed or run, and the source file is not changed. Arguments are copied as-is, so read the original first.

Import recognizes `${VAR}`, `${env:VAR}` and `{env:VAR}` in environment variables and headers, Bearer headers, and Codex's `bearer_token_env_var`. It skips literal environment and header values, interactive host inputs such as `${input:...}`, URL query strings and unsupported options. Add those yourself in the editor.

After adding a server, select it and use **Manage → Connect & refresh** to save its tool list, then reconnect MCP in the agent.

### Local JSON connections

Choose **Add server → Local JSON connection** for a local Streamable HTTP service. Give it a name and select the agents. Use a trusted local UTF-8 JSON file of up to 64 KiB. You can enter the absolute path while the service is off. For safety, importing a sample cannot select a local connection file.

1. In **General**, select **Port field** and enter a JSON pointer such as `/runtime/port`. The gateway uses `http://127.0.0.1` with that port and the path you enter (default `/mcp`). Alternatively, choose **Full URL field** and enter a pointer such as `/server/url`. Only HTTP or HTTPS on `127.0.0.1`, `localhost` or `[::1]` is supported. Omit user info, queries and fragments.
2. Under **Authentication**, choose no authentication, Bearer or a custom header. For either authenticated mode, enter a pointer such as `/auth/key`. A custom header such as `X-API-Key` gets the raw value. Never paste the token. Use `~1` for a slash and `~0` for a tilde in a field name.
3. Save, start the service and **Connect & refresh**. The gateway checks the file before sending requests and starts a new session when the address or token changes. It never replays a tool call. If the file changes during approval, refresh the list and review the action again.

Example profile entry for a service that publishes a port and a Bearer token in nested fields

~~~json
{"connection_file":{"path":"C:/ProgramData/Example/service.json","port":"/runtime/port","token":"/auth/key"}}
~~~

For AppSandbox, choose `C:\ProgramData\AppSandbox\host.json`, **Full URL field** `/mcpEndpoint` and **Bearer** `/token`. This replaces the v0.0.3 `--appsandbox` command. When upgrading, record any custom permissions and timeouts, replace the old stdio entry with this connection and restore those settings. Keep the agent's gateway registration.

## Assign agents

Use **Assign agents** in the details panel, or **＋ Add** on a row where an agent has no entry.

- Agents you add copy the selected source's connection, permissions, enabled state and shared OAuth account.
- Unchecking an agent and confirming deletes the server from that profile. To pause it instead, use **Manage → Turn off**.
- Other agents keep their own settings and permissions. Each profile keeps its own tool list.

## Manage a server

Select a row and click **Manage** next to an agent.

| Action | What it does |
|---|---|
| **Connect & refresh** | Connects to the server and saves its allowed tools. Reconnect MCP in the agent afterwards. |
| Turn on / Turn off | Takes effect on the next request. |
| Edit | Opens the editor (see below). |
| Copy to other agents | Copies environment, arguments, permissions and OAuth account to profiles that do not have the server. |
| Delete from profile | Removes the server from this profile only. |
| Recent status | Time and result type of the last 12 events for the current config. Arguments, responses and secrets are not recorded. Concurrent writes from several processes can drop entries. |
| Shared OAuth | See [Shared OAuth](#shared-oauth). |

**Profile location** opens the profile so you can edit the JSON directly. **File location** opens the config file of a server registered directly in an agent. Those servers are read-only in the panel.

## Edit a server

The editor has four tabs. A tab with a difference from other agents is marked with ●, and **Edit** opens the first such tab.

- **General** — command, arguments and description. Use `npx`, `uvx`, `docker`, `python` or an executable path. Arguments are a JSON array of strings, for example `["mcp-server-time", "--local-timezone=Asia/Seoul"]` with `uvx`. Leaving command, URL or arguments empty keeps the current value. Enter `[]` to clear all arguments.
- **Environment variables** — values passed to a stdio server. Use the folder picker for paths. Typed values are masked on screen but stored in plain text in the profile, so put secrets in system environment variables and enter only the variable name. You can map a different variable name. For HTTP servers, enter an environment variable per header or a Bearer token variable; `Bearer ` is added for you. The values must be present in the gateway's environment.
- **Run options** — enabled state, start and call timeouts (defaults 10 and 120 seconds) and the stdio working folder. Give servers that install packages on first start a longer start timeout.
- **Tools & permissions** — see below.

**Apply to other agents** saves this edit and copies only the items you choose — timeouts, enabled state, allow and block lists, per-call approval, read-only list — to servers with the same name and transport. Preview the changes per agent, then click **Save & apply**. Command, paths, environment, authentication and pinned tools on the targets are kept. Applying an unset value can remove a limit on the target.

After changing connection details, run **Manage → Connect & refresh** and reconnect MCP.

## Permissions and approval

Set these in **Tools & permissions**. They apply to search, describe and call in both exposure modes. Changes do not stop work already in progress.

| Setting | Profile key | Meaning |
|---|---|---|
| Allowlist | `enabled_tools` | Only these tools run. An empty list blocks all tools. |
| Blocklist | `disabled_tools` | Overrides the allow list. |
| Tools to confirm on every call | `confirm_tools` | Comma-separated names, or `*` for all. Default: none. |
| Read-only tools for filtering and paging | `read_tools` | Tools you have checked are read-only. Allows result filters and paging. |
| Read tools to pin | `pinned_tools` | Shared tools mode only. See [Pins](#pins). |

When a confirmation is required, a window shows the server and tool name. Use **Show arguments** if needed. Closing it or waiting 90 seconds rejects the call and nothing is sent.

The agent's own approval in shared tools mode applies to `call_tool` as a whole, not to each downstream tool. Avoid auto-approving `call_tool` for a profile that includes risky tools.

Some reads are reviewed in advance: AppSandbox `api_version`, Fusion `fusion_mcp_read`, BRW `catalog`, and Context7 `resolve-library-id` and `query-docs`. They are recognized only when name, description and schema fingerprint match. Add other tools to `read_tools` only after confirming they are actually read-only.

## Differences

The **Differences** view lists servers whose basics, environment, run options, or tools and permissions differ between agents. The same config letter means the compared items match. In an agent card, click a differing item under **Edit here** to open that tab. Variable values, raw headers and arguments are not shown, and logins are not checked.

## Local ports

For enabled local HTTP/HTTPS servers and loopback SSE entries, the panel checks Windows TCP listening state every 30 seconds. Click the indicator at the bottom right to see server, address, state and agents. Rows with the same name and address are merged. If there is nothing to show, the indicator disappears. No requests are sent and no MCP servers are started.

STDIO servers often have no port. To show one, use **Connect agents → Local ports**, pick a server name, and enter a port or a local JSON file (up to 64 KiB) with an integer top-level `port`. The file is read every time. Save an empty value to remove it. The mapping is stored only in your `~/.agents/mcp-panel/local-ports.json`.

## Shared OAuth

1. **Add server → OAuth sign-in server**: enter a name and HTTPS MCP URL, choose Streamable HTTP or SSE, and select the agents that share the account.
2. Click **Add to profiles**.
3. In any of those agents, run **Manage → Connect & refresh** and approve in the browser.

Select only agents that should have that account's permissions from the start. If the server name list changed, reconnect the existing agents.

All profiles use the same local OAuth store for the same provider name, including after a new login or re-approval. Context7 OAuth is independent of the Codex model login. The pinned [mcp-remote](https://github.com/punkpeye/mcp-remote) version handles token refresh and browser approval. Servers that require client pre-registration may need extra setup.

**Manage → Shared OAuth** shows which profiles share the login and whether a login file exists. A file existing does not mean the login is valid.

- **Sign in again** signs in to a separate folder, checks the tool list and login file, then switches all shared profiles together. Disabled states and per-profile permissions are kept. If a profile changes during the process, the switch stops.
- **Turn off all** disables the server in every linked profile.

Both keep the previous login file and the provider's approval. To give another profile the existing account, use **Manage → Copy to other agents**.

To revoke access, disconnect the app in the provider's account. Turning a server off blocks later requests from that profile only. Other profiles and the provider approval are unaffected.

## Usage

**Stats → Usage** shows, per profile for today, the last 7 days or the last 30 days: call attempts, successes, tool errors, unknown results, average response time and JSON response size.

- Searches, connection failures and rejected approvals are not counted as attempts. A call whose response was not confirmed counts as unknown.
- Average time runs from the start of the downstream call to its response or exception.
- Successful stdio searches and describes are counted separately. Searches without a server appear as (All).
- Saved KiB is the original result size minus the filtered or paged result size. Model tokens and charges are not included.

Statistics are stored per profile as SQLite files in `.panel-cache` next to the profile, by server name and local date. Changing a server's config keeps the same totals if the name is unchanged. Rows older than 30 days are removed on the next write. If saving fails, the call result is still returned and statistics may be missing. Recording starts after each client starts the new gateway.

## Pins

Shared tools mode only. In **Stats → Pin suggestions**, choose a profile and 7 or 30 days. Select a suggestion and confirm **Pin** to change only that profile's `pinned_tools`. It takes effect after the client reconnects MCP. Undo it on the same screen with **Unpin**, or manage pins by hand in **Manage → Edit**.

A tool is suggested when all of these hold. Nothing changes until you apply it.

- It is an allowed read-only tool, its saved list is at most 7 days old, and its declaration is 1,024 bytes or less.
- In the chosen period it succeeded on at least 2 different days, at least 5 times, and at least 3 times **after search**.
- **After search** means the next tool request on the same gateway, within 120 seconds of a search result or description, called that tool and succeeded. When several conversations share a connection this is approximate. **Direct calls** counts successes through the pinned name.
- Failures, rejections, refreshes, combined lookups, filters and paging are excluded. After permissions or the tool definition change, counts may use a different identifier. Past server totals are not used to estimate tool use.
- Recommendation data stores no tool names, queries, arguments or response bodies, only SHA-256 identifiers built from profile, server config and tool declaration, with counts by local date. The regular tool list cache does contain tool names and schemas.
- **Added size** is the estimated size the declaration adds to the tool list: o200k_base tokens for measured tools and UTF-8 bytes otherwise. Check your host's billing separately if it defers loading or omits calls.

Pinned names must use letters, digits, underscores and hyphens, at most 48 characters including the separator, with no double underscore inside a name. A pin needs a saved tool list and must be a reviewed read or listed in `read_tools`. After a config or schema change, refresh and reconnect. Each pin adds to the initial token cost. The default is no pins. To measure sizes, see [Tool exposure and tokens](tokens.md).
