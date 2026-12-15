**English** | [한국어](usage.ko.md)

[MCP Panel](../README.md) · [Start](start.md) · **Usage** · [Configuration](configuration.md) · [Troubleshooting](troubleshooting.md)

# Manage servers across agents

Use **Add server** to [register a new server](configuration.md#choose-a-connection). For one you already use, select its row and decide what needs to change. The panel compares global user settings, not project overrides.

## Choose the right action

| Goal | Action |
| --- | --- |
| Give another agent access to a server | **Assign agents** copies the selected entry to a new profile. |
| Match a timeout on two existing entries | **Edit → Apply to other agents** copies only the fields you select. |
| See why one agent behaves differently | Open **Differences**, select the server and click the highlighted tab on the agent card. |
| Pause a server without losing its settings | **Manage → Turn off** in that agent's profile. |

## Differences

The **Differences** view lists servers whose basics, environment, run options, or tools and permissions differ between agents. The same config letter means the compared items match. In an agent card, click a differing item under **Edit here** to open that tab. Variable values, raw headers and arguments are not shown, and logins are not checked.

In the [example screenshot](../panel-example.png), select **filesystem → Codex → Run options**. Set **Call timeout (s)** to `120`. Choose **Apply to other agents**, select **Antigravity** and only **Call timeout**, then **Preview changes → Save & apply**. Check that both entries now show the same timeout. An explicit value and a default may still compare differently.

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
| Edit → Delete from profile | Removes the server from this profile only. |
| Recent status | Time and result type of the last 12 events for the current config. Arguments, responses and secrets are not recorded. Concurrent writes from several processes can drop entries. |
| Shared OAuth | See [Shared OAuth](configuration.md#shared-oauth). |

**Profile location** opens the profile so you can edit the JSON directly. **File location** opens the config file of a server registered directly in an agent. Those servers are read-only in the panel.

## Edit a server

The editor has four tabs. A tab with a difference from other agents is marked with ●, and **Edit** opens the first such tab.

- **General** — command, arguments and description. Use `npx`, `uvx`, `docker`, `python` or an executable path. Arguments are a JSON array of strings, for example `["mcp-server-time", "--local-timezone=Asia/Seoul"]` with `uvx`. Leaving command, URL or arguments empty keeps the current value. Enter `[]` to clear all arguments.
- **Environment variables** (or [Authentication](configuration.md#local-json-connections) for local JSON) — values passed to a stdio server. Use the folder picker for paths. Typed values are masked on screen but stored in plain text in the profile, so put secrets in system environment variables and enter only the variable name. You can map a different variable name. For HTTP servers, enter an environment variable per header or a Bearer token variable; `Bearer ` is added for you. The values must be present in the gateway's environment.
- **Run options** — enabled state, start and call timeouts (defaults 10 and 120 seconds) and the stdio working folder. Give servers that install packages on first start a longer start timeout.
- **Tools & permissions** — see [Permissions and approval](configuration.md#permissions-and-approval).

**Apply to other agents** saves this edit and copies only the items you choose — timeouts, enabled state, allow and block lists, per-call approval, read-only list — to servers with the same name and transport. Preview the changes per agent, then click **Save & apply**. Command, paths, environment, authentication and pinned tools on the targets are kept. Applying an unset value can remove a limit on the target.

After changing connection details, run **Manage → Connect & refresh** and reconnect MCP.

## Local ports

For active local HTTP/HTTPS, local JSON and loopback SSE entries, the panel checks Windows TCP listening state every 30 seconds. Click the indicator at the bottom right to see server, address, state and agents. Rows with the same name and address are merged. If there is nothing to show, the indicator disappears. No requests are sent and no MCP servers are started.

STDIO servers often have no port. To show one, use **Connect agents → Local ports**, pick a server name, and enter a port or a local JSON file (up to 64 KiB) with an integer top-level `port`. The file is read every time. Save an empty value to remove it. The mapping is stored only in your `~/.agents/mcp-panel/local-ports.json`.

## Usage

**Stats → Usage** shows, per profile for today, the last 7 days or the last 30 days. It reports call attempts, successes, tool errors, unknown results, average response time and JSON response size.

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
- **Added size** estimates the extra cost of the declaration in o200k_base tokens for measured tools and UTF-8 bytes otherwise. Check your host's billing separately if it defers loading or omits calls.

Pinned names must use letters, digits, underscores and hyphens, at most 48 characters including the separator, with no double underscore inside a name. A pin needs a saved tool list and must be a reviewed read or listed in `read_tools`. After a config or schema change, refresh and reconnect. Each pin adds to the initial token cost. The default is no pins. To measure sizes, see [Tool exposure and tokens](tokens.md).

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

If a dialog is open when you change [the interface language](start.md), the change takes effect the next time you start the app.
