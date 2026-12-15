**English** | [한국어](troubleshooting.ko.md)

[MCP Panel](../README.md) · [Start](start.md) · [Usage](usage.md) · [Configuration](configuration.md) · **Troubleshooting**

# Troubleshooting

Start with the affected agent's card. **Manage → Recent status** shows recent outcomes for this configuration. A saved tool count only means that the panel has a catalog. An open port only means something is listening.

## I see File location instead of Manage

The agent registered this server directly. MCP Panel can compare the entry but cannot edit it. Open **File location** to inspect the original. To move it, keep a private copy of its settings, connect the agent, remove the direct registration in the original client and [add the server to its profile](configuration.md#choose-a-connection). Review permissions before enabling it.

If tools appear twice, check the agent's own settings and host injection. With T3, Paseo or Orca, keep the host's MCP injection list empty for servers managed by the panel. Built-in host tools are separate. Project-level overrides do not appear in the panel.

## The agent cannot find a tool

1. Check the correct profile. A dash means no assignment. **Off** means the entry is disabled, including after import. [Assign the server](usage.md#assign-agents) or turn it on after reviewing its configuration.
2. Check [tool permissions](configuration.md#permissions-and-approval). An empty allowlist blocks every tool. A blocklist takes priority.
3. Start the upstream service, then select **Manage → Connect & refresh** on this agent's card. F5 only redraws the panel with current settings.
4. Reconnect MCP in that agent or start a new session. A shared profile may expose just three tools. In indexed mode, an `index_tools` entry means the tool list is missing. See [tool naming and discovery](agents.md).

## The server fails to start

- **Local command** — test the launcher in PowerShell. For the [Time example](start.md), check `uvx --version`. Restart the agent after changing PATH. If the first package download takes longer than 10 seconds, increase **Run options → Startup timeout (s)**. The call timeout is separate.
- **HTTP** — check the service, address and port. For a [local JSON connection](configuration.md#local-json-connections), check the file path and field names after restarting the app. Keep tokens out of screenshots and error reports.
- **OAuth** — check which profiles share the login in **Manage → Shared OAuth**. If approval has expired, use **Sign in again** and complete the browser prompt. See [shared sign-in](configuration.md#shared-oauth) before changing the account.

## A call timed out or the connection changed

If the message says `No tool call sent`, refresh the list and review the request again. If the outcome is uncertain, check the target app before repeating any operation that changes data. Closing a connection does not undo work already started. MCP Panel never automatically replays a tool call.

For differing timeouts, [compare the two agents](usage.md#differences). For a moved installation or a gateway that can no longer be found, [check the registered path](configuration.md#update-the-windows-zip).
