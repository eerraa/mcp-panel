"""Local shortcut recommendations. Only opaque tool IDs and daily counts reach SQLite."""
from dataclasses import dataclass
import hashlib
import json
import re
import threading
import time

import discovery
import operations
from transport import encode


def eligible(server, cfg, item):
    name = item["name"]
    alias = f"{server}__{name}"
    return ("__" not in server and "__" not in name
            and bool(re.fullmatch("[a-zA-Z0-9_-]{1,48}", alias))
            and (name in cfg.get("read_tools",[]) or discovery.reviewed(server,item)))


def declaration(server, item):
    return {"name":f'{server}__{item["name"]}',"description":str(item.get("description","")),
            "inputSchema":item["inputSchema"]}


def identity(server, item):
    # The cache key already binds the profile, upstream and access policy.
    return hashlib.sha256(encode([server.path.stem, declaration(server.name,item)])).digest()


class Recent:
    """Match only one subsequent call to the latest discovery in this stdio process."""
    def __init__(self):
        self.lock = threading.Lock()
        self.until = 0
        self.keys = set()

    def note(self, servers, hits):
        keys = set()
        for row in hits:
            server = servers.get(row["server"])
            if server:
                item = (server.cached or {}).get(row["name"])
                if item and eligible(server.name,server.cfg,item):
                    keys.add(identity(server,item))
        with self.lock:
            self.keys = keys
            self.until = time.monotonic()+120

    def take(self):
        with self.lock:
            keys,self.keys = self.keys,set()
            return keys if self.until>=time.monotonic() else set()


def activity(server,item,keys,pinned):
    if keys is not None and eligible(server.name,server.cfg,item):
        key = identity(server,item)
        return (key,int(not pinned and key in keys),int(pinned))


@dataclass(frozen=True)
class Candidate:
    server: str
    name: str
    key: bytes
    size: int
    tokens: int | None
    calls: int
    days: int
    discovered: int
    direct: int
    pinned: bool
    status: str


def assess(pinned, stale, size, calls, days, discovered):
    if pinned:
        return "Pinned"
    if stale:
        return "Needs list refresh"
    if size>1024:
        return "Large declaration"
    if calls<5 or days<2:
        return "Too few samples"
    if discovered<3:
        return "Rarely searched"
    return "Suggested"


def cost_path(profile):
    return operations.database(profile).with_suffix(".o200k.json")


def costs(profile):
    try:
        values = json.loads(cost_path(profile).read_bytes())
        return {k:v for k,v in values.items() if type(v) is int and v>0}
    except (OSError,ValueError,AttributeError):
        return {}


def candidates(gateway, days=30):
    """Only inspect enabled, permitted, cached read tools. Never connect."""
    counts = operations.read_activity(gateway.path,days)
    estimates = costs(gateway.path)
    rows = []
    for server in gateway.servers.values():
        for name,item in (server.cached or {}).items():
            if not eligible(server.name,server.cfg,item):
                continue
            key = identity(server,item)
            calls,active,discovered,direct = counts.get(key,(0,0,0,0))
            size = len(encode(declaration(server.name,item)))+1  # comma after the common tools
            pinned = name in server.cfg.get("pinned_tools",[])
            status = assess(pinned, server.stale, size, calls, active, discovered)
            rows.append(Candidate(server.name,name,key,size,estimates.get(key.hex()),calls,active,discovered,direct,pinned,status))
    return sorted(rows,key=lambda r:(r.status!="Suggested",not r.pinned,-r.discovered,-r.calls,r.size,r.server,r.name))
