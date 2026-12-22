**English** | [한국어](start.ko.md)

[MCP Panel](../README.md) · **Start** · [Usage](usage.md) · [Configuration](configuration.md) · [Troubleshooting](troubleshooting.md)

# Connect your first MCP server

Connect one agent, ask it for the time in Seoul, then give another agent access to the same server. You can run the first check with just one agent.

## Install the Windows app

Download the [Windows x64 ZIP for v0.0.5](https://github.com/eerraa/mcp-panel/releases/download/v0.0.5/mcp-panel-0.0.5-windows-x64.zip) and [its SHA-256 file](https://github.com/eerraa/mcp-panel/releases/download/v0.0.5/mcp-panel-0.0.5-windows-x64.zip.sha256) into the same folder.

1. The Windows executables are unsigned. In PowerShell, open the folder containing the new ZIP and its adjacent `.sha256` file. Compare the hash with the first value in that file. Stop if they differ.

   ~~~powershell
   Get-FileHash .\mcp-panel-0.0.5-windows-x64.zip -Algorithm SHA256
   ~~~

2. Extract the entire ZIP into a permanent, writable folder controlled by your account. Keep **MCP Panel.exe**, **mcp-panel-gateway.exe** and **oauth/** together. For an existing installation, [migrate or update](configuration.md#update-the-windows-zip) before connecting agents. Leave an existing `data/` folder in place.
3. Open **MCP Panel.exe**. The browser opens a local page, normally at `http://127.0.0.1:22234/`. Use the language control in the sidebar. **Quit panel** stops the local app. Your agents can still run the gateway independently.

The native executables embed the WebUI and use the installed files directly. They need no Python, Tk or system Node.js. The Python fallback built with `-Runtime Onedir` also requires the shared `_internal/` directory. Neither build extracts to `%TEMP%\_MEI*`.

The native app creates **data/** beside the executables. It contains profiles, login files, cache, usage and preferences. Back it up privately. Agent configuration files remain in their usual locations. The browser, Windows and external MCP servers manage their own files. Review each server command and its arguments before running it with your Windows permissions.

## Connect one agent

In **Agents**, choose **Connect…** next to Claude Code, Codex, Pi or Antigravity. Check the proposed change and file location, then click **Connect**. Keep the default tool mode for this exercise.

The panel adds one `mcp-panel` entry to that agent's user settings. It uses an existing profile or creates an empty one. Existing direct registrations stay in place. Avoid registering the same server again through a host such as T3, Paseo or Orca.

## Try the Time server

This exercise uses [uv](https://github.com/astral-sh/uv) and the [Time MCP server](https://github.com/modelcontextprotocol/servers/tree/main/src/time). Make sure `uvx --version` runs in PowerShell. If you installed uv while the panel or agent was open, restart them to pick up the new PATH. The first run downloads the package.

1. In **Servers**, choose **Add server → Local (STDIO)** and select the connected agent.
2. Enter these values and click **Save only**. Use a different name if `time` is taken.

   | Field | Value |
   | --- | --- |
   | Name | `time` |
   | Executable | `uvx` |
   | Arguments | Enter `mcp-server-time` in one row, or choose **Edit as JSON array** and enter `["mcp-server-time"]`. |

3. Select `time` and click **Refresh all tools**. The saved tools should include `get_current_time`.
4. Reconnect MCP in the agent or start a new session. You can now close the panel.

> Use the time server to tell me the current time in Seoul.

Check the tool call for `Asia/Seoul`. The time will vary. With the default settings, Codex and Antigravity can find `time__get_current_time`. Claude Code and Pi use `call_tool` with server `time` and tool `get_current_time`.

## Add a second agent or remove the example

Connect another agent and select `time`. Under **Agents**, keep the first agent selected and add the second. Click **Apply assignment**, then **Refresh all tools**. Reconnect MCP in the new agent and repeat the question. Each profile keeps its own permissions and tool list.

To remove the example, open **… → Delete server…** and select the profiles. To keep it for later, turn off the switch beside **Refresh all tools**.

[Compare agent settings](usage.md) · [Other clients and connection types](configuration.md) · [If the test fails](troubleshooting.md)
