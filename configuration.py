"""Transport settings shared by the editor, import preview and gateway."""
import re
from copy import deepcopy
from urllib.parse import urlsplit

VARIABLE = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
HEADER = re.compile(r"[A-Za-z0-9_!#$%&'*+.^\x60|~-]+")
RESERVED_HEADERS = {"host", "content-length", "transfer-encoding", "connection", "accept",
                    "content-type", "mcp-session-id", "mcp-protocol-version", "upgrade", "proxy-authorization"}
STDIO = ("env", "env_vars", "env_from", "args", "cwd")
HTTP = ("env_http_headers", "bearer_token_env_var")
POLICIES = ("enabled_tools","disabled_tools","confirm_tools","read_tools","pinned_tools")
TABS = ("기본 설정", "환경 변수", "실행 옵션", "도구 및 권한")


def check_transport(cfg):
    local = "command" in cfg
    if local == ("url" in cfg) or any(k in cfg for k in (HTTP if local else STDIO)):
        raise ValueError("연결 방식과 맞지 않는 항목이 있습니다.")
    if local:
        if not cfg["command"].strip() or any("\0" in x for x in
                (cfg["command"], cfg.get("cwd",""), *cfg.get("args",()), *cfg.get("env",{}).values())):
            raise ValueError("실행 파일과 인수, 경로를 확인하세요.")
        names = [*cfg.get("env",{}), *cfg.get("env_vars",()), *cfg.get("env_from",{})]
        refs = [*cfg.get("env_vars",()), *cfg.get("env_from",{}).values()]
        if (any(not k or "=" in k or "\0" in k for k in names)
                or any(not VARIABLE.fullmatch(k) for k in refs)
                or len(names) != len({k.casefold() for k in names})):
            raise ValueError("환경 변수 이름이나 중복 여부를 확인하세요.")
    else:
        address = urlsplit(cfg["url"])
        if (not address.hostname or address.username is not None or address.port == 0 or address.fragment
                or any(c.isspace() for c in cfg["url"]) or address.scheme not in ("https","http")
                or (address.scheme=="http" and address.hostname not in ("localhost","127.0.0.1","::1"))):
            raise ValueError("HTTPS 또는 로컬 HTTP 주소를 입력하세요.")
        mapping = cfg.get("env_http_headers",{})
        names = {k.lower() for k in mapping}
        if (len(names)!=len(mapping) or names & RESERVED_HEADERS or any(not HEADER.fullmatch(k) for k in mapping)
                or any(not VARIABLE.fullmatch(v) for v in mapping.values())):
            raise ValueError("헤더 이름과 값을 제공할 환경 변수 이름을 확인하세요.")
        if "bearer_token_env_var" in cfg and ("authorization" in names or
                not VARIABLE.fullmatch(cfg["bearer_token_env_var"])):
            raise ValueError("Bearer 토큰용 환경 변수와 Authorization 헤더를 확인하세요.")


def reference(value):
    """Never evaluate shell syntax or substitute values at import time."""
    if isinstance(value,str):
        match = re.fullmatch(r"(?:\$\{(?:env:)?([A-Za-z_]\w*)\}|\{env:([A-Za-z_]\w*)\})", value)
        if match:
            return match[1] or match[2]
    raise ValueError("환경 변수 참조가 필요합니다.")


def imported(entry):
    cfg = deepcopy(entry)
    if "disabled" in cfg and type(cfg["disabled"]) is bool:
        del cfg["disabled"]
    if any(cfg.get(k) for k in ("pinned_tools","read_tools")):
        raise ValueError()
    if "command" in cfg:
        if cfg.pop("type","stdio") not in ("local","stdio"):
            raise ValueError()
        if isinstance(cfg["command"],list):
            if not cfg["command"] or "args" in cfg:
                raise ValueError()
            cfg["command"], *cfg["args"] = cfg["command"]
        for key in ("environment","env"):
            for k,v in cfg.pop(key,{}).items():
                if k.casefold()=="mcp_remote_config_dir" or k in cfg.get("env_from",{}):
                    raise ValueError()
                var = reference(v)
                if var==k:
                    cfg.setdefault("env_vars",[]).append(k)
                else:
                    cfg.setdefault("env_from",{})[k]=var
        if any(k.casefold()=="mcp_remote_config_dir" for k in
               [*cfg.get("env_vars",[]), *cfg.get("env_from",{})]):
            raise ValueError()
    else:
        if cfg.pop("type","http") not in ("http","streamable-http","streamable_http","remote"):
            raise ValueError()
        urls = [k for k in ("url","httpUrl","serverUrl") if k in cfg]
        if len(urls)!=1:
            raise ValueError()
        cfg["url"]=cfg.pop(urls[0])
        if urlsplit(cfg["url"]).query:
            raise ValueError()
        for key in ("headers","http_headers"):
            for k,v in cfg.pop(key,{}).items():
                if k.lower()=="authorization" and v.lower().startswith("bearer "):
                    if "bearer_token_env_var" in cfg:
                        raise ValueError()
                    cfg["bearer_token_env_var"]=reference(v[7:])
                else:
                    if k in cfg.get("env_http_headers",{}):
                        raise ValueError()
                    cfg.setdefault("env_http_headers",{})[k]=reference(v)
    if any(not isinstance(arg,str) or re.search(r"\$\{|\{env:",arg)
           for arg in [cfg.get("command",""),cfg.get("cwd",""),cfg.get("url",""),*cfg.get("args",[])]):
        raise ValueError()
    return cfg
