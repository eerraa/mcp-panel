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
    env = v.get("env") or {}
    if not isinstance(env,dict):raise ValueError("Invalid environment.")
    off = v.get("enabled") is False or v.get("disabled") is True
    auth = []
    for k,label in [("headersHelper","동적 헤더"),("env_http_headers","환경 변수 헤더"),
                    ("bearer_token_env_var","토큰 변수"),("oauth","OAuth"),("auth","인증 설정")]:
        if v.get(k): auth.append(label)
    if v.get("headers") or v.get("http_headers"): auth.append("헤더 지정")
    if "MCP_REMOTE_CONFIG_DIR" in env: auth.append("공유 OAuth")
    extra = []
    if env: extra.append(f"환경 변수 {len(env)}개")
    refs=len(v.get("env_vars") or [])+len(v.get("env_from") or {})
    if refs:extra.append(f"전달 변수 {refs}개")
    if args: extra.append(f"인수 {len(args)}개")
    if v.get("enabled_tools") is not None: extra.append(f"허용 도구 {len(v['enabled_tools'])}개")
    if v.get("confirm_tools"): extra.append("개별 승인")
    if v.get("disabled_tools"): extra.append("차단 목록")
    if v.get("pinned_tools"): extra.append(f"바로 노출 {len(v['pinned_tools'])}개")
    if v.get("read_tools"): extra.append("읽기 필터")
    if "toolExposure" in v: extra.append("도구별 노출")
    if "omit_tools_from" in v: extra.append("노출 제한")
    if v.get("exposure") in ("direct","hidden","deferred","codemode"): extra.append(v["exposure"])
    if any("timeout" in k for k in v): extra.append("시간 제한")
    if v.get("required"): extra.append("필수")
    if cmd:
        dest = ntpath.basename(cmd)
    else:
        try:
            u=urlsplit(url)
            dest=(u.hostname or "주소 미확인")+(f":{u.port}" if u.port else "")
        except ValueError:
            dest="주소 미확인"
    ignored={"env_from","type","url","serverUrl","httpUrl","command","args","env","env_vars","enabled",
             "disabled","description","headers","http_headers","headersHelper","env_http_headers",
             "bearer_token_env_var","auth","oauth"}
    options={k:x for k,x in v.items() if k not in ignored}
    for key in POLICIES:
        if isinstance(options.get(key),list) and all(isinstance(n,str) for n in options[key]):
            options[key]=sorted(set(options[key]))
    refs={k:k for k in v.get("env_vars",[]) if isinstance(k,str)}
    refs.update(v.get("env_from") or {})
    if not cmd:
        refs.update(v.get("env_http_headers") or {})
        if v.get("bearer_token_env_var"):refs["Authorization"]=v["bearer_token_env_var"]
    labels = {"연결 방식":typ, "사용 여부":off, "대상":(ntpath.normcase(cmd) if cmd else url),
              "인수":args, "인증 방식":auth, "환경 변수":(env,refs),
              "옵션":options}
    return {"type":typ, "dest":dest, "off":off, "auth":", ".join(auth),
            "endpoint":None if cmd else local_ports.endpoint(url),
            "options":"  ·  ".join(extra), "compare": labels}


def changed_keys(mappings):
    missing=object()
    return [k for k in sorted(set().union(*mappings))
            if any(m.get(k,missing)!=mappings[0].get(k,missing) for m in mappings[1:])]


def difference_notes(active):
    envs=[v["compare"]["환경 변수"] for v in active]
    variables=changed_keys([e[0] for e in envs])
    variables+=changed_keys([e[1] for e in envs])
    options=changed_keys([v["compare"]["옵션"] for v in active])
    for item in active:
        cfg=item["compare"]["옵션"]
        notes=["변수 차이  ·  "+key for key in variables]
        for key in options:
            if key in ("startup_timeout_sec","tool_timeout_sec"):
                title,default=("시작",10) if key=="startup_timeout_sec" else ("호출",120)
                if key in cfg and type(cfg[key]) in (int,float):
                    notes.append(f"{title} 제한  ·  {cfg[key]}초")
                elif "index" in item:
                    notes.append(f"{title} 제한  ·  기본 {default}초")
                else:
                    notes.append(f"{title} 제한  ·  미지정")
            elif key in ("enabled_tools","disabled_tools"):
                title="허용 목록" if key=="enabled_tools" else "차단 목록"
                notes.append(title+"  ·  "+(f"{len(cfg[key])}개 지정" if isinstance(cfg.get(key),list) else "미지정"))
            else:
                notes.append("옵션 차이  ·  "+key)
        item["notes"]=notes
    if variables and not options and all(
            all(isinstance(e[0].get(k),str) and ntpath.isabs(e[0][k]) for k in variables)
            for e in envs):
        return "환경 변수에 지정된 경로가 에이전트마다 다릅니다."
    if options and not variables:
        labels=[]
        for k,label in (("startup_timeout_sec","시작 제한"),("tool_timeout_sec","호출 제한"),
                        ("enabled_tools","허용 목록"),("disabled_tools","차단 목록")):
            if k in options:labels.append(label)
        if len(labels)==len(options):return " · ".join(labels)+" 설정이 다릅니다."
    return "구성 문자가 같으면 비교한 설정이 같습니다."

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
                        errors[app]="중복 등록"
                    item=normalize(cfg)
                    server=Server(PROFILES[app],n,cfg)
                    cached=server.cached
                    item["index"]="목록 없음" if cached is None else f"도구 {len(cached)}개"
                    if server.stale:item["index"]+=" · 7일 경과"
                    clients[app][n]=item
        except Exception:
            errors[app]="읽기 실패"
            clients[app]={}
    present=sum(bool(entries) or app in modes for app,entries in clients.items())
    rows={}
    for name in sorted(set().union(*clients.values()),key=str.casefold):
        entries={a:servers.get(name) for a,servers in clients.items()}
        active=[v for v in entries.values() if v]
        keys = active[0]["compare"]
        diffs=[k for k in keys if any(v["compare"][k]!=active[0]["compare"][k] for v in active[1:])]
        if "연결 방식" in diffs:
            diffs=[k for k in diffs if k not in ("대상","인수")]
        variants=[]
        for v in active:
            if v["compare"] not in variants:variants.append(v["compare"])
            v["variant"]=chr(65+variants.index(v["compare"]))
        explanation=difference_notes(active)
        different_options=changed_keys([v["compare"]["옵션"] for v in active])
        for v in active: del v["compare"]
        sections=set()
        if set(diffs)&{"연결 방식","대상","인수"}:sections.add(0)
        if set(diffs)&{"환경 변수","인증 방식"}:sections.add(1)
        if "사용 여부" in diffs:sections.add(2)
        if "옵션" in diffs:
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
       "꺼짐":(AMBER,AMBER_BG)}
HELP=("사용 순서\n"
      "1. 에이전트 연결  ·  사용할 에이전트 설정에 mcp-panel 게이트웨이를 추가합니다.\n"
      "2. 서버 추가  ·  명령·URL을 직접 입력하거나 JSON·TOML 예시를 가져옵니다. OAuth 서버는 별도 메뉴를 사용합니다.\n"
      "3. 관리  ·  서버를 선택하고 ‘관리 → 연결 및 갱신’으로 도구 목록을 저장합니다.\n"
      "4. 비교  ·  ‘설정 차이’ 탭에서 에이전트별로 다른 항목을 확인하고 바로 편집합니다.\n\n"
      "단축키\n"
      "Ctrl+N 서버 추가   ·   Ctrl+I 가져오기   ·   Ctrl+F 검색   ·   Esc 검색 지우기\n"
      "↑ ↓ 서버 선택   ·   Enter 편집   ·   Ctrl+1~4 보기 전환   ·   F5 새로 고침\n\n"
      "헤더 값, 환경 변수 값과 실행 인수는 화면에 표시하지 않습니다.")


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
        self.tabs=("전체","설정 차이","일부 등록","비활성")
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
        m=menu("파일")
        m.add_command(label="새로 고침",accelerator="F5",command=self.refresh)
        files=tk.Menu(m,tearoff=0)
        for app in FILES:files.add_command(label=app,command=lambda a=app:self.reveal(a))
        m.add_cascade(label="에이전트 설정 파일 위치",menu=files)
        m.add_separator()
        m.add_command(label="종료",command=self.root.destroy)
        m=menu("서버")
        m.add_command(label="서버 추가…",accelerator="Ctrl+N",command=lambda:Editor(self))
        m.add_command(label="OAuth 서버 추가…",command=self.oauth_dialog)
        m.add_command(label="JSON · TOML에서 가져오기…",accelerator="Ctrl+I",command=self.import_dialog)
        m.add_separator()
        m.add_command(label="선택한 서버 편집",accelerator="Enter",command=self.open_selected)
        m.add_command(label="선택한 서버 관리…",command=lambda:self.selected_action("manage"))
        m.add_command(label="에이전트 배정 변경…",command=lambda:self.selected_action("assign"))
        m=menu("에이전트")
        m.add_command(label="연결 및 도구 노출…",command=self.exposure_dialog)
        each=tk.Menu(m,tearoff=0)
        for app in FILES:each.add_command(label=app+" 연결…",command=lambda a=app:self.agent_action(a))
        m.add_cascade(label="에이전트별 연결",menu=each)
        m.add_command(label="다른 클라이언트용 설정…",command=self.clients_dialog)
        m.add_command(label="로컬 포트…",command=self.port_dialog)
        m=menu("보기")
        self.view=tk.IntVar(value=0)
        for i,name in enumerate(self.tabs):
            m.add_radiobutton(label=name,variable=self.view,value=i,accelerator=f"Ctrl+{i+1}",
                              command=lambda i=i:self.switch(i))
        m.add_separator()
        m.add_command(label="서버 검색",accelerator="Ctrl+F",command=self.focus_search)
        m=menu("통계")
        m.add_command(label="사용 통계…",command=self.usage_dialog)
        m.add_command(label="바로 노출 추천…",command=self.recommendation_dialog)
        m=menu("도움말")
        m.add_command(label="사용 순서와 단축키",command=lambda:messagebox.showinfo("MCP Panel 사용 안내",HELP,parent=self.root))
        m.add_command(label=f"MCP Panel {VERSION}",state="disabled")
        self.root.configure(menu=bar)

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
        self.subtitle=self.label(top,"에이전트별 MCP 서버 관리",12,HEADER_TEXT)
        add=tk.Menubutton(top,text="＋ 서버 추가  ▾",font=self.f(13,True),bg="#B8F1E4",fg=INK,relief="flat",bd=0,
                          activebackground="#D0F5EC",activeforeground=INK,cursor="hand2",padx=p(13),pady=p(6),
                          direction="below")
        menu=tk.Menu(add,tearoff=0,font=self.f(13))
        menu.add_command(label="명령 · URL 직접 입력",command=lambda:Editor(self))
        menu.add_command(label="OAuth 로그인 서버",command=self.oauth_dialog)
        menu.add_command(label="JSON · TOML 예시 가져오기",command=self.import_dialog)
        add["menu"]=menu
        add.pack(side="right",padx=(p(8),p(22)))
        self.button(top,"사용 통계",self.usage_dialog,HEADER_BUTTON,"white").pack(side="right",padx=(p(8),0))
        self.button(top,"에이전트 연결",self.exposure_dialog,HEADER_BUTTON,"white").pack(side="right")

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
        self.placeholder=tk.Label(inner,text="이름 · 주소 · 방식 검색   Ctrl+F",font=self.f(12),bg="white",fg="#91A3A7",cursor="xterm")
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
        refresh=self.label(bar,"새로 고침",12,GREEN,True)
        refresh.configure(cursor="hand2")
        refresh.bind("<Button-1>",lambda _:self.refresh())
        refresh.pack(side="right")
        self.time=self.label(bar,"",12,MUTED)
        self.time.pack(side="right",padx=p(8))
        self.network=self.label(bar,"",12,GREEN,True)
        self.network.configure(cursor="hand2")
        self.network.bind("<Button-1>",lambda _:self.port_dialog())
        self.network.bind("<Enter>",lambda _:self.hint("로컬 HTTP·SSE 서버의 포트 수신 상태입니다. 클릭하면 상세 보기"))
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
            self.network.configure(text="로컬 포트 확인 중…" if self.port_groups else "")
        self.time.configure(text="확인 "+datetime.datetime.now().strftime("%H:%M:%S"))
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
        messagebox.showinfo("직접 등록",self.selected+"은(는) 에이전트 설정 파일에 직접 등록된 서버입니다.\n"
                            "패널에서 편집하려면 에이전트를 연결하고 해당 프로필에 서버를 추가하세요.",parent=self.root)
    def selected_action(self,kind):
        apps=self.owned()
        if not apps:
            messagebox.showinfo("서버 선택","패널 프로필에 등록된 서버를 먼저 선택하세요.",parent=self.root)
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
            menu.add_command(label=f"{app}  ·  편집",command=lambda a=app:self.edit_server(a))
            menu.add_command(label=f"{app}  ·  관리",command=lambda a=app:self.manage(a))
        if self.owned(name):
            menu.add_separator()
            menu.add_command(label="에이전트 배정 변경…",command=self.assignment_dialog)
        else:
            menu.add_command(label="직접 등록된 서버  ·  설정 파일에서 편집",state="disabled")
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
        if self.port_error:msg+=("  ·  " if msg else "")+"로컬 포트 설정 읽기 실패"
        if msg:self.info_text,self.info_color=msg,DANGER
        elif not self.rows:
            self.info_text,self.info_color="시작하기  ·  ① 에이전트 연결  →  ② ＋ 서버 추가  →  ③ 관리에서 도구 목록 갱신",GREEN
        elif not self.modes:
            self.info_text,self.info_color="에이전트를 연결하면 서버를 패널에서 추가·편집할 수 있습니다.  ·  상단 ‘에이전트 연결’",AMBER
        else:self.info_text,self.info_color="↑↓ 선택  ·  Enter 편집  ·  오른쪽 클릭 메뉴  ·  Ctrl+F 검색  ·  값과 인수는 표시하지 않습니다",MUTED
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
        self.txt(c,16,22,"MCP 서버",14,INK,True)
        shown=f"{len(self.visible)}개"+(" 검색됨" if query else " 표시")
        self.txt(c,16,43,shown+"  ·  행을 선택해 비교",11,MUTED,limit=col-20)
        for j,app in enumerate(FILES):
            x=col+(j+.5)*cw;tag=f"h{j}"
            self.box(c,col+j*cw,0,col+(j+1)*cw,HEAD,"#EAF1F1",tag)
            name_w=min(self.f(12,True).measure(app)/self.scale,cw-26)
            self.box(c,x-name_w/2-11,17,x-name_w/2-5,25,COLORS[j],tag)
            self.txt(c,x+4,21,app,12,INK,True,"center",cw-26,tag)
            count=sum(bool(v["entries"][app]) for v in self.rows.values())
            if app in self.errors:
                label,color,bold,tip=self.errors[app],DANGER,True,"설정 파일을 읽지 못했습니다. 클릭하면 파일 위치를 엽니다."
            elif app in self.modes:
                label=f"{'개별 검색' if self.modes[app] else '공통 도구'} · {count}개"
                color,bold,tip=MUTED,False,"연결됨. 클릭하면 도구 노출 방식을 변경합니다."
            else:
                label=f"＋ 연결  ·  직접 {count}개" if count else "＋ 연결"
                color,bold,tip=GREEN,True,"클릭하면 이 에이전트에 게이트웨이를 연결합니다."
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
                sub,fg="설정 차이  ·  "+" · ".join(("기본","환경","실행","권한")[k] for k in r["sections"]),AMBER
            elif r["missing"]:sub,fg=f"{r['count']}곳에만 등록",MUTED
            elif r["count"]>1:sub,fg=f"{r['count']}곳 등록  ·  설정 일치","#3F7F73"
            else:sub,fg="한 곳에 등록",MUTED
            self.txt(c,16,y+36,sub,11,fg,r["diffs"]!=[],"w",col-24,tag)
            for j,(app,v) in enumerate(r["entries"].items()):
                x=col+(j+.5)*cw
                label="확인 불가" if app in self.errors else "—" if not v else "꺼짐" if v["off"] else v["type"]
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
            self.txt(c,w/2,y,"조건에 맞는 서버가 없습니다",15,MUTED,False,"center")
            parts=[]
            if query:parts.append(("검색어 지우기",lambda:self.search.set("")))
            if self.tab:parts.append(("전체 보기",lambda:self.switch(0)))
            for k,(text,cmd) in enumerate(parts):
                x=w/2+(k-(len(parts)-1)/2)*130
                self.txt(c,x,y+32,text,13,GREEN,True,"center",tag=f"e{k}")
                self.link(c,f"e{k}",cmd)
            return y+60
        steps=[(bool(self.modes),"에이전트 연결",
                "Claude Code, Codex 등 사용할 에이전트 설정에 mcp-panel 게이트웨이 항목 하나를 추가합니다. 다른 서버는 유지됩니다.",
                [("에이전트 연결 →",self.exposure_dialog)]),
               (False,"MCP 서버 추가",
                "명령이나 URL을 직접 입력하거나, 공개 문서의 JSON·TOML 예시를 붙여 넣어 가져옵니다.",
                [("＋ 서버 추가 →",lambda:Editor(self)),("가져오기 →",self.import_dialog),("OAuth 서버 →",self.oauth_dialog)]),
               (False,"도구 목록 갱신",
                "목록에서 서버를 선택하고 ‘관리 → 연결 및 갱신’으로 도구 목록을 저장한 뒤 에이전트에서 MCP를 다시 연결합니다.",[])]
        x0=max(24,min(60,w*.06));width=min(w-x0-24,620)
        self.txt(c,x0,y,"MCP Panel 시작하기",19,INK,True)
        self.txt(c,x0,y+28,"세 단계로 에이전트와 서버를 연결합니다.",12,MUTED)
        y+=62
        for k,(done,title,desc,actions) in enumerate(steps):
            active=not done and all(s[0] for s in steps[:k])
            fill=GREEN if done else (GREEN_BG if active else "#EDF3F4")
            c.create_oval(*map(self.p,(x0,y,x0+28,y+28)),fill=fill,outline="")
            self.txt(c,x0+14,y+14,"✓" if done else str(k+1),13,"white" if done else (GREEN if active else MUTED),True,"center")
            self.txt(c,x0+42,y+14,title+("  ·  완료" if done else ""),15,INK if active or done else MUTED,True)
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
            self.label(box,"서버 상세",17,INK,True).pack(anchor="w")
            text=("목록에서 서버를 선택하면 에이전트별 등록 상태와 설정 차이를 비교하고 바로 편집할 수 있습니다."
                  if self.rows else "아직 표시할 서버가 없습니다. 에이전트를 연결한 다음 서버를 추가하세요.")
            self.wrap(box,text,12,MUTED).pack(anchor="w",pady=(p(8),p(14)))
            if not self.rows:
                self.small(box,"에이전트 연결",self.exposure_dialog,True).pack(anchor="w")
                self.small(box,"＋ 서버 추가",lambda:Editor(self)).pack(anchor="w",pady=p(6))
            self.side.bind_wheel(body)
            return
        r=self.rows[self.selected]
        can_assign=any(v and "index" in v for v in r["entries"].values())
        head=tk.Frame(body,bg="white");head.pack(fill="x",padx=p(18),pady=(p(16),p(4)))
        line=tk.Frame(head,bg="white");line.pack(fill="x")
        self.label(line,f"{r['count']} / {len(FILES)} 등록",12,GREEN,True).pack(side="right",anchor="n",pady=p(5))
        self.wrap(line,self.selected,19,INK,True,90).pack(side="left",anchor="w")
        if r["diffs"]:
            reason,fg="설정 차이  ·  "+" · ".join(TABS[i] for i in r["sections"]),AMBER
        else:reason,fg=("한 곳에 등록" if r["count"]==1 else "등록된 설정이 같습니다"),GREEN
        self.wrap(head,reason,12,fg,True).pack(anchor="w",pady=(p(4),0))
        self.wrap(head,r["explanation"] if r["diffs"] else "도구 수는 저장된 목록 기준입니다. ‘관리’에서 갱신하세요.",
                  11,MUTED).pack(anchor="w",pady=(p(2),0))
        if can_assign:
            row=tk.Frame(head,bg="white");row.pack(fill="x",pady=(p(10),p(2)))
            self.small(row,"에이전트 배정 변경",self.assignment_dialog,True).pack(side="left")
        for j,(app,v) in enumerate(r["entries"].items()):
            self.agent_card(body,j,app,v,r,can_assign)
        tk.Frame(body,bg=RULE,height=1).pack(fill="x")
        self.wrap(body,"구성 문자(A, B…)가 같은 에이전트는 비교한 설정이 같습니다. 헤더 값, 환경 변수 값과 실행 인수는 표시하지 않습니다.",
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
            tk.Label(top,text="구성 "+v["variant"],font=self.f(11,True),bg=GREEN_BG,fg=GREEN,padx=p(6)).pack(side="left",padx=p(8))
        owned=bool(v and "index" in v)
        add=not v and app in self.modes and can_assign
        connect=not v and app not in self.modes and app not in self.errors
        if owned:
            self.small(top,"관리",lambda:self.manage(app)).pack(side="right")
            self.small(top,"편집",lambda:self.edit_server(app),True).pack(side="right",padx=p(5))
        elif add:self.small(top,"＋ 추가",lambda:self.assignment_dialog(app),True).pack(side="right")
        elif connect:self.small(top,"연결",lambda:self.setup_dialog(app),True).pack(side="right")
        else:self.small(top,"파일 위치",lambda:self.reveal(app)).pack(side="right")
        if not v:
            text=self.errors.get(app) or ("등록되지 않음" if app in self.modes else "에이전트 미연결")
            self.label(card,text,12,DANGER if app in self.errors else MUTED).pack(anchor="w",pady=(p(6),0))
            return
        off="꺼짐  ·  " if v["off"] else ""
        self.wrap(card,off+v["type"]+"  ·  "+v["dest"],13,AMBER if v["off"] else INK,indent=0).pack(anchor="w",pady=(p(6),0))
        status=(("개별 검색" if self.modes.get(app) else "공통 도구")+"  ·  "+v["index"] if owned else "직접 등록  ·  읽기 전용")
        self.wrap(card,status+("  ·  "+v["auth"] if v["auth"] else ""),12,MUTED).pack(anchor="w",pady=(p(2),0))
        if v["options"]:self.wrap(card,v["options"],12,MUTED).pack(anchor="w",pady=(p(2),0))
        if v.get("notes"):
            notes=tk.Frame(card,bg=AMBER_BG);notes.pack(fill="x",pady=(p(7),0))
            for note in v["notes"]:
                self.wrap(notes,note,12,AMBER,indent=16).pack(anchor="w",padx=p(8),pady=(p(3),p(3)))
        if owned and r["sections"]:
            row=tk.Frame(card,bg="white");row.pack(fill="x",pady=(p(7),0))
            self.label(row,"바로 편집",11,MUTED).pack(side="left",padx=(0,p(6)))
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
            messagebox.showerror("배정 변경","설정이 바뀌었습니다. 새로 고침 후 다시 열어 주세요.",parent=self.root)
            return
        win,box=self.dialog("에이전트 배정",padding=20)
        ttk.Label(box,text=name,style="Title.TLabel").pack(anchor="w")
        ttk.Label(box,text="이 서버를 사용할 에이전트를 선택하세요.",style="Muted.TLabel").pack(anchor="w",pady=(self.p(2),self.p(10)))
        group=ttk.LabelFrame(box,text="  사용할 에이전트  ",padding=self.p(10))
        group.pack(fill="x")
        choices={}
        for app,client in CLIENT_BY_APP.items():
            old=expected.get(client)
            value=choices[client]=tk.BooleanVar(value=old is not None or target==app)
            state=("꺼짐" if not old.get("enabled",True) else "등록됨") if old else "미등록"
            if client not in expected:state="직접 등록 또는 관리 불가"
            ttk.Checkbutton(group,text=app+"    ·    "+state,variable=value,
                            state="normal" if client in expected else "disabled").pack(anchor="w",pady=self.p(2))
        ttk.Label(box,text="체크하면 등록하고, 해제하면 해당 프로필에서 삭제합니다. 기존 등록의 권한과 켜짐 상태는 유지됩니다.",
                  style="Muted.TLabel",wraplength=self.p(430)).pack(anchor="w",pady=self.p(8))
        ttk.Label(box,text="새로 등록할 때 복사할 설정",style="Heading.TLabel").pack(anchor="w",pady=(self.p(6),self.p(4)))
        origin=ttk.Combobox(box,state="readonly",values=sources)
        origin.current(0)
        origin.pack(fill="x")
        ttk.Label(box,text="실행 인수, 환경 설정, 권한과 OAuth 계정 연결이 함께 복사됩니다.\n목록이 없는 서버는 관리에서 연결 및 갱신 후 MCP를 다시 연결하세요.",
                  style="Muted.TLabel").pack(anchor="w",pady=self.p(10))
        def submit():
            selected={c for c in expected if choices[c].get()}
            added=[a for a,c in CLIENT_BY_APP.items() if c in selected and not expected[c]]
            removed=[a for a,c in CLIENT_BY_APP.items() if expected.get(c) and c not in selected]
            if not (added or removed):
                win.destroy()
                return
            summary=[]
            if added:summary.append(origin.get()+" 설정으로 추가  ·  "+", ".join(added))
            if removed:summary.append("등록 삭제  ·  "+", ".join(removed))
            if not messagebox.askyesno("배정 변경 확인",name+"\n\n"+"\n".join(summary),parent=win):return
            try:assign_profiles(name,CLIENT_BY_APP[origin.get()],selected,expected)
            except Exception:
                messagebox.showerror("배정 변경 실패","프로필 변경이나 중복 등록을 확인하고 다시 열어 주세요.",parent=win)
                return
            win.destroy()
            self.search.set("")
            self.switch(0)
            self.refresh()
            if name in self.rows:self.select(name)
        ttk.Button(box,text="배정 저장",command=submit).pack(side="right")
        ttk.Button(box,text="취소",command=win.destroy).pack(side="right",padx=8)
        return win

    def port_dialog(self):
        win,box=self.dialog("로컬 포트")
        ttk.Label(box,text="로컬 포트",font=self.f(17,True)).pack(anchor="w")
        ttk.Label(box,text="활성 로컬 HTTP·SSE 주소는 자동으로 표시됩니다. 30초마다 Windows의 수신 상태를 확인합니다.\n포트가 열려 있어도 MCP 연결 또는 인증이 실패할 수 있습니다.",
                  wraplength=self.p(640)).pack(anchor="w",pady=self.p(8))
        frame=ttk.Frame(box)
        frame.pack(fill="both",expand=True)
        table=ttk.Treeview(frame,columns=("서버","주소","상태","에이전트"),show="headings",height=7)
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
                status=local_ports.LABELS[state] if key in self.port_state else "확인 중"
                table.insert("","end",values=(name,address,status,", ".join(apps)))
            empty.configure(text="" if self.port_groups else "표시할 활성 로컬 포트가 없습니다.")
            table.yview_moveto(top)
        def update_table():
            render()
            win.timer=win.after(2000,update_table)
        update_table()
        win.bind("<Destroy>",lambda e:win.after_cancel(win.timer) if e.widget is win else None)
        ttk.Separator(box).pack(fill="x",pady=self.p(10))
        ttk.Label(box,text="STDIO 서버의 로컬 포트 추가",font=self.f(13,True)).pack(anchor="w")
        ttk.Label(box,text="서버 이름별로 포트 번호 또는 최상위 port 값이 있는 로컬 JSON 파일을 지정하세요.\n같은 이름의 STDIO 등록에만 적용됩니다. 비워서 저장하면 표시를 해제합니다.",
                  wraplength=self.p(640)).pack(anchor="w",pady=6)
        try:settings=local_ports.load_settings()
        except (OSError,ValueError):
            ttk.Label(box,text="로컬 포트 설정 파일을 읽지 못했습니다.").pack(anchor="w")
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
                messagebox.showerror("저장 실패","1~65535 사이의 포트 번호 또는 로컬 JSON 경로를 확인하세요.",parent=win)
                return
            win.destroy()
            self.refresh()
        ttk.Button(row,text="파일 선택",command=choose).pack(side="left")
        ttk.Button(row,text="저장",command=submit).pack(side="left",padx=(6,0))
        return win

    def setup_dialog(self,app,parent=None):
        client=CLIENT_BY_APP[app]
        win,box=self.dialog(app+" 연결",parent)
        ttk.Label(box,text=app+"에 게이트웨이 연결",font=self.f(16,True)).pack(anchor="w")
        path=PROFILES[app]
        try:
            before=path.read_bytes() if path.exists() else None
            count=len(load_profile(path)) if before is not None else 0
        except Exception:
            ttk.Label(box,text="프로필을 읽을 수 없습니다. 파일을 확인하세요.").pack(anchor="w")
            return win
        note=(f"저장된 프로필의 서버 {count}개와 해당 권한을 사용합니다." if before is not None
              else "빈 프로필을 만듭니다. 연결한 다음 ‘＋ 서버 추가’로 서버를 추가하세요.")
        ttk.Label(box,text=note+"\n에이전트 설정에 아래 항목 하나만 추가합니다. 다른 서버는 유지합니다.",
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
                content="게이트웨이 실행 파일과 프로필 위치를 확인하세요."
                connect.configure(state="disabled")
            display.insert("1.0",content)
            display.configure(state="disabled")
        def submit():
            try:
                if (path.read_bytes() if path.exists() else None)!=before:raise ValueError()
                set_connected(client,True,indexed=indexed.get())
            except Exception:
                messagebox.showerror("연결 실패","설정 형식, 프로필 변경, 중복된 서버 이름 또는 파일 권한을 확인하세요.",parent=win)
                return
            win.destroy()
            self.refresh()
            if parent:parent.destroy()
        if client in INDEXED_CLIENTS:
            ttk.Checkbutton(box,text="개별 검색 사용  ·  저장한 도구 목록을 에이전트에 바로 전달 (권장)",
                            variable=indexed,command=render).pack(anchor="w")
        display.pack(fill="both",expand=True,pady=6)
        ttk.Label(box,text="연결 후 에이전트에서 MCP를 다시 연결하세요.",style="Muted.TLabel").pack(side="left")
        connect=ttk.Button(box,text="연결하기",command=submit)
        connect.pack(side="right")
        ttk.Button(box,text="취소",command=win.destroy).pack(side="right",padx=8)
        render()
        return win

    def exposure_dialog(self):
        win,box=self.dialog("에이전트 연결",padding=20)
        ttk.Label(box,text="에이전트 연결과 도구 노출",font=self.f(17,True)).pack(anchor="w")
        ttk.Label(box,text="개별 검색은 저장한 도구 목록을 에이전트에 전달합니다. 공통 도구는 게이트웨이에서 검색하고 호출합니다.",
                  style="Muted.TLabel",wraplength=self.p(520)).pack(anchor="w",pady=(self.p(4),self.p(12)))
        choices={}
        initial={}
        def connection(app):
            if any(initial[c]!=bool(combo.current()) for c,combo in choices.items()):
                messagebox.showinfo("도구 노출","변경한 노출 방식을 저장한 다음 연결을 변경하세요.",parent=win)
                return
            if app not in self.modes:
                self.setup_dialog(app,win)
                return
            try:
                expected=read_config(app)[GATE]
                if not messagebox.askyesno("연결 해제",app+" 설정에서 mcp-panel 등록만 제거할까요?\n프로필과 로그인, 다른 서버는 유지됩니다.",parent=win):return
                set_connected(CLIENT_BY_APP[app],False,expected=expected)
            except Exception:
                messagebox.showerror("해제 실패","등록 내용과 파일 권한을 확인한 후 다시 열어 주세요.",parent=win)
                return
            win.destroy()
            self.refresh()
        for app,client in CLIENT_BY_APP.items():
            row=ttk.Frame(box)
            row.pack(fill="x",pady=self.p(4))
            ttk.Label(row,text=app,width=14,font=self.f(13,True)).pack(side="left")
            ttk.Button(row,text="연결 해제" if app in self.modes else "연결",
                       command=lambda a=app:connection(a)).pack(side="right",padx=(self.p(6),0))
            ttk.Button(row,text="파일 위치",command=lambda a=app:self.reveal(a)).pack(side="right")
            if app not in self.modes:
                ttk.Label(row,text=self.errors.get(app,"미연결"),style="Muted.TLabel").pack(side="left")
            elif client in INDEXED_CLIENTS:
                combo=choices[client]=ttk.Combobox(row,state="readonly",width=16,values=["공통 도구","개별 검색 (권장)"])
                initial[client]=self.modes[app]
                combo.current(int(self.modes[app]))
                combo.pack(side="left")
            else:
                ttk.Label(row,text="공통 도구 (권장)").pack(side="left")
        ttk.Label(box,text="노출 방식은 저장 후 다음 MCP 연결부터 적용됩니다. 개별 검색은 도구별 승인을 확인하세요.",
                  style="Muted.TLabel",wraplength=self.p(520)).pack(anchor="w",pady=self.p(12))
        def submit():
            changes={c:bool(combo.current()) for c,combo in choices.items() if initial[c]!=bool(combo.current())}
            try:
                if changes:configure_exposure(changes, expected=initial)
            except Exception:
                messagebox.showerror("노출 변경 실패","게이트웨이 등록 형식과 변경 여부를 확인하세요.",parent=win)
                return
            win.destroy()
            self.refresh()
        ttk.Button(box,text="다른 클라이언트용 설정",command=self.clients_dialog).pack(side="left")
        ttk.Button(box,text="로컬 포트",command=self.port_dialog).pack(side="left",padx=6)
        ttk.Button(box,text="저장",command=submit).pack(side="right")
        return win

    def table_dialog(self,parent,cols,widths,height,numeric):
        frame=ttk.Frame(parent)
        frame.pack(fill="both",expand=True)
        frame.grid_rowconfigure(0,weight=1);frame.grid_columnconfigure(0,weight=1)
        table=ttk.Treeview(frame,columns=cols,show="headings",height=height,selectmode="browse")
        for i,(header,width) in enumerate(zip(cols,widths)):
            table.heading(header,text=header,anchor="e" if numeric(i) else "w")
            table.column(header,width=self.p(width),minwidth=self.p(40),stretch=True,anchor="e" if numeric(i) else "w")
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
        win.title("MCP Panel  ·  사용 통계")
        win.bind("<Escape>",lambda _:win.destroy())
        self.fit(win,980,600)
        center(win,self.root)
        p=self.p
        box=tk.Frame(win,bg=PAPER)
        box.pack(fill="both",expand=True,padx=p(20),pady=p(18))
        row=tk.Frame(box,bg=PAPER)
        row.pack(fill="x")
        title=self.label(row,"게이트웨이 호출",18,INK,True)
        title.pack(side="left")
        period=ttk.Combobox(row,width=11,state="readonly",values=("오늘","최근 7일","최근 30일"))
        period.current(1)
        period.pack(side="right")
        client=ttk.Combobox(row,width=16,state="readonly",values=("전체 프로필",*FILES))
        client.current(0)
        client.pack(side="right",padx=p(8))
        totals=self.label(box,"",13,GREEN,True)
        totals.pack(anchor="w",pady=p(12))
        actions=tk.Frame(box,bg=PAPER)
        actions.pack(side="bottom",fill="x",pady=(p(10),0))
        notes=tk.Frame(box,bg=PAPER)
        notes.pack(side="bottom",fill="x")
        for line in ("로컬 날짜 기준  ·  검색과 승인 거절은 제외  ·  평균 시간은 하위 서버 호출 구간입니다.",
                     "보기는 필터·페이지 응답 수입니다. 절감량은 원본에서 이어 읽기까지 뺀 JSON 크기 차이로, 음수면 전송량이 늘었습니다."):
            l=self.label(notes,line,12,MUTED);l.configure(justify="left",wraplength=p(900));l.pack(anchor="w",pady=(p(8),0) if line[0]=="로" else 0)
        notes.bind("<Configure>",lambda e:[w.configure(wraplength=max(p(200),e.width-p(4))) for w in notes.winfo_children()])
        cols=("프로필","서버","시도","성공","도구 오류","결과 불명","평균 ms","원본 KiB","보기","절감 KiB","검색","상세")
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
                    n,e,u=data["calls"],data["errors"],data["uncertain"]
                    rows.append((app,name,n,n-e-u,e,u,data["average_ms"],f'{data["bytes"]/1024:,.1f}',
                                 data["views"],f'{data["saved"]/1024:,.2f}',data["searches"],data["details"]))
            for entry in sorted(rows,key=lambda r:-r[2]):
                table.insert("","end",values=entry)
            counts=[sum(r[i] for r in rows) for i in range(2,6)]
            note="시도 {:,}건     성공 {:,}건     도구 오류 {:,}건     결과 불명 {:,}건".format(*counts)
            if missing:note+="    집계 불가  "+", ".join(missing)
            totals.configure(text=note if rows or missing else "선택한 기간에 기록된 호출이 없습니다.")
        for item in (period,client):item.bind("<<ComboboxSelected>>",render)
        self.button(actions,"바로 노출 추천",lambda:self.recommendation_dialog(client.get()),GREEN,"white").pack(side="left")
        self.button(actions,"새로 고침",render,SOFT,INK).pack(side="right")
        render()
        return win

    def recommendation_dialog(self, selected="전체 프로필"):
        win=tk.Toplevel(self.root,bg=PAPER)
        win.title("MCP Panel  ·  바로 노출 추천")
        win.transient(self.root)
        win.bind("<Escape>",lambda _:win.destroy())
        self.fit(win,940,620)
        center(win,self.root)
        p=self.p
        box=tk.Frame(win,bg=PAPER)
        box.pack(fill="both",expand=True,padx=p(20),pady=p(18))
        top=tk.Frame(box,bg=PAPER)
        top.pack(fill="x")
        self.label(top,"바로 노출 추천",18,INK,True).pack(side="left")
        period=ttk.Combobox(top,width=10,state="readonly",values=("최근 7일","최근 30일"))
        period.current(1)
        period.pack(side="right")
        client=ttk.Combobox(top,width=15,state="readonly",values=("전체 프로필",*FILES))
        client.set(selected)
        client.pack(side="right",padx=p(8))
        summary=self.label(box,"",13,GREEN,True)
        summary.pack(anchor="w",pady=p(10))
        actions=tk.Frame(box,bg=PAPER)
        actions.pack(side="bottom",fill="x",pady=(p(12),0))
        notes=tk.Frame(box,bg=PAPER)
        notes.pack(side="bottom",fill="x")
        self.label(notes,"추천 기준    2일 이상 사용  ·  성공 5회 이상  ·  탐색 후 성공 3회 이상  ·  선언 1 KiB 이하  ·  최신 목록",
                   12,INK,True).pack(anchor="w",pady=(p(12),p(4)))
        for line in ("탐색 후는 같은 연결에서 검색·상세 조회 후 2분 안에 다음 요청으로 해당 도구를 실행해 성공한 횟수입니다.",
                     "추가 크기는 선언의 o200k_base 추정 토큰입니다. 미측정 항목은 바이트로 표시합니다. 모델 과금은 다를 수 있습니다."):
            self.label(notes,line,12,MUTED).pack(anchor="w")
        for w in notes.winfo_children():w.configure(justify="left")
        notes.bind("<Configure>",lambda e:[w.configure(wraplength=max(p(200),e.width-p(4))) for w in notes.winfo_children()])
        cols=("프로필","서버","읽기 도구","성공","일수","탐색 후","바로 호출","추가 크기","판정")
        table=self.table_dialog(box,cols,(105,110,164,53,50,67,80,96,112),13,lambda i:3<=i<=7)
        table.tag_configure("추천",foreground=GREEN,background="#E5F6F1")
        note=self.label(actions,"",12,MUTED)
        note.pack(side="left")
        records={}
        def chosen():
            keys=table.selection()
            return records.get(keys[0]) if keys else None
        def selection(*_):
            entry=chosen()
            active=bool(entry and (entry[1].pinned or entry[1].status=="추천"))
            action.configure(text="바로 노출 해제" if entry and entry[1].pinned else "바로 노출 적용",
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
            for key,(app,row) in sorted(records.items(),key=lambda x:(x[1][1].status!="추천",
                        not x[1][1].pinned,-x[1][1].discovered,-x[1][1].calls,x[1][1].size)):
                size=f"{row.tokens:,} 토큰" if row.tokens else f"{row.size:,} B"
                table.insert("","end",iid=key,tags=(row.status,),values=(app,row.server,row.name,row.calls,
                             row.days,row.discovered,row.direct,size,row.status))
            count=sum(row.status=="추천" for _,row in records.values())
            text=f"추천 {count}개    ·    검토 대상 {len(records)}개"
            if missing:text+="    확인 불가  "+", ".join(missing)
            elif not records:text+="    관리에서 허용된 도구 목록을 갱신하세요."
            elif not count:text+="    지금은 추가로 추천할 도구가 없습니다."
            summary.configure(text=text)
            note.configure(text="공통 도구 프로필만 추천합니다. 개별 검색에는 고정이 필요 없습니다.")
            selection()
        def change():
            entry=chosen()
            if not entry:return
            app,row=entry
            verb="해제" if row.pinned else "적용"
            if not messagebox.askyesno("바로 노출 "+verb,
                    f"{app}에서 {row.server}__{row.name} 바로 노출을 {verb}할까요?\n"
                    "이 프로필을 공유하는 클라이언트에도 적용됩니다. 개별 승인 설정은 유지됩니다.",parent=win):
                return
            try:apply_recommendation(CLIENT_BY_APP[app],row,(7,30)[period.current()])
            except Exception:
                messagebox.showerror("변경 실패","프로필, 도구 목록 또는 추천 조건이 바뀌었습니다. 다시 확인하세요.",parent=win)
                render()
                return
            self.refresh()
            render()
            note.configure(text=f"{app}  ·  {verb} 완료. MCP를 다시 연결하면 반영됩니다.")
        action=self.button(actions,"바로 노출 적용",change,GREEN,"white")
        action.pack(side="right")
        self.button(actions,"새로 고침",render,SOFT,INK).pack(side="right",padx=p(8))
        table.bind("<<TreeviewSelect>>",selection)
        for widget in (client,period):widget.bind("<<ComboboxSelected>>",render)
        render()
        return win

    def import_dialog(self):
        win,box=self.dialog("설정 가져오기",padding=16)
        ttk.Label(box,text="MCP 설정 가져오기",style="Title.TLabel").pack(anchor="w")
        ttk.Label(box,text="공개 문서의 JSON 또는 TOML 예시를 붙여 넣거나 파일을 여세요. mcpServers, servers, mcp_servers, mcp 형식을 지원합니다.\n"
                  "인수와 경로를 확인하고, 실제 키 대신 환경 변수 참조를 사용하세요.",
                  style="Muted.TLabel",wraplength=self.p(600)).pack(anchor="w",pady=(self.p(4),self.p(8)))
        area=tk.Text(box,width=68,height=12,wrap="none",font=self.f(13),relief="flat",
                     highlightthickness=1,highlightbackground=FIELD_BORDER,highlightcolor=GREEN,padx=self.p(8),pady=self.p(6))
        area.pack(fill="both",expand=True)
        def preview(file=False):
            try:
                if file:
                    filename=filedialog.askopenfilename(parent=win,title="MCP 설정 열기",
                                                       filetypes=[("MCP 설정","*.json *.toml")])
                    if not filename:return
                    data=import_candidates(Path(filename))
                else:
                    text=area.get("1.0","end").strip()
                    data=import_text(text,toml=not text.startswith("{"))
                if not data[0]:raise ValueError()
            except Exception:
                messagebox.showerror("가져오기","호환되는 항목이 없습니다. 형식과 지원되지 않는 옵션을 확인하세요.\n직접 입력한 환경 변수 값·헤더, 대화형 입력 및 URL 쿼리는 가져오지 않습니다.",parent=win)
                return
            win.destroy()
            self.import_preview(*data)
        ttk.Button(box,text="파일 열기…",command=lambda:preview(True)).pack(side="left",pady=10)
        ttk.Button(box,text="붙여 넣은 설정 확인",command=preview).pack(side="right",pady=10)
        area.focus_set()
        return win

    def import_preview(self,candidates,skipped):
        win,box=self.dialog("서버 가져오기")
        ttk.Label(box,text=f"가져올 수 있는 서버 {len(candidates)}개  ·  제외 {skipped}개",font=self.f(15,True)).pack(anchor="w")
        ttk.Label(box,text="선택한 항목만 꺼진 상태로 추가합니다. 원본 파일은 유지합니다.\n실행 인수도 복사됩니다. 원본에서 명령과 비밀 값 포함 여부를 먼저 확인하세요.",
                  style="Muted.TLabel",wraplength=self.p(500)).pack(anchor="w",pady=self.p(10))
        ttk.Label(box,text="서버",style="Heading.TLabel").pack(anchor="w",pady=(0,self.p(3)))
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
            if refs:msg+="\n필요한 환경 변수  ·  "+", ".join(sorted(refs))
            dest.configure(text=msg)
        select.bind("<<ComboboxSelected>>",show)
        select.current(0)
        show()
        ttk.Label(box,text="추가할 에이전트  ·  연결된 에이전트만 선택할 수 있습니다",style="Heading.TLabel").pack(anchor="w",pady=(self.p(4),self.p(3)))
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
                messagebox.showerror("저장 실패","대상 선택, 이름 중복과 프로필을 확인하세요.",parent=win)
                return
            win.destroy()
            self.search.set("")
            self.switch(0)
            self.refresh()
            self.select(name)
        ttk.Button(box,text="꺼진 상태로 추가",command=submit).pack(anchor="e",pady=self.p(12))
        return win

    def clients_dialog(self):
        win,box=self.dialog("다른 클라이언트")
        detected=discover_clients()
        ttk.Label(box,text="다른 클라이언트용 설정",font=self.f(16,True)).pack(anchor="w")
        ttk.Label(box,text="감지된 사용자 설정  ·  "+(", ".join(detected) or "추가 설정 파일을 찾지 못했습니다."),
                  style="Muted.TLabel",wraplength=self.p(540)).pack(anchor="w",pady=self.p(6))
        ttk.Label(box,text="대상 형식과 공유할 프로필을 선택하세요. 로그인과 실행 권한도 함께 사용됩니다.",
                  wraplength=self.p(540)).pack(anchor="w")
        row=ttk.Frame(box)
        row.pack(fill="x",pady=self.p(10))
        target=ttk.Combobox(row,state="readonly",values=["일반 MCP",*detected,"VS Code 형식"])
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
                display.insert("1.0","사용 가능한 프로필과 게이트웨이 실행 파일을 확인하세요.")
            display.configure(state="disabled")
        for item in (target,selected):
            item.bind("<<ComboboxSelected>>",render)
        ttk.Label(box,text="기존 파일은 유지하고 필요한 서버 항목만 병합하세요. 자동으로 수정하지 않습니다.",
                  style="Muted.TLabel",wraplength=self.p(540)).pack(anchor="w",pady=self.p(8))
        def open_import():
            win.destroy()
            self.import_dialog()
        ttk.Button(box,text="JSON · TOML에서 서버 가져오기",command=open_import).pack(anchor="w")
        render()
        return win

    def oauth_dialog(self):
        try:oauth_runtime()
        except Exception:
            hint=("ZIP 전체를 풀고 실행 파일 옆의 oauth 폴더를 확인하세요." if getattr(sys,"frozen",False)
                  else "소스 설치에 필요한 Node.js와 OAuth 패키지를 확인하세요.")
            messagebox.showerror("OAuth 실행 파일 확인",hint,parent=self.root)
            return
        win,box=self.dialog("OAuth 서버 추가",padding=22)
        ttk.Label(box,text="OAuth 서버 추가",style="Title.TLabel").pack(anchor="w")
        ttk.Label(box,text="선택한 에이전트가 한 로그인 계정을 공유합니다.",style="Muted.TLabel").pack(anchor="w",pady=(self.p(2),self.p(4)))
        def field(label):
            ttk.Label(box,text=label,style="Heading.TLabel").pack(anchor="w",pady=(self.p(10),self.p(3)))
            entry=ttk.Entry(box,width=52,font=self.f(14))
            entry.pack(fill="x",ipady=self.p(3))
            return entry
        name=field("이름  ·  영문 소문자, 숫자, - 또는 _")
        url=field("MCP 주소  ·  HTTPS, 키와 쿼리 문자열 제외")
        ttk.Label(box,text="전송 방식",style="Heading.TLabel").pack(anchor="w",pady=(self.p(10),self.p(3)))
        protocol=ttk.Combobox(box,state="readonly",values=("Streamable HTTP","SSE (이전 방식)"))
        protocol.current(0)
        protocol.pack(anchor="w")
        group=ttk.LabelFrame(box,text="  사용할 에이전트  ",padding=self.p(8))
        group.pack(fill="x",pady=self.p(14))
        choices={}
        for app,client in zip(FILES,CLIENTS):
            ready=app in self.modes
            choices[client]=tk.BooleanVar(value=ready)
            ttk.Checkbutton(group,text=app if ready else app+" (미연결)",variable=choices[client],
                            state="normal" if ready else "disabled").pack(side="left",padx=(0,self.p(10)))
        ttk.Label(box,text="저장 후 서버를 선택하고 ‘관리 → 연결 및 갱신’에서 로그인하세요.",style="Muted.TLabel").pack(anchor="w")
        def submit():
            key=name.get().strip()
            try:
                add_oauth(key,url.get().strip(),[c for c,v in choices.items() if v.get()],
                          transport=("http-only","sse-only")[protocol.current()])
            except Exception:
                messagebox.showerror("등록 실패","이름 중복, HTTPS 주소, 선택한 프로필을 확인하세요.",parent=win)
                return
            win.destroy()
            self.search.set("")
            self.switch(0)
            self.refresh()
            self.select(key)
        buttons=ttk.Frame(box);buttons.pack(fill="x",pady=(self.p(14),0))
        ttk.Button(buttons,text="프로필에 추가",command=submit).pack(side="right")
        ttk.Button(buttons,text="취소",command=win.destroy).pack(side="right",padx=self.p(6))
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
        self.label(body,app+" 프로필  ·  도구 목록 갱신, 켜고 끄기, 편집과 다른 에이전트로 복사",12,MUTED).pack(anchor="w")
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
        book.add(tools,text="  도구 목록  ")
        book.add(history,text="  최근 상태  ")
        oauth=ttk.Frame(book,padding=self.p(14))
        if "MCP_REMOTE_CONFIG_DIR" in load_profile(path)[name].get("env",{}):
            book.add(oauth,text="  공유 OAuth  ")
        view.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        view.pack(fill="both",expand=True)
        def update(note=""):
            cfg=load_profile(path)[name]
            server=Server(path,name,cfg)
            cached=server.cached or {}
            enabled=cfg.get("enabled",True)
            toggle.configure(text="끄기" if enabled else "켜기")
            check.configure(state="normal" if enabled else "disabled")
            when=datetime.datetime.fromtimestamp(server.stamp/1e9).strftime("%m/%d %H:%M") if server.stamp else "미갱신"
            state.configure(text=note or f"{app}  ·  {'사용 중' if enabled else '꺼짐'}  ·  저장된 도구 {len(cached)}개  ·  {when}")
            if "MCP_REMOTE_CONFIG_DIR" in cfg.get("env",{}):render_login()
            view.delete(0,"end")
            for tool in sorted(cached):view.insert("end",tool)
            history.delete(0,"end")
            for event in history_text(path,name,cfg) or ["아직 기록이 없습니다."]:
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
                messagebox.showerror("저장 실패","설정이 바뀌었습니다. 다시 확인하세요.",parent=window)
                return
            update("다음 요청부터 적용됩니다. 목록 표시에는 재연결이 필요할 수 있습니다.")
        def refresh_tools():
            state.configure(text="서버 연결 중…  OAuth는 브라우저 승인이 필요할 수 있습니다.")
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
                update("도구 목록 갱신 완료" if results.get() else "갱신 실패  ·  앱 실행 상태와 로그인을 확인하세요.")
            threading.Thread(target=worker,daemon=True).start()
            poll()
        check=self.button(actions,"연결 및 갱신",refresh_tools,GREEN,"white")
        check.pack(side="left")
        toggle=self.button(actions,"끄기",flip,SOFT,INK)
        self.button(actions,"프로필 위치",lambda:self.reveal(app,path),"white",INK).pack(side="right")
        def open_editor(copy_to):
            window.destroy()
            Editor(self,CLIENT_BY_APP[app],name,copy_to)
        edit=self.button(actions,"편집",lambda:open_editor(False),SOFT,INK)
        edit.pack(side="left",padx=self.p(8))
        clone=self.button(actions,"다른 에이전트에 복사",lambda:open_editor(True),SOFT,INK)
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
                explain("공유 설정을 확인할 수 없습니다. OAuth 어댑터와 프로필을 확인하세요.")
                return
            labels=", ".join(a for a,k in CLIENT_BY_APP.items() if k in group)
            explain("계정 공유 프로필    "+labels)
            explain("로컬 로그인 파일 있음  ·  만료와 승인 상태는 연결 시 확인합니다." if saved else "저장된 로그인 파일을 찾지 못했습니다.")
            explain("다시 로그인하면 새 계정의 도구 목록을 확인한 뒤 공유 프로필을 함께 전환합니다. 꺼진 서버는 그대로 유지합니다.")
            explain("모두 끄기는 다음 요청부터 적용됩니다. 기존 로그인 파일과 제공자 승인은 유지합니다.")
            def change_login(reconnect):
                title="공유 계정 다시 로그인" if reconnect else "공유 서버 모두 끄기"
                prompt="브라우저 승인 후 함께 전환할까요?" if reconnect else "모든 공유 프로필에서 이 서버를 끌까요?"
                if not messagebox.askyesno(title,f"{name}  ·  {labels}\n{prompt}",parent=window):return
                for button in (check,edit,toggle,clone,login,disable):button.configure(state="disabled")
                window.protocol("WM_DELETE_WINDOW",lambda:window.bell())
                state.configure(text="처리 중…  로그인하는 경우 브라우저에서 승인을 완료하세요.")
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
                    try:update("공유 설정 변경 완료" if results.get() else "변경 실패  ·  승인과 프로필 변경 여부를 확인하세요.")
                    except Exception:window.destroy()
                threading.Thread(target=worker,daemon=True).start()
                done()
            login=ttk.Button(oauth,text="다시 로그인",command=lambda:change_login(True))
            login.pack(anchor="w",pady=self.p(6))
            disable=ttk.Button(oauth,text="모두 끄기",command=lambda:change_login(False))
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
