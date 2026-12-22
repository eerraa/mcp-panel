from i18n import tr
import json
import runpy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import exposure
from gateway import Gateway, save, load_profile, Failure
import manage


class Discovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "codex.json"
        self.calls = self.path.with_name("calls")
        self.cfg = {"command": sys.executable, "args": [
            "-I", "-B", "-u", str(Path(__file__).with_name("fixture.py").resolve()),
            str(self.calls), "--compact"], "disabled_tools": ["write"]}
        self.store()

    def store(self):
        save(self.path, {"mcpServers": {"sample": self.cfg}})

    def create(self, client="codex"):
        gateway = Gateway(self.path, client=client)
        self.addCleanup(gateway.close)
        return gateway

    def tools(self, gateway):
        return {t["name"]: t for t in gateway.dispatch("tools/list", {})["tools"]}

    def prime(self):
        g = self.create(None)
        catalog = g.servers["sample"].refresh()
        g.close()
        return catalog

    def test_fresh_profile_only_indexes_on_request(self):
        g = self.create()
        alias, = self.tools(g)
        self.assertFalse(self.calls.exists())
        self.assertTrue(g.invoke(alias, {"server":"sample"})["isError"])
        self.assertFalse(self.calls.exists())
        self.assertFalse(g.invoke(alias, {})["isError"])
        self.assertEqual(list(self.tools(g)), [alias])
        self.assertEqual(self.calls.read_text().splitlines(), ["start"])
        self.assertEqual(set(self.tools(self.create())), {"sample__read", "sample__read_electronics"})

    def test_no_common_route_or_policy_bypass(self):
        self.cfg.update(confirm_tools=["read"], pinned_tools=["read"], read_tools=["read"])
        self.store()
        catalog = self.prime()
        for client in ("codex", "antigravity"):
            with self.subTest(client=client):
                g = self.create(client)
                self.assertFalse(g.pins)
                tools = self.tools(g)
                self.assertEqual(set(tools), {"sample__read", "sample__read_electronics"})
                self.assertEqual(tools["sample__read"]["inputSchema"], catalog["read"]["inputSchema"])
                self.assertEqual(tools["sample__read"]["title"], "sample read")
                self.assertNotIn("call_tool", g.dispatch("initialize", {})["instructions"])
                for name in ("search_tools", "describe_tool", "call_tool", "sample__write"):
                    self.assertTrue(g.invoke(name, {"server":"sample","name":"read"})["isError"])
                with patch("approval.ask", return_value=False) as ask:
                    self.assertTrue(g.invoke("sample__read", {})["isError"])
                    self.assertEqual(ask.call_args.args[1:3], ("sample", "read"))
        self.assertEqual(self.calls.read_text().splitlines(), ["start"] * 3)

    def test_common_defaults_and_no_extra_connections(self):
        self.prime()
        for client in ("pi", "claude", None):
            g = self.create(client)
            self.assertEqual(set(self.tools(g)), {"search_tools","describe_tool","call_tool"})
        g = self.create()
        self.assertEqual(self.calls.read_text().splitlines(), ["start"])
        result = g.invoke("sample__read", {"action":"hello"})
        self.assertEqual(result["content"][0]["text"], "hello")
        self.assertEqual(self.calls.read_text().splitlines(), ["start", "start", "hello"])

    def test_changed_catalog_blocks_call_and_requires_reconnect(self):
        items = self.prime()
        items["read"]["description"] = "old"
        save(self.create().servers["sample"].path, items)
        g = self.create()
        self.assertTrue(g.invoke("sample__read", {})["isError"])
        self.assertNotIn("sample__read", self.tools(g))
        self.assertEqual(self.calls.read_text().splitlines(), ["start", "start"])

    def test_revoked_route_and_offline_recovery(self):
        self.prime()
        self.calls.with_suffix(".off").touch()
        g = self.create()
        self.assertIn("sample__read", self.tools(g))
        self.assertEqual(self.calls.read_text().splitlines(), ["start"])
        self.assertTrue(g.invoke("sample__read", {})["isError"])
        self.calls.with_suffix(".off").unlink()
        self.assertFalse(g.invoke("sample__read", {})["isError"])
        self.cfg["enabled"] = False
        self.store()
        self.assertFalse(self.tools(g))
        self.assertTrue(g.invoke("sample__read", {})["isError"])
        self.assertEqual(self.calls.read_text().splitlines().count("normal"), 1)

    def test_name_boundaries(self):
        cases = [("a", "b__c"), ("a__b", "c"), ("a", "_read"), ("a_", "read"),
                 ("a", None), ("a","index_tools"), ("가", "조회"), ("x"*50, "read")]
        aliases = {exposure.alias_for(*key) for key in cases}
        self.assertEqual(len(aliases), len(cases))
        for name in aliases:
            self.assertRegex(name, r"^[A-Za-z0-9_-]{1,48}$")


class ManagedProfiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        for k, v in (("HOME",self.home), ("DATA",self.home/"data")):
            ctx = patch.object(manage, k, v)
            ctx.start()
            self.addCleanup(ctx.stop)
        self.before = {}
        for client, filename in manage.CLIENTS.items():
            path = self.home / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            if client == "codex":
                text = ('[mcp_servers.node_repl]\ncommand="keep"\n'
                        '[mcp_servers.brw]\ncommand="fixture"\n[unrelated]\nx=1\n')
            else:
                text = json.dumps({"settings":1,"mcpServers":{"brw":{"command":"fixture"}}}, indent=2)
            path.write_text(text, encoding="utf-8-sig")
            self.before[client] = manage.parse(client, text)
            manage.create_profile(client)
            manage.set_connected(client, True)

    def test_single_client_does_not_report_missing_peers(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(manage,"HOME",Path(tmp)), \
                patch.object(manage,"DATA",Path(tmp)/"data"):
            manage.set_connected("codex",True)
            manage.edit_profiles("demo",["codex"],{"command":"fixture"})
            panel=runpy.run_path(str(Path(__file__).resolve().parents[1]/"panel.pyw"))
            for app,client in panel["CLIENT_BY_APP"].items():
                panel["FILES"][app]=Path(tmp)/manage.CLIENTS[client]
            rows,errors,modes=panel["snapshot"]()
            self.assertEqual(errors,{})
            self.assertEqual(modes,{"Codex":True})
            self.assertFalse(rows["demo"]["missing"])

    def test_reversible_exposure(self):
        common = {c:False for c in exposure.INDEXED_CLIENTS}
        self.assertEqual(manage.configure_exposure(common, dry=True), 2)
        self.assertEqual(manage.configure_exposure(common), 2)
        self.assertEqual(manage.configure_exposure(common), 0)
        self.assertNotIn("omit_tools_from",manage.sources("codex")[3][manage.GATE])
        self.assertEqual(manage.configure_exposure({"codex":True}), 1)
        self.assertEqual(manage.sources("codex")[3][manage.GATE]["omit_tools_from"], ["direct"])
        for client in manage.CLIENTS:
            entry = manage.sources(client)[3][manage.GATE]
            manage.set_connected(client, False, expected=entry)
        for client, expected in self.before.items():
            _, raw, text, _ = manage.sources(client)
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            self.assertEqual(manage.parse(client, text), expected)

    def test_rollback_if_second_client_write_fails(self):
        original = {c:manage.sources(c)[1] for c in manage.CLIENTS}
        atomic = manage.atomic
        def guarded(path, old, new):
            if path.name == "mcp_config.json":
                raise OSError()
            atomic(path, old, new)
        with patch("manage.atomic", side_effect=guarded), self.assertRaises(OSError):
            manage.configure_exposure({"codex":False,"antigravity":False})
        self.assertEqual(original, {c:manage.sources(c)[1] for c in manage.CLIENTS})

    def test_assign_preserves_distinct_policies_and_detects_stale_source(self):
        cfg = {"command":"a", "confirm_tools":["*"], "env":{"TEST":"setting"}}
        other = {"command":"b", "enabled":False}
        manage.edit_profiles("app", ["pi"], cfg)
        manage.edit_profiles("app", ["codex"], other)
        def current():
            return {c:load_profile(manage.profile(c)).get("app") for c in manage.CLIENTS}
        before = current()
        manage.assign_profiles("app", "pi", {"codex","antigravity"}, before)
        self.assertEqual(current(), dict(before, pi=None, antigravity=cfg))
        with self.assertRaises(Failure):
            manage.assign_profiles("app", "pi", {"claude"}, before)
        self.assertEqual(current(), dict(before, pi=None, antigravity=cfg))

    def test_panel_add_remove_and_exposure(self):
        from http.client import HTTPConnection
        import threading
        import local_ports
        import web_server

        def api(port, method, path, body=None):
            headers = {}
            payload = None
            if body is not None:
                payload = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
            conn = HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request(method, path, payload, headers)
                resp = conn.getresponse()
                data = json.loads(resp.read())
                self.assertEqual(resp.status, 200, (method, path, data))
                self.assertTrue(data["ok"])
                return data
            finally:
                conn.close()

        manage.edit_profiles("sample", ["pi"], {"command": "fixture"})
        self.enterContext(patch.object(local_ports, "SETTINGS", self.home / "ports.json"))
        server = self.enterContext(web_server.create_server(0))
        worker = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)
        port = server.server_port
        state = api(port, "GET", "/api/state")
        clients = {c["id"]: c for c in state["clients"]}
        self.assertTrue(all(c["error"] is None for c in clients.values()))
        api(port, "POST", "/api/servers/sample/assign",
            {"source": "pi", "clients": ["pi", "antigravity"]})
        self.assertIn("sample", load_profile(manage.profile("antigravity")))
        api(port, "POST", "/api/servers/sample/assign",
            {"source": "pi", "clients": ["pi"]})
        self.assertNotIn("sample", load_profile(manage.profile("antigravity")))
        self.assertTrue(clients["codex"]["indexed"])
        api(port, "PUT", "/api/agents/exposure", {"changes": {"codex": False}})
        clients = {c["id"]: c for c in api(port, "GET", "/api/state")["clients"]}
        self.assertFalse(clients["codex"]["indexed"])
        self.assertTrue(clients["antigravity"]["indexed"])
        api(port, "POST", "/api/agents/claude/disconnect")
        clients = {c["id"]: c for c in api(port, "GET", "/api/state")["clients"]}
        self.assertFalse(clients["claude"]["connected"])
        api(port, "POST", "/api/agents/claude/connect", {"indexed": False})
        clients = {c["id"]: c for c in api(port, "GET", "/api/state")["clients"]}
        self.assertTrue(clients["claude"]["connected"])
