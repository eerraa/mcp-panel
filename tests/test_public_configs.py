from i18n import tr
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import manage
import transport
from editor import Editor
from gateway import Failure, load_profile, validate_profile


class PublicSettings(unittest.TestCase):
    def test_launchers_and_config_formats(self):
        for root in ("servers","mcpServers","mcp_servers","mcp"):
            good,skip=manage.import_text(json.dumps({root:{
                "files":{"command":"npx","args":["-y","@modelcontextprotocol/server-filesystem","C:/My Folder"]},
                "clock":{"command":"uvx","args":["mcp-server-time"]},
                "container":{"command":"docker","args":["run","-i","--rm","mcp/fetch"]},
                "browser":{"type":"local","command":["npx","@playwright/mcp@latest"]},
                "example":{"type":"remote","url":"https://example.org/mcp"}}}))
            self.assertEqual((len(good),skip),(5,0))
            self.assertTrue(all(not c["enabled"] for c in good.values()))
            self.assertEqual(good["browser"]["args"],["@playwright/mcp@latest"])
            self.assertEqual(good["files"]["args"][-1],"C:/My Folder")
        self.assertIn("tool", manage.import_text('{"name":"tool","command":"python","args":["-m","tool"]}')[0])

    def test_environment_and_header_references(self):
        doc={"mcpServers":{
            "local":{"command":"demo","env":{"CLIENT":"{env:TEST_APP}","LABEL":"$"+"{env:LABEL}"}},
            "api":{"type":"streamable-http","serverUrl":"https://example.org/mcp",
                   "headers":{"Authorization":"Bearer $"+"{TEST_TOKEN}","X-Extra":"$"+"{env:EXTRA}"}}}}
        good,skip=manage.import_text(json.dumps(doc))
        self.assertEqual(skip,0)
        self.assertEqual(good["local"]["env_vars"],["LABEL"])
        with patch.dict(os.environ,{"TEST_APP":"demo","LABEL":"one","TEST_TOKEN":"fake","EXTRA":"ok"}):
            env=transport.environment(good["local"])
            self.assertEqual((env["CLIENT"],env["LABEL"]),("demo","one"))
            self.assertNotIn("TEST_TOKEN",env)
            with patch("transport.http.client.HTTPSConnection") as conn:
                response=conn.return_value.getresponse.return_value.__enter__.return_value
                response.status=202
                transport.HTTP(good["api"]).send({"method":"notifications/initialized"},1)
                headers=conn.return_value.request.call_args.args[3]
                self.assertEqual(headers["Authorization"],"Bearer fake")
                self.assertEqual(headers["X-Extra"],"ok")
        self.assertNotIn("fake",json.dumps(good))
        toml='[mcp_servers.demo]\nurl="https://example.org"\nbearer_token_env_var="TEST_API"\n'
        self.assertEqual(manage.import_text(toml,toml=True)[0]["demo"]["bearer_token_env_var"],"TEST_API")

    def test_no_implicit_credentials_or_unknown_options(self):
        url="https://example.org/mcp"
        for cfg in ({"command":"node","env":{"A":"literal"}},
                    {"command":"demo","env_vars":["PATH"],"env_from":{"Path":"PATH"}},
                    {"command":"demo","args":["$"+"{input:interactive}"]},
                    {"url":url,"headers":{"Authorization":"Bearer inline"}},
                    {"url":url,"env_http_headers":{"Host":"SERVER"}},
                    {"url":url,"headers":{"Authorization":"Bearer $"+"{input:token}"}},
                    {"url":url,"bearer_token_env_var":"ONE","env_http_headers":{"authorization":"TWO"}},
                    {"command":"node","unsupported":True}):
            self.assertEqual(manage.import_text(json.dumps({"servers":{"a":cfg}})),({},1))
        with self.assertRaises(Failure):
            validate_profile({"mcpServers":{"a":{"url":url,"args":["unused"]}}})

    def test_shared_sse_adapter(self):
        with patch.object(manage,"oauth_runtime",return_value=("node",Path("proxy.js"))):
            cfg=manage.oauth("https://example.org/sse","sample",transport="sse-only")
            self.assertEqual(cfg["args"][2:4],["--transport","sse-only"])
            with self.assertRaises(Failure):
                manage.oauth("https://example.org/sse","sample",transport="unknown")

    def test_bundled_sse_loopback(self):
        dist=Path(__file__).resolve().parents[1]/"dist"
        if not (dist/"oauth/node.exe").is_file():
            self.skipTest("Build the portable runtime first.")
        from queue import Queue, Empty
        channels={}
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                if self.path!="/sse":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type","text/event-stream")
                self.end_headers()
                endpoint="/messages/"+str(self.client_address[1])
                replies=channels[endpoint]=Queue()
                self.wfile.write(f"event: endpoint\ndata: {endpoint}\n\n".encode())
                while True:
                    try:result=replies.get(timeout=12)
                    except Empty:return
                    if result is None:return
                    self.wfile.write(b"event: message\ndata: "+json.dumps(result).encode()+b"\n\n")
            def do_POST(self):
                obj=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(202)
                self.end_headers()
                if "id" not in obj:return
                if obj["method"]=="initialize":
                    result={"protocolVersion":obj["params"]["protocolVersion"],"capabilities":{"tools":{}},
                            "serverInfo":{"name":"fixture","version":"1"}}
                else:
                    result={"tools":[{"name":"sample","inputSchema":{"type":"object"}}]}
                channels[self.path].put({"jsonrpc":"2.0","id":obj["id"],"result":result})
        with tempfile.TemporaryDirectory() as tmp,ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            with patch.object(sys,"frozen",True,create=True), patch.object(sys,"executable",str(dist/"MCP Panel.exe")), \
                    patch.object(manage,"DATA",Path(tmp)):
                cfg=manage.oauth("https://example.org/sse","fixture",transport="sse-only")
            cfg["args"][1]=f"http://127.0.0.1:{server.server_port}/sse"
            cfg["startup_timeout_sec"]=12
            session=transport.Session(cfg)
            try:self.assertEqual(list(session.catalog()),["sample"])
            finally:
                for replies in list(channels.values()):replies.put(None)
                session.close()
                server.shutdown()


class Editing(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows panel")
    def test_close_detail_before_idle_cancels_pending_layout(self):
        import tkinter as tk
        from ui_kit import ScrollFrame
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        frame = ScrollFrame(root, "white", 10)
        pending = set(root.tk.call("after", "info"))
        frame.clear()
        frame.clear()
        self.assertEqual(len(set(root.tk.call("after", "info")) - pending), 1)
        frame.destroy()
        self.assertEqual(set(root.tk.call("after", "info")), pending)
        root.update_idletasks()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        for name,value in (("HOME",root),("DATA",root/"state")):
            ctx=patch.object(manage,name,value)
            ctx.start()
            self.addCleanup(ctx.stop)
        for client in ("claude","codex","pi"):
            manage.set_connected(client,True)
            manage.edit_profiles("demo",[client],{"command":"demo","env":{"DATA_DIR":str(root/client)},
                                                   "args":["--stdio"],"confirm_tools":["save"]})

    def current(self):
        return {c:load_profile(manage.profile(c))["demo"] for c in ("claude","codex","pi")}

    @unittest.skipUnless(sys.platform=="win32","Windows panel")
    def test_local_json_edit_and_compare_offline(self):
        import tkinter as tk
        import local_ports
        panel=runpy.run_path(str(Path(__file__).resolve().parents[1]/"panel.pyw"))
        for app,client in panel["CLIENT_BY_APP"].items():
            panel["FILES"][app]=manage.HOME/manage.CLIENTS[client]
        root=tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        path=manage.HOME/"demo.json"
        with patch.object(root,"after"),patch.object(panel["Panel"],"scan"), \
             patch("tkinter.messagebox.showerror",side_effect=AssertionError):
            gui=panel["Panel"](root)
            edit=Editor(gui)
            edit.kind.set("JSON")
            edit.key.insert(0,"desktop")
            edit.file.path.insert(0,str(path))
            edit.file.mode.set("bearer")
            edit.choices["codex"].set(True)
            edit.choices["pi"].set(True)
            cfg=edit.build()
            self.assertEqual(cfg,{"connection_file":{"path":str(path),"port":"/port","token":"/token"}})
            edit.submit()
            self.assertFalse(path.exists())
            edit=Editor(gui,"codex","desktop")
            self.assertFalse(edit.dirty())
            edit.file.source.set("url")
            edit.file.pointer.delete(0,"end")
            edit.file.pointer.insert(0,"/server/url")
            edit.file.mode.set("header")
            edit.submit()
            row=gui.rows["desktop"]
            self.assertEqual(row["sections"],[0,1])
            self.assertNotIn(str(path),str(row["entries"]["Codex"]["dest"]))
            path.write_text(json.dumps({"port":2345,"server":{"url":"http://localhost:1234/mcp"}}))
            groups=local_ports.targets({"desktop":row},{})
            self.assertEqual({local_ports.resolve_port(k[2]) for k in groups},{1234,2345})
            self.assertEqual(load_profile(manage.profile("pi"))["desktop"],cfg)

    def test_sync_scoped_to_selected_options(self):
        old=self.current()
        updated=dict(old["codex"],startup_timeout_sec=20,tool_timeout_sec=600)
        manage.sync_options("demo","codex",["pi"],["tool_timeout_sec"],old,updated)
        self.assertEqual(self.current(),dict(old,codex=updated,pi=dict(old["pi"],tool_timeout_sec=600)))
        with self.assertRaises(Failure):
            manage.sync_options("demo","codex",["pi"],["env"],self.current(),updated)
        with self.assertRaises(Failure):
            manage.sync_options("demo","claude",["pi"],["startup_timeout_sec"],old,updated)
        self.assertEqual(self.current()["claude"],old["claude"])

    @unittest.skipUnless(sys.platform=="win32","Windows panel")
    def test_edit_masked_variable_preserves_other_fields_and_profiles(self):
        import tkinter as tk
        from tkinter import ttk
        panel=runpy.run_path(str(Path(__file__).resolve().parents[1]/"panel.pyw"))
        for app,client in panel["CLIENT_BY_APP"].items():
            panel["FILES"][app]=manage.HOME/manage.CLIENTS[client]
        root=tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        def widgets(parent):
            for w in parent.winfo_children():
                yield w
                yield from widgets(w)
        with patch.object(root,"after"),patch.object(panel["Panel"],"scan"), \
             patch("tkinter.messagebox.showerror",side_effect=AssertionError):
            gui=panel["Panel"](root)
            gui.selected="demo"
            self.assertEqual(gui.rows["demo"]["sections"],[1])
            old=self.current()
            edit=gui.edit_server("Codex")
            self.assertEqual(edit.book.index(edit.book.select()),1)
            self.assertEqual(edit.build(),old["codex"])
            table=edit.local.table
            self.assertNotIn("codex",str(table.item("0","values")))
            table.selection_set("0")
            form=edit.local.edit(True)
            value=[w for w in widgets(form) if type(w) is ttk.Entry][-1]
            self.assertTrue(value.cget("show"))
            value.delete(0,"end")
            value.insert(0,"D:/Custom Path")
            next(w for w in widgets(form) if type(w) is ttk.Button and w.cget("text")==tr("Apply")).invoke()
            self.assertEqual(self.current(),old)
            edit.submit()
            self.assertEqual(self.current(),dict(old,codex=dict(old["codex"],env={"DATA_DIR":"D:/Custom Path"})))
            new=Editor(gui)
            new.kind.set("HTTP")
            new.destination.insert(0,"https://example.org/mcp")
            new.remote.rows["Authorization"]=("Bearer","API_KEY")
            self.assertEqual(new.build(),{"url":"https://example.org/mcp","bearer_token_env_var":"API_KEY"})
            new.window.destroy()
            edit=gui.edit_server("Codex")
            edit.timeout.delete(0,"end")
            edit.timeout.insert(0,"900")
            sync=edit.sync()
            before=self.current()
            def click(kind,label):
                next(w for w in widgets(sync) if type(w) is kind and w.cget("text")==label).invoke()
            click(ttk.Checkbutton,"Pi")
            click(ttk.Checkbutton,tr("Call timeout"))
            click(ttk.Button,tr("Preview changes"))
            self.assertEqual(self.current(),before)
            click(ttk.Button,tr("Save & apply"))
            for c in ("pi","codex"):before[c]["tool_timeout_sec"]=900
            self.assertEqual(self.current(),before)
