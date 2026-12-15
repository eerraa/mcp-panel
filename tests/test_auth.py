"""Local fake OAuth issuer and local HTTP host. No account or external URL used."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs
import connection_file
import transport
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
        profile = self.base/"p.json"
        spec = {"path":str(path), "url":"/server/address", "token":"/auth/0"}
        save(profile, {"mcpServers":{"demo":{"connection_file":spec}}})
        gw = Gateway(profile)
        self.addCleanup(gw.close)
        self.assertEqual(len(gw.dispatch("tools/list",{})["tools"]), 3)
        self.assertFalse(self.host.events)
        call = lambda: gw.invoke("call_tool",{"server":"demo","name":"status"})
        self.assertTrue(call()["isError"])
        for i in range(2):
            self.host.expected = f"fake-local-{i}"
            save(path, dict(server=dict(address=self.host.base+"/mcp"), auth=[self.host.expected]))
            self.assertEqual(call()["content"][0]["text"], "ok")
        self.assertEqual(self.host.events, ["initialize","notifications/initialized","tools/list","tools/call"] * 2)
        for p in self.base.rglob("*"):
            if p.is_file() and p != path:
                self.assertNotIn(b"fake-local-", p.read_bytes())

    def test_rotation_during_approval(self):
        path = self.base/"address.json"
        self.host.expected = "before"
        save(path,dict(port=self.host.server_port,key=self.host.expected))
        profile = self.base/"demo.json"
        save(profile,{"mcpServers":{"demo":{"connection_file":{
            "path":str(path),"port":"/port","token":"/key"},"confirm_tools":["*"]}}})
        gw = Gateway(profile)
        self.addCleanup(gw.close)
        def rotate(*args):
            self.host.expected = "after"
            save(path,dict(port=self.host.server_port,key=self.host.expected))
            return True
        with patch("approval.ask",side_effect=rotate):
            result=gw.invoke("call_tool",{"server":"demo","name":"status"})
        self.assertIn("No tool call sent",result["content"][0]["text"])
        self.assertNotIn("tools/call",self.host.events)

    def test_changed_port_renegotiates_and_does_not_replay(self):
        path = self.base/"port.json"
        self.host.expected = "dummy"
        spec = {"path":str(path),"port":"/runtime/port","token":"/key"}
        session = transport.Session({"connection_file":spec})
        self.addCleanup(session.close)
        def publish(host):
            save(path,dict(runtime=dict(port=str(host.server_port)),key="dummy"))
        publish(self.host)
        self.assertIn("status",session.catalog())
        other = Auth()
        other.setUp()
        self.addCleanup(other.doCleanups)
        other.host.expected = "dummy"
        publish(other.host)
        with self.assertRaises(transport.Failure):
            session.rpc("tools/call",{"name":"status"})
        self.assertFalse(other.host.events)
        self.assertNotIn("tools/call",self.host.events)
        self.assertIn("status",session.catalog())
        self.assertEqual(other.host.events,["initialize","notifications/initialized","tools/list"])
        session.close()

    def test_header_and_no_auth(self):
        path = self.base/"a.json"
        cfg = {"path":str(path), "port":"/a~1b/~0port", "endpoint":"/rpc"}
        save(path,{"a/b":{"~port":1234},"v":"demo"})
        self.assertEqual(connection_file.read(cfg),("http://127.0.0.1:1234/rpc",{}))
        cfg.update(token="/v",header="X-Key")
        with patch("transport.http.client.HTTPConnection") as conn:
            response=conn.return_value.getresponse.return_value.__enter__.return_value
            response.status=202
            transport.HTTP({"connection_file":cfg},connection_file.read(cfg)).send({"method":"test"},1)
            args=conn.return_value.request.call_args.args
            self.assertEqual(args[1],"/rpc")
            self.assertEqual(args[3]["X-Key"],"demo")
            self.assertNotIn("Authorization",args[3])

    def test_connection_file_validation_and_privacy(self):
        from gateway import validate_profile, Failure
        import manage
        path = self.base/"info.json"
        spec = dict(path=str(path),port="/p")
        for bad in (dict(path="relative.json"),dict(url="/u"),dict(header="X-Test"),
                    dict(token="literal"),dict(token="/t",header="Host"),dict(unexpected="/x"),
                    dict(endpoint="//example.org"),dict(port="/bad~2")):
            with self.assertRaises(Failure):
                validate_profile({"mcpServers":{"app":{"connection_file":dict(spec,**bad)}}})
        for extra in ({"env":{}},{"command":"run"},{"url":"https://example.org"},{"bearer_token_env_var":"KEY"}):
            with self.assertRaises(Failure):
                validate_profile({"mcpServers":{"app":dict(connection_file=spec,**extra)}})
        self.assertEqual(manage.import_text(json.dumps({"servers":{"demo":{"connection_file":spec}}})),({},1))
        for invalid in (True, 0, 65536, -1, "8080/mcp", None):
            save(path,{"p":invalid})
            with self.assertRaises(ValueError):
                connection_file.read(spec)
        for invalid in (b"{",b'{"p":23,"p":24}',b" "*65537):
            path.write_bytes(invalid)
            with self.assertRaises(ValueError):
                connection_file.read(spec)
        for url in ("https://example.org", "http://localhost@elsewhere/mcp", "http://localhost:0",
                    "http://127.0.0.1/?token=private", "http://[::1]other/mcp", "file:///a"):
            save(path,dict(u=url,t="dummy"))
            with self.assertRaisesRegex(ValueError,"unavailable or invalid"):
                connection_file.read(dict(path=str(path),url="/u",token="/t"))
        for invalid in (None, "", "secret\r\ninvalid", ["secret"]):
            save(path,dict(p=1234,t=invalid))
            with self.assertRaises(Failure) as err:
                transport.local_snapshot({"connection_file":dict(spec,token="/t")})
            self.assertNotIn("secret", str(err.exception))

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
