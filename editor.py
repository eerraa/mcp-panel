"""Profile-only registration and policy editor. Never prefill raw argument or header values."""
import datetime
import json
import ntpath
import re
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from urllib.parse import urlsplit

from manage import CLIENTS, edit_profiles, profile, sync_options
from configuration import TABS, POLICIES, VARIABLE, ValidationError, check_transport, transport_kind
from i18n import tr
from gateway import Server, load_profile
from ui_kit import PAPER, ScrollFrame, center, install_style

LABELS = dict(zip(CLIENTS, ("Claude Code", "Codex", "Pi", "Antigravity")))
EVENTS = {"indexed":tr("Refresh list"), "offline":tr("Connection failed"), "success":tr("Call succeeded"), "error":tr("Tool errors"),
          "declined":tr("Approval denied"), "uncertain":tr("Result needs checking")}


def history_text(path, name, cfg):
    events = Server(path, name, cfg).history()
    return [datetime.datetime.fromtimestamp(t).strftime("%m/%d  %H:%M:%S    ") + EVENTS.get(k, tr("Other"))
            for t,k in events]


def checked_url(value):
    address = urlsplit(value)
    if (not address.hostname or address.username is not None or address.query or address.fragment
            or any(c.isspace() for c in value) or not address.port and address.port is not None):
        raise ValueError()
    return value


def names(value):
    return list(dict.fromkeys(re.split(r"[\s,]+", value.strip()))) if value.strip() else []


def current_target(cfg):
    """A value-free summary of the saved destination: executable name or host only."""
    try:
        if "connection_file" in cfg:
            return tr("Local JSON") + "  ·  " + ntpath.basename(cfg["connection_file"]["path"])
        if "command" in cfg:
            args = len(cfg.get("args") or [])
            return "STDIO  ·  " + ntpath.basename(cfg["command"]) + (tr("  ·  {0} args").format(args) if args else "")
        if "url" in cfg:
            u = urlsplit(cfg["url"])
            return "HTTP  ·  " + (u.hostname or tr("Unknown host")) + (f":{u.port}" if u.port else "")
    except (ValueError, TypeError, AttributeError):
        pass
    return ""


class Bindings:
    """An in-memory draft. The table never displays environment values."""
    def __init__(self, parent, old, http=False, p=None):
        p = p or (lambda n: n)
        self.http=http
        self.rows={}
        if http:
            self.rows={k:("Environment variables",v) for k,v in old.get("env_http_headers",{}).items()}
            if "bearer_token_env_var" in old:
                self.rows["Authorization"]=("Bearer",old["bearer_token_env_var"])
        else:
            self.rows={k:("Direct value",v) for k,v in old.get("env",{}).items()}
            self.rows.update({k:("Environment variables",k) for k in old.get("env_vars",[])})
            self.rows.update({k:("Environment variables",v) for k,v in old.get("env_from",{}).items()})
        self.original=self.rows.copy()
        self.frame=box=ttk.Frame(parent)
        ttk.Label(box,text=tr("HTTP auth headers") if http else tr("Env vars passed to the server"),
                  style="Heading.TLabel").pack(anchor="w")
        note=(tr("Header values are read from env vars. Bearer adds ‘Bearer ’ before the token automatically.")
              if http else tr("Enter paths and plain values directly. Reference secrets such as API keys by env var name."))
        ttk.Label(box,text=note,style="Muted.TLabel",wraplength=p(560)).pack(anchor="w",pady=(2,8))
        frame=ttk.Frame(box)
        frame.pack(fill="both",expand=True)
        self.table=t=ttk.Treeview(frame,columns=("key","mode","source"),show="headings",
                                  height=6,selectmode="browse")
        for col,label,width in [("key",tr("HTTP header") if http else tr("Variable name"),175),
                                ("mode",tr("Input type"),150),("source",tr("Source variable / stored value"),165)]:
            t.heading(col,text=label,anchor="w")
            t.column(col,width=p(width),minwidth=p(60),anchor="w")
        bar=ttk.Scrollbar(frame,command=t.yview)
        t.configure(yscrollcommand=bar.set)
        bar.pack(side="right",fill="y")
        t.pack(fill="both",expand=True)
        self.empty=ttk.Label(t,text=tr("No entries yet.  Click ‘＋ Add’."),style="Muted.TLabel",background="white")
        t.bind("<Double-1>",lambda e:self.edit(True) if t.identify_row(e.y) else None)
        t.bind("<Delete>",lambda _:self.remove())
        t.bind("<<TreeviewSelect>>",lambda _:self.states())
        row=ttk.Frame(box)
        row.pack(fill="x",pady=8)
        ttk.Button(row,text=tr("＋ Add"),command=self.edit).pack(side="left")
        self.change=ttk.Button(row,text=tr("Modify"),command=lambda:self.edit(True))
        self.change.pack(side="left",padx=5)
        self.delete=ttk.Button(row,text=tr("Delete"),command=self.remove)
        self.delete.pack(side="left")
        ttk.Label(row,text=tr("Not applied until you save."),style="Muted.TLabel").pack(side="right")
        self.refresh()

    def states(self):
        state="normal" if self.table.selection() else "disabled"
        for b in (self.change,self.delete):b.configure(state=state)

    def refresh(self):
        self.table.delete(*self.table.get_children())
        for i,(key,(kind,source)) in enumerate(self.rows.items()):
            self.table.insert("","end",iid=str(i),values=(key,tr(kind),"••••••" if kind=="Direct value" else source))
        if self.rows:self.empty.place_forget()
        else:self.empty.place(relx=.5,rely=.55,anchor="center")
        self.states()

    def selected(self):
        sel=self.table.selection()
        if sel:return list(self.rows)[int(sel[0])]

    def remove(self):
        key=self.selected()
        if key and messagebox.askyesno(tr("Delete entry"),tr("Delete the entry for {0}?").format(key),parent=self.frame):
            self.rows.pop(key)
            self.refresh()

    def edit(self,editing=False):
        old=self.selected() if editing else None
        if editing and not old:return
        default="Environment variables" if self.http else "Direct value"
        kind,value=self.rows.get(old,(default,""))
        win=tk.Toplevel(self.frame,bg=PAPER)
        win.title((tr("Header") if self.http else tr("Environment variables"))+(tr(" · Edit") if editing else tr(" · Add")))
        win.transient(self.frame.winfo_toplevel())
        box=ttk.Frame(win,padding=16)
        box.pack(fill="both",expand=True)
        name=tk.StringVar(win,old or "")
        source=tk.StringVar(win,value)
        reveal=tk.BooleanVar(win,False)
        ttk.Label(box,text=tr("HTTP header name") if self.http else tr("Variable name passed to the server"),style="Heading.TLabel").pack(anchor="w")
        key=ttk.Entry(box,textvariable=name,width=48)
        key.pack(fill="x",pady=4)
        ttk.Label(box,text=tr("Input type"),style="Heading.TLabel").pack(anchor="w",pady=(6,0))
        choices=("Environment variables","Bearer") if self.http else ("Direct value","Environment variables")
        combo=ttk.Combobox(box,state="readonly",values=[tr(c) for c in choices])
        combo.current(choices.index(kind))
        def mode():
            return choices[combo.current()]
        combo.pack(fill="x",pady=4)
        hint=ttk.Label(box,style="Heading.TLabel")
        hint.pack(anchor="w",pady=(6,0))
        field=ttk.Entry(box,textvariable=source,exportselection=False)
        field.pack(fill="x",pady=5)
        row=ttk.Frame(box)
        row.pack(fill="x",pady=(4,0))
        def choose():
            path=filedialog.askdirectory(parent=win)
            if path:source.set(path)
        show=ttk.Checkbutton(row,text=tr("Show value"),variable=reveal,
                             command=lambda:field.configure(show="" if reveal.get() else "•"))
        show.pack(side="left")
        browse=ttk.Button(row,text=tr("Choose folder"),command=choose)
        browse.pack(side="left",padx=6)
        def update(event=None):
            if event:source.set("")
            direct=mode()=="Direct value"
            reveal.set(False)
            field.configure(show="•" if direct else "")
            key.configure(state="readonly" if mode()=="Bearer" else "normal")
            if mode()=="Bearer":name.set("Authorization")
            for widget in (show,browse):widget.configure(state="normal" if direct else "disabled")
            hint.configure(text=tr("Value  ·  stored as plain text in the profile") if direct else tr("Env var to read the value from"))
        combo.bind("<<ComboboxSelected>>",update)
        update()
        def apply():
            k=name.get().strip()
            value=source.get() if mode()=="Direct value" else source.get().strip()
            draft=self.rows.copy()
            if old:draft.pop(old)
            if (not k or k.casefold()=="mcp_remote_config_dir" or any(k.casefold()==n.casefold() for n in draft)
                    or (not self.http and not VARIABLE.fullmatch(k))
                    or (mode()!="Direct value" and not VARIABLE.fullmatch(value))):
                messagebox.showerror(tr("Check input"),tr("Check the variable name, reserved names or duplicates."),parent=win)
                return
            draft[k]=(mode(),value)
            try:
                check_transport(dict({"url":"https://example.org"} if self.http else {"command":"demo"},
                                     **self.settings(draft)))
            except ValidationError as exc:
                messagebox.showerror(tr("Check input"),str(exc),parent=win)
                return
            self.rows=draft
            self.refresh()
            win.destroy()
        ttk.Button(row,text=tr("Apply"),command=apply).pack(side="right")
        ttk.Button(row,text=tr("Cancel"),command=win.destroy).pack(side="right",padx=5)
        win.bind("<Escape>",lambda _:win.destroy())
        win.bind("<Return>",lambda _:apply())
        center(win,self.frame.winfo_toplevel())
        win.grab_set()
        (field if editing else key).focus_set()
        return win

    def settings(self,rows=None):
        cfg={}
        for k,(mode,value) in (self.rows if rows is None else rows).items():
            if mode=="Bearer":cfg["bearer_token_env_var"]=value
            elif self.http:cfg.setdefault("env_http_headers",{})[k]=value
            elif mode=="Direct value":cfg.setdefault("env",{})[k]=value
            elif value==k:cfg.setdefault("env_vars",[]).append(k)
            else:cfg.setdefault("env_from",{})[k]=value
        return cfg


class ConnectionFields:
    """Edit selectors only. The form never opens the service's file."""
    def __init__(self, parent, auth_parent, spec, field, p):
        self.frame = box = ttk.Frame(parent)
        self.auth_frame = auth = ttk.Frame(auth_parent)
        self.path = field(box, tr("Local JSON file"), spec.get("path",""),
                          note=tr("Choose the service's own file. It can be missing while the app is closed."))
        def choose():
            path = filedialog.askopenfilename(parent=box.winfo_toplevel(),filetypes=[("JSON","*.json")])
            if path:
                self.path.delete(0,"end")
                self.path.insert(0,path)
        ttk.Button(box,text=tr("Choose file"),command=choose).pack(anchor="w",pady=p(4))
        def radios(frame, options, value):
            var = tk.StringVar(frame,value)
            row = ttk.Frame(frame)
            row.pack(fill="x",pady=p(4))
            for key,label in options:
                ttk.Radiobutton(row,text=label,variable=var,value=key).pack(side="left",padx=(0,p(10)))
            return var
        self.source = radios(box,[("port",tr("Port field")),("url",tr("Full URL field"))],
                             "url" if "url" in spec else "port")
        self.pointer = field(box,tr("JSON pointer"),spec.get("url",spec.get("port","/port")),
                             note=tr("Examples: /port or /server/url. Only loopback addresses are allowed."))
        self.endpoint = field(box,tr("HTTP path for port mode"),spec.get("endpoint","/mcp"))
        self.endpoint_default = "endpoint" in spec
        ttk.Label(box,text=tr("Set authentication in the next tab."),style="Muted.TLabel").pack(anchor="w",pady=p(6))
        ttk.Label(auth,text=tr("Authentication from the same JSON file"),style="Heading.TLabel").pack(anchor="w")
        self.mode = radios(auth,[("none",tr("No authentication")),("bearer","Bearer"),("header",tr("Custom header"))],
                           "header" if "header" in spec else "bearer" if "token" in spec else "none")
        self.token = field(auth,tr("Token field"),spec.get("token","/token"),
                           note=tr("Enter the JSON pointer, never the token itself."))
        self.header = field(auth,tr("Header name"),spec.get("header","X-API-Key"),
                            note=tr("Custom headers send the value as written. Bearer adds the prefix automatically."))
        def update(*_):
            self.endpoint.configure(state="normal" if self.source.get()=="port" else "disabled")
            self.token.configure(state="disabled" if self.mode.get()=="none" else "normal")
            self.header.configure(state="normal" if self.mode.get()=="header" else "disabled")
        for var in (self.source,self.mode):
            var.trace_add("write",update)
        update()

    def settings(self):
        source = self.source.get()
        result = {"path":self.path.get().strip(),source:self.pointer.get().strip()}
        if source == "port" and (self.endpoint_default or self.endpoint.get().strip() != "/mcp"):
            result["endpoint"] = self.endpoint.get().strip()
        if self.mode.get() != "none":
            result["token"] = self.token.get().strip()
        if self.mode.get() == "header":
            result["header"] = self.header.get().strip()
        return result


class Editor:
    def __init__(self, panel, client=None, name="", copy_to=False, tab=0, marks=()):
        self.panel, self.client, self.copy_to = panel, client, copy_to
        self.old = load_profile(profile(client))[name] if client else {}
        self.name = name
        p = panel.p
        install_style(panel.root, panel.f, p)
        win = self.window = tk.Toplevel(panel.root, bg=PAPER)
        win.transient(panel.root)
        title = tr("Copy to other agents") if copy_to else (tr("Edit server") if client else tr("Add server"))
        win.title("MCP Panel  ·  " + title)
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        if not copy_to:
            win.geometry(f"{min(sw-40,p(700))}x{min(sh-110,p(700))}")
        win.minsize(min(sw-40,p(520)), min(sh-110,p(420)))
        outer = ttk.Frame(win, padding=(p(20),p(16),p(20),p(14)))
        outer.pack(fill="both", expand=True)
        ttk.Label(outer,text=title,font=panel.f(19,True)).pack(anchor="w")
        if client:
            context=f"{LABELS[client]}   ·   {name}"
            if not copy_to and current_target(self.old):context+="   ·   "+current_target(self.old)
        else:
            context=tr("Enter the connection type and target, then choose agents to add it to. All tabs are saved together.")
        ttk.Label(outer,text=context,style="Muted.TLabel",wraplength=p(640)).pack(anchor="w",pady=(2,p(10)))
        buttons = ttk.Frame(outer)
        buttons.pack(side="bottom",fill="x",pady=(p(12),0))
        self.choices = {}
        if not client or copy_to:
            group = ttk.LabelFrame(outer,text=tr("  Add to agents  ") if not copy_to else tr("  Copy to agents  "),padding=p(8))
            group.pack(fill="x",pady=(0,p(10)))
            row = ttk.Frame(group)
            row.pack(fill="x")
            ready_any = False
            for i,(key,label) in enumerate(LABELS.items()):
                connected = label in panel.modes and profile(key).is_file()
                ready = connected and name not in load_profile(profile(key))
                ready_any |= ready
                opt = self.choices[key] = tk.BooleanVar(value=False)
                text = label if ready else label + (tr("  (already added)") if connected else tr("  (not connected)"))
                ttk.Checkbutton(row,text=text,variable=opt,state="normal" if ready else "disabled").grid(
                    row=i//2,column=i%2,sticky="w",padx=(0,p(12)))
            if not ready_any:
                ttk.Label(group,text=tr("No agents to choose. First connect one via ‘Connect agents’ in the main window."),
                          style="Warn.TLabel",wraplength=p(600)).pack(anchor="w",pady=(p(6),0))
        if copy_to:
            ttk.Label(outer,text=tr("Existing entries are not overwritten. Run arguments, environment and permissions are copied together.\nOAuth servers use the same sign-in account."),style="Muted.TLabel").pack(anchor="w")
        else:
            self.book = book = ttk.Notebook(outer)
            book.pack(fill="both",expand=True)
            pages=[]
            self.scrolls=[]
            for i,label in enumerate(TABS):
                page=ttk.Frame(book)
                scroll=ScrollFrame(page,PAPER,p(17))
                scroll.pack(fill="both",expand=True)
                content=ttk.Frame(scroll.inner,padding=(p(14),p(10),p(14),p(10)))
                content.pack(fill="both",expand=True)
                self.scrolls.append(scroll)
                pages.append(content)
                book.add(page,text=("  ● " if i in marks else "  ")+label+"  ")
            conn,env,run,rules=pages
            book.select(tab)
            def field(parent, label, value="", readonly=False, note=""):
                title=ttk.Label(parent,text=label,style="Heading.TLabel")
                title.pack(anchor="w",pady=(p(8),0))
                if note:ttk.Label(parent,text=note,style="Muted.TLabel",wraplength=p(600)).pack(anchor="w")
                widget = ttk.Entry(parent,width=56,font=panel.f(13))
                widget.insert(0,value)
                if readonly:
                    widget.configure(state="readonly")
                widget.pack(fill="x",ipady=p(3),pady=(p(3),0))
                widget.title=title
                return widget
            self.key = field(conn,tr("Name"),name,bool(client),"" if client else tr("Letters, digits, - or _ recommended. Used as the tool name prefix in agents."))
            self.kind = tk.StringVar(value=transport_kind(self.old))
            ttk.Label(conn,text=tr("Connection type"),style="Heading.TLabel").pack(anchor="w",pady=(p(10),0))
            row = ttk.Frame(conn)
            row.pack(fill="x",pady=(p(3),0))
            self.auth = "MCP_REMOTE_CONFIG_DIR" in self.old.get("env",{})
            for kind,text in (("stdio",tr("Local process (STDIO)")),("HTTP",tr("Remote URL (HTTP)")),("JSON",tr("Local JSON"))):
                ttk.Radiobutton(row,text=text,value=kind,variable=self.kind,
                                state="disabled" if client else "normal").pack(side="left",padx=(0,p(14)))
            keep=tr("  ·  leave blank to keep current") if client else ""
            target=ttk.Frame(conn)
            target.pack(fill="x")
            basic=ttk.Frame(target)
            basic.pack(fill="x")
            self.destination = field(basic,tr("Command or server URL")+keep,"",self.auth)
            self.params = field(basic,tr("Run arguments  ·  JSON array")+(tr("  ·  [] clears all") if client else ""),"",self.auth)
            self.hint=ttk.Label(basic,style="Muted.TLabel",wraplength=p(600))
            self.hint.pack(anchor="w",pady=p(5))
            self.summary = field(conn,tr("Description for tool search"),self.old.get("description",""),
                                 note=tr("Helps agents find this server. Optional."))
            self.enabled=tk.BooleanVar(win,self.old.get("enabled",True))
            ttk.Checkbutton(run,text=tr("Enable server  ·  when off, its tools are unavailable from the next request"),variable=self.enabled).pack(anchor="w",pady=(p(4),0))
            times=ttk.Frame(run)
            times.pack(fill="x")
            left,right=ttk.Frame(times),ttk.Frame(times)
            left.pack(side="left",fill="x",expand=True,padx=(0,p(8)))
            right.pack(side="left",fill="x",expand=True)
            self.startup=field(left,tr("Startup timeout (s)"),str(self.old.get("startup_timeout_sec",10)))
            self.timeout=field(right,tr("Call timeout (s)"),str(self.old.get("tool_timeout_sec",120)))
            ttk.Label(run,text=tr("Give servers that install packages on first run a generous startup timeout. Defaults are 10 s and 120 s."),
                      style="Muted.TLabel",wraplength=p(600)).pack(anchor="w",pady=(p(4),0))
            self.cwd=field(run,tr("Working directory  ·  STDIO only"),self.old.get("cwd",""),self.auth)
            def choose_cwd():
                path=filedialog.askdirectory(parent=win)
                if path:
                    self.cwd.delete(0,"end")
                    self.cwd.insert(0,path)
            browse=ttk.Button(run,text=tr("Choose folder…"),command=choose_cwd)
            browse.pack(anchor="w",pady=p(6))
            if self.auth:
                ttk.Label(env,text=tr("Change the shared OAuth link in the main window under ‘Manage → Shared OAuth’."),
                          wraplength=p(600)).pack(anchor="w")
                self.params.configure(state="readonly")
                browse.configure(state="disabled")
                self.hint.configure(text=tr("Shared OAuth URL and command are fixed."))
            else:
                self.local=Bindings(env,self.old,p=p)
                self.remote=Bindings(env,self.old,True,p=p)
                self.file=ConnectionFields(target,env,self.old.get("connection_file",{}),field,p)
                self.file_initial=self.file.settings()
                env_tab=book.tab(1,"text")
                def change(*_):
                    http=self.kind.get()=="HTTP"
                    dynamic=self.kind.get()=="JSON"
                    book.tab(1,text=env_tab.replace(TABS[1],tr("Authentication")) if dynamic else env_tab)
                    for frame in (basic,self.file.frame,self.local.frame,self.remote.frame,self.file.auth_frame):
                        frame.pack_forget()
                    (self.file.frame if dynamic else basic).pack(fill="x")
                    (self.file.auth_frame if dynamic else self.remote.frame if http else self.local.frame).pack(fill="both",expand=True)
                    for widget in (self.cwd,browse):
                        widget.configure(state="disabled" if http or dynamic else "normal")
                    self.params.configure(state="disabled" if http else "normal")
                    self.destination.title.configure(text=(tr("Server URL") if http else tr("Command"))+keep)
                    self.hint.configure(text=(tr("HTTPS or local HTTP URL. Omit keys and query strings. Set up authentication in the ‘Environment variables’ tab.")
                        if http else tr("Example   npx  +  [\"-y\", \"package\"]      or      uvx  +  [\"package\"]")))
                self.kind.trace_add("write",change)
                change()
            self.restrict = tk.BooleanVar(value="enabled_tools" in self.old)
            ttk.Checkbutton(rules,text=tr("Run only allowlisted tools  ·  an empty list blocks all"),variable=self.restrict).pack(anchor="w",pady=(p(4),0))
            self.allow = field(rules,tr("Allowed tools"),", ".join(self.old.get("enabled_tools",[])))
            self.block = field(rules,tr("Blocked tools"),", ".join(self.old.get("disabled_tools",[])),note=tr("Takes priority over the allowlist."))
            self.confirm = field(rules,tr("Tools to confirm on every call"),", ".join(self.old.get("confirm_tools",[])),
                                 note=tr("* means all. Denied if the approval window is closed or after 90 seconds."))
            self.reads = field(rules,tr("Read-only tools for filtering and paging"),", ".join(self.old.get("read_tools",[])),note=tr("Exact names only."))
            self.pins = field(rules,tr("Read tools to pin  ·  Shared tools mode only"),", ".join(self.old.get("pinned_tools",[])),note=tr("Optional."))
            if client and panel.modes.get(LABELS[client]):
                self.pins.configure(state="disabled")
                ttk.Label(rules,text=tr("This agent uses Indexed tools, so pinning isn't needed."),
                          style="Muted.TLabel").pack(anchor="w",pady=(p(3),0))
            ttk.Label(rules,text=tr("Separate names with commas. Applied separately from the agent's own approval settings."),
                      style="Muted.TLabel",wraplength=p(600)).pack(anchor="w",pady=p(12))
            for scroll in self.scrolls:scroll.bind_wheel(scroll.inner)

        if client and not copy_to:
            ttk.Button(buttons,text=tr("Delete from profile"),command=self.remove).pack(side="left")
            ttk.Button(buttons,text=tr("Apply to other agents…"),command=self.sync).pack(side="left",padx=6)
        ttk.Button(buttons,text=tr("Copy") if copy_to else tr("Save"),command=self.submit).pack(side="right")
        ttk.Button(buttons,text=tr("Cancel"),command=self.close).pack(side="right",padx=p(6))
        if not copy_to:
            ttk.Label(buttons,text=tr("Ctrl+S Save"),style="Muted.TLabel").pack(side="right",padx=p(8))
        win.bind("<Escape>",lambda e:self.close() if e.widget.winfo_toplevel() is win else None)
        win.bind("<Control-s>",lambda _:self.submit())
        win.protocol("WM_DELETE_WINDOW",self.close)
        center(win,panel.root)
        if not client and not copy_to:self.key.focus_set()

    def dirty(self):
        if self.copy_to:return False
        try:
            if not self.client:
                drafts=[] if self.auth else [self.local,self.remote]
                return bool(self.key.get().strip() or self.destination.get().strip() or self.params.get().strip()
                            or any(b.rows for b in drafts) or self.file.settings()!=self.file_initial)
            return self.build()!=self.old
        except Exception:
            return True

    def close(self):
        try:
            if self.dirty() and not messagebox.askyesno(tr("Discard changes"),tr("Discard unsaved changes and close?"),parent=self.window):
                return
        except tk.TclError:
            pass
        self.window.destroy()

    def build(self):
        cfg = self.old.copy()
        dest, params = self.destination.get().strip(), self.params.get().strip()
        dynamic=self.kind.get()=="JSON"
        if not self.client and not dest and not dynamic:
            raise ValidationError(tr("Enter a command or URL."))
        if dynamic:
            cfg["connection_file"]=self.file.settings()
        elif not self.auth:
            http=self.kind.get()=="HTTP"
            bindings=self.remote if http else self.local
            if bindings.rows!=bindings.original:
                for k in ("env","env_vars","env_from","env_http_headers","bearer_token_env_var"):
                    cfg.pop(k,None)
                cfg.update(bindings.settings())
            if http:
                if dest:
                    if self.old and dest!=self.old["url"] and (cfg.get("env_http_headers") or cfg.get("bearer_token_env_var")):
                        raise ValidationError(tr("To change the URL, first delete the existing auth headers and save."))
                    cfg["url"]=checked_url(dest)
            else:
                if dest:
                    if self.old and dest!=self.old["command"] and (
                            any(cfg.get(k) for k in ("env","env_vars","env_from")) or (self.old.get("args") and not params)):
                        raise ValidationError(tr("Before changing the command, remove existing env vars and re-enter the arguments."))
                    cfg["command"]=dest
                if params:
                    cfg["args"]=json.loads(params)
                    if not isinstance(cfg["args"],list) or not all(isinstance(a,str) for a in cfg["args"]):
                        raise ValidationError(tr("Run arguments must be a JSON array of strings."))
                if self.cwd.get()!=self.old.get("cwd",""):
                    if self.cwd.get().strip():cfg["cwd"]=self.cwd.get().strip()
                    else:cfg.pop("cwd",None)
        if self.summary.get()!=self.old.get("description",""):
            cfg["description"]=self.summary.get().strip()
        if self.enabled.get()!=self.old.get("enabled",True):
            cfg["enabled"]=self.enabled.get()
        for key,entry,default in (("startup_timeout_sec",self.startup,10),("tool_timeout_sec",self.timeout,120)):
            try:
                seconds=float(entry.get())
                if not 0<seconds<=86400:raise ValueError()
            except ValueError:
                raise ValidationError(tr("Enter a time over 0 and up to 86400 seconds.")) from None
            if seconds!=self.old.get(key,default):
                cfg[key]=int(seconds) if seconds.is_integer() else seconds
        for key,entry in zip(POLICIES,(self.allow,self.block,self.confirm,self.reads,self.pins)):
            if key=="enabled_tools" and not self.restrict.get():
                cfg.pop(key,None)
            elif entry.get()!= ", ".join(self.old.get(key,[])) or (key=="enabled_tools" and key not in cfg):
                if key=="enabled_tools" or entry.get().strip():cfg[key]=names(entry.get())
                else:cfg.pop(key,None)
        check_transport(cfg)
        return cfg

    def sync(self):
        try:
            draft=self.build()
            possible={c:load_profile(profile(c)).get(self.name) for c,a in LABELS.items() if a in self.panel.modes}
            expected={c:v for c,v in possible.items() if v and transport_kind(v)==transport_kind(draft)
                      and ("MCP_REMOTE_CONFIG_DIR" in v.get("env",{}))==self.auth}
            if self.client not in expected or self.old!=expected[self.client]:raise ValueError()
        except Exception:
            messagebox.showerror(tr("Needs review"),tr("Check the input or whether the source has changed."),parent=self.window)
            return
        if len(expected)<2:
            messagebox.showinfo(tr("No targets"),tr("No other agents have this server registered the same way."),parent=self.window)
            return
        win=tk.Toplevel(self.window,bg=PAPER)
        win.title(tr("Apply to other agents"))
        win.transient(self.window)
        box=ttk.Frame(win,padding=16)
        box.pack(fill="both",expand=True)
        ttk.Label(box,text=tr("Apply to other agents"),style="Title.TLabel").pack(anchor="w")
        ttk.Label(box,text=tr("Saves the source edit and applies only the items selected below to other agents.\nCommand, env vars, auth settings and working folder are not copied."),
                  style="Muted.TLabel").pack(anchor="w",pady=(2,8))
        def checks(choices,parent,side):
            selected={}
            for k,label in choices.items():
                selected[k]=tk.BooleanVar(win,False)
                ttk.Checkbutton(parent,text=label,variable=selected[k]).pack(side=side,anchor="w",padx=4,pady=1)
            return selected
        row=ttk.LabelFrame(box,text=tr("  Apply to agents  "),padding=8)
        row.pack(fill="x",pady=(0,8))
        clients=checks({c:LABELS[c] for c in expected if c!=self.client},row,"left")
        labels=dict(zip(("startup_timeout_sec","tool_timeout_sec","enabled",*POLICIES[:-1]),
                        (tr("Startup timeout"),tr("Call timeout"),tr("Server enabled"),tr("Allowlist"),tr("Blocklist"),tr("Per-call approval"),tr("Read-only tools"))))
        group=ttk.LabelFrame(box,text=tr("  Items to apply  "),padding=8)
        group.pack(fill="x")
        fields=checks(labels,group,"top")
        def apply():
            targets=[k for k,v in clients.items() if v.get()]
            keys=[k for k,v in fields.items() if v.get()]
            if not targets or not keys:
                messagebox.showinfo(tr("Selection needed"),tr("Select targets and items to apply."),parent=win)
                return
            lines=[]
            def show(k,cfg):
                if k in POLICIES:return (", ".join(cfg[k]) or tr("Empty list")) if k in cfg else tr("Not set")
                if k=="enabled":return tr("On") if cfg.get(k,True) else tr("Off")
                return str(cfg.get(k,10 if k=="startup_timeout_sec" else 120))+tr("s")
            for c in targets:
                for k in keys:
                    if expected[c].get(k)!=draft.get(k):
                        lines.append(f"{LABELS[c]} · {labels[k]}   {show(k,expected[c])} → {show(k,draft)}")
            if not lines:
                messagebox.showinfo(tr("No differences"),tr("The selected items are already the same."),parent=win)
                return
            preview=tk.Toplevel(win,bg=PAPER)
            preview.title(tr("Preview changes"))
            preview.transient(win)
            from tkinter.scrolledtext import ScrolledText
            view=ScrolledText(preview,width=68,height=14,wrap="word",font=self.panel.f(13),relief="flat")
            view.pack(fill="both",expand=True,padx=12,pady=12)
            view.insert("1.0",tr("{0}  ·  save source {1}\n\n").format(self.name, LABELS[self.client])+"\n\n".join(lines))
            view.configure(state="disabled")
            def commit():
                try:sync_options(self.name,self.client,targets,keys,expected,draft)
                except Exception:
                    messagebox.showerror(tr("Save failed"),tr("The target changed or the settings are invalid."),parent=preview)
                    return
                self.saved(self.name)
            ttk.Button(preview,text=tr("Save & apply"),command=commit).pack(side="right",padx=12,pady=8)
            def cancel():
                preview.destroy()
                win.grab_set()
            ttk.Button(preview,text=tr("Cancel"),command=cancel).pack(side="right")
            preview.protocol("WM_DELETE_WINDOW",cancel)
            preview.bind("<Escape>",lambda _:cancel())
            center(preview,win)
            preview.grab_set()
        buttons=ttk.Frame(box)
        buttons.pack(fill="x",pady=(10,0))
        ttk.Button(buttons,text=tr("Preview changes"),command=apply).pack(side="right")
        ttk.Button(buttons,text=tr("Cancel"),command=win.destroy).pack(side="right",padx=6)
        win.bind("<Escape>",lambda e:win.destroy() if e.widget.winfo_toplevel() is win else None)
        center(win,self.window)
        win.grab_set()
        return win

    def submit(self):
        try:
            name = self.name if self.client else self.key.get().strip()
            config = self.old if self.copy_to else self.build()
            targets = [c for c, selected in self.choices.items() if selected.get()]
            editing = self.client and not self.copy_to
            edit_profiles(name, [self.client] if editing else targets, config,
                          expected=self.old if editing else None)
        except (ValueError,TypeError,KeyError) as exc:
            # Parser errors can quote input in either language.
            detail = str(exc) if isinstance(exc, ValidationError) else ""
            messagebox.showerror(tr("Save failed"),(detail+"\n\n" if detail else "")+tr("Check the command, arguments array, env vars and timeouts."),parent=self.window)
            return
        except Exception:
            messagebox.showerror(tr("Save failed"),tr("Check targets, duplicate names, permissions and setting changes."),parent=self.window)
            return
        self.saved(name)

    def saved(self,name):
        self.window.destroy()
        self.panel.search.set("")
        self.panel.switch(0)
        self.panel.refresh()
        self.panel.select(name)

    def remove(self):
        if not messagebox.askyesno(tr("Remove server"),tr("Remove {1} from {0}?\nOther profiles and OAuth sign-in data are kept.").format(LABELS[self.client], self.name),parent=self.window):
            return
        try:
            edit_profiles(self.name, [self.client], None, expected=self.old)
        except Exception:
            messagebox.showerror(tr("Delete failed"),tr("The profile has changed. Reopen the window to check."),parent=self.window)
            return
        self.window.destroy()
        self.panel.refresh()
