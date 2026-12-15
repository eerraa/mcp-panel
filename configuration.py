"""Transport settings shared by the editor, import preview and gateway."""
import re
from copy import deepcopy
from urllib.parse import urlsplit
from i18n import tr
from connection_file import valid_path, valid_endpoint, valid_pointer


class ValidationError(ValueError):
    """A fixed, localized message safe to display without exposing input."""


VARIABLE = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
HEADER = re.compile(r"[A-Za-z0-9_!#$%&'*+.^\x60|~-]+")
RESERVED_HEADERS = {"host", "content-length", "transfer-encoding", "connection", "accept",
                    "content-type", "mcp-session-id", "mcp-protocol-version", "upgrade", "proxy-authorization"}
STDIO = ("env", "env_vars", "env_from", "args", "cwd")
HTTP = ("env_http_headers", "bearer_token_env_var")
POLICIES = ("enabled_tools","disabled_tools","confirm_tools","read_tools","pinned_tools")
TABS = (tr("General"), tr("Environment variables"), tr("Run options"), tr("Tools & permissions"))


def transport_kind(cfg):
    if "connection_file" in cfg:
        return "JSON"
    return "HTTP" if "url" in cfg else "stdio"


def check_file(spec):
    if (not isinstance(spec, dict) or spec.keys() - {"path","port","url","endpoint","token","header"}
            or not all(isinstance(v,str) for v in spec.values()) or not valid_path(spec.get("path",""))):
        raise ValidationError(tr("Choose an absolute path to a local .json file."))
    if (("port" in spec) == ("url" in spec) or ("url" in spec and "endpoint" in spec)
            or not valid_endpoint(spec.get("endpoint","/mcp"))):
        raise ValidationError(tr("Choose either a port with a path such as /mcp or a full URL field."))
    if any(not valid_pointer(spec[k]) for k in ("port","url","token") if k in spec):
        raise ValidationError(tr("Use JSON pointers such as /port, /server/url or /token."))
    if "header" in spec and ("token" not in spec or not HEADER.fullmatch(spec["header"])
                             or spec["header"].lower() in RESERVED_HEADERS):
        raise ValidationError(tr("Check the custom header name and token field."))


def check_transport(cfg):
    if "connection_file" in cfg:
        if any(k in cfg for k in (*HTTP,*STDIO,"command","url")):
            raise ValidationError(tr("Some items don't match the connection type."))
        check_file(cfg["connection_file"])
        return
    local = "command" in cfg
    if local == ("url" in cfg) or any(k in cfg for k in (HTTP if local else STDIO)):
        raise ValidationError(tr("Some items don't match the connection type."))
    if local:
        if not cfg["command"].strip() or any("\0" in x for x in
                (cfg["command"], cfg.get("cwd",""), *cfg.get("args",()), *cfg.get("env",{}).values())):
            raise ValidationError(tr("Check the executable, arguments and paths."))
        names = [*cfg.get("env",{}), *cfg.get("env_vars",()), *cfg.get("env_from",{})]
        refs = [*cfg.get("env_vars",()), *cfg.get("env_from",{}).values()]
        if (any(not k or "=" in k or "\0" in k for k in names)
                or any(not VARIABLE.fullmatch(k) for k in refs)
                or len(names) != len({k.casefold() for k in names})):
            raise ValidationError(tr("Check env var names and duplicates."))
    else:
        address = urlsplit(cfg["url"])
        if (not address.hostname or address.username is not None or address.port == 0 or address.fragment
                or any(c.isspace() for c in cfg["url"]) or address.scheme not in ("https","http")
                or (address.scheme=="http" and address.hostname not in ("localhost","127.0.0.1","::1"))):
            raise ValidationError(tr("Enter an HTTPS or local HTTP URL."))
        mapping = cfg.get("env_http_headers",{})
        names = {k.lower() for k in mapping}
        if (len(names)!=len(mapping) or names & RESERVED_HEADERS or any(not HEADER.fullmatch(k) for k in mapping)
                or any(not VARIABLE.fullmatch(v) for v in mapping.values())):
            raise ValidationError(tr("Check header names and the env vars that supply their values."))
        if "bearer_token_env_var" in cfg and ("authorization" in names or
                not VARIABLE.fullmatch(cfg["bearer_token_env_var"])):
            raise ValidationError(tr("Check the Bearer token env var and the Authorization header."))


def reference(value):
    """Never evaluate shell syntax or substitute values at import time."""
    if isinstance(value,str):
        match = re.fullmatch(r"(?:\$\{(?:env:)?([A-Za-z_]\w*)\}|\{env:([A-Za-z_]\w*)\})", value)
        if match:
            return match[1] or match[2]
    raise ValidationError(tr("Env var reference required."))


def imported(entry):
    cfg = deepcopy(entry)
    if "connection_file" in cfg:
        # Only explicit local configuration may select a file to read.
        raise ValueError()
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
