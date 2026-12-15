"""Estimate MCP payload sizes from cached schemas. No server sessions or model calls."""
import argparse
import json
from pathlib import Path
import sys

import tiktoken

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gateway import definitions, encode, load_profile, cache_path, output, permitted, tool


def snapshot(path):
    catalogs = {}
    for server, cfg in load_profile(path).items():
        if not cfg.get("enabled", True):
            continue
        file = cache_path(path, server, cfg)
        if not file.is_file():
            catalogs[server] = {}
            continue
        entries = json.loads(file.read_bytes())
        catalogs[server] = {k: v for k, v in entries.items() if permitted(cfg, k)}
    return catalogs


def simulate(catalogs, count):
    string = {"type": "string"}
    target = {"server": string, "name": string}
    args = {**target, "arguments": {"type": "object", "additionalProperties": True}}
    find = tool("search_tools", "Find tools and input hints. Supply server for discovery, full for schema.",
                {"query": string, "server": string, "full": {"type": "boolean"},
                 "offset": {"type": "integer"}, "refresh": {"type": "boolean"}}, [])
    call = tool("call_tool", "Invoke a known tool once. Never replay an uncertain change.", args, list(target))
    one = tool("mcp", "Provide query to discover tools, or server and name to invoke once.",
               {**find["inputSchema"]["properties"], **args}, [])
    compact = [find, call]
    # Keep existing methods and arguments. Avoid repeating the same list of server names.
    compatible = definitions(catalogs)
    compatible[0]["description"] = "Find tools. Specify server for discovery or refresh."
    compatible[1]["description"] = "Get the full schema for a tool."
    compatible[2]["description"] = call["description"]
    for entry in compatible:
        entry["inputSchema"]["properties"]["server"] = string
    interfaces = {
        "current": definitions(catalogs),
        "compatible_three": compatible,
        "compact_two": compact,
        "two_plus_projection": [find, tool("call_tool",
            "Invoke once. Optionally select result fields by JSON Pointer.",
            {**args, "select": {"type": "array", "items": string}}, list(target))],
        "one_mixed_action": [one],
    }
    flat = [dict(t, name=server + "__" + k) for server, values in catalogs.items() for k,t in values.items()]
    samples = {}
    # One deterministic example from each cached server.
    for s, tools in sorted(catalogs.items()):
        if not tools:
            continue
        k = min(tools)
        t = tools[k]
        desc = " ".join(t.get("description","").split())[:120]
        hit = {"server":s,"name":k,"summary":desc}
        props = t["inputSchema"].get("properties",{})
        hint = {**hit, "required": t["inputSchema"].get("required",[]),
                "inputs": {name:p.get("enum",p.get("type","?")) if isinstance(p,dict) else "?"
                           for name,p in props.items()}}
        # Hints are intentionally lossy. Never substitute them for validation or safety descriptions.
        samples[s+"/"+k] = {
            "one_hit_plus_detail": count(output({"total":1,"tools":[hit]})) + count(output(t)),
            "one_hit_with_hint": count(output({"total":1,"tools":[hint]})),
            "inline_full": count(output(t)),
            "named_tool_schema":count(dict(t,name=s+"__"+k)),
        }
    rows = [{"id":i,"status":"open" if i%10==0 else "closed","label":f"Example {i}",
             "note":"Sample data for a projection benchmark."} for i in range(100)]
    selection = [r["id"] for r in rows if r["status"]=="open"]
    return {
        "servers":len(catalogs), "tools":len(flat),
        "original_lists":sum(count({"tools":list(v.values())}) for v in catalogs.values() if v),
        "flat_list":count({"tools":flat}),
        "list_only":{key:count({"tools":v}) for key,v in interfaces.items()},
        "server_names_separate":count(sorted(catalogs)),
        "discovery_results_only":samples,
        "synthetic_only":{"full":count(output(rows)), "selected":count(output({"ids":selection,"total":len(selection)}))}
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile",type=Path)
    enc = tiktoken.get_encoding("o200k_base")
    def count(value):
        return len(enc.encode(encode(value).decode("utf8"), disallowed_special=()))
    print(json.dumps(simulate(snapshot(parser.parse_args().profile.resolve()), count), indent=2))
