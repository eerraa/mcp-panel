import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import discovery
from gateway import Gateway, save, Failure
import operations
import result_view


def data(result):
    return json.loads(result["content"][0]["text"])


def reply(value):
    return {"content":[{"type":"text","text":value}]}


class Optimization(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder/"test.json"
        self.count = self.folder/"trace"
        self.cfg = {"command":sys.executable,"args":["-I","-B","-u",
                    str(Path(__file__).with_name("fixture.py").resolve()),str(self.count)],"read_tools":["read"]}
        self.write()
        self.g = Gateway(self.path)
        self.addCleanup(self.g.close)

    def write(self):
        save(self.path,{"mcpServers":{"test":self.cfg}})

    def call(self,action=None,name="read",**kw):
        if action is not None:
            kw["arguments"] = {"action":action}
        return self.g.invoke("call_tool",dict(server="test",name=name,**kw))

    def test_field_selection_and_legacy_passthrough(self):
        text = json.dumps({"a/b":[{"~id":"ok"}],"other":"private"*150})
        result = self.call(text,select=["/a~1b/0/~0id"])
        self.assertEqual(data(result),{"selected":{"/a~1b/0/~0id":"ok"}})
        self.assertEqual(data(self.call(text)),json.loads(text))
        row = operations.summary(self.path)["test"]
        self.assertEqual(row["views"],1)
        self.assertGreater(row["saved"],500)
        self.assertNotIn(b"private",operations.database(self.path).read_bytes())
        self.assertEqual(data(self.call(text,select=["/missing"])),json.loads(text))
        self.assertEqual(self.count.read_text().count("private"),450)

    def test_results_that_must_not_be_shortened(self):
        for value in ({"warnings":["important"],"foo":"x"},{"nested":{"unit":"mm"}}):
            self.assertEqual(data(self.call(json.dumps(value),select=["/foo"])),value)
        self.assertTrue(self.call("error",page_size=256)["isError"])
        self.assertEqual(self.call("image",page_size=256)["content"][0]["type"],"image")
        self.assertIsNone(result_view.extract(dict(reply('{"x":1}'),structuredContent={"x":2})))
        self.assertIsNone(result_view.extract(dict(reply("plain"),_meta={"notice":"private"})))

    def test_invalid_views_never_dispatch(self):
        for kw in (dict(page_size=True),dict(page_size=1),dict(select=["bad"]),
                   dict(select=["/bad~2"]),dict(select=[]),dict(find=""),dict(cursor="invalid"),
                   dict(then_docs=True),dict(then_docs="true"),dict(name="write",page_size=256)):
            self.assertTrue(self.call(**kw)["isError"])
        self.assertNotIn("normal",self.count.read_text() if self.count.exists() else "")

    def test_pages_no_replay_and_scoping(self):
        text = "x"*520
        first = data(self.call(text,page_size=256))
        cursor = first["cursor"]
        other = Gateway(self.path)
        self.addCleanup(other.close)
        self.assertTrue(other.invoke("call_tool",dict(server="test",name="read",cursor=cursor))["isError"])
        self.assertTrue(self.call(name="write",cursor=cursor)["isError"])
        self.assertTrue(self.call("never",cursor=cursor)["isError"])
        second = data(self.call(cursor=cursor))
        last = data(self.call(cursor=second["cursor"]))
        self.assertEqual(first["text"]+second["text"]+last["text"],text)
        self.assertFalse(last["more"])
        self.assertEqual(operations.summary(self.path)["test"]["views"],3)
        self.cfg["disabled_tools"] = ["read"]
        self.write()
        self.assertTrue(self.call(cursor=cursor)["isError"])
        self.assertEqual(self.g.pages.used,0)
        self.assertEqual(self.count.read_text().splitlines(),["start",text])

    def test_find_and_expiry(self):
        self.g.pages = result_view.Pages(ttl=.15)
        text = "a"*510+"\nNeedle\nEnd"
        first = data(self.call(text,page_size=256))
        self.assertEqual(data(self.call(cursor=first["cursor"],find="needle"))["lines"],["Needle"])
        time.sleep(.22)
        self.assertTrue(self.call(cursor=first["cursor"])["isError"])
        self.assertNotIn("normal",self.count.read_text())

    def test_capacity_eviction_and_unicode(self):
        pages = result_view.Pages(capacity=1100)
        self.addCleanup(pages.clear)
        first = pages.render("scope","한"*300,False,{"page_size":256})
        second = pages.render("scope","글"*300,False,{"page_size":256})
        with self.assertRaises(Failure):
            pages.read("scope",{"cursor":first["cursor"]})
        self.assertEqual(pages.read("scope",{"cursor":second["cursor"]})["text"],"글"*44)
        self.assertLessEqual(pages.used,1100)

    def test_reviewed_flow_requires_exact_match(self):
        save(self.path,{"mcpServers":{"context7":self.cfg}})
        self.g.reload()
        s = self.g.servers["context7"]
        req = dict(server="context7",name="resolve-library-id",arguments={"libraryName":"Demo","query":"docs"},then_docs=True)
        one = reply("Available Libraries:\n- Title: Demo\n- Context7-compatible library ID: /test/demo")
        many = reply(one["content"][0]["text"]+"\n- Title: Demo\n- Context7-compatible library ID: /other/demo")
        self.assertIsNone(discovery.unique_library(many,"Demo"))
        self.assertIsNone(discovery.unique_library(one,"Other"))
        with patch.object(s,"get",return_value={}),patch("discovery.reviewed",return_value=True),patch.object(s,"execute") as call:
            call.side_effect = [many,one,reply("docs")]
            self.assertEqual(self.g.invoke("call_tool",req),many)
            self.assertEqual(call.call_count,1)
            self.assertEqual(self.g.invoke("call_tool",req)["content"][-1]["text"],"docs")
            self.assertEqual(call.call_args.args,("query-docs",{"libraryId":"/test/demo","query":"docs"}))
        self.cfg["disabled_tools"] = ["query-docs"]
        save(self.path,{"mcpServers":{"context7":self.cfg}})
        self.assertTrue(self.g.invoke("call_tool",req)["isError"])
        self.assertFalse(self.count.exists())

    def test_hints_require_matching_schema(self):
        tool={"name":"fusion_mcp_read","description":"new constraints","inputSchema":{
            "type":"object","properties":{"kind":{"type":"string","enum":["A","B"]}},
            "required":["kind"],"oneOf":[{},{}]}}
        hit = discovery.hint("fusion-local",tool,"open documents")
        self.assertTrue(hit["needsDetail"])
        self.assertNotIn("example",hit)
        for args in ({},{"kind":"C"}):
            with self.assertRaises(Failure):
                discovery.check_args(tool,args)
        discovery.check_args(tool,{"kind":"A"})

    def test_local_search_stable_and_policy_filtered(self):
        s = self.g.servers["test"]
        t = {"name":"api_version","description":"Version","inputSchema":{"type":"object","properties":{}}}
        save(s.path,{"api_version":t})
        tools = self.g.dispatch("tools/list",{})
        self.assertEqual([t["name"] for t in tools["tools"]],["search_tools","describe_tool","call_tool"])
        self.assertEqual(data(self.g.search(query="버전"))["tools"][0]["name"],"api_version")
        self.assertEqual(tools,self.g.dispatch("tools/list",{}))
        self.assertFalse(self.count.exists())
        self.cfg["disabled_tools"] = ["api_version"]
        self.write()
        self.assertEqual(data(self.g.search(query="버전"))["total"],0)

    def test_pins_are_explicit_and_never_skip_policy(self):
        self.cfg.update(pinned_tools=["read","write"],confirm_tools=["read"])
        self.write()
        self.g.reload()
        self.g.servers["test"].refresh()
        self.assertEqual(len(self.g.dispatch("tools/list",{})["tools"]),3)
        g = Gateway(self.path)
        self.addCleanup(g.close)
        self.assertEqual([t["name"] for t in g.dispatch("tools/list",{})["tools"]][3:],["test__read"])
        with patch("approval.ask",return_value=False):
            self.assertTrue(g.invoke("test__read",{"action":"must-not-send"})["isError"])
        with patch("approval.ask",return_value=True):
            self.assertFalse(g.invoke("test__read",{"action":"once"})["isError"])
        self.cfg["disabled_tools"]=["read"]
        self.write()
        self.assertTrue(g.invoke("test__read",{"action":"must-not-send"})["isError"])
        self.assertFalse("must-not-send" in self.count.read_text())
        self.assertEqual(self.count.read_text().count("once"),1)

    def test_suggestions_are_read_only(self):
        result = self.call("never",name="reed")
        self.assertTrue(result["isError"])
        self.assertIn("Candidates",result["content"][0]["text"])
        self.assertNotIn("never",self.count.read_text())

    def test_discovery_accounting_does_not_save_query(self):
        self.g.search(query="private-search")
        self.assertFalse(operations.database(self.path).exists())
        self.g.dispatch("tools/call",{"name":"search_tools","arguments":{"query":"private-search"}})
        self.assertEqual(operations.summary(self.path)["(전체)"]["searches"],1)
        self.assertNotIn(b"private-search",operations.database(self.path).read_bytes())
        self.g.dispatch("tools/call",{"name":"describe_tool","arguments":{"server":"test","name":"read"}})
        self.assertEqual(operations.summary(self.path)["test"]["details"],1)

    def test_numeric_precision_and_duplicate_keys_remain_intact(self):
        for raw in ('{"x":1.234567890123456789}', '{"x":1,"x":2}'):
            self.assertEqual(self.call(raw,select=["/x"])["content"][0]["text"],raw)
