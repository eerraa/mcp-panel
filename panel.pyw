"""Windows MCP Panel. Only managed launch options and local profiles are editable."""
import ctypes
import datetime
import ntpath
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import font, ttk, messagebox, filedialog
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i18n
from i18n import tr
from gateway import Gateway, Server, load_profile
from manage import CLIENTS, GATE, profile, add_oauth, edit_profiles, discover_clients, snippet
from editor import Editor, history_text, LABELS
from manage import shared_login, login_saved, update_login, import_candidates
import operations
import local_ports
import recommendations
from manage import apply_recommendation
from manage import assign_profiles, configure_exposure, is_indexed, INDEXED_CLIENTS
from manage import managed_entry, native_snippet, set_connected, parse, key, oauth_runtime
from transport import VERSION
from configuration import POLICIES, TABS
from manage import import_text
from ui_kit import (FONT, INK, MUTED, GREEN, PAPER, RULE, HEADER, HEADER_BUTTON, HEADER_TEXT, AMBER,
                    AMBER_BG, GREEN_BG, DANGER, HOVER, FIELD_BORDER, SOFT, ScrollFrame, center, install_style)

HOME = Path.home()
FILES = {LABELS[c]:HOME / path for c,path in CLIENTS.items()}
COLORS = ["#C16B41", "#087967", "#8263C8", "#3574C6"]
PROFILES = dict(zip(FILES, map(profile, CLIENTS)))
CLIENT_BY_APP = dict(zip(FILES, CLIENTS))


def managed(app, servers):
    return managed_entry(CLIENT_BY_APP[app],servers.get(GATE))


def read_config(app):
    client=CLIENT_BY_APP[app]
    servers=parse(client,FILES[app].read_text("utf-8-sig")).get(key(client),{})
    if not isinstance(servers, dict) or not all(isinstance(x,dict) for x in servers.values()):
        raise ValueError()
    return servers

def normalize(v):
    # Comparisons use the local values, but no header/argument/env values are rendered.
    cmd = v.get("command", "")
    url = v.get("serverUrl", v.get("url", v.get("httpUrl","")))
    args = v.get("args") or []
    typ = "STDIO" if cmd else ("SSE" if v.get("type")=="sse" else ("HTTP" if url else "?"))
    spec = v.get("connection_file")
    if spec:
        typ = "JSON"
    env = v.get("env") or {}
    if not isinstance(env,dict):raise ValueError("Invalid environment.")
    off = v.get("enabled") is False or v.get("disabled") is True
    auth = []
    if spec and "token" in spec:
        auth.append(tr("Custom header") if "header" in spec else "Bearer")
    for k,label in [("headersHelper",tr("Dynamic headers")),("env_http_headers",tr("Env headers")),
                    ("bearer_token_env_var",tr("Token variable")),("oauth","OAuth"),("auth",tr("Auth config"))]:
        if v.get(k): auth.append(label)
    if v.get("headers") or v.get("http_headers"): auth.append(tr("Custom headers"))
    if "MCP_REMOTE_CONFIG_DIR" in env: auth.append(tr("Shared OAuth"))
    extra = []
    if env: extra.append(tr("Environment variables  ·  {0}").format(len(env)))
    refs=len(v.get("env_vars") or [])+len(v.get("env_from") or {})
    if refs:extra.append(tr("Forwarded variables  ·  {0}").format(refs))
    if args: extra.append(tr("Arguments  ·  {0}").format(len(args)))
    if v.get("enabled_tools") is not None: extra.append(tr("Allowed tools  ·  {0}").format(len(v['enabled_tools'])))
    if v.get("confirm_tools"): extra.append(tr("Per-call approval"))
    if v.get("disabled_tools"): extra.append(tr("Blocklist"))
    if v.get("pinned_tools"): extra.append(tr("{0} pinned").format(len(v['pinned_tools'])))
    if v.get("read_tools"): extra.append(tr("Read filter"))
    if "toolExposure" in v: extra.append(tr("Per-tool exposure"))
    if "omit_tools_from" in v: extra.append(tr("Exposure limit"))
    if v.get("exposure") in ("direct","hidden","deferred","codemode"): extra.append(v["exposure"])
    if any("timeout" in k for k in v): extra.append(tr("Timeouts"))
    if v.get("required"): extra.append(tr("Required"))
    if spec:
        dest = ntpath.basename(spec["path"])
    elif cmd:
        dest = ntpath.basename(cmd)
    else:
        try:
            u=urlsplit(url)
            dest=(u.hostname or tr("Unknown host"))+(f":{u.port}" if u.port else "")
        except ValueError:
            dest=tr("Unknown host")
    ignored={"env_from","type","url","serverUrl","httpUrl","command","args","env","env_vars","enabled",
             "disabled","description","headers","http_headers","headersHelper","env_http_headers",
             "bearer_token_env_var","auth","oauth","connection_file"}
    options={k:x for k,x in v.items() if k not in ignored}
    for key in POLICIES:
        if isinstance(options.get(key),list) and all(isinstance(n,str) for n in options[key]):
            options[key]=sorted(set(options[key]))
    refs={k:k for k in v.get("env_vars",[]) if isinstance(k,str)}
    refs.update(v.get("env_from") or {})
    if not cmd:
        refs.update(v.get("env_http_headers") or {})
        if v.get("bearer_token_env_var"):refs["Authorization"]=v["bearer_token_env_var"]
    labels = {"transport":typ, "disabled":off, "target":(ntpath.normcase(cmd) if cmd else url),
              "args":args, "auth":auth, "env":(env,refs),
              "options":options}
    address = None if cmd else local_ports.endpoint(url)
    if spec:
        labels["target"] = {k:spec[k] for k in ("path","port","url","endpoint") if k in spec}
        labels["auth"] = [auth,spec.get("token"),spec.get("header")]
        address = ("localhost",tuple(sorted(labels["target"].items())))
    return {"type":typ, "dest":dest, "off":off, "auth":", ".join(auth),
            "endpoint":address,
            "options":"  ·  ".join(extra), "compare": labels}


def changed_keys(mappings):
    missing=object()
    return [k for k in sorted(set().union(*mappings))
            if any(m.get(k,missing)!=mappings[0].get(k,missing) for m in mappings[1:])]


def difference_notes(active):
    envs=[v["compare"]["env"] for v in active]
    variables=changed_keys([e[0] for e in envs])
    variables+=changed_keys([e[1] for e in envs])
    options=changed_keys([v["compare"]["options"] for v in active])
    for item in active:
        cfg=item["compare"]["options"]
        notes=[tr("Variable differs  ·  ")+key for key in variables]
        for key in options:
            if key in ("startup_timeout_sec","tool_timeout_sec"):
                title,default=(tr("Startup"),10) if key=="startup_timeout_sec" else (tr("Call"),120)
                if key in cfg and type(cfg[key]) in (int,float):
                    notes.append(tr("{0} timeout  ·  {1}s").format(title, cfg[key]))
                elif "index" in item:
                    notes.append(tr("{0} timeout  ·  default {1}s").format(title, default))
                else:
                    notes.append(tr("{0} timeout  ·  not set").format(title))
            elif key in ("enabled_tools","disabled_tools"):
                title=tr("Allowlist") if key=="enabled_tools" else tr("Blocklist")
                notes.append(title+"  ·  "+(tr("{0} set").format(len(cfg[key])) if isinstance(cfg.get(key),list) else tr("Not set")))
            else:
                notes.append(tr("Option differs  ·  ")+key)
        item["notes"]=notes
    if variables and not options and all(
            all(isinstance(e[0].get(k),str) and ntpath.isabs(e[0][k]) for k in variables)
            for e in envs):
        return tr("Paths set in environment variables differ by agent.")
    if options and not variables:
        labels=[]
        for k,label in (("startup_timeout_sec",tr("Startup timeout")),("tool_timeout_sec",tr("Call timeout")),
                        ("enabled_tools",tr("Allowlist")),("disabled_tools",tr("Blocklist"))):
            if k in options:labels.append(label)
        if len(labels)==len(options):return " · ".join(labels)+tr(" settings differ.")
    return tr("Same config letter means the compared settings match.")

def snapshot():
    clients,errors,modes={},{},{}
    for app,path in FILES.items():
        if not path.exists():
            clients[app]={}
            continue
        try:
            native=read_config(app)
            clients[app]={k:normalize(v) for k,v in native.items()}
            if managed(app,native):
                modes[app]=is_indexed(CLIENT_BY_APP[app],native[GATE])
                del clients[app][GATE]
                for n,cfg in load_profile(PROFILES[app]).items():
                    if n in clients[app]:
                        errors[app]=tr("Duplicate entry")
                    item=normalize(cfg)
                    server=Server(PROFILES[app],n,cfg)
                    cached=server.cached
                    item["index"]=tr("No tool list") if cached is None else tr("Tools  ·  {0}").format(len(cached))
                    if server.stale:item["index"]+=tr(" · over 7 days old")
                    clients[app][n]=item
        except Exception:
            errors[app]=tr("Read failed")
            clients[app]={}
    present=sum(bool(entries) or app in modes for app,entries in clients.items())
    rows={}
    for name in sorted(set().union(*clients.values()),key=str.casefold):
        entries={a:servers.get(name) for a,servers in clients.items()}
        active=[v for v in entries.values() if v]
        keys = active[0]["compare"]
        diffs=[k for k in keys if any(v["compare"][k]!=active[0]["compare"][k] for v in active[1:])]
        if "transport" in diffs:
            diffs=[k for k in diffs if k not in ("target","args")]
        variants=[]
        for v in active:
            if v["compare"] not in variants:variants.append(v["compare"])
            v["variant"]=chr(65+variants.index(v["compare"]))
        explanation=difference_notes(active)
        different_options=changed_keys([v["compare"]["options"] for v in active])
        for v in active: del v["compare"]
        sections=set()
        if set(diffs)&{"transport","target","args"}:sections.add(0)
        if set(diffs)&{"env","auth"}:sections.add(1)
        if "disabled" in diffs:sections.add(2)
        if "options" in diffs:
            sections.update(3 if k in POLICIES or k in ("toolExposure","exposure","omit_tools_from") else 2
                            for k in different_options)
        rows[name]={"entries":entries, "diffs":diffs, "sections":sorted(sections), "explanation":explanation,
                    "missing":len(active)<present,
                    "count":len(active), "off":any(v["off"] for v in active)}
    return rows, errors, {a:m for a,m in modes.items() if a not in errors}

def stamp():
    try:return tuple((f.stat().st_mtime_ns,f.stat().st_size) if f.exists() else None
                     for f in [*FILES.values(),*PROFILES.values(),local_ports.SETTINGS,profile("codex").parent/".panel-cache"])
    except OSError:return ()


def shade(color, amount=0.08):
    """Hover tint: darken light colors, lighten dark ones."""
    color={"white":"#FFFFFF"}.get(color,color)
    r,g,b=(int(color[i:i+2],16) for i in (1,3,5))
    light=(r*299+g*587+b*114)/1000>140
    mix=(lambda v:round(v*(1-amount))) if light else (lambda v:round(v+(255-v)*amount*1.6))
    return "#%02X%02X%02X"%(mix(r),mix(g),mix(b))


CHIPS={"STDIO":("#285C74","#E7F1FA"),"HTTP":("#136757","#DCF4EB"),"SSE":("#6D4F91","#F4ECFF"),
       "JSON":("#305897","#E8F0FD"),
       tr("Off"):(AMBER,AMBER_BG)}
HELP = tr(
    "Getting started\n"
    "1. Connect agents  ·  Add the mcp-panel gateway to the config of each agent you use.\n"
    "2. Add server  ·  Enter a command or URL, or import a JSON or TOML sample. OAuth servers have their own menu item.\n"
    "3. Manage  ·  Select a server and save its tool list with ‘Manage → Connect & refresh’.\n"
    "4. Compare  ·  Review per-agent differences in the ‘Differences’ tab and edit them directly.\n"
    "\n"
    "Shortcuts\n"
    "Ctrl+N Add server   ·   Ctrl+I Import   ·   Ctrl+F Search   ·   Esc Clear search\n"
    "↑ ↓ Select server   ·   Enter Edit   ·   Ctrl+1~4 Switch view   ·   F5 Refresh\n"
    "\n"
    "The comparison hides header values, environment values and command arguments."
)


class Panel:
    HEAD,ROW=62,50

    def __init__(self,root):
        self.root=root
        self.scale=max(1,root.winfo_fpixels("1i")/96)
        self.fonts={}
        p=self.p
        install_style(root,self.f,p)
        root.title(f"MCP Panel {VERSION}")
        icon=Path(__file__).with_name("panel.ico")
        if icon.exists():root.iconbitmap(default=str(icon))
        root.configure(bg=PAPER)
        sw,sh=root.winfo_screenwidth(),root.winfo_screenheight()
        w=min(sw-28,p(1280)); h=min(sh-90,p(800))
        self.initial=(w,h)
        root.geometry(f"{w}x{h}+{max(0,(sw-w)//2)}+{max(0,(sh-h)//2-15)}")
        root.minsize(min(w,p(720)),min(h,p(520)))
        self.queue=queue.Queue()
        self.port_state={}
        self.port_busy=False
        self.tab=0
        self.selected=None
        self.visible=[]
        self.search=tk.StringVar()
        self.narrow=self.compact=None
        self.detail_key=None
        self.wraps=[]
        self.tabs=(tr("All"),tr("Differences"),tr("Partial"),tr("Disabled"))
        self.build_menu()
        self.build_header()
        self.build_filters()
        self.build_status()
        main=self.main=tk.Frame(root,bg=PAPER)
        main.pack(fill="both",expand=True,padx=p(20),pady=(0,p(2)))
        self.table_frame,self.table=self.area(main)
        self.side=ScrollFrame(main,"white",p(17))
        self.side.configure(highlightbackground=RULE,highlightthickness=1)
        self.side.canvas.bind("<Configure>",lambda _:self.rewrap(),add="+")
        self.search.trace_add("write",lambda *_:self.change())
        root.bind("<F5>",lambda _:self.refresh())
        root.bind("<Control-f>",lambda _:self.focus_search())
        root.bind("<Control-n>",lambda _:Editor(self))
        root.bind("<Control-i>",lambda _:self.import_dialog())
        root.bind("<Escape>",lambda _:self.search.set(""))
        root.bind("<Return>",lambda _:self.open_selected())
        for i in range(len(self.tabs)):root.bind(f"<Control-Key-{i+1}>",lambda _,i=i:self.switch(i))
        for key,n in [("<Down>",1),("<Up>",-1)]:root.bind(key,lambda _,n=n:self.move(n))
        root.bind("<Configure>",self.layout,add="+")
        self.layout()
        self.refresh()
        root.after(400,self.tick)
        root.after(30000,self.auto_ports)

    # ---------- primitives ----------
    def p(self,n):return round(n*self.scale)
    def f(self,size,bold=False):
        key=size,bold
        if key not in self.fonts:self.fonts[key]=font.Font(family=FONT,size=-self.p(size),weight="bold" if bold else "normal")
        return self.fonts[key]
    def label(self,parent,text,size,fg,bold=False):
        return tk.Label(parent,text=text,font=self.f(size,bold),bg=parent["bg"],fg=fg,bd=0)
    def paint(self,b,bg,fg=None):
        b.base=bg
        b.configure(bg=bg,activebackground=shade(bg,.14),**({"fg":fg,"activeforeground":fg} if fg else {}))
    def button(self,parent,text,cmd,bg,fg,size=13):
        b=tk.Button(parent,text=text,font=self.f(size,True),cursor="hand2",relief="flat",bd=0,
                    padx=self.p(12),pady=self.p(6),command=cmd,highlightthickness=1,
                    highlightbackground=parent["bg"],highlightcolor=GREEN,disabledforeground="#9AAAAD")
        self.paint(b,bg,fg)
        b.bind("<Enter>",lambda _:b.configure(bg=shade(b.base)) if str(b["state"])!="disabled" else None)
        b.bind("<Leave>",lambda _:b.configure(bg=b.base))
        return b
    def small(self,parent,text,cmd,primary=False):
        b=self.button(parent,text,cmd,GREEN_BG if primary else "#EDF3F4",GREEN if primary else INK,12)
        b.configure(padx=self.p(9),pady=self.p(3))
        return b
    def wrap(self,parent,text,size,fg,bold=False,indent=0):
        w=tk.Label(parent,text=text,font=self.f(size,bold),bg=parent["bg"],fg=fg,justify="left",anchor="w")
        self.wraps.append((w,indent))
        w.configure(wraplength=self.side_width()-self.p(indent))
        return w
    def side_width(self):
        w=self.side.canvas.winfo_width()
        return (w if w>50 else self.p(360))-self.p(40)
    def rewrap(self):
        width=self.side_width()
        for w,indent in self.wraps:
            try:w.configure(wraplength=max(self.p(120),width-self.p(indent)))
            except tk.TclError:pass
    def hint(self,text=""):
        self.info.configure(text=text or self.info_text,fg=MUTED if text else self.info_color)
    def dialog(self,title,parent=None,padding=18):
        win=tk.Toplevel(self.root,bg=PAPER)
        win.title("MCP Panel  ·  "+title)
        win.transient(parent or self.root)
        box=ttk.Frame(win,padding=self.p(padding))
        box.pack(fill="both",expand=True)
        win.bind("<Escape>",lambda e:win.destroy() if e.widget.winfo_toplevel() is win else None)
        center(win,parent or self.root)
        return win,box

    # ---------- layout ----------
    def build_menu(self):
        bar=tk.Menu(self.root)
        def menu(title):
            m=tk.Menu(bar,tearoff=0)
            bar.add_cascade(label=title,menu=m)
            return m
        m=menu(tr("File"))
        m.add_command(label=tr("Refresh"),accelerator="F5",command=self.refresh)
        files=tk.Menu(m,tearoff=0)
        for app in FILES:files.add_command(label=app,command=lambda a=app:self.reveal(a))
        m.add_cascade(label=tr("Agent config file locations"),menu=files)
        m.add_separator()
        m.add_command(label=tr("Exit"),command=self.root.destroy)
        m=menu(tr("Server"))
        m.add_command(label=tr("Add server…"),accelerator="Ctrl+N",command=lambda:Editor(self))
        m.add_command(label=tr("Local JSON connection…"),command=lambda:Editor(self).kind.set("JSON"))
        m.add_command(label=tr("Add OAuth server…"),command=self.oauth_dialog)
        m.add_command(label=tr("Import from JSON · TOML…"),accelerator="Ctrl+I",command=self.import_dialog)
        m.add_separator()
        m.add_command(label=tr("Edit selected server"),accelerator="Enter",command=self.open_selected)
        m.add_command(label=tr("Manage selected server…"),command=lambda:self.selected_action("manage"))
        m.add_command(label=tr("Assign agents…"),command=lambda:self.selected_action("assign"))
        m=menu(tr("Agents"))
        m.add_command(label=tr("Connection & tool exposure…"),command=self.exposure_dialog)
        each=tk.Menu(m,tearoff=0)
        for app in FILES:each.add_command(label=tr("Connect {0}…").format(app),command=lambda a=app:self.agent_action(a))
        m.add_cascade(label=tr("Per-agent connection"),menu=each)
        m.add_command(label=tr("Config for other clients…"),command=self.clients_dialog)
        m.add_command(label=tr("Local ports…"),command=self.port_dialog)
        m=menu(tr("View"))
        self.view=tk.IntVar(value=0)
        for i,name in enumerate(self.tabs):
            m.add_radiobutton(label=name,variable=self.view,value=i,accelerator=f"Ctrl+{i+1}",
                              command=lambda i=i:self.switch(i))
        m.add_separator()
        m.add_command(label=tr("Search servers"),accelerator="Ctrl+F",command=self.focus_search)
        language=tk.Menu(m,tearoff=0)
        self.language=tk.StringVar(self.root, i18n.preference())
        for value,label in zip(i18n.CHOICES, (tr("System"), "English", "한국어")):
            language.add_radiobutton(label=label, value=value, variable=self.language,
                                     command=self.change_language)
        m.add_cascade(label=tr("Language"), menu=language)
        m=menu(tr("Stats"))
        m.add_command(label=tr("Usage…"),command=self.usage_dialog)
        m.add_command(label=tr("Pin suggestions…"),command=self.recommendation_dialog)
        m=menu(tr("Help"))
        m.add_command(label=tr("Getting started & shortcuts"),command=lambda:messagebox.showinfo(tr("MCP Panel guide"),HELP,parent=self.root))
        m.add_command(label=f"MCP Panel {VERSION}",state="disabled")
        self.root.configure(menu=bar)

    def change_language(self):
        choice = self.language.get()
        try:
            i18n.save_preference(choice)
        except OSError:
            self.language.set(i18n.preference())
            messagebox.showerror(tr("Language"), tr("Could not save the language setting."), parent=self.root)
            return
        if i18n.resolve(choice) == i18n.LANGUAGE:
            return
        # An editor or a pending operation must never be closed by a language change.
        if any(isinstance(w, tk.Toplevel) for w in self.root.winfo_children()):
            messagebox.showinfo(tr("Language"), tr("Language will change the next time you open MCP Panel."),
                                parent=self.root)
            return
        if not messagebox.askyesno(tr("Language"), tr("Restart MCP Panel now to change the language?"),
                                   parent=self.root):
            return
        command = [sys.executable]
        env = os.environ.copy()
        if getattr(sys, "frozen", False):
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        else:
            command.extend(["-I", "-B", str(Path(__file__).resolve())])
        try:
            subprocess.Popen(command, env=env)
        except OSError:
            messagebox.showinfo(tr("Language"), tr("Language will change the next time you open MCP Panel."),
                                parent=self.root)
            return
        self.root.destroy()

    def build_header(self):
        p=self.p
        top=tk.Frame(self.root,bg=HEADER)
        top.pack(fill="x")
        logo=tk.Canvas(top,width=p(32),height=p(32),bg=HEADER,highlightthickness=0)
        logo.pack(side="left",padx=(p(22),p(11)),pady=p(13))
        for j,color in enumerate(["#6EDDC5","#B8F1E4","#72ACC6","#F4BA6D"]):
            x=2+j%2*15;y=2+j//2*15
            logo.create_rectangle(p(x),p(y),p(x+12),p(y+12),fill=color,outline="")
        self.brand=self.label(top,"MCP Panel",20,"white",True)
        self.brand.pack(side="left")
        self.subtitle=self.label(top,tr("Manage MCP servers per agent"),12,HEADER_TEXT)
        add=tk.Menubutton(top,text=tr("＋ Add server  ▾"),font=self.f(13,True),bg="#B8F1E4",fg=INK,relief="flat",bd=0,
                          activebackground="#D0F5EC",activeforeground=INK,cursor="hand2",padx=p(13),pady=p(6),
                          direction="below")
        menu=tk.Menu(add,tearoff=0,font=self.f(13))
        menu.add_command(label=tr("Enter a command or URL"),command=lambda:Editor(self))
        menu.add_command(label=tr("Local JSON connection…"),command=lambda:Editor(self).kind.set("JSON"))
        menu.add_command(label=tr("OAuth sign-in server"),command=self.oauth_dialog)
        menu.add_command(label=tr("Import JSON · TOML sample"),command=self.import_dialog)
        add["menu"]=menu
        add.pack(side="right",padx=(p(8),p(22)))
        self.button(top,tr("Usage"),self.usage_dialog,HEADER_BUTTON,"white").pack(side="right",padx=(p(8),0))
        self.button(top,tr("Connect agents"),self.exposure_dialog,HEADER_BUTTON,"white").pack(side="right")

    def build_filters(self):
        p=self.p
        bar=self.filters=tk.Frame(self.root,bg=PAPER)
        bar.pack(fill="x",padx=p(20),pady=(p(13),p(11)))
        self.tabbox=tk.Frame(bar,bg=PAPER)
        self.buttons=[]
        for i,name in enumerate(self.tabs):
            b=self.button(self.tabbox,name,lambda i=i:self.switch(i),"white",INK)
            b.pack(side="left",padx=(0,p(6)));self.buttons.append(b)
        self.searchbox=box=tk.Frame(bar,bg=FIELD_BORDER)
        inner=tk.Frame(box,bg="white")
        inner.pack(fill="both",expand=True,padx=1,pady=1)
        tk.Label(inner,text="⌕",font=self.f(15),bg="white",fg=MUTED).pack(side="left",padx=(p(8),0))
        self.input=tk.Entry(inner,textvariable=self.search,width=24,font=self.f(14),relief="flat",fg=INK,bd=0)
        self.input.pack(side="left",fill="x",expand=True,padx=p(6),ipady=p(6))
        self.placeholder=tk.Label(inner,text=tr("Search servers   Ctrl+F"),font=self.f(12),bg="white",fg="#91A3A7",cursor="xterm")
        self.placeholder.bind("<Button-1>",lambda _:self.input.focus_set())
        self.clear=tk.Button(inner,text="✕",font=self.f(11,True),bg="white",fg=MUTED,relief="flat",bd=0,
                             cursor="hand2",activebackground=SOFT,command=lambda:self.search.set(""))
        self.input.bind("<Return>",lambda _:(self.table.focus_set(),"break")[1])
        self.input.bind("<Down>",lambda _:self.move(1))
        def ghost(*_):
            empty=not self.search.get()
            if empty:self.placeholder.place(in_=self.input,x=0,rely=.5,anchor="w");self.clear.pack_forget()
            else:self.placeholder.place_forget();self.clear.pack(side="right",padx=p(4))
        self.search.trace_add("write",ghost)
        ghost()

    def build_status(self):
        p=self.p
        bar=tk.Frame(self.root,bg=PAPER)
        bar.pack(side="bottom",fill="x",padx=p(22),pady=(p(7),p(9)))
        self.info_text,self.info_color="",MUTED
        self.info=self.label(bar,"",12,MUTED)
        self.info.pack(side="left")
        refresh=self.label(bar,tr("Refresh"),12,GREEN,True)
        refresh.configure(cursor="hand2")
        refresh.bind("<Button-1>",lambda _:self.refresh())
        refresh.pack(side="right")
        self.time=self.label(bar,"",12,MUTED)
        self.time.pack(side="right",padx=p(8))
        self.network=self.label(bar,"",12,GREEN,True)
        self.network.configure(cursor="hand2")
        self.network.bind("<Button-1>",lambda _:self.port_dialog())
        self.network.bind("<Enter>",lambda _:self.hint(tr("Listening status of local HTTP and SSE server ports. Click for details")))
        self.network.bind("<Leave>",lambda _:self.hint())
        self.network.pack(side="right",padx=(0,p(14)))

    def area(self,parent):
        frame=tk.Frame(parent,bg="white",highlightbackground=RULE,highlightthickness=1)
        sc=ttk.Scrollbar(frame);sc.pack(side="right",fill="y")
        c=tk.Canvas(frame,width=1,bg="white",height=1,highlightthickness=0,takefocus=1,
                    yscrollcommand=sc.set,yscrollincrement=self.p(17))
        c.pack(fill="both",expand=True);sc.configure(command=c.yview)
        c.bind("<MouseWheel>",lambda e:c.yview_scroll(-3 if e.delta>0 else 3,"units"))
        c.bind("<Configure>",lambda _:self.draw() if hasattr(self,'rows') else None)
        c.bind("<Button-1>",lambda _:c.focus_set(),add="+")
        return frame,c

    def layout(self,event=None):
        if event is not None and event.widget is not self.root:return
        p=self.p
        width,height=self.root.winfo_width(),self.root.winfo_height()
        if width<=1:width,height=self.initial
        lw,lh=width/self.scale,height/self.scale
        compact=lw<800
        if compact!=self.compact:
            self.compact=compact
            self.tabbox.grid_forget();self.searchbox.grid_forget()
            self.filters.grid_columnconfigure(0,weight=1)
            self.tabbox.grid(row=0,column=0,sticky="w")
            if compact:
                self.searchbox.grid(row=1,column=0,sticky="ew",pady=(p(9),0))
                self.subtitle.pack_forget()
            else:
                self.searchbox.grid(row=0,column=1,sticky="e",padx=(p(10),0))
                self.subtitle.pack(side="left",after=self.brand,padx=p(12),pady=(p(5),0))
        # Without servers the onboarding gets the whole area; otherwise detail sits right or below.
        mode="empty" if not getattr(self,"rows",None) else "narrow" if lw<880 else "wide"
        if mode!=self.narrow:
            self.narrow=mode
            self.table_frame.pack_forget();self.side.pack_forget()
            if mode=="narrow":
                self.side.pack(side="bottom",fill="x",pady=(p(10),0))
                self.table_frame.pack(side="top",fill="both",expand=True)
            elif mode=="wide":
                self.side.pack(side="right",fill="y",padx=(p(14),0))
                self.table_frame.pack(side="left",fill="both",expand=True)
            else:self.table_frame.pack(fill="both",expand=True)
        if mode=="narrow":size={"height":p(max(160,min(300,lh*.30))),"width":1}
        else:size={"width":p(max(320,min(430,lw*.31))),"height":1}
        if any(int(self.side.canvas.cget(k))!=v for k,v in size.items()):self.side.canvas.configure(**size)

    # ---------- data ----------
    def refresh(self):
        self.last=stamp()
        self.rows,self.errors,self.modes=snapshot()
        try:
            self.port_groups=local_ports.targets(self.rows,local_ports.load_settings())
            self.port_error=False
        except (ValueError,OSError):
            self.port_groups=local_ports.targets(self.rows,{})
            self.port_error=True
        if not self.port_groups or self.port_state.keys()!=self.port_groups.keys():
            self.port_state={}
            self.network.configure(text=tr("Checking local ports…") if self.port_groups else "")
        self.time.configure(text=tr("Checked ")+datetime.datetime.now().strftime("%H:%M:%S"))
        self.detail_key=None
        self.layout()
        self.scan()
        self.draw()
    def scan(self):
        if self.port_groups and not self.port_busy:
            self.port_busy=True
            def worker(groups):
                try:state=local_ports.lookup(groups)
                except Exception:state={key:(None,None) for key in groups}
                self.queue.put((groups,state))
            threading.Thread(target=worker,args=(self.port_groups,),daemon=True).start()
    def auto_ports(self):
        self.scan(); self.root.after(30000,self.auto_ports)
    def tick(self):
        if stamp()!=self.last:self.refresh()
        if not self.queue.empty():
            groups,state=self.queue.get()
            self.port_busy=False
            if groups==self.port_groups:
                self.port_state=state
                self.network.configure(text=local_ports.summary(state))
            else:self.scan()
        self.root.after(1700,self.tick)

    # ---------- navigation ----------
    def switch(self,i):
        self.tab=i
        if hasattr(self,"view"):self.view.set(i)
        self.change()
    def change(self):
        self.table.yview_moveto(0);self.draw()
    def select(self,n):
        self.selected=n;self.draw();self.see()
    def focus_search(self):
        self.input.focus_set();self.input.select_range(0,"end")
    def see(self):
        """Scroll the table so the selected row is visible below the header."""
        if self.selected not in self.visible:return
        idx=self.visible.index(self.selected)
        top,bottom=self.table.canvasy(0),self.table.canvasy(self.table.winfo_height())
        y=self.p(self.HEAD+idx*self.ROW)
        if bottom-top<self.p(self.HEAD+self.ROW):return
        if y<top+self.p(self.HEAD) or y+self.p(self.ROW)>bottom:
            total=self.p(self.HEAD+self.ROW*len(self.visible)+4)
            self.table.yview_moveto(max(0,(y-self.p(self.HEAD))/total))
    def move(self,delta):
        if not self.visible:return
        idx=self.visible.index(self.selected) if self.selected in self.visible else -delta
        idx=max(0,min(len(self.visible)-1,idx+delta))
        self.select(self.visible[idx])
    def matches(self,name,query):
        if not query:return True
        values=[name]+[x for v in self.rows[name]["entries"].values() if v for x in (v["dest"],v["type"])]
        return any(query in str(x).casefold() for x in values)
    def owned(self,name=None):
        r=self.rows.get(name or self.selected)
        return [a for a,v in r["entries"].items() if v and "index" in v] if r else []
    def open_selected(self):
        if not self.selected or self.selected not in self.rows:return
        apps=self.owned()
        if apps:
            sections=self.rows[self.selected]["sections"]
            preferred=[a for a in apps if self.rows[self.selected]["entries"][a].get("notes")] if sections else []
            return self.edit_server((preferred or apps)[0])
        messagebox.showinfo(tr("Direct entry"),tr("{0} is registered directly in the agent's config file.\nTo edit it in the panel, connect the agent and add the server to its profile.").format(self.selected),parent=self.root)
    def selected_action(self,kind):
        apps=self.owned()
        if not apps:
            messagebox.showinfo(tr("Select a server"),tr("First select a server registered in a panel profile."),parent=self.root)
            return
        return self.manage(apps[0]) if kind=="manage" else self.assignment_dialog()
    def agent_action(self,app):
        if app in self.errors:return self.reveal(app)
        if app in self.modes:return self.exposure_dialog()
        return self.setup_dialog(app)
    def row_menu(self,event,name):
        self.select(name)
        menu=tk.Menu(self.root,tearoff=0,font=self.f(13))
        for app in self.owned(name):
            menu.add_command(label=tr("{0}  ·  Edit").format(app),command=lambda a=app:self.edit_server(a))
            menu.add_command(label=tr("{0}  ·  Manage").format(app),command=lambda a=app:self.manage(a))
        if self.owned(name):
            menu.add_separator()
            menu.add_command(label=tr("Assign agents…"),command=self.assignment_dialog)
        else:
            menu.add_command(label=tr("Direct entry  ·  edit in the config file"),state="disabled")
        try:menu.tk_popup(event.x_root,event.y_root)
        finally:menu.grab_release()

    # ---------- table ----------
    def txt(self,c,x,y,val,size=13,fg=INK,bold=False,anchor="w",limit=None,tag=""):
        f=self.f(size,bold)
        if limit and f.measure(val)>self.p(limit):
            val=val[:80]
            while val and f.measure(val+"…")>self.p(limit):val=val[:-1]
            val+="…"
        return c.create_text(self.p(x),self.p(y),text=val,font=f,fill=fg,anchor=anchor,tags=tag)
    def box(self,c,x,y,x2,y2,color,tag=""):
        return c.create_rectangle(*map(self.p,[x,y,x2,y2]),fill=color,outline="",tags=tag)
    def link(self,c,tag,cmd,hint=""):
        c.tag_bind(tag,"<Button-1>",lambda _:cmd())
        c.tag_bind(tag,"<Enter>",lambda _:(c.configure(cursor="hand2"),self.hint(hint)))
        c.tag_bind(tag,"<Leave>",lambda _:(c.configure(cursor=""),self.hint()))
    def status(self):
        msg="  ·  ".join(a+" "+e for a,e in self.errors.items())
        if self.port_error:msg+=("  ·  " if msg else "")+tr("Failed to read local port settings")
        if msg:self.info_text,self.info_color=msg,DANGER
        elif not self.rows:
            self.info_text,self.info_color=tr("Get started  ·  ① Connect agents  →  ② ＋ Add server  →  ③ Refresh tool lists in Manage"),GREEN
        elif not self.modes:
            self.info_text,self.info_color=tr("Connect an agent to add and edit servers in the panel.  ·  ‘Connect agents’ at the top"),AMBER
        else:self.info_text,self.info_color=tr("↑↓ Select  ·  Enter Edit  ·  Right-click menu  ·  Ctrl+F Search  ·  Values and args are hidden"),MUTED
        self.hint()
    def draw(self):
        groups=[list(self.rows)]+[[n for n,r in self.rows.items() if r[k]] for k in ("diffs","missing","off")]
        for i,(b,n) in enumerate(zip(self.buttons,self.tabs)):
            b.configure(text=f"{n}  {len(groups[i])}")
            self.paint(b,GREEN if i==self.tab else "white","white" if i==self.tab else INK)
        query=self.search.get().casefold().strip()
        self.visible=[n for n in groups[self.tab] if self.matches(n,query)]
        if self.selected not in self.visible:self.selected=next(iter(self.visible),None)
        self.status()
        w=self.table.winfo_width()/self.scale
        if w>=200:self.draw_table(w,query)
        self.detail()
    def draw_table(self,w,query):
        c=self.table;HEAD,ROW=self.HEAD,self.ROW
        c.delete("all")
        col=max(150,min(260,w*.3));cw=(w-col)/len(FILES)
        self.box(c,0,0,w,HEAD,"#EAF1F1")
        self.txt(c,16,22,tr("MCP servers"),14,INK,True)
        shown=tr("{0}").format(len(self.visible))+(tr(" found") if query else tr(" shown"))
        self.txt(c,16,43,shown+tr("  ·  select to compare"),11,MUTED,limit=col-20)
        for j,app in enumerate(FILES):
            x=col+(j+.5)*cw;tag=f"h{j}"
            self.box(c,col+j*cw,0,col+(j+1)*cw,HEAD,"#EAF1F1",tag)
            name_w=min(self.f(12,True).measure(app)/self.scale,cw-26)
            self.box(c,x-name_w/2-11,17,x-name_w/2-5,25,COLORS[j],tag)
            self.txt(c,x+4,21,app,12,INK,True,"center",cw-26,tag)
            count=sum(bool(v["entries"][app]) for v in self.rows.values())
            if app in self.errors:
                label,color,bold,tip=self.errors[app],DANGER,True,tr("Couldn't read the config file. Click to open its location.")
            elif app in self.modes:
                label=tr("{0} · {1}").format(tr("Indexed tools") if self.modes[app] else tr("Shared tools"), count)
                color,bold,tip=MUTED,False,tr("Connected. Click to change tool exposure.")
            else:
                label=tr("＋ Connect  ·  {0} direct").format(count) if count else tr("＋ Connect")
                color,bold,tip=GREEN,True,tr("Click to connect the gateway to this agent.")
            self.txt(c,x,43,label,11,color,bold,"center",cw-6,tag)
            self.link(c,tag,lambda a=app:self.agent_action(a),app+"  ·  "+tip)
        self.box(c,0,HEAD-1,w,HEAD,RULE)
        for i,name in enumerate(self.visible):
            y=HEAD+i*ROW;r=self.rows[name];tag=f"r{i}"
            chosen=name==self.selected
            bg=self.box(c,0,y,w,y+ROW-1,GREEN_BG if chosen else "white",tag)
            if chosen:self.box(c,0,y,4,y+ROW-1,GREEN,tag)
            self.txt(c,16,y+18,name,14,GREEN if chosen else INK,True,"w",col-24,tag)
            if r["diffs"]:
                sub,fg=tr("Differences  ·  ")+" · ".join((tr("Basics"),tr("Env"),tr("Runtime"),tr("Permissions"))[k] for k in r["sections"]),AMBER
            elif r["missing"]:sub,fg=tr("Assigned to {0}").format(r['count']),MUTED
            elif r["count"]>1:sub,fg=tr("In {0} agents  ·  settings match").format(r['count']),"#3F7F73"
            else:sub,fg=tr("In one agent"),MUTED
            self.txt(c,16,y+36,sub,11,fg,r["diffs"]!=[],"w",col-24,tag)
            for j,(app,v) in enumerate(r["entries"].items()):
                x=col+(j+.5)*cw
                label=tr("Unknown") if app in self.errors else "—" if not v else tr("Off") if v["off"] else v["type"]
                if v and r["diffs"] and cw>=78:label+="  "+v["variant"]
                color,chip=CHIPS.get(label.split()[0],(MUTED,"#F3F5F6"))
                if v:
                    half=min(cw/2-4,self.f(12,True).measure(label)/self.scale/2+10)
                    self.box(c,x-half,y+13,x+half,y+37,chip,tag)
                self.txt(c,x,y+25,label,12,color,bool(v),"center",tag=tag)
            self.box(c,0,y+ROW-1,w,y+ROW,RULE,tag)
            c.tag_bind(tag,"<Button-1>",lambda _,n=name:(self.select(n),self.table.focus_set()))
            c.tag_bind(tag,"<Double-1>",lambda _,n=name:(self.select(n),self.open_selected()))
            c.tag_bind(tag,"<Button-3>",lambda e,n=name:self.row_menu(e,n))
            if not chosen:
                c.tag_bind(tag,"<Enter>",lambda _,b=bg:c.itemconfigure(b,fill=HOVER))
                c.tag_bind(tag,"<Leave>",lambda _,b=bg:c.itemconfigure(b,fill="white"))
        bottom=HEAD+len(self.visible)*ROW
        if not self.visible:bottom=self.draw_empty(c,w,query)
        c.configure(cursor="",scrollregion=(0,0,self.p(w),self.p(bottom+4)))
    def draw_empty(self,c,w,query):
        y=self.HEAD+34
        if self.rows:
            self.txt(c,w/2,y,tr("No matching servers"),15,MUTED,False,"center")
            parts=[]
            if query:parts.append((tr("Clear search"),lambda:self.search.set("")))
            if self.tab:parts.append((tr("Show all"),lambda:self.switch(0)))
            for k,(text,cmd) in enumerate(parts):
                x=w/2+(k-(len(parts)-1)/2)*130
                self.txt(c,x,y+32,text,13,GREEN,True,"center",tag=f"e{k}")
                self.link(c,f"e{k}",cmd)
            return y+60
        steps=[(bool(self.modes),tr("Connect agents"),
                tr("Adds one mcp-panel gateway entry to the config of each agent you use, such as Claude Code or Codex. Other servers are kept."),
                [(tr("Connect agents →"),self.exposure_dialog)]),
               (False,tr("Add MCP servers"),
                tr("Enter a command or URL, or paste a JSON or TOML sample from public docs to import it."),
                [(tr("＋ Add server →"),lambda:Editor(self)),(tr("Import →"),self.import_dialog),(tr("OAuth server →"),self.oauth_dialog)]),
               (False,tr("Refresh tool lists"),
                tr("Select a server, save its tool list with ‘Manage → Connect & refresh’, then reconnect MCP in the agent."),[])]
        x0=max(24,min(60,w*.06));width=min(w-x0-24,620)
        self.txt(c,x0,y,tr("Get started with MCP Panel"),19,INK,True)
        self.txt(c,x0,y+28,tr("Connect agents and servers in three steps."),12,MUTED)
        y+=62
        for k,(done,title,desc,actions) in enumerate(steps):
            active=not done and all(s[0] for s in steps[:k])
            fill=GREEN if done else (GREEN_BG if active else "#EDF3F4")
            c.create_oval(*map(self.p,(x0,y,x0+28,y+28)),fill=fill,outline="")
            self.txt(c,x0+14,y+14,"✓" if done else str(k+1),13,"white" if done else (GREEN if active else MUTED),True,"center")
            self.txt(c,x0+42,y+14,title+(tr("  ·  done") if done else ""),15,INK if active or done else MUTED,True)
            item=c.create_text(self.p(x0+42),self.p(y+34),text=desc,font=self.f(12),fill=MUTED,anchor="nw",
                               width=self.p(width-42))
            box=c.bbox(item)
            y=(box[3]/self.scale if box else y+52)+10
            x=x0+42
            for n,(text,cmd) in enumerate(actions if not done else []):
                tag=f"s{k}_{n}"
                tw=self.f(13,True).measure(text)/self.scale+22
                if x+tw>w-12:x=x0+42;y+=36
                self.box(c,x,y,x+tw,y+30,GREEN if active and n==0 else GREEN_BG,tag)
                self.txt(c,x+tw/2,y+15,text,13,"white" if active and n==0 else GREEN,True,"center",tag=tag)
                self.link(c,tag,cmd)
                x+=tw+8
            y+=(44 if actions and not done else 14)+12
        return y

    # ---------- detail ----------
    def detail(self):
        key=(self.selected,id(self.rows))
        if key==self.detail_key:return
        self.detail_key=key
        self.side.clear();self.wraps=[]
        body=self.side.inner;p=self.p
        if not self.selected or self.selected not in self.rows:
            box=tk.Frame(body,bg="white");box.pack(fill="x",padx=p(18),pady=p(20))
            self.label(box,tr("Server details"),17,INK,True).pack(anchor="w")
            text=(tr("Select a server to compare its per-agent entries and differences, and edit them directly.")
                  if self.rows else tr("No servers to show yet. Connect an agent, then add a server."))
            self.wrap(box,text,12,MUTED).pack(anchor="w",pady=(p(8),p(14)))
            if not self.rows:
                self.small(box,tr("Connect agents"),self.exposure_dialog,True).pack(anchor="w")
                self.small(box,tr("＋ Add server"),lambda:Editor(self)).pack(anchor="w",pady=p(6))
            self.side.bind_wheel(body)
            return
        r=self.rows[self.selected]
        can_assign=any(v and "index" in v for v in r["entries"].values())
        head=tk.Frame(body,bg="white");head.pack(fill="x",padx=p(18),pady=(p(16),p(4)))
        line=tk.Frame(head,bg="white");line.pack(fill="x")
        self.label(line,tr("{0} / {1} added").format(r['count'], len(FILES)),12,GREEN,True).pack(side="right",anchor="n",pady=p(5))
        self.wrap(line,self.selected,19,INK,True,90).pack(side="left",anchor="w")
        if r["diffs"]:
            reason,fg=tr("Differences  ·  ")+" · ".join(TABS[i] for i in r["sections"]),AMBER
        else:reason,fg=(tr("In one agent") if r["count"]==1 else tr("Registered settings match")),GREEN
        self.wrap(head,reason,12,fg,True).pack(anchor="w",pady=(p(4),0))
        self.wrap(head,r["explanation"] if r["diffs"] else tr("Tool counts come from the saved list. Refresh them in ‘Manage’."),
                  11,MUTED).pack(anchor="w",pady=(p(2),0))
        if can_assign:
            row=tk.Frame(head,bg="white");row.pack(fill="x",pady=(p(10),p(2)))
            self.small(row,tr("Assign agents"),self.assignment_dialog,True).pack(side="left")
        for j,(app,v) in enumerate(r["entries"].items()):
            self.agent_card(body,j,app,v,r,can_assign)
        tk.Frame(body,bg=RULE,height=1).pack(fill="x")
        self.wrap(body,tr("Agents with the same config letter (A, B…) have matching compared settings. Header values, env var values and run arguments are hidden."),
                  11,MUTED,indent=0).pack(anchor="w",padx=p(18),pady=p(12))
        self.side.bind_wheel(body)
    def agent_card(self,body,j,app,v,r,can_assign):
        p=self.p
        tk.Frame(body,bg=RULE,height=1).pack(fill="x")
        card=tk.Frame(body,bg="white");card.pack(fill="x",padx=(p(18),p(14)),pady=p(11))
        top=tk.Frame(card,bg="white");top.pack(fill="x")
        tk.Frame(top,bg=COLORS[j],width=p(5),height=p(18)).pack(side="left",padx=(0,p(8)))
        self.label(top,app,14,INK,True).pack(side="left")
        if v and r["diffs"]:
            tk.Label(top,text=tr("Config ")+v["variant"],font=self.f(11,True),bg=GREEN_BG,fg=GREEN,padx=p(6)).pack(side="left",padx=p(8))
        owned=bool(v and "index" in v)
        add=not v and app in self.modes and can_assign
        connect=not v and app not in self.modes and app not in self.errors
        if owned:
            self.small(top,tr("Manage"),lambda:self.manage(app)).pack(side="right")
            self.small(top,tr("Edit"),lambda:self.edit_server(app),True).pack(side="right",padx=p(5))
        elif add:self.small(top,tr("＋ Add"),lambda:self.assignment_dialog(app),True).pack(side="right")
        elif connect:self.small(top,tr("Connect"),lambda:self.setup_dialog(app),True).pack(side="right")
        else:self.small(top,tr("File location"),lambda:self.reveal(app)).pack(side="right")
        if not v:
            text=self.errors.get(app) or (tr("Not added") if app in self.modes else tr("Agent not connected"))
            self.label(card,text,12,DANGER if app in self.errors else MUTED).pack(anchor="w",pady=(p(6),0))
            return
        off=tr("Off  ·  ") if v["off"] else ""
        self.wrap(card,off+v["type"]+"  ·  "+v["dest"],13,AMBER if v["off"] else INK,indent=0).pack(anchor="w",pady=(p(6),0))
        status=((tr("Indexed tools") if self.modes.get(app) else tr("Shared tools"))+"  ·  "+v["index"] if owned else tr("Direct entry  ·  read-only"))
        self.wrap(card,status+("  ·  "+v["auth"] if v["auth"] else ""),12,MUTED).pack(anchor="w",pady=(p(2),0))
        if v["options"]:self.wrap(card,v["options"],12,MUTED).pack(anchor="w",pady=(p(2),0))
        if v.get("notes"):
            notes=tk.Frame(card,bg=AMBER_BG);notes.pack(fill="x",pady=(p(7),0))
            for note in v["notes"]:
                self.wrap(notes,note,12,AMBER,indent=16).pack(anchor="w",padx=p(8),pady=(p(3),p(3)))
        if owned and r["sections"]:
            row=tk.Frame(card,bg="white");row.pack(fill="x",pady=(p(7),0))
            self.label(row,tr("Edit here"),11,MUTED).pack(side="left",padx=(0,p(6)))
            for sec in r["sections"]:
                b=tk.Label(row,text=TABS[sec]+" ›",font=self.f(11,True),bg="white",fg=GREEN,cursor="hand2")
                b.bind("<Button-1>",lambda _,s=sec:self.edit_server(app,s))
                b.pack(side="left",padx=(0,p(8)))

    def edit_server(self,app,tab=None):
        sections=self.rows[self.selected]["sections"]
        if tab is None:tab=sections[0] if sections else 0
        return Editor(self,CLIENT_BY_APP[app],self.selected,tab=tab,marks=sections)

    # ---------- dialogs ----------
    def assignment_dialog(self, target=None):
        name=self.selected
        expected={}
        try:
            for app in self.modes:
                v=self.rows[name]["entries"][app]
                if not v or "index" in v:
                    expected[CLIENT_BY_APP[app]]=load_profile(PROFILES[app]).get(name)
            sources=[app for app,c in CLIENT_BY_APP.items() if expected.get(c) is not None]
            if not sources:raise ValueError()
        except Exception:
            messagebox.showerror(tr("Assign"),tr("Settings have changed. Refresh and reopen."),parent=self.root)
            return
        win,box=self.dialog(tr("Agent assignment"),padding=20)
        ttk.Label(box,text=name,style="Title.TLabel").pack(anchor="w")
        ttk.Label(box,text=tr("Choose the agents that use this server."),style="Muted.TLabel").pack(anchor="w",pady=(self.p(2),self.p(10)))
        group=ttk.LabelFrame(box,text=tr("  Agents  "),padding=self.p(10))
        group.pack(fill="x")
        choices={}
        for app,client in CLIENT_BY_APP.items():
            old=expected.get(client)
            value=choices[client]=tk.BooleanVar(value=old is not None or target==app)
            state=(tr("Off") if not old.get("enabled",True) else tr("Added")) if old else tr("Unassigned")
            if client not in expected:state=tr("Direct entry or not manageable")
            ttk.Checkbutton(group,text=app+"    ·    "+state,variable=value,
                            state="normal" if client in expected else "disabled").pack(anchor="w",pady=self.p(2))
        ttk.Label(box,text=tr("Check to add, uncheck to remove from that profile. Existing permissions and on/off state are kept."),
                  style="Muted.TLabel",wraplength=self.p(430)).pack(anchor="w",pady=self.p(8))
        ttk.Label(box,text=tr("Settings to copy for new entries"),style="Heading.TLabel").pack(anchor="w",pady=(self.p(6),self.p(4)))
        origin=ttk.Combobox(box,state="readonly",values=sources)
        origin.current(0)
        origin.pack(fill="x")
        ttk.Label(box,text=tr("Run arguments, environment, permissions and OAuth account link are copied together.\nFor servers without a tool list, use Connect & refresh in Manage, then reconnect MCP."),
                  style="Muted.TLabel").pack(anchor="w",pady=self.p(10))
        def submit():
            selected={c for c in expected if choices[c].get()}
            added=[a for a,c in CLIENT_BY_APP.items() if c in selected and not expected[c]]
            removed=[a for a,c in CLIENT_BY_APP.items() if expected.get(c) and c not in selected]
            if not (added or removed):
                win.destroy()
                return
            summary=[]
            if added:summary.append(origin.get()+tr(" settings → add  ·  ")+", ".join(added))
            if removed:summary.append(tr("Remove  ·  ")+", ".join(removed))
            if not messagebox.askyesno(tr("Confirm assignment"),name+"\n\n"+"\n".join(summary),parent=win):return
            try:assign_profiles(name,CLIENT_BY_APP[origin.get()],selected,expected)
            except Exception:
                messagebox.showerror(tr("Assignment failed"),tr("Check for profile changes or duplicate entries, then reopen."),parent=win)
                return
            win.destroy()
            self.search.set("")
            self.switch(0)
            self.refresh()
            if name in self.rows:self.select(name)
        ttk.Button(box,text=tr("Save assignment"),command=submit).pack(side="right")
        ttk.Button(box,text=tr("Cancel"),command=win.destroy).pack(side="right",padx=8)
        return win

    def port_dialog(self):
        win,box=self.dialog(tr("Local ports"))
        ttk.Label(box,text=tr("Local ports"),font=self.f(17,True)).pack(anchor="w")
        ttk.Label(box,text=tr("Active local HTTP and SSE addresses appear automatically. Windows listening status is checked every 30 seconds.\nAn open port doesn't guarantee that MCP connection or auth will succeed."),
                  wraplength=self.p(640)).pack(anchor="w",pady=self.p(8))
        frame=ttk.Frame(box)
        frame.pack(fill="both",expand=True)
        table=ttk.Treeview(frame,columns=(tr("Server"),tr("Address"),tr("Status"),tr("Agents")),show="headings",height=7)
        for col,width in zip(table["columns"],(155,140,80,275)):
            table.heading(col,text=col,anchor="w")
            table.column(col,width=self.p(width),minwidth=self.p(60),anchor="w")
        bar=ttk.Scrollbar(frame,command=table.yview)
        table.configure(yscrollcommand=bar.set)
        bar.pack(side="right",fill="y")
        table.pack(fill="both",expand=True)
        empty=ttk.Label(box)
        empty.pack(anchor="w")
        last=None
        def render():
            nonlocal last
            if last==(self.port_groups,self.port_state):return
            last=(self.port_groups,self.port_state)
            top=table.yview()[0]
            table.delete(*table.get_children())
            for key,apps in self.port_groups.items():
                name,host,_=key
                port,state=self.port_state.get(key,(None,None))
                if ":" in host:host="["+host+"]"
                address=f"{host}:{port}" if port else "—"
                status=local_ports.LABELS[state] if key in self.port_state else tr("Checking")
                table.insert("","end",values=(name,address,status,", ".join(apps)))
            empty.configure(text="" if self.port_groups else tr("No active local ports to show."))
            table.yview_moveto(top)
        def update_table():
            render()
            win.timer=win.after(2000,update_table)
        update_table()
        win.bind("<Destroy>",lambda e:win.after_cancel(win.timer) if e.widget is win else None)
        ttk.Separator(box).pack(fill="x",pady=self.p(10))
        ttk.Label(box,text=tr("Add local ports for STDIO servers"),font=self.f(13,True)).pack(anchor="w")
        ttk.Label(box,text=tr("For each server name, enter a port number or a local JSON file with a top-level port value.\nApplies only to STDIO entries with the same name. Save it empty to stop showing it."),
                  wraplength=self.p(640)).pack(anchor="w",pady=6)
        try:settings=local_ports.load_settings()
        except (OSError,ValueError):
            ttk.Label(box,text=tr("Couldn't read the local port settings file.")).pack(anchor="w")
            return win
        names=sorted(set(settings)|{n for n,r in self.rows.items()
                                   if any(v and v["type"]=="STDIO" for v in r["entries"].values())})
        if not names:return win
        row=ttk.Frame(box)
        row.pack(fill="x")
        select=ttk.Combobox(row,values=names,state="readonly",width=19)
        select.pack(side="left")
        select.set(self.selected if self.selected in names else names[0])
        value=tk.StringVar()
        field=ttk.Entry(row,textvariable=value,width=30)
        field.pack(side="left",fill="x",expand=True,padx=6)
        def show(*_):value.set(str(settings.get(select.get(),"")))
        select.bind("<<ComboboxSelected>>",show)
        show()
        def choose():
            path=filedialog.askopenfilename(parent=win,filetypes=[("JSON","*.json")])
            if path:value.set(path)
        def submit():
            try:local_ports.set_source(select.get(),value.get().strip())
            except (ValueError,OSError):
                messagebox.showerror(tr("Save failed"),tr("Enter a port number from 1 to 65535 or a local JSON path."),parent=win)
                return
            win.destroy()
            self.refresh()
        ttk.Button(row,text=tr("Choose file"),command=choose).pack(side="left")
        ttk.Button(row,text=tr("Save"),command=submit).pack(side="left",padx=(6,0))
        return win

    def setup_dialog(self,app,parent=None):
        client=CLIENT_BY_APP[app]
        win,box=self.dialog(tr("Connect {0}").format(app),parent)
        ttk.Label(box,text=tr("Connect the gateway to {0}").format(app),font=self.f(16,True)).pack(anchor="w")
        path=PROFILES[app]
        try:
            before=path.read_bytes() if path.exists() else None
            count=len(load_profile(path)) if before is not None else 0
        except Exception:
            ttk.Label(box,text=tr("Can't read the profile. Check the file.")).pack(anchor="w")
            return win
        note=(tr("Uses saved servers and permissions. Servers in this profile  ·  {0}").format(count) if before is not None
              else tr("Creates an empty profile. After connecting, add servers with ‘＋ Add server’."))
        ttk.Label(box,text=note+tr("\nAdds only the entry below to the agent config. Other servers are kept."),
                  wraplength=self.p(570)).pack(anchor="w",pady=(self.p(8),self.p(2)))
        ttk.Label(box,text=str(FILES[app]),style="Muted.TLabel",wraplength=self.p(570)).pack(anchor="w",pady=(0,self.p(6)))
        indexed=tk.BooleanVar(value=client in INDEXED_CLIENTS)
        display=tk.Text(box,width=72,height=12,wrap="char",font=self.f(12),relief="flat",
                        highlightthickness=1,highlightbackground=RULE,padx=self.p(8),pady=self.p(6))
        def render():
            display.configure(state="normal")
            display.delete("1.0","end")
            try:
                content=native_snippet(client,indexed.get())
                connect.configure(state="normal")
            except Exception:
                content=tr("Check the gateway executable and profile location.")
                connect.configure(state="disabled")
            display.insert("1.0",content)
            display.configure(state="disabled")
        def submit():
            try:
                if (path.read_bytes() if path.exists() else None)!=before:raise ValueError()
                set_connected(client,True,indexed=indexed.get())
            except Exception:
                messagebox.showerror(tr("Connection failed"),tr("Check the config format, profile changes, duplicate server names or file permissions."),parent=win)
                return
            win.destroy()
            self.refresh()
            if parent:parent.destroy()
        if client in INDEXED_CLIENTS:
            ttk.Checkbutton(box,text=tr("Use Indexed tools  ·  send saved tool lists straight to the agent (recommended)"),
                            variable=indexed,command=render).pack(anchor="w")
        display.pack(fill="both",expand=True,pady=6)
        ttk.Label(box,text=tr("After connecting, reconnect MCP in the agent."),style="Muted.TLabel").pack(side="left")
        connect=ttk.Button(box,text=tr("Connect now"),command=submit)
        connect.pack(side="right")
        ttk.Button(box,text=tr("Cancel"),command=win.destroy).pack(side="right",padx=8)
        render()
        return win

    def exposure_dialog(self):
        win,box=self.dialog(tr("Connect agents"),padding=20)
        ttk.Label(box,text=tr("Agent connection & tool exposure"),font=self.f(17,True)).pack(anchor="w")
        ttk.Label(box,text=tr("Indexed tools let the agent search the saved catalog. Shared tools let the gateway handle searches and calls."),
                  style="Muted.TLabel",wraplength=self.p(520)).pack(anchor="w",pady=(self.p(4),self.p(12)))
        choices={}
        initial={}
        def connection(app):
            if any(initial[c]!=bool(combo.current()) for c,combo in choices.items()):
                messagebox.showinfo(tr("Tool exposure"),tr("Save the exposure change before changing the connection."),parent=win)
                return
            if app not in self.modes:
                self.setup_dialog(app,win)
                return
            try:
                expected=read_config(app)[GATE]
                if not messagebox.askyesno(tr("Disconnect"),tr("Remove the mcp-panel entry from {0}?\nYour profile, sign-ins and other servers will stay in place.").format(app),parent=win):return
                set_connected(CLIENT_BY_APP[app],False,expected=expected)
            except Exception:
                messagebox.showerror(tr("Disconnect failed"),tr("Check the entry and file permissions, then reopen."),parent=win)
                return
            win.destroy()
            self.refresh()
        for app,client in CLIENT_BY_APP.items():
            row=ttk.Frame(box)
            row.pack(fill="x",pady=self.p(4))
            ttk.Label(row,text=app,width=14,font=self.f(13,True)).pack(side="left")
            ttk.Button(row,text=tr("Disconnect") if app in self.modes else tr("Connect"),
                       command=lambda a=app:connection(a)).pack(side="right",padx=(self.p(6),0))
            ttk.Button(row,text=tr("File location"),command=lambda a=app:self.reveal(a)).pack(side="right")
            if app not in self.modes:
                ttk.Label(row,text=self.errors.get(app,tr("Not connected")),style="Muted.TLabel").pack(side="left")
            elif client in INDEXED_CLIENTS:
                combo=choices[client]=ttk.Combobox(row,state="readonly",width=28,values=[tr("Shared tools"),tr("Indexed tools (recommended)")])
                initial[client]=self.modes[app]
                combo.current(int(self.modes[app]))
                combo.pack(side="left")
            else:
                ttk.Label(row,text=tr("Shared tools (recommended)")).pack(side="left")
        ttk.Label(box,text=tr("Exposure changes apply from the next MCP connection. For Indexed tools, review per-tool approvals."),
                  style="Muted.TLabel",wraplength=self.p(520)).pack(anchor="w",pady=self.p(12))
        def submit():
            changes={c:bool(combo.current()) for c,combo in choices.items() if initial[c]!=bool(combo.current())}
            try:
                if changes:configure_exposure(changes, expected=initial)
            except Exception:
                messagebox.showerror(tr("Exposure change failed"),tr("Check the gateway entry format and whether it has changed."),parent=win)
                return
            win.destroy()
            self.refresh()
        ttk.Button(box,text=tr("Config for other clients"),command=self.clients_dialog).pack(side="left")
        ttk.Button(box,text=tr("Local ports"),command=self.port_dialog).pack(side="left",padx=6)
        ttk.Button(box,text=tr("Save"),command=submit).pack(side="right")
        return win

    def table_dialog(self,parent,cols,widths,height,numeric):
        frame=ttk.Frame(parent)
        frame.pack(fill="both",expand=True)
        frame.grid_rowconfigure(0,weight=1);frame.grid_columnconfigure(0,weight=1)
        table=ttk.Treeview(frame,columns=cols,show="headings",height=height,selectmode="browse")
        for i,(header,width) in enumerate(zip(cols,widths)):
            table.heading(header,text=header,anchor="e" if numeric(i) else "w")
            needed=self.f(12,True).measure(header)+self.p(18)
            table.column(header,width=max(needed,self.p(width)),minwidth=max(needed,self.p(40)),stretch=True,anchor="e" if numeric(i) else "w")
        ybar=ttk.Scrollbar(frame,command=table.yview)
        xbar=ttk.Scrollbar(frame,orient="horizontal",command=table.xview)
        table.configure(yscrollcommand=ybar.set,xscrollcommand=xbar.set)
        table.grid(row=0,column=0,sticky="nsew");ybar.grid(row=0,column=1,sticky="ns");xbar.grid(row=1,column=0,sticky="ew")
        return table

    def fit(self,win,width,height):
        sw,sh=win.winfo_screenwidth(),win.winfo_screenheight()
        win.geometry(f"{min(sw-40,self.p(width))}x{min(sh-110,self.p(height))}")

    def usage_dialog(self):
        win=tk.Toplevel(self.root,bg=PAPER)
        win.transient(self.root)
        win.title(tr("MCP Panel  ·  Usage"))
        win.bind("<Escape>",lambda _:win.destroy())
        self.fit(win,980,600)
        center(win,self.root)
        p=self.p
        box=tk.Frame(win,bg=PAPER)
        box.pack(fill="both",expand=True,padx=p(20),pady=p(18))
        row=tk.Frame(box,bg=PAPER)
        row.pack(fill="x")
        title=self.label(row,tr("Gateway calls"),18,INK,True)
        title.pack(side="left")
        period=ttk.Combobox(row,width=11,state="readonly",values=(tr("Today"),tr("Last 7 days"),tr("Last 30 days")))
        period.current(1)
        period.pack(side="right")
        client=ttk.Combobox(row,width=16,state="readonly",values=(tr("All profiles"),*FILES))
        client.current(0)
        client.pack(side="right",padx=p(8))
        totals=self.label(box,"",13,GREEN,True)
        totals.pack(anchor="w",pady=p(12))
        actions=tk.Frame(box,bg=PAPER)
        actions.pack(side="bottom",fill="x",pady=(p(10),0))
        notes=tk.Frame(box,bg=PAPER)
        notes.pack(side="bottom",fill="x")
        for index,line in enumerate((tr("Local dates  ·  searches and denied approvals excluded  ·  Avg time covers downstream server calls only."),
                     tr("Views count filtered or paged responses. Savings compare the original JSON size with all pages sent. Negative values mean more data was sent."))):
            l=self.label(notes,line,12,MUTED);l.configure(justify="left",wraplength=p(900));l.pack(anchor="w",pady=(p(8),0) if index==0 else 0)
        notes.bind("<Configure>",lambda e:[w.configure(wraplength=max(p(200),e.width-p(4))) for w in notes.winfo_children()])
        cols=(tr("Profile"),tr("Server"),tr("Attempts"),tr("Success"),tr("Tool errors"),tr("Unknown result"),tr("Avg ms"),tr("Raw KiB"),tr("View"),tr("Saved KiB"),tr("Search"),tr("Detail"))
        table=self.table_dialog(box,cols,(100,132,54,54,74,74,70,76,48,80,48,48),15,lambda i:i>=2)
        def render(*_):
            table.delete(*table.get_children())
            rows=[]
            missing=[]
            for app,path in PROFILES.items():
                if client.current() and client.get()!=app:continue
                try:
                    stats=operations.summary(path,(1,7,30)[period.current()])
                except Exception:
                    missing.append(app)
                    continue
                for name,data in stats.items():
                    if name == "(전체)":
                        name = tr("(All)")
                    n,e,u=data["calls"],data["errors"],data["uncertain"]
                    rows.append((app,name,n,n-e-u,e,u,data["average_ms"],f'{data["bytes"]/1024:,.1f}',
                                 data["views"],f'{data["saved"]/1024:,.2f}',data["searches"],data["details"]))
            for entry in sorted(rows,key=lambda r:-r[2]):
                table.insert("","end",values=entry)
            counts=[sum(r[i] for r in rows) for i in range(2,6)]
            note=tr("Attempts {:,}     Success {:,}     Tool errors {:,}     Unknown result {:,}").format(*counts)
            if missing:note+=tr("    Unavailable  ")+", ".join(missing)
            totals.configure(text=note if rows or missing else tr("No calls recorded in the selected period."))
        for item in (period,client):item.bind("<<ComboboxSelected>>",render)
        self.button(actions,tr("Pin suggestions"),lambda:self.recommendation_dialog(client.get()),GREEN,"white").pack(side="left")
        self.button(actions,tr("Refresh"),render,SOFT,INK).pack(side="right")
        render()
        return win

    def recommendation_dialog(self, selected=tr("All profiles")):
        win=tk.Toplevel(self.root,bg=PAPER)
        win.title(tr("MCP Panel  ·  Pin suggestions"))
        win.transient(self.root)
        win.bind("<Escape>",lambda _:win.destroy())
        self.fit(win,940,620)
        center(win,self.root)
        p=self.p
        box=tk.Frame(win,bg=PAPER)
        box.pack(fill="both",expand=True,padx=p(20),pady=p(18))
        top=tk.Frame(box,bg=PAPER)
        top.pack(fill="x")
        self.label(top,tr("Pin suggestions"),18,INK,True).pack(side="left")
        period=ttk.Combobox(top,width=10,state="readonly",values=(tr("Last 7 days"),tr("Last 30 days")))
        period.current(1)
        period.pack(side="right")
        client=ttk.Combobox(top,width=15,state="readonly",values=(tr("All profiles"),*FILES))
        client.set(selected)
        client.pack(side="right",padx=p(8))
        summary=self.label(box,"",13,GREEN,True)
        summary.pack(anchor="w",pady=p(10))
        actions=tk.Frame(box,bg=PAPER)
        actions.pack(side="bottom",fill="x",pady=(p(12),0))
        notes=tk.Frame(box,bg=PAPER)
        notes.pack(side="bottom",fill="x")
        self.label(notes,tr("Criteria    used on 2+ days  ·  5+ successes  ·  3+ successes after search  ·  declaration ≤ 1 KiB  ·  current list"),
                   12,INK,True).pack(anchor="w",pady=(p(12),p(4)))
        for line in (tr("After search counts successful runs of the tool in the next request within 2 minutes of a search or detail lookup on the same connection."),
                     tr("Added size is the declaration's estimated o200k_base tokens. Unmeasured items show bytes. Model billing may differ.")):
            self.label(notes,line,12,MUTED).pack(anchor="w")
        for w in notes.winfo_children():w.configure(justify="left")
        notes.bind("<Configure>",lambda e:[w.configure(wraplength=max(p(200),e.width-p(4))) for w in notes.winfo_children()])
        cols=(tr("Profile"),tr("Server"),tr("Read tool"),tr("Success"),tr("Days"),tr("After search"),tr("Direct calls"),tr("Added size"),tr("Verdict"))
        table=self.table_dialog(box,cols,(105,110,164,53,50,67,80,96,112),13,lambda i:3<=i<=7)
        table.tag_configure("Suggested",foreground=GREEN,background="#E5F6F1")
        note=self.label(actions,"",12,MUTED)
        note.pack(side="left")
        records={}
        def chosen():
            keys=table.selection()
            return records.get(keys[0]) if keys else None
        def selection(*_):
            entry=chosen()
            active=bool(entry and (entry[1].pinned or entry[1].status=="Suggested"))
            action.configure(text=tr("Unpin") if entry and entry[1].pinned else tr("Pin"),
                             state="normal" if active else "disabled")
            if entry:
                app,row=entry
                note.configure(text=f"{app}  ·  {row.server}__{row.name}   (+{row.size:,} B)")
        def render(*_):
            table.delete(*table.get_children())
            records.clear()
            missing=[]
            days=(7,30)[period.current()]
            for app,path in PROFILES.items():
                if client.current() and client.get()!=app:continue
                if not path.is_file():continue
                if self.modes.get(app):continue
                try:
                    g=Gateway(path)
                    try:rows=recommendations.candidates(g,days)
                    finally:g.close()
                except Exception:
                    missing.append(app)
                    continue
                for row in rows:
                    records[str(len(records))]=(app,row)
            for key,(app,row) in sorted(records.items(),key=lambda x:(x[1][1].status!="Suggested",
                        not x[1][1].pinned,-x[1][1].discovered,-x[1][1].calls,x[1][1].size)):
                size=tr("{0:,} tokens").format(row.tokens) if row.tokens else f"{row.size:,} B"
                table.insert("","end",iid=key,tags=(row.status,),values=(app,row.server,row.name,row.calls,
                             row.days,row.discovered,row.direct,size,tr(row.status)))
            count=sum(row.status=="Suggested" for _,row in records.values())
            text=tr("{0} suggested    ·    {1} reviewed").format(count, len(records))
            if missing:text+=tr("    Unknown  ")+", ".join(missing)
            elif not records:text+=tr("    Refresh the allowed tool lists in Manage.")
            elif not count:text+=tr("    No more tools to suggest right now.")
            summary.configure(text=text)
            note.configure(text=tr("Suggestions apply to Shared tools only. Indexed tools need no pins."))
            selection()
        def change():
            entry=chosen()
            if not entry:return
            app,row=entry
            verb=tr("Remove") if row.pinned else tr("Apply")
            if not messagebox.askyesno(tr("Pin · ")+verb,
                    tr("{3} pin for {1}__{2} in {0}?\nAlso applies to clients sharing this profile. Per-call approval settings are kept.").format(app, row.server, row.name, verb),parent=win):
                return
            try:apply_recommendation(CLIENT_BY_APP[app],row,(7,30)[period.current()])
            except Exception:
                messagebox.showerror(tr("Change failed"),tr("The profile, tool list or suggestion criteria changed. Check again."),parent=win)
                render()
                return
            self.refresh()
            render()
            note.configure(text=tr("{0}  ·  {1} done. Reconnect MCP to apply.").format(app, verb))
        action=self.button(actions,tr("Pin"),change,GREEN,"white")
        action.pack(side="right")
        self.button(actions,tr("Refresh"),render,SOFT,INK).pack(side="right",padx=p(8))
        table.bind("<<TreeviewSelect>>",selection)
        for widget in (client,period):widget.bind("<<ComboboxSelected>>",render)
        render()
        return win

    def import_dialog(self):
        win,box=self.dialog(tr("Import settings"),padding=16)
        ttk.Label(box,text=tr("Import MCP settings"),style="Title.TLabel").pack(anchor="w")
        ttk.Label(box,text=tr("Paste a JSON or TOML sample from public docs, or open a file. Supports mcpServers, servers, mcp_servers and mcp formats.\nCheck arguments and paths, and use env var references instead of real keys."),
                  style="Muted.TLabel",wraplength=self.p(600)).pack(anchor="w",pady=(self.p(4),self.p(8)))
        area=tk.Text(box,width=68,height=12,wrap="none",font=self.f(13),relief="flat",
                     highlightthickness=1,highlightbackground=FIELD_BORDER,highlightcolor=GREEN,padx=self.p(8),pady=self.p(6))
        area.pack(fill="both",expand=True)
        def preview(file=False):
            try:
                if file:
                    filename=filedialog.askopenfilename(parent=win,title=tr("Open MCP settings"),
                                                       filetypes=[(tr("MCP settings"),"*.json *.toml")])
                    if not filename:return
                    data=import_candidates(Path(filename))
                else:
                    text=area.get("1.0","end").strip()
                    data=import_text(text,toml=not text.startswith("{"))
                if not data[0]:raise ValueError()
            except Exception:
                messagebox.showerror(tr("Import"),tr("No compatible entries. Check the format and unsupported options.\nInline environment values and headers, interactive inputs and URL queries are not imported."),parent=win)
                return
            win.destroy()
            self.import_preview(*data)
        ttk.Button(box,text=tr("Open file…"),command=lambda:preview(True)).pack(side="left",pady=10)
        ttk.Button(box,text=tr("Check pasted settings"),command=preview).pack(side="right",pady=10)
        area.focus_set()
        return win

    def import_preview(self,candidates,skipped):
        win,box=self.dialog(tr("Import servers"))
        ttk.Label(box,text=tr("{0} importable  ·  {1} excluded").format(len(candidates), skipped),font=self.f(15,True)).pack(anchor="w")
        ttk.Label(box,text=tr("Adds only the selected entries, turned off. The source file is kept.\nRun arguments are copied too. Check the source for commands and secrets first."),
                  style="Muted.TLabel",wraplength=self.p(500)).pack(anchor="w",pady=self.p(10))
        ttk.Label(box,text=tr("Server"),style="Heading.TLabel").pack(anchor="w",pady=(0,self.p(3)))
        select=ttk.Combobox(box,state="readonly",values=sorted(candidates))
        select.pack(fill="x")
        dest=ttk.Label(box,text="",wraplength=self.p(490))
        dest.pack(anchor="w",pady=self.p(10))
        def show(*_):
            cfg=candidates[select.get()]
            info=normalize(cfg)
            refs=set(cfg.get("env_vars",[]))|set(cfg.get("env_from",{}).values())|set(cfg.get("env_http_headers",{}).values())
            if cfg.get("bearer_token_env_var"):refs.add(cfg["bearer_token_env_var"])
            msg="  ·  ".join(filter(None,(info["type"],info["dest"],info["options"])))
            if refs:msg+=tr("\nRequired env vars  ·  ")+", ".join(sorted(refs))
            dest.configure(text=msg)
        select.bind("<<ComboboxSelected>>",show)
        select.current(0)
        show()
        ttk.Label(box,text=tr("Add to agents  ·  only connected agents can be selected"),style="Heading.TLabel").pack(anchor="w",pady=(self.p(4),self.p(3)))
        row=ttk.Frame(box)
        row.pack(fill="x")
        choices={}
        for app,path in PROFILES.items():
            try:active=managed(app,read_config(app)) and path.is_file()
            except Exception:active=False
            choices[CLIENT_BY_APP[app]]=var=tk.BooleanVar()
            ttk.Checkbutton(row,text=app,variable=var,state="normal" if active else "disabled").pack(side="left",padx=(0,self.p(8)))
        def submit():
            name=select.get()
            try:
                edit_profiles(name,[k for k,v in choices.items() if v.get()],candidates[name])
            except Exception:
                messagebox.showerror(tr("Save failed"),tr("Check the targets, duplicate names and profiles."),parent=win)
                return
            win.destroy()
            self.search.set("")
            self.switch(0)
            self.refresh()
            self.select(name)
        ttk.Button(box,text=tr("Add turned off"),command=submit).pack(anchor="e",pady=self.p(12))
        return win

    def clients_dialog(self):
        win,box=self.dialog(tr("Other clients"))
        detected=discover_clients()
        ttk.Label(box,text=tr("Config for other clients"),font=self.f(16,True)).pack(anchor="w")
        ttk.Label(box,text=tr("Detected user config  ·  ")+(", ".join(detected) or tr("No additional config files found.")),
                  style="Muted.TLabel",wraplength=self.p(540)).pack(anchor="w",pady=self.p(6))
        ttk.Label(box,text=tr("Choose a target format and a profile to share. Sign-ins and run permissions are shared too."),
                  wraplength=self.p(540)).pack(anchor="w")
        row=ttk.Frame(box)
        row.pack(fill="x",pady=self.p(10))
        target=ttk.Combobox(row,state="readonly",values=[tr("Generic MCP"),*detected,tr("VS Code format")])
        target.current(0)
        target.pack(side="left")
        sources=[app for app,path in PROFILES.items() if path.is_file()]
        selected=ttk.Combobox(row,state="readonly",values=sources)
        selected.pack(side="left",padx=self.p(10))
        display=tk.Text(box,width=68,height=14,wrap="char",font=self.f(12),relief="flat",
                        highlightthickness=1,highlightbackground=RULE,padx=self.p(8),pady=self.p(6))
        display.pack(fill="both",expand=True)
        def render(*_):
            display.configure(state="normal")
            display.delete("1.0","end")
            try:
                display.insert("1.0",snippet(target.get(),CLIENT_BY_APP[selected.get()]))
            except Exception:
                display.insert("1.0",tr("Check the available profiles and the gateway executable."))
            display.configure(state="disabled")
        for item in (target,selected):
            item.bind("<<ComboboxSelected>>",render)
        ttk.Label(box,text=tr("Keep your existing file and merge in only the needed server entries. Nothing is changed automatically."),
                  style="Muted.TLabel",wraplength=self.p(540)).pack(anchor="w",pady=self.p(8))
        def open_import():
            win.destroy()
            self.import_dialog()
        ttk.Button(box,text=tr("Import servers from JSON · TOML"),command=open_import).pack(anchor="w")
        render()
        return win

    def oauth_dialog(self):
        try:oauth_runtime()
        except Exception:
            hint=(tr("Extract the whole ZIP and check the oauth folder next to the executable.") if getattr(sys,"frozen",False)
                  else tr("Check Node.js and the OAuth packages required for source installs."))
            messagebox.showerror(tr("Check OAuth executable"),hint,parent=self.root)
            return
        win,box=self.dialog(tr("Add OAuth server"),padding=22)
        ttk.Label(box,text=tr("Add OAuth server"),style="Title.TLabel").pack(anchor="w")
        ttk.Label(box,text=tr("The selected agents share one sign-in account."),style="Muted.TLabel").pack(anchor="w",pady=(self.p(2),self.p(4)))
        def field(label):
            ttk.Label(box,text=label,style="Heading.TLabel").pack(anchor="w",pady=(self.p(10),self.p(3)))
            entry=ttk.Entry(box,width=52,font=self.f(14))
            entry.pack(fill="x",ipady=self.p(3))
            return entry
        name=field(tr("Name  ·  lowercase letters, digits, - or _"))
        url=field(tr("MCP URL  ·  HTTPS, no keys or query strings"))
        ttk.Label(box,text=tr("Transport"),style="Heading.TLabel").pack(anchor="w",pady=(self.p(10),self.p(3)))
        protocol=ttk.Combobox(box,state="readonly",values=("Streamable HTTP",tr("SSE (legacy)")))
        protocol.current(0)
        protocol.pack(anchor="w")
        group=ttk.LabelFrame(box,text=tr("  Agents  "),padding=self.p(8))
        group.pack(fill="x",pady=self.p(14))
        choices={}
        for app,client in zip(FILES,CLIENTS):
            ready=app in self.modes
            choices[client]=tk.BooleanVar(value=ready)
            ttk.Checkbutton(group,text=app if ready else app+tr(" (not connected)"),variable=choices[client],
                            state="normal" if ready else "disabled").pack(side="left",padx=(0,self.p(10)))
        ttk.Label(box,text=tr("After saving, select the server and sign in via ‘Manage → Connect & refresh’."),style="Muted.TLabel").pack(anchor="w")
        def submit():
            key=name.get().strip()
            try:
                add_oauth(key,url.get().strip(),[c for c,v in choices.items() if v.get()],
                          transport=("http-only","sse-only")[protocol.current()])
            except Exception:
                messagebox.showerror(tr("Add failed"),tr("Check for duplicate names, the HTTPS URL and the selected profiles."),parent=win)
                return
            win.destroy()
            self.search.set("")
            self.switch(0)
            self.refresh()
            self.select(key)
        buttons=ttk.Frame(box);buttons.pack(fill="x",pady=(self.p(14),0))
        ttk.Button(buttons,text=tr("Add to profiles"),command=submit).pack(side="right")
        ttk.Button(buttons,text=tr("Cancel"),command=win.destroy).pack(side="right",padx=self.p(6))
        name.focus_set()
        return win

    def manage(self,app):
        name,path=self.selected,PROFILES[app]
        window=tk.Toplevel(self.root,bg=PAPER)
        window.title(f"MCP Panel  ·  {app}  ·  {name}")
        window.transient(self.root)
        self.fit(window,640,560)
        center(window,self.root)
        window.protocol("WM_DELETE_WINDOW",window.destroy)
        window.bind("<Escape>",lambda _:window.tk.eval(window.protocol("WM_DELETE_WINDOW")))
        body=tk.Frame(window,bg=PAPER)
        body.pack(fill="both",expand=True,padx=self.p(20),pady=self.p(18))
        self.label(body,name,19,INK,True).pack(anchor="w")
        self.label(body,app+tr(" profile  ·  refresh tool lists, turn on/off, edit and copy to other agents"),12,MUTED).pack(anchor="w")
        state=self.label(body,"",12,MUTED)
        state.pack(anchor="w",pady=self.p(6))
        actions=tk.Frame(body,bg=PAPER)
        actions.pack(fill="x",side="bottom",pady=(self.p(14),0))
        book=ttk.Notebook(body)
        book.pack(fill="both",expand=True,pady=(self.p(10),0))
        tools=ttk.Frame(book)
        view=tk.Listbox(tools,relief="flat",font=self.f(13),fg=INK,selectbackground=GREEN)
        scroll=ttk.Scrollbar(tools,command=view.yview)
        history=tk.Listbox(book,relief="flat",font=self.f(13),fg=INK)
        book.add(tools,text=tr("  Tool list  "))
        book.add(history,text=tr("  Recent status  "))
        oauth=ttk.Frame(book,padding=self.p(14))
        if "MCP_REMOTE_CONFIG_DIR" in load_profile(path)[name].get("env",{}):
            book.add(oauth,text=tr("  Shared OAuth  "))
        view.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        view.pack(fill="both",expand=True)
        def update(note=""):
            cfg=load_profile(path)[name]
            server=Server(path,name,cfg)
            cached=server.cached or {}
            enabled=cfg.get("enabled",True)
            toggle.configure(text=tr("Turn off") if enabled else tr("Turn on"))
            check.configure(state="normal" if enabled else "disabled")
            when=datetime.datetime.fromtimestamp(server.stamp/1e9).strftime("%m/%d %H:%M") if server.stamp else tr("Not refreshed")
            state.configure(text=note or tr("{0}  ·  {1}  ·  {2} saved tools  ·  {3}").format(app, tr("Enabled") if enabled else tr("Off"), len(cached), when))
            if "MCP_REMOTE_CONFIG_DIR" in cfg.get("env",{}):render_login()
            view.delete(0,"end")
            for tool in sorted(cached):view.insert("end",tool)
            history.delete(0,"end")
            for event in history_text(path,name,cfg) or [tr("No records yet.")]:
                history.insert("end",event)
            self.refresh()
        def flip():
            configs=load_profile(path)
            cfg=configs[name].copy()
            if cfg.get("enabled",True):
                cfg["enabled"]=False
            else:
                cfg.pop("enabled",None)
            try:
                edit_profiles(name,[CLIENT_BY_APP[app]],cfg,expected=configs[name])
            except Exception:
                messagebox.showerror(tr("Save failed"),tr("Settings have changed. Check again."),parent=window)
                return
            update(tr("Applies from the next request. The tool list may need a reconnect to update."))
        def refresh_tools():
            state.configure(text=tr("Connecting…  OAuth may require browser approval."))
            if str(oauth) in book.tabs():book.tab(oauth,state="disabled")
            check.configure(state="disabled")
            toggle.configure(state="disabled")
            edit.configure(state="disabled")
            clone.configure(state="disabled")
            results=queue.Queue()
            def worker():
                try:
                    gateway=Gateway(path)
                    try:
                        result=gateway.invoke("search_tools",{"server":name,"refresh":True})
                        ok=not result["isError"]
                    finally:gateway.close()
                except Exception:ok=False
                results.put(ok)
            def poll():
                if results.empty():
                    window.after(200,poll)
                    return
                toggle.configure(state="normal")
                edit.configure(state="normal")
                clone.configure(state="normal")
                if str(oauth) in book.tabs():book.tab(oauth,state="normal")
                update(tr("Tool list refreshed") if results.get() else tr("Refresh failed  ·  check that the app is running and signed in."))
            threading.Thread(target=worker,daemon=True).start()
            poll()
        check=self.button(actions,tr("Connect & refresh"),refresh_tools,GREEN,"white")
        check.pack(side="left")
        toggle=self.button(actions,tr("Turn off"),flip,SOFT,INK)
        self.button(actions,tr("Profile location"),lambda:self.reveal(app,path),"white",INK).pack(side="right")
        def open_editor(copy_to):
            window.destroy()
            Editor(self,CLIENT_BY_APP[app],name,copy_to)
        edit=self.button(actions,tr("Edit"),lambda:open_editor(False),SOFT,INK)
        edit.pack(side="left",padx=self.p(8))
        clone=self.button(actions,tr("Copy to other agents"),lambda:open_editor(True),SOFT,INK)
        clone.pack(side="left")
        toggle.pack(side="left",padx=self.p(8))
        def render_login():
            for widget in oauth.winfo_children():widget.destroy()
            def explain(text):
                ttk.Label(oauth,text=text,wraplength=self.p(440),font=self.f(12)).pack(anchor="w",pady=self.p(4))
            try:
                folder,group=shared_login(name,CLIENT_BY_APP[app])
                saved=login_saved(folder)
            except Exception:
                explain(tr("Can't check shared settings. Check the OAuth adapter and profiles."))
                return
            labels=", ".join(a for a,k in CLIENT_BY_APP.items() if k in group)
            explain(tr("Shared-account profiles    ")+labels)
            explain(tr("Local sign-in file found  ·  expiry and approval are checked on connect.") if saved else tr("No saved sign-in file found."))
            explain(tr("Signing in again checks the new account's tool list, then switches the shared profiles together. Servers that are off stay off."))
            explain(tr("Turn off all applies from the next request. Existing sign-in files and provider approvals are kept."))
            def change_login(reconnect):
                title=tr("Sign in again to shared account") if reconnect else tr("Turn off all shared servers")
                prompt=tr("Switch them together after browser approval?") if reconnect else tr("Turn off this server in all shared profiles?")
                if not messagebox.askyesno(title,f"{name}  ·  {labels}\n{prompt}",parent=window):return
                for button in (check,edit,toggle,clone,login,disable):button.configure(state="disabled")
                window.protocol("WM_DELETE_WINDOW",lambda:window.bell())
                state.configure(text=tr("Working…  If signing in, finish approval in the browser."))
                results=queue.Queue()
                def worker():
                    try:update_login(name,group,reconnect=reconnect)
                    except Exception:results.put(False)
                    else:results.put(True)
                def done():
                    if results.empty():
                        window.after(200,done)
                        return
                    window.protocol("WM_DELETE_WINDOW",window.destroy)
                    for button in (edit,toggle,clone):button.configure(state="normal")
                    try:update(tr("Shared settings updated") if results.get() else tr("Change failed  ·  check the approval and any profile changes."))
                    except Exception:window.destroy()
                threading.Thread(target=worker,daemon=True).start()
                done()
            login=ttk.Button(oauth,text=tr("Sign in again"),command=lambda:change_login(True))
            login.pack(anchor="w",pady=self.p(6))
            disable=ttk.Button(oauth,text=tr("Turn off all"),command=lambda:change_login(False))
            disable.pack(anchor="w")
        update()
        return window

    def reveal(self,app,path=None):
        path=path or FILES[app]
        target=['/select,',str(path)] if path.exists() else [str(path.parent)]
        subprocess.Popen([str(Path(os.environ['SystemRoot'])/'explorer.exe'),*target])

if __name__=="__main__":
    try:ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:pass
    main=tk.Tk()
    if "--self-test" in sys.argv:
        if "--expect-language" in sys.argv and i18n.LANGUAGE != sys.argv[sys.argv.index("--expect-language")+1]:
            sys.exit(1)
        if getattr(sys,"frozen",False):oauth_runtime()
        main.withdraw()
    app=Panel(main)
    if "--self-test" in sys.argv:
        main.update_idletasks()
        test=app.usage_dialog()
        test.withdraw()
        app.exposure_dialog().withdraw()
        app.setup_dialog("Codex").withdraw()
        app.port_dialog().withdraw()
        app.import_dialog().withdraw()
        Editor(app).window.withdraw()
        if app.selected and any(v and "index" in v for v in app.rows[app.selected]["entries"].values()):
            app.assignment_dialog().withdraw()
        app.recommendation_dialog().withdraw()
        main.update_idletasks()
        main.destroy()
        sys.exit(0)
    main.mainloop()
