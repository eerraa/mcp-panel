"""Local fake OAuth issuer and AppSandbox host. No account or external URL used."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs
import appsandbox_mcp
from gateway import Gateway, save

PROXY = Path("oauth/node_modules/mcp-remote/dist/proxy.js").resolve()
if not PROXY.is_file():
    PROXY = Path("dist/oauth/node_modules/mcp-remote/dist/proxy.js").resolve()


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, data, status=200, headers=None):
        payload = json.dumps(data).encode() if data is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        url = self.server.base
        if self.path.startswith("/.well-known/oauth-protected-resource"):
            return self.respond(dict(resource=url+"/mcp", authorization_servers=[url]))
        if self.path.startswith("/.well-known/oauth-authorization-server"):
            return self.respond(dict(issuer=url, authorization_endpoint=url+"/authorize", token_endpoint=url+"/token",
                                     registration_endpoint=url+"/register", device_authorization_endpoint=url+"/device",
                                     response_types_supported=["code"], code_challenge_methods_supported=["S256"],
                                     grant_types_supported=["authorization_code", "refresh_token",
                                                            "urn:ietf:params:oauth:grant-type:device_code"]))
        self.respond({}, 405)

    def do_DELETE(self):
        self.respond(None, 204)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/register":
            return self.respond(dict(json.loads(raw), client_id="fixture"), 201)
        if self.path == "/device":
            self.server.events.append("device")
            return self.respond(dict(device_code="demo", user_code="demo", expires_in=60, interval=1,
                                     verification_uri=self.server.base+"/fixture"))
        if self.path == "/token":
            grant = parse_qs(raw.decode())["grant_type"][0]
            first = grant.endswith("device_code")
            self.server.events.append("first" if first else "refresh")
            if not first and self.server.revoked:
                self.server.revoked = False
                return self.respond({"error": "invalid_grant"}, 400)
            self.server.epoch += 1
            self.server.expected = f"sample-{self.server.epoch}"
            return self.respond(dict(access_token=self.server.expected, refresh_token="mock-renewal",
                                     token_type="Bearer", expires_in=1 if self.server.epoch==1 else 3600))
        if self.path != "/mcp":
            return self.respond({}, 404)
        if not self.server.expected or self.headers.get("Authorization") != "Bearer "+self.server.expected:
            return self.respond({"error":"unauthorized"}, 401, {
                "WWW-Authenticate": f'Bearer resource_metadata="{self.server.base}/.well-known/oauth-protected-resource/mcp"'})
        req = json.loads(raw)
        method = req["method"]
        self.server.events.append(method)
        if "id" not in req:
            return self.respond(None, 202)
        if method == "initialize":
            result = dict(protocolVersion=req["params"]["protocolVersion"], capabilities={"tools":{}},
                          serverInfo={"name":"mock","version":"1"})
        elif method == "tools/list":
            result = {"tools":[{"name":"status","inputSchema":{"type":"object"}}]}
        else:
            result = {"content":[{"type":"text","text":"ok"}]}
        self.respond({"jsonrpc":"2.0","id":req["id"],"result":result}, headers={"Mcp-Session-Id":"fixture"})


class Auth(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.host = host = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        host.base = f"http://127.0.0.1:{host.server_port}"
        host.events, host.expected, host.epoch, host.revoked = [], None, 0, False
        threading.Thread(target=host.serve_forever,daemon=True).start()
        self.addCleanup(host.server_close)
        self.addCleanup(host.shutdown)

    def test_app_restart_and_local_rotation(self):
        path = self.base/"host.json"
        s = appsandbox_mcp.Session()
        with patch.object(appsandbox_mcp, "HOST", path):
            for i in range(2):
                self.host.expected = f"fake-local-{i}"
                save(path, dict(port=self.host.server_port, mcpEndpoint=self.host.base+"/mcp", token=self.host.expected))
                if not i:
                    s.handle(dict(id=1,method="initialize",params={"protocolVersion":"2025-06-18"}))
                    s.handle(dict(method="notifications/initialized"))
                out = s.handle(dict(id=2+i, method="tools/call", params={"name":"status"}))
                self.assertEqual(out["result"]["content"][0]["text"], "ok")
            self.assertEqual(self.host.events, ["initialize","notifications/initialized","tools/call"] * 2)
            s.close()

    @unittest.skipUnless(PROXY.is_file() and shutil.which("node"), "optional mcp-remote not installed")
    def test_shared_provider_refresh(self):
        for client in ("a","b","c","d"):
            if client == "c":
                self.assertEqual(self.host.events.count("device"), 1, self.host.events)
                self.assertEqual(self.host.events.count("refresh"), 1, self.host.events)
                self.host.expected = "expired"
                self.host.revoked = True
            path = self.base/f"{client}.json"
            save(path, {"mcpServers":{"test":{"command":shutil.which("node"),
                "args":[str(PROXY), self.host.base+"/mcp","--transport","http-only","--device-code"],
                "env":{"MCP_REMOTE_CONFIG_DIR":str(self.base/"mock-auth")}, "startup_timeout_sec":12}}})
            g = Gateway(path)
            try:
                result = g.invoke("search_tools", {"server":"test","refresh":True})
                self.assertFalse(result["isError"], (result,self.host.events))
            finally:
                g.close()
        self.assertEqual(self.host.events.count("device"), 2, self.host.events)
        self.assertGreaterEqual(self.host.events.count("refresh"), 2, self.host.events)
        self.assertEqual(self.host.events.count("tools/list"), 4)
