**English** | [한국어](agents.ko.md)

[MCP Panel](../README.md) · [Start](start.md) · [Usage](usage.md) · [Configuration](configuration.md) · [Troubleshooting](troubleshooting.md)

# Call tools through MCP Panel

For agents and skill authors. Read the server names in `initialize` and check the available tools before choosing a call format. A human manages [profile permissions](configuration.md#permissions-and-approval).

- **Shared tools mode** · you see `search_tools`, `describe_tool`, `call_tool`, and any pinned `server__tool` shortcuts.
- **Indexed tools mode** · you see one tool per downstream tool, named `server__tool` (Codex and Antigravity).

## Shared tools mode

### Find, check, call

1. If you already know the server, tool name and arguments, call `call_tool` directly. Skip search.
2. Otherwise call `search_tools` with a `query`, and add `server` if you know it.
3. If a hit has `needsDetail`, call `describe_tool` for the full schema before calling. Examples in hits are never run for you.
4. Call `call_tool` with `server`, `name` and `arguments`.

The examples below assume a Filesystem server registered as `files` that allows `C:/Work`.

| Tool | Input | Result |
|---|---|---|
| `search_tools` | `{}` | Servers in this profile with indexed tool counts |
| `search_tools` | `{"query":"list_directory","limit":1}` | Best match from saved lists, exact name first |
| `search_tools` | `{"server":"files","refresh":true}` | Connects to that server only and refreshes its list |
| `describe_tool` | `{"server":"files","name":"list_directory"}` | Description and input schema of one tool |
| `call_tool` | `{"server":"files","name":"list_directory","arguments":{"path":"C:/Work"}}` | Entries the server allows |

### `search_tools` behavior

- Without `server`, search reads only saved lists and never connects. A server never indexed shows `indexed: null`. Searching with that `server` makes the first connection.
- A query returns 3 hits by default. An exact name returns same-name candidates first. Listing a server returns 8 per page. `limit` goes up to 25. Pass `nextOffset` back as `offset` for the next page.
- Ranking uses exact names, Korean and English synonyms, and local BM25. Summaries are cut at 120 characters.
- `indexesOlderThan7Days` names servers whose saved list is old. Search does not refresh them by itself. Use `refresh: true` on one server when needed.
- A skill name such as `mcp__files__list_directory` works as the `query`, or as `name` together with `server`. Do not register old server names in the host. A client hard-wired to call old names directly must switch to `call_tool`.

### Read only what you need

These are top-level `call_tool` arguments, next to `server`, `name` and `arguments`. Without them the original MCP response is returned unchanged. They work only on reviewed read tools and tools the user listed in `read_tools`. Otherwise the call is refused and nothing is sent.

~~~json
{"server":"appsandbox","name":"api_version","select":["/version","/apiVersion"]}
~~~

- `select`: 1 to 32 JSON Pointers. `/items/0/name` is the first item's name.
- `find`: keeps lines containing the string, case-insensitive. With `select`, fields are selected first.
- `page_size`: 256 to 16,384 characters. A long result returns `more`, `totalChars` and `cursor`.
- `cursor`: call again with the same `server` and `name`, plus `cursor` and no `arguments`. Adding `find` or `select` re-filters the cached result without calling the server again.

Results are kept in the gateway process memory for up to 5 minutes, up to 32 MiB of original UTF-8 or 64 results, oldest evicted first. A config change, reconnect or expiry ends the cursor. A cursor can be reused by anything sharing the same gateway, so do not pass it to another conversation.

Filters are not access control. Errors, images, metadata, mismatched structured results, missing fields and results over processing limits come back in full. Text filtering drops non-matching lines, so use the full result when warnings, exact numbers or sources matter.

### Context7 shortcut

On Context7 `resolve-library-id`, set `then_docs: true` and put `libraryName` and `query` in `arguments`. If both reviewed tools are allowed and exactly one candidate's title matches, the gateway continues to `query-docs`. Otherwise it stops after the first result. Approval still applies to each step. To page through the docs result, use `query-docs` as the tool name.

### Pinned shortcuts

The user may pin frequently used read tools. They appear as `server__tool`, for example `appsandbox__api_version`, and are called like any tool. They are fixed for the session. If one is reported as changed, ask the user to reconnect MCP.

## Indexed tools mode

Each allowed tool appears as `server__tool`, for example `files__list_directory`. Names that are too long, collide with the separator or contain unsupported characters become a shortened name with `___` and a hash. Use your client's own tool search to find them.

- The shared `search_tools`, `describe_tool` and `call_tool` are not available, and neither are result filters, paging or `then_docs`.
- A server with no saved list appears as one tool whose name contains `index_tools`. Call it with no arguments to index the server, then ask the user to reconnect MCP to load the tools.
- If a tool's schema changed since the list was saved, the call is stopped. Ask the user to refresh and reconnect.

## Permissions and approval

The user's profile decides what you can use. The same rules apply in both modes to search, describe and call.

- Tools outside the allow list or on the block list are not found and cannot be called.
- Some tools need the user to confirm each call in a local window. If they reject it or 90 seconds pass, the gateway withholds the tool call. Do not retry a rejected call on your own.
- In shared tools mode, your host's approval applies to `call_tool` as a whole, not to each downstream tool.
- A shorter tool list does not grant or remove permissions by itself.

## Errors and recovery

| Message (starts with) | What to do |
|---|---|
| `Unknown tool. No call sent.` | Search that server again. Candidates may be included. |
| `Tool is not allowed in this profile.` | Stop. Only the user can change permissions. |
| `Tool definition changed.` / `Catalog changed.` / `Profile changed.` | Ask the user to refresh the list and reconnect MCP. |
| `Result views require a reviewed read tool.` | Call again without `select`, `find`, `page_size` or `cursor`. |
| `Server refused the connection.` | Check that the app is running. In shared mode search that server with `refresh: true`. In indexed mode ask the user to refresh its list. |
| `MCP initialization failed.` / `Server unavailable…` | Ask the user to check the app, login or profile. |

MCP Panel never resends a tool call automatically. If a response is lost during a change, check the result before calling again. Downstream servers and the OAuth adapter may have their own retry policies.

Cancelling a request skips queued work or stops communication in progress. It does not guarantee that work already started in the downstream app is cancelled or undone. Up to 8 different servers are handled in parallel. Requests to the same server run in order.

For a user-facing recovery procedure, see [Troubleshooting](troubleshooting.md).
