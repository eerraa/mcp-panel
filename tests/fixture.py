"""A local stdio fixture. No calls to applications or remote services."""
import json
import sys
import time
from pathlib import Path

counter = Path(sys.argv[1])


def record(value):
    with counter.open("a") as f:
        f.write(value + "\n")


record("start")
if counter.with_suffix(".off").exists():
    sys.exit(1)
for line in sys.stdin:
    req = json.loads(line)
    if "id" not in req:
        continue
    reply = {"jsonrpc": "2.0", "id": req["id"]}
    if req["method"] == "initialize":
        reply["result"] = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                           "serverInfo": {"name": "fixture", "version": "1"}}
    elif req["method"] == "tools/list":
        second = "cursor" in req["params"]
        names = ["read", "write"] if second else ["read_electronics"]
        description = "Read the test value." if "--compact" in sys.argv else "x" * 10000
        reply["result"] = {"tools": [{"name": n, "description": description,
                                      "inputSchema": {"type": "object"}} for n in names]}
        if not second:
            reply["result"]["nextCursor"] = "second"
    else:
        action = req["params"]["arguments"].get("action", "normal")
        record(action)
        if action == "wait":
            end = time.monotonic() + 8
            while not counter.with_suffix(".resume").exists() and time.monotonic() < end:
                time.sleep(.02)
        if action == "drop":
            sys.exit(0)
        if action == "rpc":
            reply["error"] = {"code": -32602, "message": "test-only-private-value"}
        elif action == "image":
            reply["result"] = {"content": [{"type": "image", "mimeType": "image/png", "data": "iVBORw=="}],
                               "structuredContent": {"key": "ok"}, "_meta": {"trace": 1}}
        else:
            reply["result"] = {"content": [{"type": "text", "text": action}], "isError": action == "error"}
    print(json.dumps(reply), flush=True)
