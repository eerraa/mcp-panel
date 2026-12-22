from i18n import tr
import json
from pathlib import Path
import runpy
import sys
import socket
import tempfile
import unittest
from unittest.mock import patch

import local_ports as ports


panel = runpy.run_path(str(Path(__file__).resolve().parents[1] / "panel.pyw"))
normalize = panel["normalize"]


class LocalPorts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        ctx = patch.object(ports, "SETTINGS", self.folder/"settings.json")
        ctx.start()
        self.addCleanup(ctx.stop)

    def test_no_registration_means_no_footer(self):
        self.assertEqual(ports.load_settings(), {})
        self.assertEqual(ports.targets({}, {"leftover": 4000}), {})
        with patch.object(ports, "listeners") as listeners:
            self.assertEqual(ports.summary(ports.lookup({})), "")
            listeners.assert_not_called()

    def test_loopback_only(self):
        for url in (None, "file:///path", "http://[", "https://example.org/mcp",
                    "http://localhost.example.org", "http://127.0.0.1:0", "http://localhost:70000"):
            self.assertIsNone(ports.endpoint(url))
        self.assertEqual(ports.endpoint("https://LOCALHOST./mcp"), ("localhost",443))
        self.assertEqual(ports.endpoint("http://127.0.0.3/mcp"), ("127.0.0.3",80))
        self.assertEqual(ports.endpoint("http://[::1]:4567/path?hidden"), ("::1",4567))

    def test_groups_enabled_registrations(self):
        rows = {"custom":{"entries":{
            "A":normalize({"httpUrl":"http://localhost:1234/mcp"}),
            "B":normalize({"serverUrl":"http://localhost:1234/sse","type":"sse"}),
            "C":normalize({"url":"https://localhost:4321"}),
            "D":normalize({"url":"http://localhost:5678", "enabled":False})}},
            "ignored":{"entries":{"A":None, "B":normalize({"command":"file"}),
                                  "C":normalize({"url":"http://localhost", "disabled":True})}}}
        groups=ports.targets(rows,{})
        self.assertEqual(groups,{("custom","localhost",1234):("A","B"),
                                 ("custom","localhost",4321):("C",)})
        with patch.object(ports,"listeners",return_value={("::1",1234)}) as check:
            state=ports.lookup(groups)
            check.assert_called_once_with({1234,4321})
            self.assertIn(tr("Open")+" 1",ports.summary(state))
            self.assertIn(tr("Closed")+" 1",ports.summary(state))

    def test_port_mapping_tracks_current_json_and_can_be_removed(self):
        file=self.folder/"port.json"
        rows={"helper":{"entries":{"A":normalize({"command":"file"}),
                                   "B":normalize({"command":"file","disabled":True}),
                                   "C":normalize({"url":"https://example.org"})}}}
        ports.set_source("helper",str(file))
        groups=ports.targets(rows,ports.load_settings())
        self.assertEqual(list(groups.values()),[("A",)])
        self.assertIn(tr("Unknown"),ports.summary(ports.lookup(groups)))
        with patch.object(ports,"listeners",return_value={("0.0.0.0",4567)}):
            file.write_text('{"port":4567,"other":"sensitive"}')
            summary=ports.summary(ports.lookup(groups))
            self.assertIn("helper  "+tr("Open"),summary)
            self.assertNotIn("sensitive",summary)
            file.write_text('{"port":4568}')
            self.assertIn(tr("Closed"),ports.summary(ports.lookup(groups)))
        ports.set_source("helper","1234")
        self.assertEqual(ports.load_settings(),{"helper":1234})
        ports.set_source("helper","")
        self.assertEqual(ports.targets(rows,ports.load_settings()),{})

    def test_reject_invalid_settings_and_json(self):
        for source in (True, [], {}, 0, 65536, "relative.json", str(self.folder/"foo.txt"),
                       r"\\server\share\file.json"):
            ports.SETTINGS.write_text(json.dumps({"bad":source}))
            with self.assertRaises(ValueError):
                ports.load_settings()
        file=self.folder/"port.json"
        for data in ("{", "{}", '{"port":true}', '{"port":70000}', '{"port":99}'+" "*65536):
            file.write_text(data)
            self.assertIsNone(ports.resolve_port(str(file)))

    def test_listener_address_family_and_missing_permission(self):
        keys=[("a","::1",1234),("b","127.0.0.1",1234),("c","127.0.0.1",5678)]
        with patch.object(ports,"listeners",return_value={("::",1234),("10.0.0.1",5678)}):
            status=ports.lookup(keys)
            self.assertEqual(list(status.values()),[(1234,True),(1234,False),(5678,False)])
            self.assertIn(tr("{0} local ports   ").format(3).strip(),ports.summary(status))
        with patch.object(ports,"listeners",side_effect=PermissionError()):
            self.assertTrue(all(s is None for p,s in ports.lookup(keys).values()))

    @unittest.skipUnless(sys.platform=="win32","Windows panel")
    def test_native_listener_status(self):
        for family,host in ((socket.AF_INET,"127.0.0.1"),(socket.AF_INET6,"::1")):
            with socket.socket(family) as listener:
                listener.bind((host,0))
                port = listener.getsockname()[1]
                self.assertNotIn((host,port),ports.listeners({port}))
                listener.listen()
                self.assertEqual(ports.listeners({port}) & {(host,port)}, {(host,port)})

    def test_port_editor_round_trip(self):
        from http.client import HTTPConnection
        import threading
        import manage
        import web_server

        self.enterContext(patch.object(manage, "HOME", self.folder))
        self.enterContext(patch.object(manage, "DATA", self.folder / "data"))
        manage.set_connected("pi", True)
        manage.edit_profiles("sample", ["pi"], {"command": "test"})
        server = self.enterContext(web_server.create_server(0))
        worker = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)
        for value in ("3456", ""):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                conn.request("PUT", "/api/ports/mapping",
                             json.dumps({"name": "sample", "value": value}).encode(),
                             {"Content-Type": "application/json"})
                resp = conn.getresponse()
                data = json.loads(resp.read())
                self.assertEqual(resp.status, 200, data)
                self.assertTrue(data["ok"])
                self.assertEqual(bool(data["ports"]["items"]), bool(value))
            finally:
                conn.close()
        self.assertEqual(ports.load_settings(), {})

    def test_path_explanation_hides_values(self):
        items=[normalize({"command":"app","env":{"DATA_DIR":path}})
               for path in (r"C:\work\first",r"C:\work\second")]
        explanation=panel["difference_notes"](items)
        self.assertIn(tr("Paths set in environment variables differ by agent."),explanation)
        self.assertNotIn("work",explanation)
        items=[normalize({"command":"app"}),normalize({"command":"app","enabled_tools":["a"],"tool_timeout_sec":200})]
        self.assertIn(tr("Call timeout")+" · "+tr("Allowlist"),panel["difference_notes"](items))

    def test_show_only_differing_keys_and_policy_summary(self):
        a=normalize({"command":"run","env":{"APP_HOME":"private1","SAME":"same"}})
        b=normalize({"command":"run","env":{"APP_HOME":"private2","SAME":"same"},
                     "enabled_tools":["a","b"],"tool_timeout_sec":300})
        a["index"]="cached"
        panel["difference_notes"]([a,b])
        self.assertIn(tr("Variable differs  ·  ")+"APP_HOME",a["notes"])
        self.assertIn(tr("{0} timeout  ·  default {1}s").format(tr("Call"),120),a["notes"])
        self.assertIn(tr("{0} timeout  ·  {1}s").format(tr("Call"),300),b["notes"])
        self.assertIn(tr("Allowlist")+"  ·  "+tr("{0} set").format(2),b["notes"])
        for secret in ("private","SAME"):
            self.assertNotIn(secret,str(a["notes"]+b["notes"]))
        self.assertEqual(normalize({"enabled_tools":["b","a"]})["compare"],
                         normalize({"enabled_tools":["a","b"]})["compare"])
        self.assertIsNone(normalize({"url":"http://localhost:bad"})["endpoint"])
