**English** | [한국어](usage.ko.md)

[MCP Panel](../README.md) · [Start](start.md) · **Usage** · [Configuration](configuration.md) · [Troubleshooting](troubleshooting.md)

# Manage servers across agents

Use **Add server** to [register a new server](configuration.md#choose-a-connection). For one you already use, select its row and decide what needs to change. The panel compares global user settings, not project overrides.

## Choose the right action

| Goal | Action |
| --- | --- |
| Give another agent access | Select it under **Agents** and click **Apply assignment**. |
| Match a timeout on two entries | Use **Edit common settings** and select just the two targets. |
| Compare agents | Choose **Differences** and select the server. |
| Pause one entry | Turn it off under **Settings by agent**. |

## Differences

The **Differences** filter shows servers with different connections, environments, run options or permissions. Letters in **Settings by agent** group entries with matching comparison fields. The panel does not test logins during comparison. An explicit value and an implicit default can have different letters.

In the [example](../panel-example.png), select **filesystem → Edit common settings**. Keep **Unify only the options I change** selected. Under **Apply to**, select only Codex and Antigravity. Set **Call timeout** to `120`, click **Save** and check the values again. The commands, environment variables and permissions stay unchanged.

## Assign agents

Select a server. If copies differ, first choose the source under **Settings**, for example **Codex only**. Save any edits before changing assignments.

- Under **Agents**, select the new agents and keep existing ones selected. Review the additions and removals, then click **Apply assignment**.
- Each new copy inherits the source connection, permissions, on/off state and shared OAuth account. An existing copy keeps its settings.
- Deselecting an agent removes the server from that profile. To pause it, use its switch instead.
- Click **Refresh all tools** to populate the new catalogs and reconnect MCP in the affected agents.

## Manage a server

Select a row in **Servers** to open its details.

| Action | Effect |
|---|---|
| **Refresh all tools** | Connects to enabled copies and saves their tool lists. Reconnect MCP afterwards. |
| Top switch | Turns all managed copies on or off. The switches under **Settings by agent** control individual copies. |
| **Tools** | Shows the selected agent’s cached list and policy badges. Switch agents to compare approval requirements. |
| **… → Delete server…** | Removes the entry from the selected profiles. |
| **Recent history** | Shows the last 12 event times and outcomes for the current configuration. Arguments, responses and secrets are excluded. |
| **Shared OAuth sign-in** | Shows the login state and [which profiles share it](configuration.md#shared-oauth). |

When you disable, remove or reconfigure a server, the gateway closes its old connection on the next tool list or call. A request already sent to that server can still finish. Its result stays out of **Recent history** for the new configuration. Other servers stay connected.

In **Agents**, use **Panel profile** to locate the profile or **Config file** to locate the agent’s settings. Direct entries are read-only in the panel.

## Edit a server

Choose one agent or **Edit common settings**. When copies differ, the default mode changes only the options you edit. **Make all selected agents identical** also copies the base agent’s connection and permissions. Review **Apply to** before saving. Each copy keeps its own on/off state.

- **Executable** and **Arguments** specify the stdio program and one argument per row. For example, with `uvx`, enter `mcp-server-time` and `--local-timezone=Asia/Seoul` on separate rows. **Edit as JSON array** accepts `["mcp-server-time", "--local-timezone=Asia/Seoul"]`.
- **Environment variables** can reference system variables. Direct values are stored as plain text in the profile. Keep secrets in environment variables and enter only their names. For HTTP, choose a variable per header or a Bearer token variable. See also [local JSON](configuration.md#local-json-connections).
- **Run options** includes the working folder and timeouts in seconds. Startup defaults to 10 and calls to 120. Fractional values over 0 and up to 86,400 are allowed.
- **Tools & permissions** controls [allowed tools and approval](configuration.md#permissions-and-approval).

**Save** checks the selected copies together. If another editor changed a target, review your draft, discard it and reopen the latest settings. Use **Save & refresh tools** after changing connection details, then reconnect MCP.

## Local ports

**Local Ports** reads Windows TCP listener status for enabled loopback HTTP, HTTPS, SSE and local JSON connections. **Check again now** updates the list without starting servers or sending requests. An open port alone does not verify MCP or authentication.

Under **STDIO port mapping**, enter a port or a local JSON file up to 64 KiB with an integer top-level `port`. Save an empty value to remove the mapping. Rust stores it in `data/local-ports.json` inside the installation. The Python edition uses `~/.agents/mcp-panel/local-ports.json`.

## Usage

**Usage & Pins → Calls** shows totals by profile for today, the last 7 days or the last 30 days. It reports call attempts, successes, tool errors, unknown results, average response time and JSON response size.

- Searches, connection failures and rejected approvals are not counted as attempts. A call whose response was not confirmed counts as unknown.
- Average time runs from the start of the downstream call to its response or exception.
- Successful stdio searches and describes are counted separately. Searches without a server appear as (All).
- Saved KiB is the original result size minus the filtered or paged result size. Model tokens and charges are not included.

Each profile has a SQLite database in `data/usage/` in the Rust edition or `.panel-cache` next to the profile in the Python edition. Totals are grouped by server name and local date. Changing a server's config keeps the same totals if the name is unchanged. Rows older than 30 days are removed on the next write. If saving fails, the call result is still returned and statistics may be missing. Recording starts after each client starts the new gateway.

## Pins

In shared tools mode, open **Usage & Pins → Pin suggestions** and choose a profile and 7 or 30 days. **Pin** changes that profile’s `pinned_tools` and takes effect when the agent reconnects MCP. Use **Unpin** to undo it, or edit the list in **Tools & permissions**.

A tool is suggested when all of these hold. Nothing changes until you apply it.

- It is an allowed read-only tool, its saved list is at most 7 days old, and its declaration is 1,024 bytes or less.
- In the chosen period it succeeded on at least 2 different days, at least 5 times, and at least 3 times **after search**.
- **After search** means the next tool request on the same gateway, within 120 seconds of a search result or description, called that tool and succeeded. When several conversations share a connection this is approximate. **Direct calls** counts successes through the pinned name.
- Failures, rejections, refreshes, combined lookups, filters and paging are excluded. After permissions or the tool definition change, counts may use a different identifier. Past server totals are not used to estimate tool use.
- Recommendation data stores no tool names, queries, arguments or response bodies, only SHA-256 identifiers built from profile, server config and tool declaration, with counts by local date. The regular tool list cache does contain tool names and schemas.
- **Added size** estimates the extra cost of the declaration in o200k_base tokens for measured tools and UTF-8 bytes otherwise. Check your host's billing separately if it defers loading or omits calls.

Pinned names must use letters, digits, underscores and hyphens, at most 48 characters including the separator, with no double underscore inside a name. A pin needs a saved tool list and must be a reviewed read or listed in `read_tools`. After a config or schema change, refresh and reconnect. Each pin adds to the initial token cost. The default is no pins. To measure sizes, see [Tool exposure and tokens](tokens.md).

## Main window

Each row represents one server. The columns show the agents, tool count and actions. Select a row for details. Use **Agents** to check tool exposure and the sidebar to [change the language](start.md).

| Key | Action |
|---|---|
| Ctrl+K or / | Search servers. Press Enter for the first result. |
| N | Open **Add server** when outside a text field. |
| Ctrl+Enter | Submit the active dialog or save the current editor. |
| Ctrl+S | Save while editing a server. |
| Esc | Clear search, close a menu or leave the current dialog. |
