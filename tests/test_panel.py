import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import gateway
import manage


def data(reply):
    return json.loads(reply["content"][0]["text"])


class GatewayTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        self.profile = folder / "a.json"
        self.count = folder / "calls"
        self.cfg = {"command": sys.executable, "args": ["-I", "-B", "-u",
                    str(Path(__file__).with_name("fixture.py").resolve()), str(self.count)]}
        self.write()
        self.g = gateway.Gateway(self.profile)
        self.addCleanup(self.g.close)

    def write(self):
        gateway.save(self.profile, {"mcpServers": {"app": self.cfg}})

    def search(self, **kw):
        return self.g.invoke("search_tools", {"server": "app", **kw})

    def call(self, action="normal", name="read"):
        return self.g.invoke("call_tool", {"server": "app", "name": name, "arguments": {"action": action}})

    def test_lazy_both_directions(self):
        self.g.dispatch("initialize", {})
        self.assertEqual(len(self.g.dispatch("tools/list", {})["tools"]), 3)
        self.assertEqual(data(self.g.invoke("search_tools", {}))["servers"][0]["indexed"], None)
        self.assertFalse(self.count.exists())
        off = self.count.with_suffix(".off")
        off.touch()
        self.assertTrue(self.search()["isError"])
        off.unlink()
        self.assertFalse(self.call()["isError"])
        self.g.close()
        off.touch()
        other = gateway.Gateway(self.profile)
        self.addCleanup(other.close)
        self.assertEqual(data(other.invoke("search_tools", {"server": "app"}))["total"], 3)
        self.assertEqual(self.count.read_text().count("start"), 2)
        self.assertTrue(other.invoke("call_tool", {"server": "app", "name": "read"})["isError"])
        off.unlink()
        self.assertFalse(other.invoke("call_tool", {"server": "app", "name": "read"})["isError"])

    def test_ranking_pagination_and_description(self):
        result = data(self.search(query="read", limit=1))
        self.assertEqual(result["tools"][0]["name"], "read")
        self.assertEqual(result["nextOffset"], 1)
        self.assertLess(len(str(result)), 350)
        self.assertEqual(data(self.search(query="read", offset=1))["tools"][0]["name"], "read_electronics")
        self.assertEqual(len(data(self.g.invoke("describe_tool", {"server": "app", "name": "read"}))["description"]), 10000)

    def test_gui_refresh_visible_in_running_gateway(self):
        other = gateway.Gateway(self.profile)
        try:
            other.servers["app"].refresh()
        finally:
            other.close()
        self.assertEqual(data(self.g.invoke("search_tools", {"query": "read"}))["total"], 2)
        self.assertEqual(self.count.read_text().count("start"), 1)

    def test_policy_updates_and_cache_isolation(self):
        self.assertEqual(data(self.search())["total"], 3)
        new_path = self.profile.with_name("b.json")
        new_path.write_bytes(self.profile.read_bytes())
        self.assertIsNone(gateway.Gateway(new_path).servers["app"].cached)
        self.cfg.update(enabled_tools=["read", "write"], disabled_tools=["write"])
        self.write()
        self.assertTrue(self.call(name="write")["isError"])
        self.assertTrue(self.g.invoke("describe_tool", {"server": "app", "name": "write"})["isError"])
        self.assertEqual(data(self.search())["total"], 1)
        self.cfg["enabled_tools"] = []
        self.write()
        self.assertTrue(self.call()["isError"])
        self.cfg["enabled"] = False
        self.write()
        self.assertEqual(self.g.dispatch("tools/list", {})["tools"], [])
        self.assertTrue(self.call()["isError"])
        self.assertNotIn("normal", self.count.read_text())

    def test_outcomes_are_preserved(self):
        self.assertTrue(self.call("error")["isError"])
        result = self.call("image")
        self.assertEqual(result["content"][0]["type"], "image")
        self.assertEqual(result["structuredContent"], {"key": "ok"})
        self.assertEqual(result["_meta"]["trace"], 1)
        self.assertEqual(self.count.read_text().count("image"), 1)

    def test_no_replay_or_raw_errors(self):
        for action in ("rpc", "drop"):
            result = self.call(action)
            self.assertTrue(result["isError"])
            self.assertNotIn("private-value", str(result))
            self.assertEqual(self.count.read_text().splitlines().count(action), 1)
            self.assertFalse(self.call()["isError"])

    def test_session_sse_and_no_http_replay(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_DELETE(self):
                self.send_response(204)
                self.end_headers()

            def do_POST(self):
                q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                method = q["method"]
                seen.append((method, self.headers.get("Mcp-Session-Id")))
                if method == "tools/call":
                    self.close_connection = True
                    return
                if method == "notifications/initialized":
                    self.send_response(202)
                    self.end_headers()
                    return
                self.send_response(200)
                if method == "initialize":
                    self.send_header("Mcp-Session-Id", "fixture-session")
                    obj = {"protocolVersion": "2025-06-18"}
                else:
                    obj = {"tools": [{"name": "read", "inputSchema": {"type": "object"}}]}
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                body = json.dumps({"jsonrpc": "2.0", "id": q["id"], "result": obj})
                self.wfile.write((": comment\n\ndata: " + body + "\n\n").encode())

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.cfg = {"url": f"http://127.0.0.1:{server.server_port}/mcp"}
            self.write()
            try:
                self.assertTrue(self.call()["isError"])
                self.assertEqual(seen, [("initialize", None), ("notifications/initialized", "fixture-session"),
                                        ("tools/list", "fixture-session"), ("tools/call", "fixture-session")])
            finally:
                server.shutdown()


class RegistrationTests(unittest.TestCase):
    def test_oauth_shared_directory_without_credentials(self):
        with TemporaryDirectory() as tmp, patch.object(manage, "HOME", Path(tmp)), \
                patch.object(manage, "DATA", Path(tmp)/"data"), patch.object(manage, "ROOT", Path(tmp)), \
                patch.object(manage.shutil, "which", return_value="node"):
            proxy = Path(tmp)/"oauth/node_modules/mcp-remote/dist/proxy.js"
            proxy.parent.mkdir(parents=True)
            proxy.touch()
            for c in ("pi", "claude"):
                native = Path(tmp)/manage.CLIENTS[c]
                native.parent.mkdir(exist_ok=True, parents=True)
                gateway.save(native, {"mcpServers": {}})
                gateway.save(manage.profile(c), {"mcpServers": {}})
            url = "https://example.org/mcp"
            manage.add_oauth("docs", url, ["pi", "claude"])
            configs = [gateway.load_profile(manage.profile(c))["docs"] for c in ("pi", "claude")]
            self.assertEqual(configs[0], configs[1])
            self.assertEqual(list(configs[0]["env"]), ["MCP_REMOTE_CONFIG_DIR"])
            with self.assertRaises(gateway.Failure):
                manage.add_oauth("docs", "https://another.example.org/mcp", ["pi"])
            for bad in ["http://example.org/mcp", url + "?secret=ignored", "https://me@example.org/mcp"]:
                with self.assertRaises(gateway.Failure):
                    manage.oauth(bad, "docs")

    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        for key, value in (("HOME", self.home), ("DATA", self.home/"data")):
            ctx=patch.object(manage, key, value)
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_independent_first_connect(self):
        for client in manage.CLIENTS:
            manage.set_connected(client,True)
            path,raw,text,entries=manage.sources(client)
            self.assertEqual(set(entries),{manage.GATE})
            reg=entries[manage.GATE]
            self.assertTrue(manage.managed_entry(client,reg))
            self.assertEqual(manage.is_indexed(client,reg),client in manage.INDEXED_CLIENTS)
            self.assertEqual(gateway.load_profile(manage.profile(client)),{})
            with self.assertRaises(gateway.Failure):
                manage.set_connected(client,True)
            self.assertEqual(path.read_bytes(),raw)
            manage.set_connected(client,False,expected=reg)
            self.assertFalse(manage.sources(client)[3])
            self.assertTrue(manage.profile(client).exists())

    def test_compact_json_and_nested_config(self):
        path=self.home/manage.CLIENTS["antigravity"]
        path.parent.mkdir(parents=True)
        nested={"mcpServers":{"keep":{"command":"demo"}}}
        for extra in ({},{"mcpServers":nested["mcpServers"]}):
            original={"project":nested,"x":3,**extra}
            path.write_text(json.dumps(original,separators=(",",":")),encoding="utf-8")
            manage.set_connected("antigravity",True)
            self.assertEqual(manage.configure_exposure({"antigravity":False}),1)
            reg=manage.sources("antigravity")[3][manage.GATE]
            manage.set_connected("antigravity",False,expected=reg)
            self.assertEqual(json.loads(path.read_bytes()),{"mcpServers":{},**original})

    def test_gateway_only_changes_its_json_member(self):
        path=self.home/manage.CLIENTS["pi"]
        path.parent.mkdir(parents=True)
        manage.create_profile("pi")
        entry=manage.registration("pi")
        own='"mcp-panel":'+json.dumps(entry)
        keep='"custom": { "someValue": 1.2300, "command" : "tool" }'
        other='"more":{"command":"second"}'
        for members in ((own,keep),(keep,own,other),(keep,own)):
            path.write_text('{"mcpServers":{'+','.join(members)+'}}',"utf8")
            manage.set_connected("pi",False,expected=entry)
            self.assertIn(keep,path.read_text("utf8"))
            manage.set_connected("pi",True)
            self.assertIn(keep,path.read_text("utf8"))

    def test_reject_unknown_or_changed_entries(self):
        manage.set_connected("codex",True)
        path,_,_,entries=manage.sources("codex")
        expected=entries[manage.GATE]
        foreign=dict(expected,args=["--profile",str(manage.profile("pi"))])
        path.write_text(manage.gateway_block(foreign),"utf8")
        raw=path.read_bytes()
        with self.assertRaises(gateway.Failure):
            manage.configure_exposure({"codex":False})
        with self.assertRaises(gateway.Failure):
            manage.set_connected("codex",False,expected=expected)
        self.assertEqual(path.read_bytes(),raw)

    def test_direct_duplicate_and_invalid_json_not_rewritten(self):
        path=self.home/manage.CLIENTS["claude"]
        gateway.save(manage.profile("claude"),{"mcpServers":{"sample":{"command":"other"}}})
        for data in (b'{"mcpServers":{"sample":{"command":"test"}}}',b'{"mcpServers":{},"mcpServers":{}}',b'{bad'):
            path.write_bytes(data)
            with self.assertRaises((gateway.Failure,ValueError)):
                manage.set_connected("claude",True)
            self.assertEqual(path.read_bytes(),data)

    def test_codex_comments_and_non_panel_tables_preserved(self):
        path=self.home/manage.CLIENTS["codex"]
        path.parent.mkdir(parents=True)
        prefix=b'# controls\r\n[mcp_servers.user_tool]\r\ncommand="test"\r\n'
        suffix=b'# project\r\n[project]\r\nx=2\r\n'
        path.write_bytes(prefix)
        manage.set_connected("codex",True)
        path.write_bytes(path.read_bytes()+suffix)
        manage.configure_exposure({"codex":False})
        self.assertTrue(path.read_bytes().startswith(prefix))
        self.assertTrue(path.read_bytes().endswith(suffix))
        self.assertNotIn(b"omit_tools_from",path.read_bytes())


if __name__ == "__main__":
    unittest.main()
