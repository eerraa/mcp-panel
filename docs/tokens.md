**English** | [한국어](tokens.ko.md)

[MCP Panel](../README.md) · [Start](start.md) · [Usage](usage.md) · [Configuration](configuration.md) · [Troubleshooting](troubleshooting.md)

# Tool exposure and token costs

When the gateway connects to a server and when a client sends tool schemas to the model are independent. In both modes the gateway reads only its local cache at startup. Two agents with the same single `mcp-panel` entry can still send the model very different numbers of tools.

## Exposure modes and costs

| Mode | Tools the gateway lists | Costs to consider |
|---|---|---|
| Indexed tools | Each allowed tool as `server__tool`. A server without a saved list gets one indexing tool. | Pays off only if the client can defer search and schema loading. The name list itself still uses tokens. |
| Shared tools | `search_tools`, `describe_tool`, `call_tool`, and read tools the user explicitly pinned. | More search round trips when the agent does not know server and tool names. One approval covers many tools, so review permissions per profile. |

Codex and Antigravity default to indexed tools. Codex is registered with `omit_tools_from = ["direct"]`. Claude Code and Pi default to shared tools. The same task can cost differently by client version, model and tool search support. To choose a mode, see [server configuration](configuration.md#choose-how-tools-are-exposed).

## Where a task can save

- **Discovery.** Call directly when tool and arguments are known. Shared search narrows candidates by exact name, synonyms and BM25. Fetch a full schema only when its details are needed.
- **Results.** On read tools, `select`, `find` and `page_size` limit what reaches the model. Paging reuses results held in the same process's memory. Errors and responses that cannot be safely reduced come back in full.
- **Permissions.** Both modes apply allow and block lists. A shorter tool list does not by itself restrict execution. In indexed mode, if a schema changed, refresh the list and reconnect the client.

How agents use these is described in [Guide for agents](agents.md). Pinning trades a larger initial list for fewer round trips. See [Pins](usage.md#pins).

## Measure your profile

Point `measure.py` at a profile whose cache is filled. It reads only the cache, does not run any tool and sends nothing to a model. The first run may download uv dependencies and the tokenizer.

For Rust, point `--gateway` at the trusted executable in your installation. The gateway supplies an offline snapshot to the tokenizer. For Python, omit this flag and specify the original profile under `~/.agents/mcp-panel/profiles/`.

~~~powershell
$panel = Read-Host 'MCP Panel folder'
uv run --no-project --with tiktoken python -B measure.py --gateway "$panel\mcp-panel-gateway.exe" --by-server --query list_directory "$panel\data\profiles\codex.json"
~~~

The table describes JSON sizes measured in o200k_base tokens.

| Field | Meaning |
|---|---|
| `full_lists` | Sum of all saved tool lists. Servers without a cache are left out. |
| `gateway_list` | The list shared tools mode returns |
| `instructions` | Initial instructions |
| `search_result` | One search hit for `--query` |
| `description` | The `describe_tool` response for that hit |

Add `--save-pin-costs` to also save the identifiers and declaration sizes that **Pin suggestions** shows, in `data/usage/` for the Rust installation or `.panel-cache` for Python. Without it the command only prints.

These numbers exclude the client's own deferred loading, conversation history, tool results and billing. To compare real usage, start fresh sessions with the same model, task, permissions and list. Separate tasks that need no tools from tasks that need several, and record completion, call count, and input, cached and output tokens together. JSON size alone cannot give a saving rate against a host's own deferred search.

## References

- [Codex config](https://learn.chatgpt.com/docs/config-file/config-reference) · [OpenAI Tool Search](https://developers.openai.com/api/docs/guides/tools-tool-search/) · [Prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching/) — distinguish the host's exposed surface from API-level deferred declarations. Caching policy differs by model provider.
- [Claude Code MCP](https://code.claude.com/docs/en/mcp#configure-tool-search) · [Pi MCP](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/mcp.md#control-tool-exposure) · [Antigravity MCP](https://antigravity.google/docs/mcp/) — default search and exception controls per client.
- [FastMCP Tool Search](https://gofastmcp.com/docs/servers/transforms/tool-search) — separating discovery from execution, BM25 search. Not appearing in search results does not mean access is blocked.
- [Cloudflare Code Mode](https://blog.cloudflare.com/code-mode-mcp/) · [Anthropic Code Execution with MCP](https://www.anthropic.com/research/code-execution-with-mcp) · [Advanced Tool Use](https://www.anthropic.com/research/advanced-tool-use) — the principle of moving intermediate results and repeated calls out of the model.
- [Context Mode](https://github.com/mksglu/context-mode) — an example of searching large responses locally. MCP Panel keeps paged results only in process memory.
- [MCP tools specification](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) — structured results, text compatibility and the trust scope of tool annotations.
