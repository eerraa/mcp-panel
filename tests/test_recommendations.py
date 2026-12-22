from i18n import tr
from datetime import date,timedelta
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import manage
import operations
import recommendations as rec
from gateway import Failure,Gateway,encode,load_profile,save


class Recommendations(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        ctx=patch.object(manage,"DATA",self.home)
        ctx.start()
        self.addCleanup(ctx.stop)
        self.path=manage.profile("pi")
        self.counter=self.home/"counter"
        self.cfg={"command":sys.executable,"args":["-I","-B","-u",str(Path(__file__).with_name("fixture.py")),
                 str(self.counter),"--compact"],"read_tools":["read"]}
        self.write()
        self.g=Gateway(self.path)
        self.addCleanup(self.g.close)

    def write(self):
        save(self.path,{"mcpServers":{"app":self.cfg}})

    def tool(self,name,/,**args):
        return self.g.dispatch("tools/call",{"name":name,"arguments":args})

    def lookup(self):
        self.tool("search_tools",server="app",query="read")

    def call(self,**fields):
        return self.tool("call_tool",server="app",name="read",**fields)

    def row(self,days=30):
        return rec.candidates(self.g,days)[0]

    def populate(self):
        self.lookup()
        yesterday=date.today()-timedelta(days=1)
        with patch.object(operations,"date",wraps=date) as clock:
            clock.today.return_value=yesterday
            self.call()
            self.lookup()
            self.call()
        for _ in range(3):
            self.lookup()
            self.call()

    def test_legacy_database_and_cold_start(self):
        operations.record(self.path,"app",{"content":[]},time.monotonic())
        self.assertEqual(rec.candidates(self.g),[])
        self.assertFalse(self.counter.exists())
        self.lookup()
        self.assertEqual(self.row().calls,0)
        self.assertEqual(self.row().status,"Too few samples")
        self.assertEqual(operations.summary(self.path)["app"]["calls"],1)

    def test_success_discovery_and_no_raw_activity(self):
        self.lookup()
        self.call(arguments={"action":"private-example"})
        self.call()
        self.tool("describe_tool",server="app",name="mcp__app__read")
        self.call()
        self.call(arguments={"action":"error"})
        self.call(arguments={"action":"drop"})
        self.call(arguments={"action":"view"},page_size=256)
        self.tool("call_tool",server="app",name="write")
        self.assertEqual((self.row().calls,self.row().discovered,self.row().days),(3,2,1))
        self.assertEqual(self.row().status,"Too few samples")
        db=operations.database(self.path)
        self.assertNotIn(b"private-example",db.read_bytes())
        self.assertNotIn(b"mcp__app__read",db.read_bytes())
        con=sqlite3.connect(db)
        try:
            self.assertEqual(con.execute("SELECT typeof(key),length(key) FROM read_activity").fetchall(),[("blob",32)])
        finally:
            con.close()

    def test_expired_unrelated_and_filtered_discovery(self):
        self.lookup()
        self.g.recent.until=0
        self.call()
        self.lookup()
        self.tool("call_tool",server="app",name="write")
        self.call()
        self.lookup()
        self.call(page_size=256)
        self.call()
        self.tool("search_tools",server="app",refresh=True,query="read")
        self.call()
        self.assertEqual((self.row().calls,self.row().discovered),(4,0))

    def test_apply_reload_and_revert(self):
        self.populate()
        row=self.row()
        self.assertEqual(row.status,"Suggested")
        self.assertEqual((row.days,row.discovered,row.calls),(2,5,5))
        initial=self.g.dispatch("tools/list",{})
        save(manage.profile("claude"),{"mcpServers":{"app":self.cfg}})
        with self.assertRaises(Failure):
            manage.apply_recommendation("claude",row,30)
        manage.apply_recommendation("pi",row,30)
        with self.assertRaises(Failure):
            manage.apply_recommendation("pi",row,30)
        self.assertEqual(self.g.dispatch("tools/list",{}),initial)
        g=Gateway(self.path)
        self.addCleanup(g.close)
        self.assertEqual(len(encode(g.dispatch("tools/list",{})))-len(encode(initial)),row.size)
        self.assertFalse(g.dispatch("tools/call",dict(name="app__read",arguments={}))["isError"])
        pinned=rec.candidates(g)[0]
        self.assertTrue(pinned.pinned)
        self.assertEqual((pinned.direct,pinned.calls,pinned.discovered),(1,6,5))
        manage.apply_recommendation("pi",pinned,30)
        self.assertEqual(load_profile(self.path)["app"],self.cfg)
        self.assertTrue(g.dispatch("tools/call",dict(name="app__read",arguments={}))["isError"])

    def test_changed_schema_permissions_and_expired_catalog(self):
        self.populate()
        row=self.row()
        path=self.g.servers["app"].path
        os.utime(path,(time.time()-8*86400,)*2)
        self.g.reload()
        self.assertEqual(self.row().status,"Needs list refresh")
        with self.assertRaises(Failure):
            manage.apply_recommendation("pi",row,30)
        catalog=json.loads(path.read_bytes())
        catalog["read"]["description"]="Changed definition"
        save(path,catalog)
        self.g.reload()
        self.assertEqual(self.row().calls,0)
        with self.assertRaises(Failure):
            manage.apply_recommendation("pi",row,30)
        self.cfg["disabled_tools"]=["read"]
        self.write()
        self.g.reload()
        self.assertEqual(rec.candidates(self.g),[])
        self.assertNotIn("pinned_tools",load_profile(self.path)["app"])

    def test_large_tool_no_search_and_age_window(self):
        self.assertEqual(rec.assess(False,False,1025,50,10,10),"Large declaration")
        self.assertEqual(rec.assess(False,False,500,20,10,2),"Rarely searched")
        self.assertEqual(rec.assess(False,False,500,5,1,4),"Too few samples")
        self.lookup()
        with patch.object(operations,"date",wraps=date) as clock:
            clock.today.return_value=date.today()-timedelta(days=8)
            self.call()
        self.assertEqual(self.row(7).calls,0)
        self.assertEqual(self.row().calls,1)
        with patch.object(operations,"date",wraps=date) as clock:
            clock.today.return_value=date.today()+timedelta(days=23)
            self.call()
        self.assertEqual(self.row().calls,0)

    def test_cost_cache_does_not_start_server_or_cross_profiles(self):
        import measure
        class Counter:
            def encode(self,text,**_):
                return text.encode()
        self.lookup()
        self.g.close()
        before=self.counter.read_bytes()
        measure.measure(self.path,Counter(),"read",save_pin_costs=True)
        row=self.row()
        self.assertEqual(row.tokens,row.size)
        self.assertEqual(self.counter.read_bytes(),before)
        self.assertEqual(rec.costs(manage.profile("claude")),{})
        rec.cost_path(self.path).write_bytes(b"bad-json")
        self.assertIsNone(self.row().tokens)

    def test_telemetry_failure_does_not_change_execution(self):
        self.lookup()
        with patch("recommendations.activity",side_effect=ValueError),patch("operations.sqlite3.connect",side_effect=OSError):
            self.assertFalse(self.call()["isError"])
        self.assertEqual(self.counter.read_text().splitlines(),["start","normal"])

    def test_recommendation_screen_confirmation_and_undo(self):
        from http.client import HTTPConnection
        import threading
        import local_ports
        import web_server

        self.populate()
        self.enterContext(patch.object(manage, "HOME", self.home))
        self.enterContext(patch.object(local_ports, "SETTINGS", self.home / "ports.json"))
        manage.set_connected("pi", True, indexed=False)
        server = self.enterContext(web_server.create_server(0))
        worker = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)

        def call(method, path, body=None):
            headers = {}
            payload = None
            if body is not None:
                payload = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                conn.request(method, path, payload, headers)
                resp = conn.getresponse()
                data = json.loads(resp.read())
                self.assertEqual(resp.status, 200, (method, path, data))
                self.assertTrue(data["ok"])
                return data
            finally:
                conn.close()

        listing = call("GET", "/api/recommendations?client=pi&days=30")
        self.assertEqual(len(listing["rows"]), 1)
        row = listing["rows"][0]
        self.assertEqual((row["server"], row["tool"], row["status"], row["pinned"]),
                         ("app", "read", "Suggested", False))
        res = call("POST", "/api/recommendations/apply",
                   {"client": "pi", "server": "app", "tool": "read", "key": row["key"], "days": 30})
        self.assertTrue(res["pinned"])
        self.assertEqual(load_profile(self.path)["app"]["pinned_tools"], ["read"])
        row = call("GET", "/api/recommendations?client=pi&days=30")["rows"][0]
        self.assertTrue(row["pinned"])
        res = call("POST", "/api/recommendations/apply",
                   {"client": "pi", "server": "app", "tool": "read", "key": row["key"], "days": 30})
        self.assertFalse(res["pinned"])
        self.assertEqual(load_profile(self.path)["app"], self.cfg)
