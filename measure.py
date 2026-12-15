"""Offline comparison of catalog payloads. Nothing is sent to a model."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from gateway import Gateway, encode, save
import recommendations


def measure(path, tokenizer, query, by_server=False, save_pin_costs=False):
    g = Gateway(path)
    def count(obj):
        return len(tokenizer.encode(encode(obj).decode("utf8"), disallowed_special=()))
    native = {n: list(s.cached.values()) for n, s in g.servers.items() if s.cached is not None}
    ready = g.dispatch("initialize", {})
    tools = g.dispatch("tools/list", {})
    search = g.invoke("search_tools", {"query": query, "limit": 1})
    matches = json.loads(search["content"][0]["text"])["tools"] if not search.get("isError") else []
    detail_size = None
    if matches:
        item = matches[0]
        # Read the cache snapshot only. A missing tool must never trigger a connection.
        from gateway import output
        detail_size = count(output(g.servers[item["server"]].cached[item["name"]]))
    sizes = {name:count({"tools": values}) for name,values in native.items()}
    if save_pin_costs:
        costs = {}
        for server in g.servers.values():
            for item in (server.cached or {}).values():
                if recommendations.eligible(server.name,server.cfg,item):
                    key = recommendations.identity(server,item).hex()
                    spec = recommendations.declaration(server.name,item)
                    costs[key] = len(tokenizer.encode(","+encode(spec).decode(),disallowed_special=()))
        save(recommendations.cost_path(path),costs)
    g.close()
    return {"profile":path.stem, "indexed_servers":len(native), "tools":sum(map(len,native.values())),
            "full_lists":sum(sizes.values()), **({"by_server":sizes} if by_server else {}),
            "gateway_list":count(tools), "instructions":count(ready["instructions"]),
            "search_result":count(search), "description":detail_size}


if __name__ == "__main__":
    import tiktoken
    parser = argparse.ArgumentParser()
    parser.add_argument("profiles", nargs="+", type=Path)
    parser.add_argument("--query", default="list_directory")
    parser.add_argument("--by-server", action="store_true")
    parser.add_argument("--save-pin-costs", action="store_true",
                        help="Cache only tool fingerprints and o200k_base size estimates locally.")
    args = parser.parse_args()
    enc = tiktoken.get_encoding("o200k_base")
    for profile in args.profiles:
        print(json.dumps(measure(profile, enc, args.query, args.by_server, args.save_pin_costs)))
