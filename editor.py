"""Profile-only registration and policy editor. Never prefill raw argument or header values."""
import datetime
import json
import ntpath
import re
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from urllib.parse import urlsplit

from manage import CLIENTS, edit_profiles, profile, sync_options
from configuration import TABS, POLICIES, VARIABLE, check_transport
from gateway import Server, load_profile
from ui_kit import PAPER, ScrollFrame, center, install_style

LABELS = dict(zip(CLIENTS, ("Claude Code", "Codex", "Pi", "Antigravity")))
EVENTS = {"indexed":"목록 갱신", "offline":"연결 실패", "success":"호출 성공", "error":"도구 오류",
          "declined":"승인 거절", "uncertain":"결과 확인 필요"}


def history_text(path, name, cfg):
    events = Server(path, name, cfg).history()
    return [datetime.datetime.fromtimestamp(t).strftime("%m/%d  %H:%M:%S    ") + EVENTS.get(k, "기타")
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
        if "command" in cfg:
            args = len(cfg.get("args") or [])
            return "STDIO  ·  " + ntpath.basename(cfg["command"]) + (f"  ·  인수 {args}개" if args else "")
        if "url" in cfg:
            u = urlsplit(cfg["url"])
            return "HTTP  ·  " + (u.hostname or "주소 미확인") + (f":{u.port}" if u.port else "")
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
            self.rows={k:("환경 변수",v) for k,v in old.get("env_http_headers",{}).items()}
            if "bearer_token_env_var" in old:
                self.rows["Authorization"]=("Bearer",old["bearer_token_env_var"])
        else:
            self.rows={k:("직접 입력",v) for k,v in old.get("env",{}).items()}
            self.rows.update({k:("환경 변수",k) for k in old.get("env_vars",[])})
            self.rows.update({k:("환경 변수",v) for k,v in old.get("env_from",{}).items()})
        self.original=self.rows.copy()
        self.frame=box=ttk.Frame(parent)
        ttk.Label(box,text="HTTP 인증 헤더" if http else "서버에 전달할 환경 변수",
                  style="Heading.TLabel").pack(anchor="w")
        note=("헤더 값은 환경 변수에서 읽습니다. Bearer는 토큰 앞에 ‘Bearer ’를 자동으로 붙입니다."
              if http else "경로와 일반 값은 직접 입력합니다. API 키 같은 비밀 값은 환경 변수 이름으로 참조하세요.")
        ttk.Label(box,text=note,style="Muted.TLabel",wraplength=p(560)).pack(anchor="w",pady=(2,8))
        frame=ttk.Frame(box)
        frame.pack(fill="both",expand=True)
        self.table=t=ttk.Treeview(frame,columns=("key","mode","source"),show="headings",
                                  height=6,selectmode="browse")
        for col,label,width in [("key","HTTP 헤더" if http else "변수 이름",175),
                                ("mode","입력 방식",90),("source","참조 변수 / 저장값",165)]:
            t.heading(col,text=label,anchor="w")
            t.column(col,width=p(width),minwidth=p(60),anchor="w")
        bar=ttk.Scrollbar(frame,command=t.yview)
        t.configure(yscrollcommand=bar.set)
        bar.pack(side="right",fill="y")
        t.pack(fill="both",expand=True)
        self.empty=ttk.Label(t,text="등록된 항목이 없습니다.  ‘＋ 추가’를 누르세요.",style="Muted.TLabel",background="white")
        t.bind("<Double-1>",lambda e:self.edit(True) if t.identify_row(e.y) else None)
        t.bind("<Delete>",lambda _:self.remove())
        t.bind("<<TreeviewSelect>>",lambda _:self.states())
        row=ttk.Frame(box)
        row.pack(fill="x",pady=8)
        ttk.Button(row,text="＋ 추가",command=self.edit).pack(side="left")
        self.change=ttk.Button(row,text="수정",command=lambda:self.edit(True))
        self.change.pack(side="left",padx=5)
        self.delete=ttk.Button(row,text="삭제",command=self.remove)
        self.delete.pack(side="left")
        ttk.Label(row,text="저장 전까지 적용되지 않습니다.",style="Muted.TLabel").pack(side="right")
        self.refresh()

    def states(self):
        state="normal" if self.table.selection() else "disabled"
        for b in (self.change,self.delete):b.configure(state=state)

    def refresh(self):
        self.table.delete(*self.table.get_children())
        for i,(key,(kind,source)) in enumerate(self.rows.items()):
            self.table.insert("","end",iid=str(i),values=(key,kind,"••••••" if kind=="직접 입력" else source))
        if self.rows:self.empty.place_forget()
        else:self.empty.place(relx=.5,rely=.55,anchor="center")
        self.states()

    def selected(self):
        sel=self.table.selection()
        if sel:return list(self.rows)[int(sel[0])]

    def remove(self):
        key=self.selected()
        if key and messagebox.askyesno("항목 삭제",key+" 항목을 삭제할까요?",parent=self.frame):
            self.rows.pop(key)
            self.refresh()

    def edit(self,editing=False):
        old=self.selected() if editing else None
        if editing and not old:return
        default="환경 변수" if self.http else "직접 입력"
        kind,value=self.rows.get(old,(default,""))
        win=tk.Toplevel(self.frame,bg=PAPER)
        win.title(("헤더" if self.http else "환경 변수")+(" 수정" if editing else " 추가"))
        win.transient(self.frame.winfo_toplevel())
        box=ttk.Frame(win,padding=16)
        box.pack(fill="both",expand=True)
        name=tk.StringVar(win,old or "")
        mode=tk.StringVar(win,kind)
        source=tk.StringVar(win,value)
        reveal=tk.BooleanVar(win,False)
        ttk.Label(box,text="HTTP 헤더 이름" if self.http else "서버에 전달할 변수 이름",style="Heading.TLabel").pack(anchor="w")
        key=ttk.Entry(box,textvariable=name,width=48)
        key.pack(fill="x",pady=4)
        ttk.Label(box,text="입력 방식",style="Heading.TLabel").pack(anchor="w",pady=(6,0))
        choices=("환경 변수","Bearer") if self.http else ("직접 입력","환경 변수")
        combo=ttk.Combobox(box,state="readonly",values=choices,textvariable=mode)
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
        show=ttk.Checkbutton(row,text="값 표시",variable=reveal,
                             command=lambda:field.configure(show="" if reveal.get() else "•"))
        show.pack(side="left")
        browse=ttk.Button(row,text="폴더 선택",command=choose)
        browse.pack(side="left",padx=6)
        def update(event=None):
            if event:source.set("")
            direct=mode.get()=="직접 입력"
            reveal.set(False)
            field.configure(show="•" if direct else "")
            key.configure(state="readonly" if mode.get()=="Bearer" else "normal")
            if mode.get()=="Bearer":name.set("Authorization")
            for widget in (show,browse):widget.configure(state="normal" if direct else "disabled")
            hint.configure(text="값  ·  프로필에 평문으로 저장됩니다" if direct else "값을 가져올 환경 변수 이름")
        combo.bind("<<ComboboxSelected>>",update)
        update()
        def apply():
            k=name.get().strip()
            value=source.get() if mode.get()=="직접 입력" else source.get().strip()
            draft=self.rows.copy()
            if old:draft.pop(old)
            if (not k or k.casefold()=="mcp_remote_config_dir" or any(k.casefold()==n.casefold() for n in draft)
                    or (not self.http and not VARIABLE.fullmatch(k))
                    or (mode.get()!="직접 입력" and not VARIABLE.fullmatch(value))):
                messagebox.showerror("입력 확인","변수 이름, 예약 이름 또는 중복을 확인하세요.",parent=win)
                return
            draft[k]=(mode.get(),value)
            try:
                check_transport(dict({"url":"https://example.org"} if self.http else {"command":"demo"},
                                     **self.settings(draft)))
            except ValueError as exc:
                messagebox.showerror("입력 확인",str(exc),parent=win)
                return
            self.rows=draft
            self.refresh()
            win.destroy()
        ttk.Button(row,text="적용",command=apply).pack(side="right")
        ttk.Button(row,text="취소",command=win.destroy).pack(side="right",padx=5)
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
            elif mode=="직접 입력":cfg.setdefault("env",{})[k]=value
            elif value==k:cfg.setdefault("env_vars",[]).append(k)
            else:cfg.setdefault("env_from",{})[k]=value
        return cfg


class Editor:
    def __init__(self, panel, client=None, name="", copy_to=False, tab=0, marks=()):
        self.panel, self.client, self.copy_to = panel, client, copy_to
        self.old = load_profile(profile(client))[name] if client else {}
        self.name = name
        p = panel.p
        install_style(panel.root, panel.f, p)
        win = self.window = tk.Toplevel(panel.root, bg=PAPER)
        win.transient(panel.root)
        title = "다른 에이전트에 복사" if copy_to else ("서버 편집" if client else "서버 추가")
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
            context="연결 방식과 대상을 입력하고 등록할 에이전트를 선택하세요. 탭 사이를 오가며 함께 저장합니다."
        ttk.Label(outer,text=context,style="Muted.TLabel",wraplength=p(640)).pack(anchor="w",pady=(2,p(10)))
        buttons = ttk.Frame(outer)
        buttons.pack(side="bottom",fill="x",pady=(p(12),0))
        self.choices = {}
        if not client or copy_to:
            group = ttk.LabelFrame(outer,text="  등록할 에이전트  " if not copy_to else "  복사할 에이전트  ",padding=p(8))
            group.pack(fill="x",pady=(0,p(10)))
            row = ttk.Frame(group)
            row.pack(fill="x")
            ready_any = False
            for key,label in LABELS.items():
                connected = label in panel.modes and profile(key).is_file()
                ready = connected and name not in load_profile(profile(key))
                ready_any |= ready
                opt = self.choices[key] = tk.BooleanVar(value=False)
                text = label if ready else label + ("  (이미 등록)" if connected else "  (미연결)")
                ttk.Checkbutton(row,text=text,variable=opt,state="normal" if ready else "disabled").pack(
                    side="left",padx=(0,p(12)))
            if not ready_any:
                ttk.Label(group,text="선택할 수 있는 에이전트가 없습니다. 메인 창의 ‘에이전트 연결’에서 먼저 연결하세요.",
                          style="Warn.TLabel",wraplength=p(600)).pack(anchor="w",pady=(p(6),0))
        if copy_to:
            ttk.Label(outer,text="기존 등록은 덮어쓰지 않습니다. 실행 인수, 환경 설정과 권한이 함께 복사됩니다.\n"
                      "OAuth 서버는 같은 로그인 계정을 사용합니다.",style="Muted.TLabel").pack(anchor="w")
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
            self.key = field(conn,"이름",name,bool(client),"" if client else "영문, 숫자, - 또는 _ 권장. 에이전트에서 도구 이름 앞에 붙습니다.")
            self.kind = tk.StringVar(value="HTTP" if "url" in self.old else "stdio")
            ttk.Label(conn,text="연결 방식",style="Heading.TLabel").pack(anchor="w",pady=(p(10),0))
            row = ttk.Frame(conn)
            row.pack(fill="x",pady=(p(3),0))
            self.auth = "MCP_REMOTE_CONFIG_DIR" in self.old.get("env",{})
            for kind,text in (("stdio","로컬 실행 (STDIO)"),("HTTP","원격 주소 (HTTP)")):
                ttk.Radiobutton(row,text=text,value=kind,variable=self.kind,
                                state="disabled" if client else "normal").pack(side="left",padx=(0,p(14)))
            keep="  ·  비워 두면 기존 값 유지" if client else ""
            self.destination = field(conn,"실행 명령 또는 서버 URL"+keep,"",self.auth)
            self.params = field(conn,"실행 인수  ·  JSON 배열"+("  ·  []로 모두 지우기" if client else ""),"",self.auth)
            self.hint=ttk.Label(conn,style="Muted.TLabel",wraplength=p(600))
            self.hint.pack(anchor="w",pady=p(5))
            self.summary = field(conn,"도구 검색용 설명",self.old.get("description",""),
                                 note="에이전트가 이 서버를 찾을 때 참고합니다. 선택 사항입니다.")
            self.enabled=tk.BooleanVar(win,self.old.get("enabled",True))
            ttk.Checkbutton(run,text="서버 사용  ·  끄면 다음 요청부터 도구를 사용할 수 없습니다",variable=self.enabled).pack(anchor="w",pady=(p(4),0))
            times=ttk.Frame(run)
            times.pack(fill="x")
            left,right=ttk.Frame(times),ttk.Frame(times)
            left.pack(side="left",fill="x",expand=True,padx=(0,p(8)))
            right.pack(side="left",fill="x",expand=True)
            self.startup=field(left,"시작 제한 시간 (초)",str(self.old.get("startup_timeout_sec",10)))
            self.timeout=field(right,"호출 제한 시간 (초)",str(self.old.get("tool_timeout_sec",120)))
            ttk.Label(run,text="패키지를 처음 설치하는 서버는 시작 제한 시간을 넉넉하게 지정하세요. 기본값은 10초와 120초입니다.",
                      style="Muted.TLabel",wraplength=p(600)).pack(anchor="w",pady=(p(4),0))
            self.cwd=field(run,"작업 디렉터리  ·  STDIO 전용",self.old.get("cwd",""),self.auth)
            def choose_cwd():
                path=filedialog.askdirectory(parent=win)
                if path:
                    self.cwd.delete(0,"end")
                    self.cwd.insert(0,path)
            browse=ttk.Button(run,text="폴더 선택…",command=choose_cwd)
            browse.pack(anchor="w",pady=p(6))
            if self.auth:
                ttk.Label(env,text="공유 OAuth 연결은 메인 창의 서버 ‘관리 → 공유 OAuth’에서 변경하세요.",
                          wraplength=p(600)).pack(anchor="w")
                self.params.configure(state="readonly")
                browse.configure(state="disabled")
                self.hint.configure(text="공유 OAuth 주소와 실행 명령은 고정됩니다.")
            else:
                self.local=Bindings(env,self.old,p=p)
                self.remote=Bindings(env,self.old,True,p=p)
                def change(*_):
                    http=self.kind.get()=="HTTP"
                    self.params.configure(state="disabled" if http else "normal")
                    self.cwd.configure(state="disabled" if http else "normal")
                    browse.configure(state="disabled" if http else "normal")
                    self.destination.title.configure(text=("서버 URL" if http else "실행 명령")+keep)
                    self.hint.configure(text=("HTTPS 또는 로컬 HTTP 주소. 키와 쿼리 문자열은 넣지 말고, 인증은 ‘환경 변수’ 탭에서 설정하세요."
                        if http else '예시   npx  +  ["-y", "패키지명"]      또는      uvx  +  ["패키지명"]'))
                    for form in (self.local,self.remote):form.frame.pack_forget()
                    (self.remote if http else self.local).frame.pack(fill="both",expand=True)
                self.kind.trace_add("write",change)
                change()
            self.restrict = tk.BooleanVar(value="enabled_tools" in self.old)
            ttk.Checkbutton(rules,text="허용 목록의 도구만 실행  ·  빈 목록이면 모두 차단",variable=self.restrict).pack(anchor="w",pady=(p(4),0))
            self.allow = field(rules,"허용할 도구",", ".join(self.old.get("enabled_tools",[])))
            self.block = field(rules,"차단할 도구",", ".join(self.old.get("disabled_tools",[])),note="허용 목록보다 우선합니다.")
            self.confirm = field(rules,"호출할 때마다 확인할 도구",", ".join(self.old.get("confirm_tools",[])),
                                 note="* 는 전체. 승인 창을 닫거나 90초가 지나면 거절됩니다.")
            self.reads = field(rules,"필터·이어 읽기를 허용할 읽기 전용 도구",", ".join(self.old.get("read_tools",[])),note="개별 이름만 지정합니다.")
            self.pins = field(rules,"바로 노출할 읽기 도구  ·  공통 도구 모드 전용",", ".join(self.old.get("pinned_tools",[])),note="선택 사항입니다.")
            if client and panel.modes.get(LABELS[client]):
                self.pins.configure(state="disabled")
                ttk.Label(rules,text="이 에이전트는 개별 검색 방식이라 바로 노출이 필요하지 않습니다.",
                          style="Muted.TLabel").pack(anchor="w",pady=(p(3),0))
            ttk.Label(rules,text="각 이름은 쉼표로 구분합니다. 에이전트 자체의 승인 설정과 별도로 적용됩니다.",
                      style="Muted.TLabel",wraplength=p(600)).pack(anchor="w",pady=p(12))
            for scroll in self.scrolls:scroll.bind_wheel(scroll.inner)

        if client and not copy_to:
            ttk.Button(buttons,text="프로필에서 삭제",command=self.remove).pack(side="left")
            ttk.Button(buttons,text="다른 에이전트에 적용…",command=self.sync).pack(side="left",padx=6)
        ttk.Button(buttons,text="복사" if copy_to else "저장",command=self.submit).pack(side="right")
        ttk.Button(buttons,text="취소",command=self.close).pack(side="right",padx=p(6))
        if not copy_to:
            ttk.Label(buttons,text="Ctrl+S 저장",style="Muted.TLabel").pack(side="right",padx=p(8))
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
                            or any(b.rows for b in drafts))
            return self.build()!=self.old
        except Exception:
            return True

    def close(self):
        try:
            if self.dirty() and not messagebox.askyesno("변경 취소","저장하지 않은 변경 사항을 버리고 닫을까요?",parent=self.window):
                return
        except tk.TclError:
            pass
        self.window.destroy()

    def build(self):
        cfg = self.old.copy()
        dest, params = self.destination.get().strip(), self.params.get().strip()
        if not self.client and not dest:
            raise ValueError("실행 명령 또는 URL을 입력하세요.")
        if not self.auth:
            http=self.kind.get()=="HTTP"
            bindings=self.remote if http else self.local
            if bindings.rows!=bindings.original:
                for k in ("env","env_vars","env_from","env_http_headers","bearer_token_env_var"):
                    cfg.pop(k,None)
                cfg.update(bindings.settings())
            if http:
                if dest:
                    if self.old and dest!=self.old["url"] and (cfg.get("env_http_headers") or cfg.get("bearer_token_env_var")):
                        raise ValueError("주소를 바꾸려면 먼저 기존 인증 헤더를 삭제하고 저장하세요.")
                    cfg["url"]=checked_url(dest)
            else:
                if dest:
                    if self.old and dest!=self.old["command"] and (
                            any(cfg.get(k) for k in ("env","env_vars","env_from")) or (self.old.get("args") and not params)):
                        raise ValueError("명령 변경 전 기존 환경 변수를 제거하고 인수도 다시 입력하세요.")
                    cfg["command"]=dest
                if params:
                    cfg["args"]=json.loads(params)
                    if not isinstance(cfg["args"],list) or not all(isinstance(a,str) for a in cfg["args"]):
                        raise ValueError("실행 인수는 문자열의 JSON 배열이어야 합니다.")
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
                raise ValueError("시간은 0초 초과, 86400초 이하로 입력하세요.") from None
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
            expected={c:v for c,v in possible.items() if v and ("url" in v)==("url" in draft)
                      and ("MCP_REMOTE_CONFIG_DIR" in v.get("env",{}))==self.auth}
            if self.client not in expected or self.old!=expected[self.client]:raise ValueError()
        except Exception:
            messagebox.showerror("확인 필요","입력값이나 원본 변경 여부를 확인하세요.",parent=self.window)
            return
        if len(expected)<2:
            messagebox.showinfo("적용 대상 없음","동일한 방식으로 등록한 다른 에이전트가 없습니다.",parent=self.window)
            return
        win=tk.Toplevel(self.window,bg=PAPER)
        win.title("다른 에이전트에 적용")
        win.transient(self.window)
        box=ttk.Frame(win,padding=16)
        box.pack(fill="both",expand=True)
        ttk.Label(box,text="다른 에이전트에 적용",style="Title.TLabel").pack(anchor="w")
        ttk.Label(box,text="원본 편집을 저장하고 아래에서 선택한 항목만 다른 에이전트에 적용합니다.\n명령, 환경 변수, 인증 설정, 작업 폴더는 복사하지 않습니다.",
                  style="Muted.TLabel").pack(anchor="w",pady=(2,8))
        def checks(choices,parent,side):
            selected={}
            for k,label in choices.items():
                selected[k]=tk.BooleanVar(win,False)
                ttk.Checkbutton(parent,text=label,variable=selected[k]).pack(side=side,anchor="w",padx=4,pady=1)
            return selected
        row=ttk.LabelFrame(box,text="  적용할 에이전트  ",padding=8)
        row.pack(fill="x",pady=(0,8))
        clients=checks({c:LABELS[c] for c in expected if c!=self.client},row,"left")
        labels=dict(zip(("startup_timeout_sec","tool_timeout_sec","enabled",*POLICIES[:-1]),
                        ("시작 제한","호출 제한","사용 여부","허용 목록","차단 목록","개별 승인","읽기 전용 지정")))
        group=ttk.LabelFrame(box,text="  적용할 항목  ",padding=8)
        group.pack(fill="x")
        fields=checks(labels,group,"top")
        def apply():
            targets=[k for k,v in clients.items() if v.get()]
            keys=[k for k,v in fields.items() if v.get()]
            if not targets or not keys:
                messagebox.showinfo("선택 필요","대상과 적용할 항목을 선택하세요.",parent=win)
                return
            lines=[]
            def show(k,cfg):
                if k in POLICIES:return (", ".join(cfg[k]) or "빈 목록") if k in cfg else "미지정"
                if k=="enabled":return "사용" if cfg.get(k,True) else "꺼짐"
                return str(cfg.get(k,10 if k=="startup_timeout_sec" else 120))+"초"
            for c in targets:
                for k in keys:
                    if expected[c].get(k)!=draft.get(k):
                        lines.append(f"{LABELS[c]} · {labels[k]}   {show(k,expected[c])} → {show(k,draft)}")
            if not lines:
                messagebox.showinfo("차이 없음","선택한 항목은 이미 같습니다.",parent=win)
                return
            preview=tk.Toplevel(win,bg=PAPER)
            preview.title("변경 미리보기")
            preview.transient(win)
            from tkinter.scrolledtext import ScrolledText
            view=ScrolledText(preview,width=68,height=14,wrap="word",font=self.panel.f(13),relief="flat")
            view.pack(fill="both",expand=True,padx=12,pady=12)
            view.insert("1.0",f"{self.name}  ·  원본 {LABELS[self.client]} 저장\n\n"+"\n\n".join(lines))
            view.configure(state="disabled")
            def commit():
                try:sync_options(self.name,self.client,targets,keys,expected,draft)
                except Exception:
                    messagebox.showerror("저장 실패","대상이 바뀌었거나 설정이 잘못되었습니다.",parent=preview)
                    return
                self.saved(self.name)
            ttk.Button(preview,text="저장 및 적용",command=commit).pack(side="right",padx=12,pady=8)
            def cancel():
                preview.destroy()
                win.grab_set()
            ttk.Button(preview,text="취소",command=cancel).pack(side="right")
            preview.protocol("WM_DELETE_WINDOW",cancel)
            preview.bind("<Escape>",lambda _:cancel())
            center(preview,win)
            preview.grab_set()
        buttons=ttk.Frame(box)
        buttons.pack(fill="x",pady=(10,0))
        ttk.Button(buttons,text="변경 미리보기",command=apply).pack(side="right")
        ttk.Button(buttons,text="취소",command=win.destroy).pack(side="right",padx=6)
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
            # Only the editor's own Korean validation messages are shown; parser errors may quote input.
            detail = str(exc) if type(exc) is ValueError and re.search("[가-힣]", str(exc)) else ""
            messagebox.showerror("저장 실패",(detail+"\n\n" if detail else "")+"실행 명령, 인수 배열, 환경 변수와 제한 시간을 확인하세요.",parent=self.window)
            return
        except Exception:
            messagebox.showerror("저장 실패","대상, 이름 중복, 권한 및 설정 변경 여부를 확인하세요.",parent=self.window)
            return
        self.saved(name)

    def saved(self,name):
        self.window.destroy()
        self.panel.search.set("")
        self.panel.switch(0)
        self.panel.refresh()
        self.panel.select(name)

    def remove(self):
        if not messagebox.askyesno("등록 삭제",f"{LABELS[self.client]}에서 {self.name} 등록을 삭제할까요?\n"
                                   "다른 프로필과 OAuth 로그인 자료는 유지됩니다.",parent=self.window):
            return
        try:
            edit_profiles(self.name, [self.client], None, expected=self.old)
        except Exception:
            messagebox.showerror("삭제 실패","프로필이 변경됐습니다. 창을 다시 열어 확인하세요.",parent=self.window)
            return
        self.window.destroy()
        self.panel.refresh()
