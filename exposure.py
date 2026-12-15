"""Session-stable tool names for clients with native deferred discovery."""
from dataclasses import dataclass
import hashlib
import json
import re

from transport import Failure


INDEXED_CLIENTS = ("codex", "antigravity")


@dataclass(frozen=True)
class Route:
    server: str
    name: str | None  # None only lists a previously unindexed server.
    item: dict | None
    config: dict

    def declaration(self, alias):
        if self.item is None:
            return {
                "name": alias,
                "description": f"Connect to {self.server} to index its tools. Reconnect MCP Panel afterwards.",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            }
        title = " ".join((self.server, re.sub(r"[_-]+", " ", self.name),
                          self.item.get("title") or "")).strip()
        return dict(self.item, name=alias, title=title)


def alias_for(server, name):
    # Leave room for mcp__mcp-panel__ in clients with a 64-character limit.
    plain = server + "__" + (name or "index_tools")
    if (name and "__" not in server and "__" not in name and not server.endswith("_")
            and not name.startswith("_") and re.fullmatch(r"[A-Za-z0-9_-]{1,48}", plain)):
        return plain
    # Reserve the triple separator for escaped names. Never use enumeration
    # order to break a collision: approvals must not move to another tool.
    digest = hashlib.sha256(json.dumps([server, name]).encode()).hexdigest()[:16]
    stem = re.sub(r"[^A-Za-z0-9-]+", "_", plain)[:29].strip("_")
    return f"{stem}___{digest}"


def snapshot(servers):
    routes = {}
    for label, server in sorted(servers.items()):
        # Server.reload_cache already filters by this profile's access policy.
        entries = server.cached
        if entries is None:
            if server.cfg.get("enabled_tools") == []:
                continue
            entries = {None: None}
        for name, item in sorted(entries.items()):
            alias = alias_for(label, name)
            if alias in routes:
                raise Failure("Conflicting indexed tool names.")
            routes[alias] = Route(label, name, item, server.cfg)
    return routes
