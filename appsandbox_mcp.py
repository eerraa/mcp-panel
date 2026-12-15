"""AppSandbox stdio adapter. Read the service's per-run credentials for every RPC."""
import http.client
import json
from pathlib import Path
import sys

HOST = Path(r"C:\ProgramData\AppSandbox\host.json")


def discover():
    info = json.loads(HOST.read_text(encoding="utf-8-sig"))
    port, token = info["port"], info["token"]
    if (type(port) is not int or not 1 <= port <= 65535
            or info["mcpEndpoint"] != f"http://127.0.0.1:{port}/mcp"
            or not isinstance(token, str) or not token or not token.isprintable()):
        raise ValueError("Invalid AppSandbox discovery data")
    return port, token


class Session:
    def __init__(self):
        self.identity = self.sid = self.version = self.init = None
        self.ready = False

    def post(self, message):
        port, token = self.identity
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if self.sid:
            headers["Mcp-Session-Id"] = self.sid
            headers["MCP-Protocol-Version"] = self.version
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=600 if message else 2)
        try:
            if message is None:
                conn.request("DELETE", "/mcp", headers=headers)
            else:
                conn.request("POST", "/mcp", json.dumps(message).encode(), headers)
            response = conn.getresponse()
            if response.status == 404:
                self.sid = None
            if not 200 <= response.status < 300:
                raise OSError("AppSandbox HTTP request failed")
            data = response.read()
            if not data:
                return None
            # AppSandbox returns one JSON-RPC object per request.
            reply = json.loads(data)
            if message and message.get("method") == "initialize" and "result" in reply:
                self.version = reply["result"]["protocolVersion"]
                self.sid = response.getheader("Mcp-Session-Id")
                if not self.sid:
                    raise ValueError("Missing AppSandbox session")
            return reply
        finally:
            conn.close()

    def handle(self, message):
        identity = discover()
        method = message.get("method")
        if method == "initialize":
            self.init, self.identity, self.sid, self.ready = message, identity, None, False
        elif identity != self.identity or not self.sid:
            # Recreate only the handshake. Never replay a tool invocation.
            if self.init is None:
                raise ValueError("Expected initialize")
            self.identity, self.sid = identity, None
            self.post(self.init)
            if not self.sid:
                raise OSError("Session initialization failed")
            if self.ready and method != "notifications/initialized":
                self.post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        reply = self.post(message)
        if method == "notifications/initialized":
            self.ready = True
        return reply

    def close(self):
        try:
            if self.sid and self.identity == discover():
                self.post(None)
        except Exception:
            pass


def main():
    session = Session()
    try:
        for line in sys.stdin.buffer:
            if not line.strip():
                continue
            try:
                message = json.loads(line)
                if not isinstance(message, dict):
                    raise ValueError()
            except ValueError:
                reply = {"jsonrpc": "2.0", "id": None,
                         "error": {"code": -32700, "message": "Invalid JSON-RPC input"}}
            else:
                try:
                    reply = session.handle(message)
                    if "id" not in message or "method" not in message:
                        continue
                    if not isinstance(reply, dict):
                        raise ValueError()
                except Exception:
                    if "id" not in message:
                        continue
                    reply = {"jsonrpc": "2.0", "id": message["id"],
                             "error": {"code": -32000, "message":
                                       "AppSandbox unavailable. Check the local service and host.json."}}
            print(json.dumps(reply, separators=(",", ":")), flush=True)
    finally:
        session.close()


if __name__ == "__main__":
    main()
