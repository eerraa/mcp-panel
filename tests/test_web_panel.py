"""Exercise the real HTTP boundary with isolated local profiles and fixture MCP servers."""
import json
import os
import runpy
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

import gateway
import i18n
import local_ports
import manage
import operations
import web_server

ROOT = Path(__file__).resolve().parents[1]


class WebPanel(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module, key, value in ((manage, "HOME", self.home), (manage, "DATA", self.home / "data"),
                                   (local_ports, "SETTINGS", self.home / "ports.json"),
                                   (local_ports, "LABELS", local_ports.LABELS.copy()),
                                   (i18n, "PREFERENCE", self.home / "language.txt"), (i18n, "LANGUAGE", "en")):
            self.enterContext(patch.object(module, key, value))
        self.assets = self.home / "assets"
        self.assets.mkdir()
        for name in ("index.html", "styles.css", "app.js", "i18n.js"):
            (self.assets / name).write_text(name, encoding="utf8")
        self.server = self.enterContext(web_server.create_server(0, self.assets))
        self.port = self.server.server_port
        self.worker = threading.Thread(target=self.server.serve_forever, args=(.02,), daemon=True)
        self.worker.start()
        self.addCleanup(self.worker.join, 2)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, *, headers=None, status=200):
        headers = dict(headers or {})
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            headers.setdefault("Content-Type", "application/json; charset=utf-8")
        conn = HTTPConnection("127.0.0.1", self.port, timeout=8)
        try:
            conn.request(method, path, body, headers)
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, status, (method, path, data[:400]))
            self.assertNotIn("Access-Control-Allow-Origin", response.headers)
            self.assertNotIn("Set-Cookie", response.headers)
            if response.headers.get_content_type() != "application/json":
                self.assertEqual(response.headers["Cache-Control"], "no-cache")
                return data
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            result = json.loads(data)
            self.assertIs(result["ok"], status == 200)
            if status != 200:
                self.assertTrue(result["error"])
            return result
        finally:
            conn.close()

    def connect(self, *clients):
        for client in clients:
            manage.set_connected(client, True)

    def state(self):
        return self.request("GET", "/api/state")

    def config(self, client="pi", name="demo"):
        return gateway.load_profile(manage.profile(client))[name]

    def fixture(self):
        return dict(command=sys.executable, args=["-B", "-u", str(ROOT / "tests/fixture.py"),
                                                 str(self.home / "counter"), "--compact"], read_tools=["read"])

    def test_assets_health_and_shutdown(self):
        self.assertEqual(self.server.server_address, ("127.0.0.1", self.port))
        for path, expected in (("/", b"index.html"), ("/styles.css", b"styles.css"),
                               ("/i18n.js", b"i18n.js"), ("/app.js?v=2", b"app.js")):
            self.assertEqual(self.request("GET", path), expected)
        self.assertEqual(self.request("GET", "/favicon.ico"), (ROOT / "panel.ico").read_bytes())
        self.request("GET", "/%2e%2e/panel.pyw", status=400)
        self.request("GET", "/..%5cmanage.py", status=400)
        self.request("GET", "/manage.py", status=404)
        result = self.request("GET", "/api/health", headers={"Host": f"localhost:{self.port}"})
        self.assertEqual((result["app"], result["port"]), ("mcp-panel", self.port))
        self.assertEqual(len(self.state()["clients"]), 4)
        self.request("POST", "/api/system/shutdown")
        self.worker.join(2)
        self.assertFalse(self.worker.is_alive())
        self.assertFalse(self.server.scanner.worker.is_alive())

    def test_local_origin_and_request_validation(self):
        for host in ("127.0.0.1", "localhost", "localhost:1", f"example.org:{self.port}"):
            self.request("GET", "/api/state", headers={"Host": host}, status=403)
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            for headers in ({"Origin": "null"}, {"Origin": "http://localhost"},
                            {"Origin": f"https://localhost:{self.port}"}, {"Sec-Fetch-Site": "same-site"},
                            {"Sec-Fetch-Site": "cross-site"}):
                self.request(method, "/api/system/shutdown", {}, headers=headers, status=403)
            self.request(method, "/api/system/shutdown", b"{}", headers={"Content-Type": "text/plain"}, status=415)
        self.request("POST", "/api/ports/refresh", b"{} ", status=415)
        for data in (b"[]", b"{", b'{"a":1,"a":2}'):
            self.request("POST", "/api/ports/refresh", data, headers={"Content-Type": "application/json"}, status=400)
        for site in ("same-origin", "none"):
            self.request("POST", "/api/ports/refresh", {}, headers={"Origin": f"http://127.0.0.1:{self.port}",
                                                                    "Sec-Fetch-Site": site})
        self.request("OPTIONS", "/api/health", status=404)
        self.assertTrue(self.worker.is_alive())

    def test_frozen_asset_directory(self):
        self.assertEqual(web_server.resource_dir(), ROOT)
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "_MEIPASS", str(self.home), create=True):
            with web_server.create_server(0) as bundled:
                self.assertEqual(bundled.web_dir, self.home / "web")
            self.assertFalse(bundled.scanner.worker.is_alive())

    def test_language_in_place_and_invalid_preference(self):
        self.request("PUT", "/api/settings/language", {"choice": "ko"})
        self.assertEqual(self.state()["language"], "ko")
        self.request("PUT", "/api/settings/language", {"choice": "fr"}, status=400)
        self.assertEqual(self.request("GET", "/api/health")["languagePreference"], "ko")
        self.assertEqual(i18n.preference(), "ko")

    def test_registration_and_other_clients(self):
        for client in manage.CLIENTS:
            route = "/api/agents/" + client
            snippet = self.request("GET", route + "/snippet?indexed=false")
            self.assertFalse(snippet["profileExists"])
            self.assertIn("mcp-panel", snippet["snippet"])
            self.request("POST", route + "/connect", {"indexed": snippet["defaultIndexed"]})
        self.assertTrue(all(c["connected"] for c in self.state()["clients"]))
        changes = {"codex": False, "antigravity": False}
        self.assertEqual(self.request("PUT", "/api/agents/exposure", {"changes": changes})["changed"], 2)
        self.assertFalse(any(c["indexed"] for c in self.state()["clients"]))
        other = self.request("GET", "/api/clients/other")
        self.assertEqual(other["sources"], list(manage.CLIENTS))
        response = self.request("GET", "/api/clients/other/snippet?target=VS+Code+format&source=pi")
        self.assertIn("mcp-panel", json.loads(response["snippet"])["servers"])
        self.request("POST", "/api/agents/pi/disconnect", {})
        self.assertTrue(manage.profile("pi").exists())
        self.assertFalse(next(c["connected"] for c in self.state()["clients"] if c["id"] == "pi"))
        self.request("POST", "/api/agents/bad/connect", {}, status=400)

    def test_direct_read_only_and_broken_config_isolated(self):
        self.connect("pi")
        manage.edit_profiles("demo", ["pi"], {"command": "run"})
        (self.home / manage.CLIENTS["claude"]).write_text(json.dumps({"mcpServers": {
            "demo": {"type": "sse", "url": "http://localhost:4321/sse", "headers": {"secret": "private"}}
        }}))
        path = self.home / manage.CLIENTS["codex"]
        path.parent.mkdir()
        path.write_text("[bad")
        state = self.state()
        self.assertTrue(next(c["error"] for c in state["clients"] if c["id"] == "codex"))
        row, = state["servers"]
        self.assertEqual(row["entries"]["claude"]["type"], "SSE")
        self.assertTrue(row["entries"]["claude"]["direct"])
        self.assertIsNone(row["entries"]["claude"]["config"])
        self.assertNotIn("private", json.dumps(row))
        self.request("DELETE", "/api/servers/demo", status=400)
        self.assertEqual(self.request("DELETE", "/api/servers/demo?client=pi")["removed"], ["pi"])
        self.assertIn("demo", manage.sources("claude")[3])

    def test_validation_fields(self):
        self.connect("pi")
        body = dict(name="demo", kind="stdio", clients=["pi"], config={"command": "run"})
        for field, change in [
            ("name", {"name": "../demo"}), ("name", {"name": "mcp-panel"}),
            ("clients", {"clients": []}), ("clients", {"clients": ["bad"]}),
            ("clients", {"clients": ["pi", "pi"]}), ("command", {"config": {"command": " "}}),
            ("args", {"config": {"command": "run", "args": [5]}}),
            ("env", {"config": {"command": "run", "env": {"A": 1}}}),
            ("env", {"config": {"command": "run", "env_vars": ["A", "a"]}}),
            ("timeouts", {"config": {"command": "run", "tool_timeout_sec": True}}),
            ("url", {"kind": "http", "config": {"url": "http://example.org"}}),
            ("url", {"config": {"command": "run", "url": "https://example.org"}}),
            ("connection_file", {"kind": "json", "config": {"connection_file": {}}}),
            ("read_tools", {"config": {"command": "run", "read_tools": ["*"]}}),
        ]:
            with self.subTest(field=field):
                result = self.request("POST", "/api/servers", body | change, status=400)
                self.assertEqual(result["field"], field)
        self.assertEqual(self.state()["servers"], [])
        self.request("POST", "/api/servers", body)
        self.assertEqual(self.request("POST", "/api/servers", body, status=400)["field"], "name")

    def test_editable_config_batch_patch_and_replace(self):
        clients = ["pi", "codex"]
        self.connect(*clients)
        name = "테스트"
        path = "/api/servers/" + quote(name)
        cfg = dict(command="app", args=["x", "한글"], cwd=str(self.home), env={"SECRET": "value"},
                   env_from={"TO": "FROM"}, env_vars=["VAR"], description="my server",
                   enabled_tools=[], confirm_tools=["*"], tool_timeout_sec=900)
        self.request("POST", "/api/servers", dict(name=name, clients=["pi"], kind="stdio", config=cfg))
        http = dict(url="https://example.org/mcp", env_http_headers={"X-Key": "KEY"}, bearer_token_env_var="TOKEN")
        self.request("POST", "/api/servers", dict(name=name, clients=["codex"], kind="http", config=http))
        row, = self.state()["servers"]
        self.assertEqual(row["diffSections"], ["general", "env", "runtime", "permissions"])
        self.assertTrue(row["hasDiffs"])
        self.assertNotEqual(row["entries"]["pi"]["variant"], row["entries"]["codex"]["variant"])
        for c, original in zip(clients, (cfg, http)):
            self.assertEqual(row["entries"][c]["config"], web_server.DEFAULTS | original)
        patch_cfg = dict(command="ignored", env={"SECRET": "ignored"}, description="updated",
                         enabled_tools=None, read_tools=["read"], startup_timeout_sec=30)
        self.request("PUT", path, dict(clients=clients, mode="patch_options", config=patch_cfg))
        for c, original in zip(clients, (cfg, http)):
            expected = dict(original, description="updated", read_tools=["read"], startup_timeout_sec=30)
            expected.pop("enabled_tools", None)
            self.assertEqual(self.config(c, name), expected)
        body = dict(clients=clients, mode="replace", kind="stdio", config=web_server.DEFAULTS | cfg)
        self.request("PUT", path, body)
        self.assertEqual(self.config("pi", name), self.config("codex", name))
        self.assertEqual(self.config("pi", name)["enabled_tools"], [])
        self.request("POST", path + "/toggle", {"enabled": False})
        self.assertTrue(self.state()["servers"][0]["anyOff"])
        self.assertEqual(self.request("POST", path + "/refresh", {})["results"], {})
        self.assertEqual(self.request("DELETE", path + "?client=codex")["removed"], ["codex"])
        self.assertEqual(self.request("DELETE", path, {"clients": ["pi"]})["removed"], ["pi"])

    def test_batch_preserves_activation_and_rejects_stale_edits(self):
        clients = ["pi", "codex"]
        self.connect(*clients)
        path = "/api/servers/demo"
        body = dict(clients=clients, kind="stdio", config={"command": "original"})
        self.request("POST", "/api/servers", dict(body, name="demo"))
        self.request("POST", path + "/toggle", dict(clients=["codex"], enabled=False))

        def revisions():
            entries = self.state()["servers"][0]["entries"]
            return {c: entries[c]["revision"] for c in clients}

        original = revisions()
        replacement = dict(body, preserveEnabled=True, revisions=original,
                           config=dict(command="new", enabled=True, startup_timeout_sec=.25))
        self.request("PUT", path, dict(replacement, preserveEnabled="true"), status=400)
        self.assertEqual(self.request("PUT", path, replacement)["updated"], clients)
        self.assertEqual(self.config("pi"), {"command": "new", "startup_timeout_sec": .25})
        self.assertEqual(self.config("codex"), dict(self.config("pi"), enabled=False))
        self.assertNotEqual(original, revisions())

        # Another editor tightens one agent's permissions. No part of the
        # original batch may be written, even when its first target still matches.
        prior = revisions()
        self.request("PUT", path, dict(clients=["codex"], mode="patch_options",
                                       config={"confirm_tools": ["*"]}))
        unchanged = {c: self.config(c) for c in clients}
        self.assertEqual(unchanged["codex"]["confirm_tools"], ["*"])
        for method, suffix, action in (
                ("PUT", "", dict(body, preserveEnabled=True)),
                ("PUT", "", dict(clients=clients, mode="patch_options", config={"description": "edit"})),
                ("POST", "/assign", dict(clients=["pi"], expected=clients, source="pi")),
                ("POST", "/toggle", dict(enabled=True)),
                ("DELETE", "", dict(clients=clients))):
            with self.subTest(method=method, action=suffix):
                self.request(method, path + suffix, dict(action, revisions=prior), status=409)
                self.assertEqual({c: self.config(c) for c in clients}, unchanged)
        self.request("PUT", path, dict(body, revisions={}), status=409)
        self.request("PUT", path, dict(body, revisions=revisions(), preserveEnabled=True))
        self.assertFalse(self.config("codex")["enabled"])
        self.assertEqual(self.config("pi")["command"], "original")

    def test_refresh_skips_disabled_copies(self):
        clients = ["pi", "codex"]
        self.connect(*clients)
        path = "/api/servers/demo"
        body = dict(clients=clients, kind="stdio", config=self.fixture())
        self.request("POST", "/api/servers", dict(body, name="demo"))
        self.request("POST", path + "/toggle", dict(clients=["codex"], enabled=False))
        saved = self.request("PUT", path, dict(body, preserveEnabled=True, refresh=True))
        self.assertEqual(set(saved["refreshResults"]), {"pi"})
        self.assertTrue(saved["refreshResults"]["pi"]["ok"])
        self.assertEqual(self.request("POST", path + "/refresh", {"clients": ["codex"]})["results"], {})
        self.assertEqual((self.home / "counter").read_text().splitlines(), ["start"])

    def test_assignment_and_atomic_rollback(self):
        self.connect("pi", "claude")
        manage.edit_profiles("demo", ["pi"], {"command": "demo"})
        self.request("POST", "/api/servers/demo/assign", {"source": "pi", "clients": ["pi", "claude"]})
        self.assertEqual(self.config("pi"), self.config("claude"))
        original = manage.atomic

        def fail_second(path, old, new):
            if path == manage.profile("pi"):
                raise PermissionError("test failure")
            original(path, old, new)

        with patch.object(manage, "atomic", side_effect=fail_second):
            self.request("PUT", "/api/servers/demo", dict(clients=["claude", "pi"], mode="replace",
                         kind="stdio", config={"command": "new"}), status=400)
        self.assertEqual(self.config("claude"), {"command": "demo"})
        self.request("POST", "/api/servers/demo/assign", {"source": "pi", "clients": ["claude"]})
        self.assertNotIn("demo", gateway.load_profile(manage.profile("pi")))

    def test_assignment_replaces_membership_and_rejects_stale_edits(self):
        self.connect("pi", "claude", "codex")
        body = dict(name="demo", kind="stdio", clients=["pi"], config={"command": "original"})
        self.request("POST", "/api/servers", body)
        path = "/api/servers/demo/assign"
        first = dict(source="pi", expected=["pi"], clients=["pi", "claude"])
        self.request("POST", path, first)
        self.request("POST", path, dict(first, clients=["pi", "codex"]), status=400)
        self.assertEqual(self.config("pi"), self.config("claude"))
        self.request("PUT", "/api/servers/demo", dict(body, config={"command": "custom"}))
        self.request("POST", path, dict(source="claude", expected=first["clients"], clients=["codex", "pi"]))
        self.assertEqual(self.config("codex")["command"], "original")
        self.assertEqual(self.config("pi")["command"], "custom")
        self.request("POST", path, dict(source="pi", expected=["pi", "codex"], clients=[]))
        self.assertEqual(self.state()["servers"], [])

    def test_concurrent_add_and_delete_scope(self):
        self.connect("pi")
        barrier = threading.Barrier(3, timeout=3)

        def create(name):
            barrier.wait()
            return self.request("POST", "/api/servers", dict(name=name, clients=["pi"], kind="stdio",
                                                             config={"command": name}))

        names = ["first", "second", "third"]
        with ThreadPoolExecutor(max_workers=3) as pool:
            self.assertEqual([r["name"] for r in pool.map(create, names)], names)
        self.request("DELETE", "/api/servers/first", {"client": "pi"}, status=400)
        self.assertCountEqual(gateway.load_profile(manage.profile("pi")), names)
        self.assertEqual(self.request("DELETE", "/api/servers/first")["removed"], ["pi"])


    def test_fixture_refresh_history_and_parallel_errors(self):
        clients = ["pi", "claude"]
        self.connect(*clients)
        body = dict(name="demo", kind="stdio", clients=clients, config=self.fixture(), refresh=True)
        result = self.request("POST", "/api/servers", body)
        for client in clients:
            row = result["refreshResults"][client]
            self.assertEqual(row, dict(ok=True, toolCount=3, tools=["read", "read_electronics", "write"], error=None))
        entry = self.state()["servers"][0]["entries"]["pi"]
        self.assertEqual(entry["toolCount"], 3)
        self.assertTrue(entry["toolsIndexed"])
        self.assertTrue(entry["refreshedAt"])
        history = self.request("GET", "/api/servers/demo/history?client=pi")
        self.assertEqual(history["events"][0]["kind"], "indexed")
        self.assertIsNone(history["oauth"])
        barrier = threading.Barrier(2, timeout=3)
        original = gateway.Gateway.invoke

        def invoke(g, method, args):
            barrier.wait()
            if g.path == manage.profile("claude"):
                raise gateway.Failure("Unavailable")
            return original(g, method, args)

        with patch.object(gateway.Gateway, "invoke", invoke):
            result = self.request("POST", "/api/servers/demo/refresh", {"clients": []})["results"]
        self.assertTrue(result["pi"]["ok"])
        self.assertEqual(result["claude"]["error"], "Unavailable")
        body["config"]["enabled_tools"] = ["read"]
        updated = self.request("PUT", "/api/servers/demo", body)
        self.assertEqual(updated["refreshResults"]["claude"]["tools"], ["read"])

    def test_oauth_update_preserves_transport_and_shared_history(self):
        self.connect("pi", "claude")
        clients = ["pi", "claude"]
        body = dict(name="demo", clients=clients, url="https://example.org/mcp", transport="http-only")
        with patch.object(manage, "oauth_runtime", return_value=("node", self.home / "proxy.js")):
            self.request("POST", "/api/servers/oauth", body)
            original = self.config()
            edited = dict(clients=clients, mode="replace", kind="http",
                          config=dict(url="https://different.example", description="new", env={}, confirm_tools=["*"]))
            self.request("PUT", "/api/servers/demo", edited)
            self.assertEqual(self.config(), dict(original, description="new", confirm_tools=["*"]))
            oauth = self.request("GET", "/api/servers/demo/history?client=pi")["oauth"]
            self.assertCountEqual(oauth["sharedClients"], clients)
            self.assertFalse(oauth["loginSaved"])
            self.request("POST", "/api/servers/demo/oauth", dict(client="pi", action="disable_all"))
            self.assertFalse(any(self.config(c)["enabled"] for c in clients))

    def test_import_formats_atomic_commit_and_refresh(self):
        self.connect("pi", "claude")
        path = "/api/import/"
        doc = {"mcpServers": {"demo": self.fixture() | {"read_tools": [], "env": {"TOKEN": "{env:API}"}},
                              "bad": {"command": "run", "env": {"TOKEN": "secret"}}}}
        result = self.request("POST", path + "parse", {"text": json.dumps(doc), "format": "auto"})
        self.assertEqual(result["skipped"], 1)
        demo, = result["candidates"]
        self.assertEqual(demo["requiredEnvVars"], ["API"])
        self.assertEqual(demo["config"]["env_from"], {"TOKEN": "API"})
        settings = self.home / "settings.toml"
        settings.write_text('[mcp_servers.remote]' + "\n" + 'url="https://example.org/mcp"')
        remote, = self.request("POST", path + "parse", {"filePath": str(settings)})["candidates"]
        self.assertEqual(remote["kind"], "http")
        selected = dict(clients=["pi", "claude"], items=[demo, remote], enable=False)
        self.assertEqual(self.request("POST", path + "commit", selected)["added"], ["demo", "remote"])
        self.assertFalse(self.config()["enabled"])
        conflict = dict(selected, items=[dict(demo, name="new"), remote])
        self.request("POST", path + "commit", conflict, status=400)
        self.assertNotIn("new", gateway.load_profile(manage.profile("pi")))
        doc["mcpServers"]["demo"].pop("env")
        demo, = self.request("POST", path + "parse", {"text": json.dumps(doc), "format": "json"})["candidates"]
        body = dict(clients=["pi"], items=[dict(demo, name="fresh")], enable=True, refresh=True)
        response = self.request("POST", path + "commit", body)
        self.assertEqual(response["refreshResults"]["fresh"]["pi"]["toolCount"], 3)

    def test_ports_and_connection_file(self):
        self.connect("pi", "claude")
        manage.edit_profiles("demo", ["pi"], {"command": "run"})
        path = self.home / "port.json"
        path.write_text('{"port":3456, "token":"private"}')
        spec = dict(path=str(path), port="/port", token="/token")
        body = dict(name="dynamic", clients=["claude"], kind="json", config={"connection_file": spec})
        self.request("POST", "/api/servers", body)
        with patch.object(local_ports, "listeners", return_value={("127.0.0.1", 3456)}):
            response = self.request("PUT", "/api/ports/mapping", dict(name="demo", value="4567"))["ports"]
            self.assertEqual(response["stdioMappings"], {"demo": "4567"})
            self.assertEqual(response["stdioServers"], ["demo"])
            self.assertEqual([v["state"] for v in response["items"]], ["closed", "open"])
            path.write_text('{"port":5678}')
            refreshed = self.request("POST", "/api/ports/refresh")["ports"]
            self.assertEqual(refreshed["items"][1]["port"], 5678)
            self.request("PUT", "/api/ports/mapping", dict(name="demo", value=""))
            self.assertEqual(self.state()["ports"]["stdioMappings"], {})
            self.request("PUT", "/api/ports/mapping", dict(name="demo", value="99999"), status=400)
        self.assertNotIn("private", json.dumps(response))

    def test_usage_and_recommendation_apply_undo(self):
        self.connect("pi")
        path = manage.profile("pi")
        manage.edit_profiles("demo", ["pi"], self.fixture())
        self.request("POST", "/api/servers/demo/refresh")
        route = "/api/recommendations?days=30&client=pi"
        row, = self.request("GET", route)["rows"]
        activity = bytes.fromhex(row["key"]), 1, 0
        for offset in (1, 0):
            with patch.object(operations, "date", wraps=date) as clock:
                clock.today.return_value = date.today() - timedelta(days=offset)
                for _ in range(3):
                    operations.record(path, "demo", {"content": []}, time.monotonic(), activity)
        operations.record(path, "demo", None, time.monotonic())
        operations.record(path, "demo", {"isError": True}, time.monotonic())
        operations.saved(path, "demo", 2048, 1024)
        data = self.request("GET", "/api/usage?days=7&client=all")
        self.assertEqual(data["totals"], dict(calls=8, errors=1, uncertain=1, success=6))
        self.assertEqual(data["rows"][0]["savedKiB"], 1)
        self.assertEqual(self.request("GET", route)["suggestedCount"], 1)
        body = {k: row[k] for k in ("key", "server", "tool", "client")}
        apply = "/api/recommendations/apply"
        self.request("POST", apply, body | {"key": "old"}, status=400)
        self.assertTrue(self.request("POST", apply, body)["pinned"])
        self.assertEqual(self.config()["pinned_tools"], ["read"])
        self.assertFalse(self.request("POST", apply, body)["pinned"])
        self.assertNotIn("pinned_tools", self.config())
        with patch.object(operations, "summary", side_effect=PermissionError()):
            self.assertEqual(self.request("GET", "/api/usage?client=pi")["unavailable"], ["pi"])

    def test_native_helpers(self):
        with patch.object(web_server, "pick_file", return_value=str(self.home / "run.exe")) as picker:
            result = self.request("POST", "/api/system/pick-file", {"filter": "exe"})
            self.assertEqual(result["path"], str(self.home / "run.exe"))
            picker.assert_called_once_with("exe")
        with patch.object(web_server, "pick_folder", return_value=None):
            self.assertIsNone(self.request("POST", "/api/system/pick-folder")["path"])
        with patch("subprocess.Popen") as launch:
            self.request("POST", "/api/system/reveal", {"path": "invalid"}, status=400)
            self.request("POST", "/api/system/reveal", {"client": "pi", "target": "invalid"}, status=400)
            launch.assert_not_called()
            if os.name == "nt":
                self.connect("pi")
                self.request("POST", "/api/system/reveal", {"client": "pi", "target": "profile"})
                launch.assert_called_once_with(["explorer.exe", "/select," + str(manage.profile("pi"))])

    @unittest.skipUnless(os.name == "nt", "Windows dialogs")
    def test_native_dialog_cancel_and_cleanup(self):
        with patch.object(web_server.ctypes, "WinDLL") as dll:
            windows = dll.return_value
            windows.GetOpenFileNameW.return_value = 0
            windows.CommDlgExtendedError.return_value = 0
            self.assertIsNone(web_server.pick_file("json"))
            dialog = windows.GetOpenFileNameW.call_args.args[0]._obj
            self.assertEqual(dialog.Flags & 0x1008, 0x1008)
            self.assertEqual(dialog.lpstrFilter, "JSON")
            windows.CoInitializeEx.return_value = 0
            windows.SHBrowseForFolderW.return_value = 0
            self.assertIsNone(web_server.pick_folder())
            windows.CoUninitialize.assert_called_once()

    def test_launcher_single_instance_and_self_test(self):
        panel = runpy.run_path(str(ROOT / "panel.pyw"))
        with patch("webbrowser.open") as browser:
            self.assertEqual(panel["main"](["--port", str(self.port)]), 0)
            browser.assert_called_once_with(f"http://127.0.0.1:{self.port}/")
            self.assertEqual(panel["main"](["--port", str(self.port), "--no-browser"]), 0)
            browser.assert_called_once()
        pref = self.home / ".agents/mcp-panel/language.txt"
        pref.parent.mkdir(parents=True)
        pref.write_text("ko", encoding="ascii")
        env = dict(os.environ, USERPROFILE=str(self.home), HOME=str(self.home), APPDATA=str(self.home))
        for expected, code in (("ko", 0), ("en", 1)):
            result = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "panel.pyw"), "--self-test",
                                     "--expect-language", expected], env=env, timeout=15, capture_output=True, check=False)
            self.assertEqual(result.returncode, code, result.stderr)
