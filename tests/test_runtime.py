import io
import json
from pathlib import Path
from queue import Queue
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from gateway import Gateway, save
from scheduler import Scheduler


class Runtime(unittest.TestCase):
    launcher = [sys.executable, "-I", "-B", "-u", "gateway.py"]
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "profile.json"
        self.servers = {n: {"command": sys.executable, "args": [
            "-I", "-B", "-u", str(Path(__file__).with_name("fixture.py").resolve()), str(self.folder/n)
        ]} for n in ("one", "two-server")}
        self.store()

    def store(self):
        save(self.path, {"mcpServers": self.servers})

    def start(self, *options, creationflags=0):
        self.proc = subprocess.Popen([*self.launcher, "--profile", self.path, *options], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, creationflags=creationflags)
        self.replies = Queue()
        def reader():
            for line in self.proc.stdout:
                self.replies.put(json.loads(line))
        threading.Thread(target=reader, daemon=True).start()
        self.addCleanup(self.stop)

    def stop(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            self.fail("Gateway failed to close")
        self.proc.stdout.close()

    def send(self, method, params, ident=None):
        obj = dict(jsonrpc="2.0", method=method, params=params)
        if ident is not None:
            obj["id"] = ident
        self.proc.stdin.write(json.dumps(obj).encode()+b"\n")
        self.proc.stdin.flush()

    def call(self, ident, action, server="one"):
        self.send("tools/call", {"name": "call_tool", "arguments": {
            "server": server, "name": "read", "arguments": {"action": action}}}, ident)

    def blocked(self):
        counter = self.folder/"one"
        for _ in range(150):
            if counter.exists() and "wait" in counter.read_text():
                return
            time.sleep(.02)
        self.fail("Fixture did not start")

    def test_fifo_independent_servers_and_cancellation(self):
        self.start()
        self.call(1, "wait")
        self.blocked()
        self.call(2, "queued")
        self.call(3, "other", "two-server")
        self.assertEqual(self.replies.get(timeout=3)["id"], 3)
        self.send("notifications/cancelled", {"requestId": 2})
        self.send("notifications/cancelled", {"requestId": 1})
        self.call(4, "after")
        r = self.replies.get(timeout=4)
        self.assertEqual(r["id"], 4)
        self.assertFalse(r["result"]["isError"])
        self.assertEqual((self.folder/"one").read_text().splitlines(), ["start","wait","start","after"])

    def check_shutdown(self, sig=None):
        for cfg in self.servers.values():
            cfg["args"].append("--record-eof")
        self.store()
        self.start(creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        self.call(1, "idle")
        self.assertEqual(self.replies.get(timeout=5)["id"], 1)
        self.call(2, "pending", "two-server")
        for _ in range(250):
            log = self.folder/"two-server"
            if log.exists() and "pending" in log.read_text():
                break
            time.sleep(.02)
        else:
            self.fail("Second server did not start")
        if sig is None:
            self.proc.stdin.close()
        else:
            self.proc.send_signal(sig)  # Keep stdin open to exercise an idle pipe read.
        self.assertEqual(self.proc.wait(timeout=4), 0)
        for name in self.servers:
            self.assertEqual((self.folder/name).read_text().splitlines()[-1], "eof")

    def test_eof_closes_idle_and_pending_servers(self):
        self.check_shutdown()

    def test_signal_closes_idle_and_pending_servers(self):
        if sys.platform == "win32":
            import ctypes
            if not ctypes.windll.kernel32.GetConsoleCP():
                self.skipTest("CTRL_BREAK_EVENT needs a shared Windows console")
            self.check_shutdown(signal.CTRL_BREAK_EVENT)
        else:
            self.check_shutdown(signal.SIGTERM)

    def test_indexed_lanes_ignore_arguments_and_respect_cancellation(self):
        g = Gateway(self.path)
        try:
            for s in g.servers.values():
                s.refresh()
        finally:
            g.close()
        self.start("--client", "codex")
        def call(ident, alias, action, target):
            self.send("tools/call", {"name":alias,"arguments":{"action":action, "server":target}}, ident)
        call(1, "one__read", "wait", "two-server")
        self.blocked()
        call(2, "one__write", "queued", "one")
        call(3, "two-server__read", "other", "two-server")
        self.assertEqual(self.replies.get(timeout=3)["id"], 3)
        self.send("notifications/cancelled", {"requestId":2})
        self.send("notifications/cancelled", {"requestId":1})
        call(4, "one__read", "after", "one")
        reply = self.replies.get(timeout=4)
        self.assertEqual(reply["id"], 4)
        self.assertFalse(reply["result"]["isError"])
        self.assertEqual((self.folder/"one").read_text().splitlines(), ["start","start","wait","start","after"])

    def test_queued_request_obeys_changed_permissions(self):
        self.start()
        self.call(1, "wait")
        self.blocked()
        self.call(2, "denied")
        self.servers["one"]["enabled_tools"] = []
        self.store()
        self.send("ping", {}, 3)
        self.assertEqual(self.replies.get(timeout=2)["id"], 3)
        (self.folder/"one.resume").touch()
        self.assertEqual(self.replies.get(timeout=3)["id"], 1)
        self.assertTrue(self.replies.get(timeout=3)["result"]["isError"])
        self.assertNotIn("denied", (self.folder/"one").read_text())

    def test_skill_names_and_policy(self):
        g = Gateway(self.path)
        self.addCleanup(g.close)
        args = {"server": "two-server", "name": "mcp__two_server__read"}
        self.assertFalse(g.invoke("call_tool", args)["isError"])
        reply = g.invoke("search_tools", {"query": args["name"]})
        self.assertEqual(json.loads(reply["content"][0]["text"])["tools"][0]["name"], "read")
        self.assertTrue(g.invoke("call_tool", dict(args,server="one"))["isError"])
        self.servers["two-server"]["disabled_tools"] = ["read"]
        self.store()
        self.assertTrue(g.invoke("call_tool", args)["isError"])

    def test_invalid_inputs(self):
        out = io.BytesIO()
        s = Scheduler(Gateway(self.path).dispatch, out)
        s.accept(b"oops")
        s.accept(b'{"jsonrpc":"2.0","id":2,"method":"missing"}')
        s.close()
        self.assertEqual([json.loads(x)["error"]["code"] for x in out.getvalue().splitlines()], [-32700,-32601])
