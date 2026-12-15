import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
import operations
from pathlib import Path
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

import manage
from gateway import Gateway, Failure, load_profile, save


class Management(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for key, value in (("HOME",self.folder), ("DATA",self.folder/"state")):
            ctx = patch.object(manage, key, value)
            ctx.start()
            self.addCleanup(ctx.stop)
        for k, file in manage.CLIENTS.items():
            path = self.folder/file
            path.parent.mkdir(parents=True, exist_ok=True)
            if k=="codex":
                path.write_text("[mcp_servers.mcp-panel]\ncommand='shell'\n",encoding="utf8")
            else:
                save(path,{"mcpServers":{"mcp-panel":{"command":"shell"}}})
            save(manage.profile(k),{"mcpServers":{}})
        self.calls = self.folder/"counter"
        self.entry = {"command":sys.executable,"args":["-B","-I","-u",
                       str(Path(__file__).with_name("fixture.py").resolve()),str(self.calls)],
                      "confirm_tools":["read"],"enabled_tools":["read"]}

    def test_copy_update_and_delete(self):
        manage.edit_profiles("fixture",["codex","pi"],self.entry)
        with self.assertRaises(Failure):
            manage.edit_profiles("fixture",["claude","pi"],self.entry)
        self.assertNotIn("fixture",load_profile(manage.profile("claude")))
        new = dict(self.entry,enabled=False)
        manage.edit_profiles("fixture",["pi"],new,expected=self.entry)
        with self.assertRaises(Failure):
            manage.edit_profiles("fixture",["pi"],None,expected=self.entry)
        manage.edit_profiles("fixture",["pi"],None,expected=new)
        self.assertEqual(load_profile(manage.profile("pi")),{})
        self.assertEqual(load_profile(manage.profile("codex"))["fixture"],self.entry)

    def test_clean_setup_for_each_client_preserves_existing_files(self):
        with patch.object(manage,"DATA",self.folder/"fresh"):
            for client in manage.CLIENTS:
                src=self.folder/manage.CLIENTS[client]
                original=src.read_bytes()
                manage.create_profile(client)
                path=manage.profile(client)
                self.assertEqual(load_profile(path),{})
                for indexed in ([True,False] if client in manage.INDEXED_CLIENTS else [False]):
                    text=manage.native_snippet(client,indexed)
                    reg=manage.parse(client,text)[manage.key(client)][manage.GATE]
                    self.assertIn(str(path),reg["args"])
                    self.assertNotIn("env_vars",reg)
                    self.assertEqual(manage.is_indexed(client,reg),indexed)
                    self.assertEqual("omit_tools_from" in reg,client=="codex" and indexed)
                manage.edit_profiles("custom",[client],{"command":"demo"})
                with self.assertRaises(FileExistsError):
                    manage.create_profile(client)
                self.assertIn("custom",load_profile(path))
                self.assertEqual(src.read_bytes(),original)

    def test_standalone_snippet_uses_sibling_gateway(self):
        (self.folder/"mcp-panel-gateway.exe").touch()
        with patch.object(sys,"frozen",True,create=True),patch.object(sys,"executable",str(self.folder/"Panel.exe")):
            reg=json.loads(manage.native_snippet("antigravity",True))["mcpServers"][manage.GATE]
            self.assertEqual(reg["command"],str(self.folder/"mcp-panel-gateway.exe"))
            self.assertEqual(reg["args"],["--profile",str(manage.profile("antigravity")),"--client","antigravity"])

    def test_discovery_is_read_only_and_never_copies_client_content(self):
        cfg = self.folder/".cursor/mcp.json"
        cfg.parent.mkdir()
        cfg.write_text("private fixture",encoding="utf8")
        self.assertEqual(manage.discover_clients()["Cursor"],cfg)
        code = json.loads(manage.snippet("VS Code","pi"))
        self.assertEqual(code["servers"]["mcp-panel"]["type"],"stdio")
        self.assertNotIn("private fixture",manage.snippet("Cursor","pi"))
        self.assertEqual(cfg.read_text("utf8"),"private fixture")

    def test_denied_or_stale_approval_never_executes(self):
        manage.edit_profiles("fixture",["codex"],self.entry)
        g = Gateway(manage.profile("codex"))
        self.addCleanup(g.close)
        args = {"server":"fixture","name":"read","arguments":{"action":"must-not-send"}}
        with patch("approval.ask",return_value=False):
            self.assertTrue(g.invoke("call_tool",args)["isError"])
        def change(*_):
            manage.edit_profiles("fixture",["codex"],dict(self.entry,enabled=False),expected=self.entry)
            return True
        with patch("approval.ask", side_effect=change):
            self.assertTrue(g.invoke("call_tool",args)["isError"])
        self.assertEqual(self.calls.read_text().splitlines(),["start"])

    def test_history_is_bounded_without_arguments(self):
        manage.edit_profiles("fixture",["pi"],self.entry)
        g = Gateway(manage.profile("pi"))
        self.addCleanup(g.close)
        args = {"server":"fixture","name":"read","arguments":{"action":"private-example"}}
        with patch("approval.ask",return_value=True):
            for _ in range(14):
                self.assertFalse(g.invoke("call_tool",args)["isError"])
        history = g.servers["fixture"].history()
        self.assertEqual(len(history),12)
        self.assertEqual({item[1] for item in history},{"success"})
        self.assertNotIn("private-example",json.dumps(history))

    def test_zip_oauth_needs_no_global_node_or_source_install(self):
        folder = self.folder/"portable app"/"oauth"
        proxy = folder/manage.PROXY
        proxy.parent.mkdir(parents=True)
        proxy.touch()
        node = folder/"node.exe"
        with patch.object(sys,"frozen",True,create=True), \
                patch.object(sys,"executable",str(folder.parent/"MCP Panel.exe")), \
                patch("manage.shutil.which",side_effect=AssertionError("No global Node lookup")):
            with self.assertRaises(Failure):
                manage.oauth_runtime()
            node.touch()
            manage.add_oauth("docs","https://example.org/mcp",list(manage.CLIENTS))
            directory,group=manage.shared_login("docs","pi")
            self.assertEqual(set(group),set(manage.CLIENTS))
            for client in group:
                cfg=load_profile(manage.profile(client))["docs"]
                self.assertEqual(cfg["command"],str(node))
                self.assertEqual(cfg["args"][0],str(proxy))
                self.assertEqual(cfg["env"]["MCP_REMOTE_CONFIG_DIR"],str(directory))
            self.assertFalse(directory.exists())

    def test_shared_login_switch_is_verified_and_guarded(self):
        proxy = self.folder/"oauth/node_modules/mcp-remote/dist/proxy.js"
        proxy.parent.mkdir(parents=True)
        proxy.touch()
        with patch.object(manage, "ROOT", self.folder), patch("manage.shutil.which",return_value="node"):
            manage.add_oauth("docs","https://example.org/mcp",["pi","codex"])
            old, group = manage.shared_login("docs","pi")
            self.assertEqual(set(group), {"pi","codex"})
            with patch("transport.Session.catalog", side_effect=Failure("no login")), self.assertRaises(Failure):
                manage.update_login("docs",group,reconnect=True)
            self.assertEqual(manage.shared_login("docs","pi"),(old,group))
            with patch("transport.Session.catalog", return_value={}), self.assertRaises(Failure):
                manage.update_login("docs",group,reconnect=True)
            manage.update_login("docs",group,reconnect=False)
            with self.assertRaises(Failure):
                manage.update_login("docs",group,reconnect=True)
            _, disabled = manage.shared_login("docs","pi")
            def verified(session):
                directory = Path(session.config["env"]["MCP_REMOTE_CONFIG_DIR"])/"mcp-remote-v1"
                directory.mkdir(parents=True)
                (directory/"fake_tokens.json").touch()
                return {}
            with patch("transport.Session.catalog", verified):
                manage.update_login("docs",disabled,reconnect=True)
            new, after = manage.shared_login("docs","codex")
            self.assertNotEqual(old,new)
            self.assertEqual(set(group),set(after))
            for client in after:
                self.assertFalse(load_profile(manage.profile(client))["docs"]["enabled"])

    def test_stats_privacy_failures_and_expired_cache(self):
        path = manage.profile("pi")
        manage.edit_profiles("fixture",["pi"],dict(self.entry,confirm_tools=[]))
        g = Gateway(path)
        self.addCleanup(g.close)
        s = g.servers["fixture"]
        self.assertEqual(operations.summary(path),{})
        s.refresh()
        s.close()
        old = time.time() - 8*86400
        os.utime(s.path,(old,old))
        result = g.search(server="fixture")
        self.assertEqual(json.loads(result["content"][0]["text"])["indexesOlderThan7Days"],["fixture"])
        self.assertEqual(self.calls.read_text().splitlines(),["start"])
        for action in ("private-example","drop","error"):
            s.execute("read",{"action":action})
        stats = operations.summary(path)["fixture"]
        self.assertEqual([stats[k] for k in ("calls","uncertain","errors")],[3,1,1])
        self.assertNotIn(b"private-example",operations.database(path).read_bytes())
        with patch("operations.sqlite3.connect",side_effect=OSError()):
            self.assertFalse(s.execute("read",{})["isError"])
        self.assertEqual(self.calls.read_text().count("normal"),1)

    def test_parallel_daily_aggregation(self):
        path = manage.profile("pi")
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda i:operations.record(path,"fixture",{"ok":True},time.monotonic()),range(64)))
        self.assertEqual(operations.summary(path)["fixture"]["calls"],64)
        self.assertEqual(operations.summary(manage.profile("codex")),{})

    def test_import_is_selective_and_disabled(self):
        src = self.folder/"source.json"
        save(src,{"servers":{"mcp-panel":self.entry,"node_repl":self.entry,
            "tool":dict(self.entry,type="stdio"),"unsupported":dict(self.entry,exposure="hidden"),
            "credentials":dict(self.entry,env={"KEY":"private-example"}),
            "remote":{"serverUrl":"https://example.org/mcp"},
            "bad":{"url":"https://example.org:abc/mcp"},
            "query":{"url":"https://example.org/mcp?key=hidden"}}})
        raw = src.read_bytes()
        good,skip = manage.import_candidates(src)
        self.assertEqual(skip,6)
        self.assertEqual(set(good),{"tool","remote"})
        self.assertEqual(good["tool"],dict(self.entry,enabled=False))
        manage.edit_profiles("tool",["pi"],good["tool"])
        self.assertFalse(Gateway(manage.profile("pi")).servers)
        self.assertFalse(self.calls.exists())
        self.assertEqual(raw,src.read_bytes())
        toml = self.folder/"example.toml"
        toml.write_text("[mcp_servers.sample]\ncommand='test'\nenabled=true\n",encoding="utf8")
        self.assertEqual(manage.import_candidates(toml),({"sample":{"command":"test","enabled":False}},0))
