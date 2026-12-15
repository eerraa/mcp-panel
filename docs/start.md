**English** | [한국어](start.ko.md)

[MCP Panel](../README.md) · **Start** · [Usage](usage.md) · [Configuration](configuration.md) · [Troubleshooting](troubleshooting.md)

# Connect your first MCP server

Connect one agent, ask it for the time in Seoul, then give another agent access to the same server. You can run the first check with just one agent.

## Install the Windows app

1. Download the [Windows x64 ZIP](https://github.com/eerraa/mcp-panel/releases/download/v0.0.4/mcp-panel-0.0.4-windows-x64.zip) and its [SHA-256 file](https://github.com/eerraa/mcp-panel/releases/download/v0.0.4/mcp-panel-0.0.4-windows-x64.zip.sha256). The executables are unsigned. In PowerShell, run this in the download folder and compare the hash with the first value in the checksum file. Stop if they differ.

   ~~~powershell
   Get-FileHash .\mcp-panel-0.0.4-windows-x64.zip -Algorithm SHA256
   ~~~

2. Extract the entire ZIP to a folder you plan to keep. Agents save the gateway's path. Keep **MCP Panel.exe**, **mcp-panel-gateway.exe** and the `oauth` folder together.
3. Open **MCP Panel.exe**. The app uses Korean when Windows displays Korean and English otherwise. Choose **View → Language** to override this and restart the app.

The ZIP includes the Python runtime for MCP Panel and Node.js for shared OAuth. Individual MCP servers may need their own tools. Commands run with your Windows permissions, so review each package and its arguments before connecting.

## Connect one agent

Choose **Connect agents** and click **Connect** next to Claude Code, Codex, Pi or Antigravity. Check the proposed change and file location, then click **Connect now**. Keep the default tool mode for this exercise.

The panel adds one `mcp-panel` entry to that agent's user settings. It uses an existing profile or creates an empty one. Existing direct registrations stay in place. Avoid registering the same server again through a host such as T3, Paseo or Orca.

## Try the Time server

This exercise uses [uv](https://github.com/astral-sh/uv) and the [Time MCP server](https://github.com/modelcontextprotocol/servers/tree/main/src/time). Make sure `uvx --version` runs in PowerShell. If you installed uv while the panel or agent was open, restart them to pick up the new PATH. The first run downloads the package.

1. Choose **Add server → Enter a command or URL**, select the connected agent and choose **Local process (STDIO)**.
2. Enter these values and click **Save**. Use a different name if `time` is taken.

   | Field | Value |
   | --- | --- |
   | Name | `time` |
   | Command | `uvx` |
   | Run arguments | `["mcp-server-time"]` |

3. Select `time` in the list. On the agent's card, open **Manage → Connect & refresh**. The saved tools should include `get_current_time`.
4. Reconnect MCP in the agent or start a new session. You can now close the panel.

> Use the time server to tell me the current time in Seoul.

Check the tool call for `Asia/Seoul`. The time will vary. With the default settings, Codex and Antigravity can find `time__get_current_time`. Claude Code and Pi use `call_tool` with server `time` and tool `get_current_time`.

## Add a second agent or remove the example

Connect another agent, select `time` and choose **Assign agents**. Keep the first agent selected and add the second. Review the copied settings, save and refresh the list for the new agent. Reconnect MCP in that agent and repeat the question. Each profile keeps its own permissions and tool list.

To remove the example, use **Edit → Delete from profile** for each copy. To keep it for later, choose **Turn off**.

[Compare agent settings](usage.md) · [Other clients and connection types](configuration.md) · [If the test fails](troubleshooting.md)
