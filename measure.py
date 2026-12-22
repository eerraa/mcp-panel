"""Offline comparison of catalog payloads. Nothing is sent to a model."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from gateway import Gateway, encode, save
import recommendations


def python_snapshot(path, query):
    g = Gateway(path)
    native = {n: list(s.cached.values()) for n, s in g.servers.items() if s.cached is not None}
    ready = g.dispatch("initialize", {})
    tools = g.dispatch("tools/list", {})
    search = g.invoke("search_tools", {"query": query, "limit": 1})
    matches = json.loads(search["content"][0]["text"])["tools"] if not search.get("isError") else []
    detail = None
    if matches:
        item = matches[0]
        # Read the cache snapshot only. A missing tool must never trigger a connection.
        from gateway import output
        detail = output(g.servers[item["server"]].cached[item["name"]])
    pins = {recommendations.identity(server,item).hex():recommendations.declaration(server.name,item)
            for server in g.servers.values() for item in (server.cached or {}).values()
            if recommendations.eligible(server.name,server.cfg,item)}
    g.close()
    return dict(catalogs=native, pins=pins, instructions=ready["instructions"], tools=tools,
                search=search, description=detail)


def measure(path, tokenizer, query, by_server=False, save_pin_costs=False, gateway=None):
    def count(obj):
        return len(tokenizer.encode(encode(obj).decode("utf8"), disallowed_special=()))
    if gateway:
        # Use only an explicitly supplied executable. The gateway owns the
        # catalog format and the identities used by its recommendation ledger.
        result = subprocess.run([gateway, "--profile", path, "--measure", query],
                                stdout=subprocess.PIPE, check=True, timeout=30)
        snapshot = json.loads(result.stdout)
        key = snapshot["profileKey"]
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            raise ValueError("Invalid native profile identifier")
        directory = (path.parent.parent/"usage" if path.parent.name == "profiles" and
                     path.parent.parent.name == "data" else path.parent/".panel-cache")
        costs_path = directory/(key+".o200k.json")
    else:
        snapshot = python_snapshot(path, query)
        costs_path = recommendations.cost_path(path)
    native = snapshot["catalogs"]
    sizes = {name:count({"tools": values}) for name,values in native.items()}
    if save_pin_costs:
        costs = {key:len(tokenizer.encode(","+encode(spec).decode(),disallowed_special=()))
                 for key,spec in snapshot["pins"].items()}
        save(costs_path,costs)
    return {"profile":path.stem, "indexed_servers":len(native), "tools":sum(map(len,native.values())),
            "full_lists":sum(sizes.values()), **({"by_server":sizes} if by_server else {}),
            "gateway_list":count(snapshot["tools"]), "instructions":count(snapshot["instructions"]),
            "search_result":count(snapshot["search"]),
            "description":count(snapshot["description"]) if snapshot["description"] is not None else None}


if __name__ == "__main__":
    import tiktoken
    parser = argparse.ArgumentParser()
    parser.add_argument("profiles", nargs="+", type=Path)
    parser.add_argument("--query", default="list_directory")
    parser.add_argument("--by-server", action="store_true")
    parser.add_argument("--gateway", type=Path, help="Path to a trusted native MCP Panel gateway.")
    parser.add_argument("--save-pin-costs", action="store_true",
                        help="Cache only tool fingerprints and o200k_base size estimates locally.")
    args = parser.parse_args()
    enc = tiktoken.get_encoding("o200k_base")
    for profile in args.profiles:
        print(json.dumps(measure(profile, enc, args.query, args.by_server, args.save_pin_costs, args.gateway)))
