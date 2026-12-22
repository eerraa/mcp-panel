"""Black-box release contracts for the native executables. All writes use fixtures."""
import ctypes
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"tests")]
import test_runtime
import test_web_panel
import test_auth
import manage
import measure
import operations
import recommendations
import i18n
from gateway import save, Server

BUNDLE = Path(os.environ.get("MCP_PANEL_TEST_BUNDLE", ROOT/"target/debug")).resolve()
GATEWAY = BUNDLE/"mcp-panel-gateway.exe"
PANEL = BUNDLE/"MCP Panel.exe"
if not PANEL.exists():
    PANEL = BUNDLE/"mcp-panel.exe"


class NativeRuntime(test_runtime.Runtime):
    launcher = [GATEWAY]

    def setUp(self):
        super().setUp()
        self.assertTrue(GATEWAY.is_file(), "Build the Rust workspace first.")

    def request(self, n, method, **args):
        self.send("tools/call", {"name": method, "arguments": args}, n)
        r = self.replies.get(timeout=6)
        self.assertEqual(r["id"], n)
        return r["result"]

    # Exercise the native executable for the two base tests that otherwise
    # instantiate Python's scheduler and gateway directly.
    def test_skill_names_and_policy(self):
        self.start()
        args = {"server": "two-server", "name": "mcp__two_server__read"}
        self.assertFalse(self.request(1, "call_tool", **args)["isError"])
        search = self.request(2, "search_tools", query=args["name"])
        self.assertEqual(json.loads(search["content"][0]["text"])["tools"][0]["name"], "read")
        self.assertTrue(self.request(3, "call_tool", **dict(args, server="one"))["isError"])
        self.servers["two-server"]["disabled_tools"] = ["read"]
        self.store()
        self.assertTrue(self.request(4, "call_tool", **args)["isError"])
        self.assertFalse((self.folder/"one").exists())
        self.assertEqual((self.folder/"two-server").read_text().splitlines(), ["start", "normal"])

    def test_invalid_inputs(self):
        self.start()
        self.proc.stdin.write(b'oops\n{"jsonrpc":"2.0","id":1,"id":2,"method":"ping"}\n')
        self.send("missing", {}, 3)
        self.send("ping", {}, 4)
        replies = [self.replies.get(timeout=3) for _ in range(4)]
        self.assertEqual([r["error"]["code"] for r in replies[:3]], [-32700, -32700, -32601])
        self.assertEqual(replies[3], {"id": 4, "jsonrpc":"2.0", "result":{}})

    def test_pending_limit_and_immediate_cancellation(self):
        self.start()
        self.call(1, "wait")
        self.blocked()
        for i in range(2, 130):
            self.call(i, "queued")
        rejected = self.replies.get(timeout=3)
        self.assertEqual((rejected["id"], rejected["error"]["code"]), (129, -32000))
        self.send("notifications/cancelled", {"requestId": 127})
        self.call(130, "independent", "two-server")
        self.assertFalse(self.replies.get(timeout=3)["result"]["isError"])
        for i in range(2, 129):
            self.send("notifications/cancelled", {"requestId": i})
        self.send("ping", {}, 131)
        self.assertEqual(self.replies.get(timeout=3)["id"], 131)
        (self.folder/"one.resume").touch()
        self.assertEqual(self.replies.get(timeout=3)["id"], 1)
        self.assertEqual((self.folder/"one").read_text().splitlines(), ["start", "wait"])

    def test_catalog_is_replaced(self):
        for n in range(4):
            self.servers["one"]["tool_timeout_sec"] = n + 2
            self.store()
            r = subprocess.run([GATEWAY, "--profile", self.path, "--refresh", "one"],
                               check=True, timeout=5, capture_output=True)
            self.assertIn(b"3 tools indexed", r.stdout)
        self.assertEqual(len(list((self.folder/".panel-cache").rglob("*.json"))), 1)
        self.assertEqual(len(list((self.folder/".panel-cache").rglob("*.history"))), 1)

    def test_reload_closes_only_disabled_server(self):
        for cfg in self.servers.values():
            cfg["args"].append("--record-eof")
        self.store()
        self.start()
        for n, name in enumerate(self.servers, 1):
            self.call(n, "live", name)
            self.assertFalse(self.replies.get(timeout=4)["result"]["isError"])
        self.servers["one"]["enabled"] = False
        self.store()
        self.send("tools/list", {}, 3)
        self.assertIn("result", self.replies.get(timeout=3))
        first = self.folder/"one"
        for _ in range(100):
            if first.read_text().splitlines()[-1] == "eof":
                break
            time.sleep(.02)
        self.assertEqual(first.read_text().splitlines(), ["start", "live", "eof"])
        self.call(4, "again", "two-server")
        self.assertFalse(self.replies.get(timeout=4)["result"]["isError"])
        self.assertEqual((self.folder/"two-server").read_text().splitlines(), ["start", "live", "again"])

    def test_reload_during_call_preserves_new_history_and_closes_old_session(self):
        self.servers["one"]["args"].append("--record-eof")
        self.store()
        self.start()
        self.call(1, "wait")
        self.blocked()
        self.servers["one"]["args"][-2] = str(self.folder/"replacement")
        self.store()
        self.send("tools/list", {}, 2)
        self.assertEqual(self.replies.get(timeout=3)["id"], 2)
        # A separate panel refresh can finish before the old invocation.
        subprocess.run([GATEWAY, "--profile", self.path, "--refresh", "one"],
                       check=True, timeout=5, capture_output=True)
        history, = (self.folder/".panel-cache").rglob("*.history")
        expected = history.read_bytes()
        (self.folder/"one.resume").touch()
        reply = self.replies.get(timeout=4)
        self.assertEqual(reply["id"], 1)
        self.assertFalse(reply["result"]["isError"])
        self.proc.stdin.close()
        self.assertEqual(self.proc.wait(timeout=4), 0)
        self.assertEqual(history.read_bytes(), expected)
        self.assertEqual((self.folder/"one").read_text().splitlines(), ["start", "wait", "eof"])
        self.assertEqual((self.folder/"replacement").read_text().splitlines(), ["start", "eof"])

    def test_slow_reader_does_not_lose_replies(self):
        requests = b"".join(json.dumps(dict(jsonrpc="2.0", id=i, method="tools/list")).encode()+b"\n"
                            for i in range(64))
        with subprocess.Popen([GATEWAY, "--profile", self.path], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as proc:
            proc.stdin.write(requests)
            proc.stdin.flush()
            time.sleep(.2)
            stdout, _ = proc.communicate(timeout=5)
            self.assertEqual([json.loads(line)["id"] for line in stdout.splitlines()], list(range(64)))

    def test_unresponsive_reader_does_not_block_exit(self):
        subprocess.run([GATEWAY, "--profile", self.path, "--refresh", "one"],
                       check=True, timeout=5, capture_output=True)
        requests = b"".join(json.dumps(dict(jsonrpc="2.0", id=i, method="tools/list")).encode()+b"\n"
                            for i in range(12))
        with subprocess.Popen([GATEWAY, "--profile", self.path, "--client", "codex"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                # The indexed fixture's first reply alone exceeds the pipe.
                # Leave the read end open without consuming anything.
                proc.stdin.write(requests)
                proc.stdin.close()
                self.assertEqual(proc.wait(timeout=5), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()

    def test_discovery_results_and_stable_policy(self):
        self.servers["one"]["read_tools"] = ["read"]
        self.store()
        self.start()
        def invoke(i, **kw):
            return self.request(i, "call_tool", server="one", name="read", **kw)
        def value(reply):
            self.assertFalse(reply["isError"], reply)
            return json.loads(reply["content"][0]["text"])
        self.assertIsNone(value(self.request(1, "search_tools"))["servers"][0]["indexed"])
        self.assertFalse((self.folder/"one").exists())
        first = value(self.request(2, "search_tools", server="one", query="read", limit=1))
        self.assertEqual(first["tools"][0]["name"], "read")
        self.assertEqual(first["nextOffset"], 1)
        self.assertEqual(value(self.request(3, "describe_tool", server="one", name="read"))["name"], "read")
        self.assertTrue(invoke(4, page_size=10)["isError"])
        selected = value(invoke(5, arguments={"action": '{"a/b":[{"~k":"yes"}],"other":"x"}'},
                                select=["/a~1b/0/~0k"]))
        self.assertEqual(selected, {"selected": {"/a~1b/0/~0k": "yes"}})
        page = value(invoke(6, arguments={"action": "x"*530}, page_size=256))
        second = value(invoke(7, cursor=page["cursor"]))
        self.assertEqual(second["offset"], 256)
        self.assertTrue(invoke(8, cursor=page["cursor"], arguments={})["isError"])
        self.servers["one"]["disabled_tools"] = ["read"]
        self.store()
        self.assertTrue(invoke(9, cursor=page["cursor"])["isError"])
        self.assertTrue(invoke(10, arguments={"action":"revoked"})["isError"])
        self.assertNotIn("revoked", (self.folder/"one").read_text())
        self.assertEqual((self.folder/"one").read_text().count("x"*530), 1)

    def test_never_replay_uncertain_calls(self):
        self.start()
        for n, action in enumerate(("rpc", "drop", "image"), 1):
            result = self.request(n, "call_tool", server="one", name="read", arguments={"action": action})
            if action == "image":
                self.assertEqual(result["content"][0]["type"], "image")
                self.assertEqual(result["_meta"]["trace"], 1)
            else:
                self.assertTrue(result["isError"])
                self.assertIn("uncertain", str(result))
                self.assertNotIn("private-value", str(result))
            self.assertEqual((self.folder/"one").read_text().splitlines().count(action), 1)

    def test_rotating_local_endpoint(self):
        local = self.folder/"connection.json"
        self.servers = {"one":{"connection_file":{"path":str(local),"url":"/server","token":"/token"}}}
        self.store()
        self.start()
        self.assertTrue(self.request(1,"call_tool",server="one",name="status")["isError"])
        for n in range(2):
            host = test_auth.Auth()
            host.setUp()
            self.addCleanup(host.doCleanups)
            for i in range(2):
                host.host.expected = f"fixture-rotate-{n}-{i}"
                save(local, {"server":host.host.base+"/mcp","token":host.host.expected})
                result = self.request(2+2*n+i,"call_tool",server="one",name="status")
                self.assertEqual(result["content"][0]["text"], "ok")
            self.assertEqual(host.host.events,["initialize","notifications/initialized","tools/list","tools/call"]*2)
        for path in self.folder.rglob("*"):
            if path.is_file() and path != local:
                self.assertNotIn(b"fixture-rotate-", path.read_bytes())

    def test_sse_session_restart_and_http_cancellation(self):
        events = []
        blocked, cancelled = threading.Event(), threading.Event()
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass

            def empty(self, status):
                self.send_response(status)
                self.send_header("Content-Length","0")
                self.end_headers()

            def do_DELETE(self):
                events.append("deleted")
                self.empty(204)

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                method = req["method"]
                events.append(method)
                if method != "initialize" and self.headers.get("Mcp-Session-Id") != "test":
                    return self.empty(400)
                if method == "notifications/cancelled":
                    cancelled.set()
                if "id" not in req:
                    return self.empty(202)
                if method == "initialize":
                    result = {"protocolVersion":"2025-06-18","capabilities":{"tools":{}}}
                elif method == "tools/list":
                    if events.count(method)==2:
                        return self.empty(404)
                    result = {"tools":[{"name":"read","inputSchema":{"type":"object"}}]}
                elif req["params"]["arguments"].get("action")=="wait":
                    blocked.set()
                    cancelled.wait(5)
                    return
                else:
                    result = {"content":[{"type":"text","text":"ok"}]}
                payload = json.dumps(dict(jsonrpc="2.0", id=req["id"], result=result),indent=2)
                body = b": keepalive\r\n\r\ndata: {\"jsonrpc\":\"2.0\",\"method\":\"notifications/progress\"}\n\n"
                body += ("event: message\r\n"+"".join("data: "+s+"\r\n" for s in payload.splitlines())+"\r\n").encode()
                self.send_response(200)
                self.send_header("Content-Type","text/event-stream; charset=utf-8")
                self.send_header("Mcp-Session-Id","test")
                self.send_header("Content-Length",str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        host = self.enterContext(ThreadingHTTPServer(("127.0.0.1",0), Handler))
        threading.Thread(target=host.serve_forever,daemon=True).start()
        self.addCleanup(host.shutdown)
        self.servers = {"one":{"url":f"http://127.0.0.1:{host.server_port}/mcp"}}
        self.store()
        self.start()
        for i in (1,2):
            reply = self.request(i,"search_tools",server="one",refresh=True)
            self.assertFalse(reply["isError"],reply)
        self.assertEqual(events.count("initialize"),2)
        self.call(3,"wait")
        self.assertTrue(blocked.wait(4))
        self.send("notifications/cancelled",{"requestId":3})
        self.assertTrue(cancelled.wait(3))
        self.call(4,"next")
        self.assertEqual(self.replies.get(timeout=5)["id"],4)
        self.assertEqual(events.count("tools/call"),2)
        self.assertIn("deleted",events)
        deletes = events.count("deleted")
        self.servers.clear()
        self.store()
        self.send("tools/list", {}, 5)
        self.assertEqual(self.replies.get(timeout=3)["result"]["tools"], [])
        self.proc.stdin.close()
        self.assertEqual(self.proc.wait(timeout=4), 0)
        self.assertEqual(events.count("deleted"), deletes + 1)

    def tree(self, force, retire=False):
        self.servers["one"]["args"].append("--grandchild")
        if retire:
            self.servers["one"]["args"].extend(["--record-eof", "--stall-on-eof"])
        self.store()
        self.start()
        self.call(1, "running")
        self.assertFalse(self.replies.get(timeout=5)["result"]["isError"])
        pid = int((self.folder/"one.pid").read_text())
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(kernel.OpenProcess(0x00100000, False, pid))  # SYNCHRONIZE
        self.assertTrue(handle.value)
        try:
            self.assertEqual(kernel.WaitForSingleObject(handle, 0), 258)
            if retire:
                del self.servers["one"]
                self.store()
                self.send("tools/list", {}, 2)
                self.assertIn("result", self.replies.get(timeout=3))
                for _ in range(100):
                    if "eof" in (self.folder/"one").read_text().splitlines():
                        break
                    time.sleep(.01)
                self.assertIn("eof", (self.folder/"one").read_text().splitlines())
                self.assertEqual(kernel.WaitForSingleObject(handle, 0), 258)
            if force:
                self.proc.kill()
            else:
                self.proc.stdin.close()
            self.assertEqual(self.proc.wait(timeout=3) != 0, force)
            self.assertEqual(kernel.WaitForSingleObject(handle, 1500), 0, "Grandchild survived")
        finally:
            kernel.CloseHandle(handle)

    @unittest.skipUnless(sys.platform=="win32", "Windows Job Objects")
    def test_grandchild_closed_on_eof(self):
        self.tree(False)

    @unittest.skipUnless(sys.platform=="win32", "Windows Job Objects")
    def test_grandchild_closed_on_force(self):
        self.tree(True)

    @unittest.skipUnless(sys.platform=="win32", "Windows Job Objects")
    def test_shutdown_during_server_retirement(self):
        self.tree(False, retire=True)

    @unittest.skipUnless(sys.platform=="win32", "Windows Job Objects")
    def test_forced_exit_during_server_retirement(self):
        self.tree(True, retire=True)


class Installation:
    def setUp(self):
        (ROOT/"build").mkdir(exist_ok=True)
        tmp = self.enterContext(tempfile.TemporaryDirectory(dir=ROOT/"build"))
        self.base = Path(tmp).resolve()
        self.app = self.base/"설치 위치"
        self.app.mkdir()
        self.home = self.base/"home"
        self.home.mkdir()
        self.panel = self.app/"MCP Panel.exe"
        self.gateway = self.app/GATEWAY.name
        shutil.copyfile(PANEL, self.panel)
        shutil.copyfile(GATEWAY, self.gateway)
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                        LOCALAPPDATA=str(self.home), APPDATA=str(self.home),
                        TEMP=str(self.base), TMP=str(self.base))
        self.enterContext(patch.object(manage, "HOME", self.home))
        self.enterContext(patch.object(manage, "DATA", self.home/".agents/mcp-panel"))
        self.enterContext(patch.object(sys, "frozen", True, create=True))
        self.enterContext(patch.object(sys, "executable", str(self.panel)))

    def run_panel(self, *args, ok=True):
        r = subprocess.run([self.panel, *args], cwd=self.base, capture_output=True, env=self.env,
                           timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(r.returncode == 0, ok, (r.stdout, r.stderr))
        return r.stdout

    def make_adapter(self):
        node = self.app/"oauth/node.exe"
        proxy = node.parent/manage.PROXY
        proxy.parent.mkdir(parents=True)
        node.touch()
        proxy.touch()


class NativeInstall(Installation, unittest.TestCase):
    def test_approval_declines_on_close(self):
        from native_dialog import check_denial
        check_denial(self.gateway, self.base, self.env)

    def test_migrate_relink_and_restore(self):
        self.make_adapter()
        login = manage.oauth("https://example.org/mcp", "demo")
        saved = Path(login["env"]["MCP_REMOTE_CONFIG_DIR"])/"mcp-remote-v1/mock_tokens.json"
        save(saved, {"fixture": True})
        (saved.parent/"stale.lock").write_text("temporary")
        cfg = {"command": "unused", "args": ["a", "한글"], "read_tools":["good"]}
        item = {"name": "good", "inputSchema": {"type": "object"}}
        originals = {}
        for c, name in manage.CLIENTS.items():
            f = self.home/name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"\xef\xbb\xbf" + (b'# keep\r\n[x]\r\nuntouched = 1\r\n' if c=="codex" else
                          b'{ "keep" : 1.0000, "mcpServers":{"direct":{"command":"keep"}}}\r\n'))
            manage.set_connected(c, True)
            if c == "codex":
                reg = manage.sources(c)[3][manage.GATE]
                change = manage.registration_change(c, manage.sources(c), dict(reg, env_vars=["FIXTURE"]))
                manage.commit([change])
            originals[c] = f.read_bytes()
            path = manage.profile(c)
            save(path, {"mcpServers": {"mock": cfg, "demo": login}})
            s = Server(path, "mock", cfg)
            save(s.path, {"good": item})
            s.record("indexed")
            operations.discovery(path, "mock", False)
            key = recommendations.identity(s, item)
            operations.record(path, "mock", {"content":[]}, time.monotonic(), (key,1,0))
            save(recommendations.cost_path(path), {key.hex():57, "invalid":27})
        report = json.loads(self.run_panel("--migrate", "--dry-run"))
        self.assertEqual(report, {"dryRun": True, "profiles": 4, "registrations": 4, "loginScopes": 1})
        self.assertFalse((self.app/"data").exists())
        self.assertEqual(json.loads(self.run_panel("--migrate"))["catalogs"], 4)
        self.run_panel("--migrate", ok=False)
        self.assertTrue(saved.exists())
        self.assertEqual((self.app/"data/auth/demo/mcp-remote-v1/mock_tokens.json").read_bytes(), saved.read_bytes())
        self.assertFalse((self.app/"data/auth/demo/mcp-remote-v1/stale.lock").exists())
        self.assertEqual(manage.sources("codex")[3][manage.GATE]["env_vars"], ["FIXTURE"])
        self.assertIn(b'"keep" : 1.0000', (self.home/manage.CLIENTS["pi"]).read_bytes())
        for c in manage.CLIENTS:
            entry = manage.sources(c)[3][manage.GATE]
            path = self.app/f"data/profiles/{c}.json"
            self.assertEqual(Path(entry["args"][1]), path)
            self.assertNotIn(str(self.home), str(json.loads(path.read_bytes())))
            self.assertTrue(manage.profile(c).is_file())
            db = self.app/"data/usage"/(hashlib.sha256(path.name.encode()).hexdigest()+".sqlite3")
            self.assertTrue(db.is_file())
            with contextlib.closing(sqlite3.connect(db)) as conn:
                key, calls, searches = conn.execute("select key,calls,discovered from read_activity").fetchone()
                self.assertEqual((calls, searches), (1, 1))
                self.assertEqual(json.loads(db.with_suffix(".o200k.json").read_bytes()), {key.hex():57})
        self.assertEqual(json.loads(self.run_panel("--restore-registrations"))["restored"], 4)
        for c in manage.CLIENTS:
            self.assertEqual((self.home/manage.CLIENTS[c]).read_bytes(), originals[c])

    def test_resume_after_partial_registration(self):
        originals = {}
        for c in ("pi", "claude"):
            manage.set_connected(c, True)
            path = self.home/manage.CLIENTS[c]
            doc = json.loads(path.read_bytes())
            doc["mcpServers"][manage.GATE]["env"] = {"EXAMPLE":"private-fixture-value"}
            save(path, doc)
            originals[c] = path.read_bytes()
        self.run_panel("--migrate")
        journal = (self.app/"data/migration.json").read_bytes()
        self.assertNotIn(b"private-fixture-value", journal)
        pi = self.home/manage.CLIENTS["pi"]
        migrated = pi.read_bytes()
        pi.write_bytes(originals["pi"])
        self.assertEqual(json.loads(self.run_panel("--resume-migration", "--dry-run"))["resumed"], 1)
        self.assertEqual(pi.read_bytes(), originals["pi"])
        profile = self.app/"data/profiles/pi.json"
        before = profile.read_bytes()
        profile.write_bytes(before+b" ")
        self.run_panel("--resume-migration", ok=False)
        self.assertEqual(pi.read_bytes(), originals["pi"])
        profile.write_bytes(before)
        self.assertEqual(json.loads(self.run_panel("--resume-migration"))["resumed"], 1)
        self.assertEqual(pi.read_bytes(), migrated)
        self.assertEqual(json.loads(self.run_panel("--resume-migration"))["resumed"], 0)
        edited = json.loads(pi.read_bytes())
        edited["mcpServers"][manage.GATE]["timeout"] = 100
        save(pi, edited)
        other = self.home/manage.CLIENTS["claude"]
        current = other.read_bytes()
        self.run_panel("--restore-registrations", ok=False)
        self.assertEqual(other.read_bytes(), current)

    def test_moved_installation(self):
        with patch.object(manage, "DATA", self.app/"data"):
            manage.set_connected("pi", True)
        moved = self.base/"옮긴 위치"
        self.assertEqual(self.app.parent, self.base)
        self.assertEqual(moved.parent, self.base)
        self.app.rename(moved)
        self.panel = moved/self.panel.name
        self.assertEqual(json.loads(self.run_panel("--relink", "--dry-run"))["relinked"], 1)
        self.assertEqual(json.loads(self.run_panel("--relink"))["relinked"], 1)
        reg = manage.sources("pi")[3][manage.GATE]
        self.assertEqual(Path(reg["command"]), moved/GATEWAY.name)
        self.assertEqual(Path(reg["args"][1]), moved/"data/profiles/pi.json")

    def test_reject_conflicting_registration(self):
        manage.set_connected("pi", True)
        native = self.home/manage.CLIENTS["pi"]
        raw = json.loads(native.read_bytes())
        raw["mcpServers"][manage.GATE]["command"] = "other.exe"
        save(native, raw)
        before = native.read_bytes()
        self.run_panel("--migrate", ok=False)
        self.assertEqual(native.read_bytes(), before)
        self.assertFalse((self.app/"data").exists())


class NativePanel(Installation, unittest.TestCase):
    """Run the shared API contracts over HTTP against a separate Windows process."""
    request = test_web_panel.WebPanel.request
    state = test_web_panel.WebPanel.state
    config = test_web_panel.WebPanel.config
    test_local_origin_and_request_validation = test_web_panel.WebPanel.test_local_origin_and_request_validation
    test_registration_and_other_clients = test_web_panel.WebPanel.test_registration_and_other_clients
    test_validation_fields = test_web_panel.WebPanel.test_validation_fields
    test_editable_config_batch_patch_and_replace = test_web_panel.WebPanel.test_editable_config_batch_patch_and_replace
    test_batch_preserves_activation_and_rejects_stale_edits = test_web_panel.WebPanel.test_batch_preserves_activation_and_rejects_stale_edits
    test_refresh_skips_disabled_copies = test_web_panel.WebPanel.test_refresh_skips_disabled_copies
    test_assignment_replaces_membership_and_rejects_stale_edits = test_web_panel.WebPanel.test_assignment_replaces_membership_and_rejects_stale_edits
    test_concurrent_add_and_delete_scope = test_web_panel.WebPanel.test_concurrent_add_and_delete_scope
    test_import_formats_atomic_commit_and_refresh = test_web_panel.WebPanel.test_import_formats_atomic_commit_and_refresh
    test_language_in_place_and_invalid_preference = test_web_panel.WebPanel.test_language_in_place_and_invalid_preference
    test_oauth_update_preserves_transport_and_shared_history = test_web_panel.WebPanel.test_oauth_update_preserves_transport_and_shared_history

    def setUp(self):
        self.python = sys.executable
        super().setUp()
        self.make_adapter()
        self.enterContext(patch.object(manage, "DATA", self.app/"data"))
        self.enterContext(patch.object(i18n, "PREFERENCE", self.app/"data/language.txt"))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.args = ["--port", str(self.port), "--no-browser"]
        if self._testMethodName != "test_tray_shutdown":
            self.args.append("--no-tray")
        self.proc = subprocess.Popen([self.panel, *self.args], cwd=self.base, env=self.env,
                                     stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
        self.worker = threading.Thread(target=self.proc.wait, daemon=True)
        self.worker.start()
        self.addCleanup(self.stop)
        for _ in range(200):
            if self.proc.poll() is not None:
                self.fail(self.proc.stderr.read())
            try:
                self.assertEqual(self.request("GET", "/api/health")["runtime"], "rust")
                return
            except ConnectionError:
                time.sleep(.02)
        self.fail("Panel did not start")

    def stop(self):
        try:
            if self.proc.poll() is None:
                self.request("POST", "/api/system/shutdown")
            self.assertEqual(self.proc.wait(timeout=5), 0, self.proc.stderr.read())
            self.assertFalse((self.home/".agents").exists(), "Unexpected user profile data")
        finally:
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait()
            self.proc.stderr.close()
            self.worker.join(1)

    def connect(self, *clients):
        for c in clients:
            self.request("POST", f"/api/agents/{c}/connect", {})

    def fixture(self):
        return dict(command=self.python, args=["-I", "-B", "-u", str(ROOT/"tests/fixture.py"),
                                                str(self.home/"counter"), "--compact"], read_tools=["read"])

    def test_embedded_assets_and_single_instance(self):
        for path in ("index.html", "app.js", "styles.css", "i18n.js"):
            self.assertEqual(self.request("GET", "/"+path), (ROOT/"web"/path).read_bytes())
        self.assertEqual(self.request("GET", "/favicon.ico"), (ROOT/"panel.ico").read_bytes())
        self.request("GET", "/%2e%2e/panel.pyw", status=400)
        self.request("GET", "/..%5cmanage.py", status=400)
        self.request("GET", "/data/language.txt", status=404)
        self.run_panel(*self.args)
        self.assertEqual(len(self.state()["clients"]), 4)

    def test_tray_shutdown(self):
        self.request("POST", "/api/system/shutdown")
        self.assertEqual(self.proc.wait(4), 0)

    def test_busy_port_does_not_open_another_installation(self):
        instance = self.request("GET", "/api/health")["instance"]
        self.assertRegex(instance, r"^[a-f0-9]{64}$")
        second = self.base/"다른 설치"
        second.mkdir()
        other = second/self.panel.name
        shutil.copyfile(self.panel, other)
        with patch.object(self, "panel", other):
            self.run_panel(*self.args, ok=False)
        self.assertFalse((second/"data").exists())
        self.assertEqual(self.request("GET", "/api/health")["instance"], instance)
        self.run_panel(*self.args)

    def test_direct_read_only_and_broken_config_isolated(self):
        self.connect("pi")
        self.request("POST", "/api/servers", dict(name="demo", kind="stdio", clients=["pi"], config=self.fixture()))
        path = self.home/manage.CLIENTS["claude"]
        save(path, {"mcpServers": {"demo": {"type": "sse", "url": "http://localhost:4321/sse",
                                            "headers": {"secret": "private"}}}})
        self.connect("claude")
        before = path.read_bytes()
        self.request("POST", "/api/servers/demo/assign", {"source":"pi","clients":["pi","claude"]}, status=400)
        bad = self.home/manage.CLIENTS["codex"]
        bad.parent.mkdir()
        bad.write_text("[bad")
        state = self.state()
        self.assertTrue(next(c["error"] for c in state["clients"] if c["id"] == "codex"))
        row, = state["servers"]
        self.assertTrue(row["entries"]["claude"]["direct"])
        self.assertIsNone(row["entries"]["claude"]["config"])
        self.assertNotIn("private", json.dumps(row))
        self.request("DELETE", "/api/servers/demo", status=400)
        self.request("DELETE", "/api/servers/demo?client=pi")
        self.assertEqual(path.read_bytes(), before)

    def test_refresh_history_and_retirement(self):
        self.connect("pi", "claude")
        body = dict(name="demo", kind="stdio", clients=["pi", "claude"], config=self.fixture(), refresh=True)
        result = self.request("POST", "/api/servers", body)
        for client in body["clients"]:
            row = result["refreshResults"][client]
            self.assertEqual(row, dict(ok=True, toolCount=3, tools=["read", "read_electronics", "write"], error=None))
        entry = self.state()["servers"][0]["entries"]["pi"]
        self.assertTrue(entry["toolsIndexed"])
        self.assertTrue(entry["refreshedAt"])
        history = self.request("GET", "/api/servers/demo/history?client=pi")
        self.assertEqual(history["events"][0]["kind"], "indexed")
        self.assertIsNone(history["oauth"])
        body["config"]["enabled_tools"] = ["read"]
        updated = self.request("PUT", "/api/servers/demo", body)
        self.assertEqual(updated["refreshResults"]["claude"]["tools"], ["read"])
        cache = self.app/"data/cache"
        self.assertEqual(len(list(cache.rglob("*.json"))), 2)
        self.request("DELETE", "/api/servers/demo")
        self.assertFalse(list(cache.rglob("*.json")))
        self.assertFalse(list(cache.rglob("*.history")))

    def test_failed_oauth_does_not_retire_login_or_leave_new_directory(self):
        self.connect("pi")
        self.request("POST","/api/servers/oauth",dict(name="demo",clients=["pi"],url="https://example.org/mcp"))
        path = self.app/"data/auth/demo/mcp-remote-v1/fixture_tokens.json"
        save(path, {"fixture":True})
        cfg = self.config()
        self.request("POST","/api/servers/demo/oauth",dict(client="pi", action="reconnect"),status=400)
        self.assertEqual(self.config(),cfg)
        self.assertTrue(path.exists())
        self.assertEqual([p.name for p in (self.app/"data/auth").iterdir()], ["demo"])

    def test_usage_and_recommendation_apply_undo(self):
        self.connect("pi")
        self.request("POST","/api/servers",dict(name="demo",clients=["pi"],kind="stdio",
                                                  config=self.fixture(),refresh=True))
        route = "/api/recommendations?days=30&client=pi"
        first, = self.request("GET",route)["rows"]
        profile = self.app/"data/profiles/pi.json"
        class Counter:
            def encode(self, value, **kwargs):
                return value.encode()
        trace = self.home/"counter"
        before = trace.read_bytes()
        report = measure.measure(profile,Counter(),"read",save_pin_costs=True,gateway=self.gateway)
        self.assertEqual((report["indexed_servers"],report["tools"]),(1,3))
        self.assertTrue(report["description"])
        self.assertEqual(trace.read_bytes(),before)
        self.assertEqual(self.request("GET",route)["rows"][0]["tokens"],first["size"])
        self.assertFalse((profile.parent/".panel-cache").exists())
        with subprocess.Popen([self.gateway,"--profile",profile], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              env=self.env, cwd=self.base, creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            rows = Queue()
            def read_replies():
                for line in proc.stdout:
                    rows.put(json.loads(line))
            threading.Thread(target=read_replies,daemon=True).start()
            for i in range(6):
                params = {"name":"describe_tool" if i%2==0 else "call_tool",
                          "arguments":{"name":"read","server":"demo"}}
                proc.stdin.write(json.dumps(dict(id=i,method="tools/call",jsonrpc="2.0",params=params)).encode()+b"\n")
                proc.stdin.flush()
                self.assertFalse(rows.get(timeout=5)["result"]["isError"])
            proc.stdin.close()
            self.assertEqual(proc.wait(4),0)
        usage = self.request("GET","/api/usage?days=7&client=pi")
        self.assertEqual(usage["totals"], dict(calls=3,success=3,errors=0,uncertain=0))
        db, = (self.app/"data/usage").glob("*.sqlite3")
        with contextlib.closing(sqlite3.connect(db)) as conn, conn:
            key,calls,seen = conn.execute("select key,calls,discovered from read_activity").fetchone()
            self.assertEqual((key.hex(),calls,seen),(first["key"],3,3))
            conn.execute("insert into read_activity values (?,?,3,3,0)",
                         ((date.today()-timedelta(days=1)).isoformat(), key))
        self.assertEqual(self.request("GET",route)["suggestedCount"],1)
        body = {k:first[k] for k in ("key","server","tool","client")}
        apply = "/api/recommendations/apply"
        self.request("POST",apply,body | {"key":"stale"},status=400)
        self.assertTrue(self.request("POST",apply,body)["pinned"])
        self.assertEqual(self.config()["pinned_tools"],["read"])
        self.assertFalse(self.request("POST",apply,body)["pinned"])
        self.assertNotIn("pinned_tools",self.config())
        db.write_bytes(b"not a sqlite database")
        self.assertEqual(self.request("GET","/api/usage?client=pi")["unavailable"],["pi"])

    def test_port_mapping_and_connection_file(self):
        self.connect("pi")
        spec = self.home/"port.json"
        save(spec, {"port":self.port, "token":"private"})
        self.request("POST", "/api/servers", dict(name="demo", kind="stdio", clients=["pi"], config=self.fixture()))
        cfg = dict(connection_file=dict(path=str(spec), port="/port", token="/token"))
        self.request("POST", "/api/servers", dict(name="dynamic", kind="json", clients=["pi"], config=cfg))
        path = "/api/ports/mapping"
        result = self.request("PUT", path, dict(name="demo", value=str(self.port)))["ports"]
        self.assertEqual([v["state"] for v in result["items"]], ["open", "open"])
        self.assertNotIn("private", json.dumps(result))
        save(spec, {"port":5678})
        self.assertEqual(self.request("POST", "/api/ports/refresh")["ports"]["items"][1]["port"], 5678)
        self.request("PUT", path, dict(name="demo", value=""))
        self.assertEqual(self.state()["ports"]["stdioMappings"], {})
        self.request("PUT", path, dict(name="demo", value="99999"), status=400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
