"""Loopback MCP Panel API. Only the bundled frontend may access editable profiles."""
import ctypes
import hashlib
import json
import ntpath
import os
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

import configuration
import gateway
import i18n
import local_ports
import manage
import operations
import recommendations
from configuration import POLICIES
from i18n import tr
from transport import VERSION, Failure

DEFAULT_PORT = 22234
WRITE_LOCK = threading.Lock()
LABELS = dict(zip(manage.CLIENTS, ("Claude Code", "Codex", "Pi", "Antigravity")))
COLORS = dict(zip(manage.CLIENTS, ("#C16B41", "#087967", "#8263C8", "#3574C6")))
DEFAULTS = dict(command="", args=[], cwd="", url="", connection_file=None, description="", enabled=True,
                startup_timeout_sec=10, tool_timeout_sec=120, env={}, env_vars=[], env_from={},
                env_http_headers={}, bearer_token_env_var="", enabled_tools=None, disabled_tools=[],
                confirm_tools=[], read_tools=[], pinned_tools=[])


def resource_dir():
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


class ApiError(Exception):
    def __init__(self, message, field=None, status=400):
        super().__init__(message)
        self.field = field
        self.status = status


def require(condition, message, field=None):
    if not condition:
        raise ApiError(message, field)


def normalize(v):
    """Build value-free display summaries and temporary comparison data."""
    cmd = v.get("command", "")
    url = v.get("serverUrl", v.get("url", v.get("httpUrl", "")))
    args = v.get("args") or []
    typ = "STDIO" if cmd else ("SSE" if v.get("type") == "sse" else ("HTTP" if url else "?"))
    spec = v.get("connection_file")
    if spec:
        typ = "JSON"
    env = v.get("env") or {}
    if not isinstance(env, dict):
        raise TypeError("Invalid environment.")
    off = v.get("enabled") is False or v.get("disabled") is True
    auth = []
    if spec and "token" in spec:
        auth.append(tr("Custom header") if "header" in spec else "Bearer")
    for k, label in [
        ("headersHelper", tr("Dynamic headers")),
        ("env_http_headers", tr("Env headers")),
        ("bearer_token_env_var", tr("Token variable")),
        ("oauth", "OAuth"),
        ("auth", tr("Auth config")),
    ]:
        if v.get(k):
            auth.append(label)
    if v.get("headers") or v.get("http_headers"):
        auth.append(tr("Custom headers"))
    if "MCP_REMOTE_CONFIG_DIR" in env:
        auth.append(tr("Shared OAuth"))
    extra = []
    if env:
        extra.append(tr("Environment variables  ·  {0}").format(len(env)))
    refs = len(v.get("env_vars") or []) + len(v.get("env_from") or {})
    if refs:
        extra.append(tr("Forwarded variables  ·  {0}").format(refs))
    if args:
        extra.append(tr("Arguments  ·  {0}").format(len(args)))
    if v.get("enabled_tools") is not None:
        extra.append(tr("Allowed tools  ·  {0}").format(len(v["enabled_tools"])))
    if v.get("confirm_tools"):
        extra.append(tr("Per-call approval"))
    if v.get("disabled_tools"):
        extra.append(tr("Blocklist"))
    if v.get("pinned_tools"):
        extra.append(tr("{0} pinned").format(len(v["pinned_tools"])))
    if v.get("read_tools"):
        extra.append(tr("Read filter"))
    if "toolExposure" in v:
        extra.append(tr("Per-tool exposure"))
    if "omit_tools_from" in v:
        extra.append(tr("Exposure limit"))
    if v.get("exposure") in ("direct", "hidden", "deferred", "codemode"):
        extra.append(v["exposure"])
    if any("timeout" in k for k in v):
        extra.append(tr("Timeouts"))
    if v.get("required"):
        extra.append(tr("Required"))
    if spec:
        dest = ntpath.basename(spec["path"])
    elif cmd:
        dest = ntpath.basename(cmd)
    else:
        try:
            u = urlsplit(url)
            dest = (u.hostname or tr("Unknown host")) + (f":{u.port}" if u.port else "")
        except ValueError:
            dest = tr("Unknown host")
    ignored = {
        "env_from",
        "type",
        "url",
        "serverUrl",
        "httpUrl",
        "command",
        "args",
        "env",
        "env_vars",
        "enabled",
        "disabled",
        "description",
        "headers",
        "http_headers",
        "headersHelper",
        "env_http_headers",
        "bearer_token_env_var",
        "auth",
        "oauth",
        "connection_file",
    }
    options = {k: x for k, x in v.items() if k not in ignored}
    for key in POLICIES:
        if isinstance(options.get(key), list) and all(isinstance(n, str) for n in options[key]):
            options[key] = sorted(set(options[key]))
    refs = {k: k for k in v.get("env_vars", []) if isinstance(k, str)}
    refs.update(v.get("env_from") or {})
    if not cmd:
        refs.update(v.get("env_http_headers") or {})
        if v.get("bearer_token_env_var"):
            refs["Authorization"] = v["bearer_token_env_var"]
    labels = {
        "transport": typ,
        "disabled": off,
        "target": (ntpath.normcase(cmd) if cmd else url),
        "description": v.get("description", ""),
        "args": args,
        "auth": auth,
        "env": (env, refs),
        "options": options,
    }
    address = None if cmd else local_ports.endpoint(url)
    if spec:
        labels["target"] = {k: spec[k] for k in ("path", "port", "url", "endpoint") if k in spec}
        labels["auth"] = [auth, spec.get("token"), spec.get("header")]
        address = ("localhost", tuple(sorted(labels["target"].items())))
    return {
        "type": typ,
        "dest": dest,
        "off": off,
        "auth": ", ".join(auth),
        "endpoint": address,
        "optionsSummary": extra,
        "compare": labels,
    }


def changed_keys(mappings):
    missing = object()
    return [
        k
        for k in sorted(set().union(*mappings))
        if any(m.get(k, missing) != mappings[0].get(k, missing) for m in mappings[1:])
    ]


def difference_notes(active):
    envs = [v["compare"]["env"] for v in active]
    variables = changed_keys([e[0] for e in envs])
    variables += changed_keys([e[1] for e in envs])
    options = changed_keys([v["compare"]["options"] for v in active])
    for item in active:
        cfg = item["compare"]["options"]
        notes = [tr("Variable differs  ·  ") + key for key in variables]
        for key in options:
            if key in ("startup_timeout_sec", "tool_timeout_sec"):
                title, default = (tr("Startup"), 10) if key == "startup_timeout_sec" else (tr("Call"), 120)
                if key in cfg and type(cfg[key]) in (int, float):
                    notes.append(tr("{0} timeout  ·  {1}s").format(title, cfg[key]))
                elif item.get("managed") or "index" in item:
                    notes.append(tr("{0} timeout  ·  default {1}s").format(title, default))
                else:
                    notes.append(tr("{0} timeout  ·  not set").format(title))
            elif key in ("enabled_tools", "disabled_tools"):
                title = tr("Allowlist") if key == "enabled_tools" else tr("Blocklist")
                notes.append(
                    title
                    + "  ·  "
                    + (tr("{0} set").format(len(cfg[key])) if isinstance(cfg.get(key), list) else tr("Not set"))
                )
            else:
                notes.append(tr("Option differs  ·  ") + key)
        item["notes"] = notes
    if (
        variables
        and not options
        and all(all(isinstance(e[0].get(k), str) and ntpath.isabs(e[0][k]) for k in variables) for e in envs)
    ):
        return tr("Paths set in environment variables differ by agent.")
    if options and not variables:
        labels = []
        for k, label in (
            ("startup_timeout_sec", tr("Startup timeout")),
            ("tool_timeout_sec", tr("Call timeout")),
            ("enabled_tools", tr("Allowlist")),
            ("disabled_tools", tr("Blocklist")),
        ):
            if k in options:
                labels.append(label)
        if len(labels)==len(options):return " · ".join(labels)+tr(" settings differ.")
    return tr("Same config letter means the compared settings match.")


def revision(cfg):
    return hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()


def entry_for(client, name, cfg, managed):
    entry = normalize(cfg)
    server = gateway.Server(manage.profile(client), name, cfg) if managed else None
    tools = server.cached if server else None
    refreshed = (datetime.fromtimestamp(server.stamp / 1e9).isoformat(timespec="seconds")
                 if server and server.stamp is not None else None)
    entry.update(managed=managed, direct=not managed, enabled=not entry["off"],
                 isOauth="MCP_REMOTE_CONFIG_DIR" in (cfg.get("env") or {}),
                 toolsIndexed=tools is not None, tools=sorted(tools or {}, key=str.casefold),
                 toolCount=len(tools) if tools is not None else None, refreshedAt=refreshed,
                 stale=bool(server and server.stale), revision=revision(cfg) if managed else None,
                 config=DEFAULTS | cfg if managed else None)
    return entry


def server_row(name, entries, total):
    active = [v for v in entries.values() if v]
    variants = []
    for item in active:
        if item["compare"] not in variants:
            variants.append(item["compare"])
        item["variant"] = chr(65 + variants.index(item["compare"]))
    explanation = difference_notes(active)
    diffs = set(changed_keys([v["compare"] for v in active]))
    options = set(changed_keys([v.pop("compare")["options"] for v in active]))
    policies = {*POLICIES, "toolExposure", "exposure", "omit_tools_from"}
    sections = []
    if diffs & {"transport", "target", "args", "description"}:
        sections.append("general")
    if diffs & {"env", "auth"}:
        sections.append("env")
    if "disabled" in diffs or options - policies:
        sections.append("runtime")
    if options & policies:
        sections.append("permissions")

    def common(key):
        return active[0][key] if all(v[key] == active[0][key] for v in active) else ""

    return dict(name=name, count=len(active), totalClients=total, missing=len(active) < total,
                hasDiffs=bool(diffs), diffSections=sections, explanation=explanation,
                anyOff=any(v["off"] for v in active), managed=any(v["managed"] for v in active),
                commonType=common("type"), commonDest=common("dest"), entries=entries)


def snapshot():
    """Read native registrations and local caches without starting any MCP servers."""
    clients, by_client = [], {}
    for client, relative in manage.CLIENTS.items():
        path = manage.profile(client)
        connected = indexed = False
        error = None
        entries = {}
        try:
            native = manage.sources(client, missing=True)[3]
            reg = native.get(manage.GATE)
            connected = manage.managed_entry(client, reg)
            indexed = connected and manage.is_indexed(client, reg)
            entries = {k: entry_for(client, k, cfg, False) for k, cfg in native.items()
                       if not (connected and k == manage.GATE)}
            if connected:
                for name, cfg in gateway.load_profile(path).items():
                    if name in entries:
                        error = tr("Duplicate entry")
                        continue
                    entries[name] = entry_for(client, name, cfg, True)
        except (Failure, OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
            error = tr("Read failed")
        by_client[client] = entries
        clients.append(dict(id=client, label=LABELS[client], color=COLORS[client], connected=connected,
                            indexed=indexed, supportsIndexed=client in manage.INDEXED_CLIENTS,
                            configPath=str(manage.HOME / relative), profilePath=str(path),
                            error=error, serverCount=len(entries)))
    total = sum(c["connected"] or bool(c["serverCount"]) for c in clients)
    names = sorted(set().union(*by_client.values()), key=str.casefold)
    rows = {n: server_row(n, {c: v.get(n) for c, v in by_client.items()}, total) for n in names}
    return clients, rows


class PortScanner:
    """Poll the OS listener table and local connection files, never the endpoints."""
    def __init__(self):
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.state = {}
        self.worker = threading.Thread(target=self.run, daemon=True, name="panel-ports")
        self.worker.start()

    def run(self):
        while not self.stop.wait(30):
            with self.lock:
                self.state = local_ports.lookup(self.state)

    def close(self):
        self.stop.set()
        self.worker.join()

    def report(self, rows, refresh=False):
        error = False
        try:
            settings = local_ports.load_settings()
        except (OSError, ValueError):
            settings, error = {}, True
        groups = local_ports.targets(rows, settings)
        with self.lock:
            if refresh or groups.keys() != self.state.keys():
                self.state = local_ports.lookup(groups)
            state = self.state
        items = []
        for key, clients in groups.items():
            name, host, _ = key
            port, status = state[key]
            display = f"[{host}]" if ":" in host else host
            items.append(dict(name=name, host=host, port=port, address=f"{display}:{port or '?'}",
                              state={True: "open", False: "closed", None: "unknown"}[status],
                              clients=list(clients)))
        stdio = [n for n, r in rows.items() if any(v and v["type"] == "STDIO" for v in r["entries"].values())]
        return dict(error=error, checking=False, summary=local_ports.summary(state), items=items,
                    stdioMappings={n: str(v) for n, v in settings.items()}, stdioServers=stdio)


def valid_name(name):
    require(isinstance(name, str) and re.fullmatch(r"[\w.-]{1,100}", name)
            and name not in (manage.GATE, "node_repl", ".", ".."),
            "Enter a unique server name using letters, numbers, dots, underscores or hyphens.", "name")
    return name


def valid_client(client):
    require(isinstance(client, str) and client in manage.CLIENTS, "Select a supported client.", "client")
    return client


def selection(clients, allow_empty=False):
    require(isinstance(clients, list) and (clients or allow_empty)
            and all(isinstance(c, str) and c in manage.CLIENTS for c in clients)
            and len(set(clients)) == len(clients), "Select valid clients without duplicates.", "clients")
    return clients


def flag(body, key, default=None):
    value = body.get(key, default)
    require(type(value) is bool, "Expected true or false.", key)
    return value


def options(cfg, old=None):
    result = {} if old is None else old.copy()
    for key in ("description", *manage.SYNC_FIELDS):
        if key not in cfg:
            continue
        value = cfg[key]
        if key == "enabled_tools" and value is None:
            result.pop(key, None)
            continue
        if key in POLICIES:
            check_list(key, value)
            require(key not in ("read_tools", "pinned_tools") or "*" not in value,
                    "Name each read or pinned tool explicitly.", key)
        elif key.endswith("_sec"):
            require(type(value) in (float, int) and 0 < value <= 86400,
                    tr("Enter a time over 0 and up to 86400 seconds."), "timeouts")
        elif key == "enabled":
            flag(cfg, key)
        else:
            require(isinstance(value, str), "Expected a description.", key)
        if value != DEFAULTS[key] or key in result:
            result[key] = value
    return result


def check_list(key, value):
    require(isinstance(value, list) and all(isinstance(x, str) and "\0" not in x for x in value),
            f"{key} must be an array of strings.", key)


def configuration_for(kind, cfg):
    require(isinstance(cfg, dict) and cfg.keys() <= gateway.OPTIONS, "Invalid configuration.", "config")
    transports = {"stdio": ("command", *configuration.STDIO), "http": ("url", *configuration.HTTP),
                  "json": ("connection_file",)}
    require(isinstance(kind, str) and kind in transports, "Select a connection type.", "kind")
    for other_kind, fields in transports.items():
        if other_kind != kind:
            for key in fields:
                require(key not in cfg or cfg[key] == DEFAULTS[key],
                        tr("Some items don't match the connection type."), key)
    result = options(cfg)
    primary, *extra = transports[kind]
    result[primary] = cfg.get(primary)
    for key in extra:
        if key in cfg and cfg[key] != DEFAULTS[key]:
            result[key] = cfg[key]
    for key in ("command", "url", "cwd", "bearer_token_env_var"):
        if key in result:
            value = result[key]
            require(isinstance(value, str) and value.strip() and "\0" not in value,
                    f"Enter a valid {key}.", key)
    for key in ("args", "env_vars"):
        if key in result:
            check_list(key, result[key])
    for key in ("env", "env_from", "env_http_headers"):
        if key in result:
            require(isinstance(result[key], dict) and all(isinstance(v, str) and "\0" not in v
                    for v in result[key].values()), f"{key} must map names to strings.", key)
    try:
        configuration.check_transport(result)
    except ValueError as exc:
        field = primary
        if kind == "stdio":
            field = "env"
        if kind == "http":
            try:
                configuration.check_transport({"url": result["url"]})
            except ValueError:
                pass
            else:
                field = "bearer_token_env_var" if "bearer_token_env_var" in result else "env_http_headers"
        raise ApiError(str(exc), field) from exc
    return result


def managed_profiles(clients=None):
    """Snapshot the original bytes used for optimistic multi-profile commits."""
    profiles = {}
    for client in manage.CLIENTS if clients is None else clients:
        native = manage.sources(client, missing=True)[3]
        if not manage.managed_entry(client, native.get(manage.GATE)):
            require(clients is None, "Connect the selected agents first.", "clients")
            continue
        path = manage.profile(client)
        raw = path.read_bytes()
        profiles[client] = (path, raw, gateway.validate_profile(json.loads(raw)), native)
    return profiles


def commit(profiles):
    changes = []
    for path, raw, entries, _ in profiles.values():
        doc = {"mcpServers": entries}
        gateway.validate_profile(doc)
        changes.append((path, raw, json.dumps(doc, ensure_ascii=False).encode()))
    manage.commit(changes)


def add_servers(items, clients):
    profiles = managed_profiles(clients)
    for _, _, entries, native in profiles.values():
        for name, cfg in items.items():
            require(name not in entries and name not in native, f"{name} is already registered.", "name")
            entries[name] = cfg
    commit(profiles)


def existing(name, clients=None):
    profiles = managed_profiles(clients)
    selected = {c: p for c, p in profiles.items() if name in p[2] and name not in p[3]}
    require(selected and (clients is None or len(selected) == len(clients)),
            "No matching managed registration. Check the selected agents.", "clients")
    return selected


def refresh_one(name, client):
    try:
        with closing(gateway.Gateway(manage.profile(client))) as g:
            result = g.invoke("search_tools", {"server": name, "refresh": True})
            if result.get("isError"):
                raise Failure(result["content"][0]["text"])
            tools = sorted(g.servers[name].cached or {}, key=str.casefold)
            return dict(ok=True, toolCount=len(tools), tools=tools, error=None)
    except Exception as exc:
        return dict(ok=False, toolCount=0, tools=[], error=str(exc) or tr("Connection failed"))


def refresh_tools(name, clients):
    with ThreadPoolExecutor(max_workers=len(manage.CLIENTS)) as pool:
        jobs = {c: pool.submit(refresh_one, name, c) for c in clients}
        return {c: job.result() for c, job in jobs.items()}


def check_revisions(body, configs):
    if "revisions" in body and body["revisions"] != {
            c: revision(cfg) for c, cfg in configs.items() if cfg is not None}:
        raise ApiError("The configuration changed. Reload it before saving.", status=409)


def checked_profiles(body, name, clients):
    profiles = existing(name, clients)
    check_revisions(body, {c: entries[name] for c, (_, _, entries, _) in profiles.items()})
    return profiles


def edit_server(name, body, create=False):
    clients = selection(body.get("clients"))
    refresh = flag(body, "refresh", False)
    preserve = flag(body, "preserveEnabled", False)
    cfg = body.get("config")
    require(isinstance(cfg, dict), "Expected a configuration object.", "config")
    mode = body.get("mode", "replace")
    require(mode in ("replace", "patch_options"), "Invalid edit mode.", "mode")
    result = {"name": name, "refreshResults": None}
    if create:
        value = configuration_for(body.get("kind"), cfg)
        if refresh and not value.get("enabled", True):
            result["refreshClients"] = []
        add_servers({name: value}, clients)
    else:
        profiles = checked_profiles(body, name, clients)
        for _, _, entries, _ in profiles.values():
            old = entries[name]
            if mode == "patch_options" or "MCP_REMOTE_CONFIG_DIR" in old.get("env", {}):
                replacement = options(cfg, old)
                configuration.check_transport(replacement)
            else:
                replacement = configuration_for(body.get("kind"), cfg)
            if preserve:
                if "enabled" in old:
                    replacement["enabled"] = old["enabled"]
                else:
                    replacement.pop("enabled", None)
            # Preserve explicit defaults when the displayed values are unchanged.
            if (DEFAULTS | replacement) != (DEFAULTS | old):
                entries[name] = replacement
        if refresh:
            result["refreshClients"] = [c for c, p in profiles.items() if p[2][name].get("enabled", True)]
        commit(profiles)
        result["updated"] = clients
    return result


def history(name, client):
    cfg = existing(name, [client])[client][2][name]
    labels = {"indexed": tr("Refresh list"), "offline": tr("Connection failed"),
              "success": tr("Call succeeded"), "error": tr("Tool errors"),
              "declined": tr("Approval denied"), "uncertain": tr("Result needs checking")}
    events = [dict(timestamp=t, timeLabel=datetime.fromtimestamp(t).strftime("%m/%d  %H:%M:%S"),
                   kind=k, label=labels.get(k, tr("Other")))
              for t, k in gateway.Server(manage.profile(client), name, cfg).history()]
    oauth = None
    if "MCP_REMOTE_CONFIG_DIR" in cfg.get("env", {}):
        folder, group = manage.shared_login(name, client)
        oauth = dict(sharedClients=list(group), loginSaved=manage.login_saved(folder))
    return dict(client=client, events=events, oauth=oauth)


def server_action(method, name, action, query, body):
    if method == "GET" and action == "history":
        return history(name, valid_client(query.get("client")))
    if method == "PUT" and not action:
        return edit_server(name, body)
    if method == "DELETE" and not action:
        require(body.keys() <= {"clients", "revisions"} and query.keys() <= {"client"},
                "Specify clients in the body or client in the query.", "clients")
        clients = None
        if "client" in query:
            require("clients" not in body, "Choose one way to specify clients.", "clients")
            clients = [valid_client(query["client"])]
        elif "clients" in body:
            clients = selection(body["clients"])
        profiles = checked_profiles(body, name, clients)
        for _, _, entries, _ in profiles.values():
            del entries[name]
        commit(profiles)
        return {"removed": list(profiles)}
    if method == "POST" and action == "toggle":
        clients = selection(body["clients"]) if "clients" in body else None
        profiles = checked_profiles(body, name, clients)
        for _, _, entries, _ in profiles.values():
            entries[name]["enabled"] = flag(body, "enabled")
        commit(profiles)
        return {"updated": list(profiles)}
    if method == "POST" and action == "assign":
        clients = selection(body.get("clients"), allow_empty=True)
        source = valid_client(body.get("source"))
        expected = {c: entries.get(name) for c, (_, _, entries, native) in managed_profiles().items()
                    if name not in native}
        check_revisions(body, expected)
        if "expected" in body:
            require(set(selection(body["expected"], allow_empty=True)) ==
                    {c for c, cfg in expected.items() if cfg is not None},
                    "A registration changed. Refresh the panel.", "clients")
        manage.assign_profiles(name, source, clients, expected)
        return {}
    if method == "POST" and action == "refresh":
        clients = selection(body.get("clients", []), allow_empty=True)
        profiles = existing(name, clients or None)
        clients = [c for c, p in profiles.items() if p[2][name].get("enabled", True)]
        return {"results": refresh_tools(name, clients)}
    if method == "POST" and action == "oauth":
        client = valid_client(body.get("client"))
        require(body.get("action") in ("reconnect", "disable_all"), "Invalid OAuth action.", "action")
        existing(name, [client])
        _, group = manage.shared_login(name, client)
        manage.update_login(name, group, reconnect=body["action"] == "reconnect")
        return {}
    raise ApiError("Unknown server action.", status=404)


def add_oauth(body):
    name = valid_name(body.get("name"))
    require(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name),
            "Use a lowercase OAuth name up to 64 characters.", "name")
    clients = selection(body.get("clients"))
    managed_profiles(clients)
    url, transport = body.get("url"), body.get("transport", "http-only")
    require(transport in ("http-only", "sse-only"), "Invalid OAuth transport.", "transport")
    require(isinstance(url, str), "Enter an HTTPS URL.", "url")
    try:
        configuration.check_transport({"url": url})
        manage.add_oauth(name, url, clients, transport=transport)
    except (ValueError, Failure) as exc:
        field = "name" if "registration" in str(exc) or "already" in str(exc) else "url"
        raise ApiError(str(exc), field) from exc
    return {"name": name}


def local_path(value, field):
    require(isinstance(value, str) and "\0" not in value, "Choose a local path.", field)
    path = Path(value)
    require(path.is_absolute() and not path.drive.startswith("\\") and not value.startswith("//"),
            "Choose an absolute local path.", field)
    return path


def parse_import(body):
    if "filePath" in body:
        path = local_path(body["filePath"], "filePath")
        require(path.is_file(), "Select an existing settings file.", "filePath")
        configs, skipped = manage.import_candidates(path)
    else:
        text, fmt = body.get("text"), body.get("format", "auto")
        require(isinstance(text, str) and text.strip(), "Paste JSON or TOML settings.", "text")
        require(fmt in ("auto", "json", "toml"), "Invalid import format.", "format")
        toml = fmt == "toml" or (fmt == "auto" and not text.lstrip().startswith("{"))
        configs, skipped = manage.import_text(text, toml=toml)
    candidates = []
    for name, cfg in configs.items():
        refs = set(cfg.get("env_vars", []))
        for key in ("env_from", "env_http_headers"):
            refs.update(cfg.get(key, {}).values())
        if "bearer_token_env_var" in cfg:
            refs.add(cfg["bearer_token_env_var"])
        candidates.append(dict(name=name, kind=configuration.transport_kind(cfg).lower(),
                               dest=normalize(cfg)["dest"], requiredEnvVars=sorted(refs), config=cfg))
    return dict(skipped=skipped, candidates=candidates)


def commit_import(body):
    clients = selection(body.get("clients"))
    enable = flag(body, "enable", False)
    flag(body, "refresh", False)
    items = body.get("items")
    require(isinstance(items, list) and items, "Select servers to import.", "items")
    configs = {}
    for item in items:
        require(isinstance(item, dict), "Invalid import item.", "items")
        name = valid_name(item.get("name"))
        require(name not in configs, f"Duplicate server name {name}.", "name")
        cfg = item.get("config")
        require(isinstance(cfg, dict), "Invalid import configuration.", "config")
        # Reapply the same restrictions as preview, even for a hand-edited request.
        try:
            imported = configuration.imported(cfg)
        except (AttributeError, TypeError, ValueError) as exc:
            raise ApiError("Unsupported import. Use environment references for credentials.", "config") from exc
        configs[name] = dict(imported, enabled=enable)
    add_servers(configs, clients)
    return dict(added=list(configs), refreshResults=None)


def agent_action(method, client, action, query, body):
    supports = client in manage.INDEXED_CLIENTS
    path = manage.profile(client)
    if method == "GET" and action == "snippet":
        value = query.get("indexed", str(supports).lower())
        require(value in ("true", "false"), "Invalid indexed selection.", "indexed")
        return dict(client=client, configPath=str(manage.HOME / manage.CLIENTS[client]),
                    profileExists=path.is_file(), profileServerCount=len(gateway.load_profile(path)) if path.is_file() else 0,
                    supportsIndexed=supports, defaultIndexed=supports,
                    snippet=manage.native_snippet(client, value == "true"))
    if method == "POST" and action == "connect":
        manage.set_connected(client, True, indexed=flag(body, "indexed", supports))
        return {}
    if method == "POST" and action == "disconnect":
        entry = manage.sources(client)[3].get(manage.GATE)
        manage.set_connected(client, False, expected=entry)
        return {}
    raise ApiError("Unknown agent action.", status=404)


def usage(days, client):
    rows, unavailable = [], []
    for c in manage.CLIENTS if client == "all" else [client]:
        try:
            stats = operations.summary(manage.profile(c), days)
        except Exception:
            unavailable.append(c)
            continue
        for name, data in stats.items():
            n, e, u = data["calls"], data["errors"], data["uncertain"]
            rows.append(dict(client=c, clientLabel=LABELS[c], server=tr("(All)") if name == "(전체)" else name,
                             calls=n, success=n-e-u, errors=e, uncertain=u, averageMs=data["average_ms"],
                             rawKiB=data["bytes"]/1024, views=data["views"], savedKiB=data["saved"]/1024,
                             searches=data["searches"], details=data["details"]))
    rows.sort(key=lambda row: -row["calls"])
    totals = {k: sum(r[k] for r in rows) for k in ("calls", "success", "errors", "uncertain")}
    return dict(days=days, client=client, totals=totals, unavailable=unavailable, rows=rows)


def candidates(client, days):
    path = manage.profile(client)
    if not path.is_file():
        return []
    reg = manage.sources(client, missing=True)[3].get(manage.GATE)
    if manage.managed_entry(client, reg) and manage.is_indexed(client, reg):
        return []
    with closing(gateway.Gateway(path)) as g:
        return recommendations.candidates(g, days)


def suggestions(days, client):
    rows, unavailable = [], []
    for c in manage.CLIENTS if client == "all" else [client]:
        try:
            choices = candidates(c, days)
        except Exception:
            unavailable.append(c)
            continue
        for row in choices:
            rows.append(dict(client=c, clientLabel=LABELS[c], server=row.server, tool=row.name,
                             key=row.key.hex(), calls=row.calls, days=row.days, discovered=row.discovered,
                             direct=row.direct, size=row.size, tokens=row.tokens, pinned=row.pinned, status=row.status))
    rows.sort(key=lambda r: (r["status"] != "Suggested", not r["pinned"], -r["discovered"], -r["calls"], r["size"]))
    return dict(days=days, suggestedCount=sum(r["status"] == "Suggested" for r in rows),
                totalCount=len(rows), unavailable=unavailable, rows=rows)


def apply_suggestion(body):
    client = valid_client(body.get("client"))
    days = body.get("days", 30)
    require(days in (7, 30), "Choose 7 or 30 days.", "days")
    for row in candidates(client, days):
        if (row.key.hex(), row.server, row.name) == (body.get("key"), body.get("server"), body.get("tool")):
            manage.apply_recommendation(client, row, days)
            return {"pinned": not row.pinned}
    raise ApiError("Recommendation no longer available.", "key")


def pick_file(kind="any"):
    from ctypes import wintypes as w

    filters = {"exe": "Programs\0*.exe;*.cmd;*.bat;*.com\0", "json": "JSON\0*.json\0",
               "import": "MCP settings\0*.json;*.toml\0", "any": ""}
    require(isinstance(kind, str) and kind in filters, "Unknown file filter.", "filter")
    if os.name != "nt":
        return None

    class OpenFileName(ctypes.Structure):
        _fields_ = [
            ("lStructSize", w.DWORD), ("hwndOwner", w.HWND), ("hInstance", w.HINSTANCE),
            ("lpstrFilter", w.LPCWSTR), ("lpstrCustomFilter", w.LPWSTR), ("nMaxCustFilter", w.DWORD),
            ("nFilterIndex", w.DWORD), ("lpstrFile", w.LPWSTR), ("nMaxFile", w.DWORD),
            ("lpstrFileTitle", w.LPWSTR), ("nMaxFileTitle", w.DWORD), ("lpstrInitialDir", w.LPCWSTR),
            ("lpstrTitle", w.LPCWSTR), ("Flags", w.DWORD), ("nFileOffset", w.WORD),
            ("nFileExtension", w.WORD), ("lpstrDefExt", w.LPCWSTR), ("lCustData", w.LPARAM),
            ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", w.LPCWSTR), ("pvReserved", ctypes.c_void_p),
            ("dwReserved", w.DWORD), ("FlagsEx", w.DWORD),
        ]

    buf = ctypes.create_unicode_buffer(32768)
    dialog = OpenFileName(lStructSize=ctypes.sizeof(OpenFileName), nFilterIndex=1,
                          lpstrFilter=filters[kind] + "All files\0*.*\0\0",
                          lpstrFile=ctypes.cast(buf, w.LPWSTR), nMaxFile=len(buf),
                          Flags=0x1000 | 0x8)  # OFN_FILEMUSTEXIST | OFN_NOCHANGEDIR
    comdlg = ctypes.WinDLL("comdlg32")
    if comdlg.GetOpenFileNameW(ctypes.byref(dialog)):
        return buf.value
    if comdlg.CommDlgExtendedError():
        raise ApiError("Could not open the Windows file picker.")
    return None


def pick_folder():
    from ctypes import wintypes as w
    if os.name != "nt":
        return None

    class BrowseInfo(ctypes.Structure):
        _fields_ = [("owner", w.HWND), ("root", ctypes.c_void_p), ("display", w.LPWSTR),
                    ("title", w.LPCWSTR), ("flags", w.UINT), ("callback", ctypes.c_void_p),
                    ("param", w.LPARAM), ("image", ctypes.c_int)]

    ole = ctypes.WinDLL("ole32")
    shell = ctypes.WinDLL("shell32")
    shell.SHBrowseForFolderW.restype = ctypes.c_void_p
    if ole.CoInitializeEx(None, 2) < 0:  # STA on this request thread
        raise ApiError("Could not initialize the Windows folder picker.")
    try:
        buf = ctypes.create_unicode_buffer(32768)
        info = BrowseInfo(display=ctypes.cast(buf, w.LPWSTR), flags=0x51)  # filesystem, edit box, new UI
        pidl = shell.SHBrowseForFolderW(ctypes.byref(info))
        if not pidl:
            return None
        try:
            if shell.SHGetPathFromIDListEx(ctypes.c_void_p(pidl), buf, len(buf), 0):
                return buf.value
            return None
        finally:
            ole.CoTaskMemFree.restype = None
            ole.CoTaskMemFree(ctypes.c_void_p(pidl))
    finally:
        ole.CoUninitialize.restype = None
        ole.CoUninitialize()


def reveal(body):
    if "client" in body:
        client = valid_client(body["client"])
        target = body.get("target")
        require(target in ("config", "profile"), "Choose config or profile.", "target")
        path = manage.profile(client) if target == "profile" else manage.HOME / manage.CLIENTS[client]
        while not path.exists() and path.parent != path:
            path = path.parent
    else:
        path = local_path(body.get("path"), "path")
    require(path.exists(), "The path does not exist.", "path")
    if os.name != "nt":
        raise ApiError("Explorer requires Windows.")
    subprocess.Popen(["explorer.exe", str(path) if path.is_dir() else "/select," + str(path)])


def language():
    return dict(language=i18n.LANGUAGE, languagePreference=i18n.preference())


def api(server, method, path, query, body):
    # Serialize local read-modify-write operations across tabs. Native dialogs,
    # read-only requests and downstream catalog refreshes can run independently.
    if (method == "GET" or path.startswith("/api/system/") or path == "/api/import/parse"
            or (method == "POST" and path.endswith("/refresh"))):
        return route(server, method, path, query, body)
    with WRITE_LOCK:
        result = route(server, method, path, query, body)
    if "refreshResults" in result and body.get("refresh"):
        clients = result.get("refreshClients", body["clients"])
        if "added" in result:
            result["refreshResults"] = ({n: refresh_tools(n, clients) for n in result["added"]}
                                        if body.get("enable") else {})
        else:
            result["refreshResults"] = refresh_tools(result["name"], clients)
    return result


def route(server, method, path, query, body):
    match method, path.split("/")[2:]:
        case "GET", ["health"]:
            return dict(app="mcp-panel", version=VERSION, port=server.server_port, **language())
        case "GET", ["state"]:
            clients, rows = snapshot()
            ports = server.scanner.report(rows)
            for row in rows.values():
                for entry in row["entries"].values():
                    if entry:
                        del entry["endpoint"]
            return dict(version=VERSION, port=server.server_port, **language(),
                        checkedAt=datetime.now().strftime("%H:%M:%S"),
                        clients=clients, servers=list(rows.values()), ports=ports)
        case "PUT", ["settings", "language"]:
            choice = body.get("choice")
            require(choice in i18n.CHOICES, "Unsupported language.", "choice")
            i18n.save_preference(choice)
            local_ports.LABELS = {True: tr("Open"), False: tr("Closed"), None: tr("Unknown")}
            return language()
        case "POST", ["servers"]:
            return edit_server(valid_name(body.get("name")), body, create=True)
        case "POST", ["servers", "oauth"]:
            return add_oauth(body)
        case _, ["servers", name, *rest] if len(rest) <= 1:
            return server_action(method, valid_name(name), rest[0] if rest else None, query, body)
        case "POST", ["import", "parse"]:
            return parse_import(body)
        case "POST", ["import", "commit"]:
            return commit_import(body)
        case "PUT", ["agents", "exposure"]:
            changes = body.get("changes")
            require(isinstance(changes, dict), "Expected exposure settings.", "changes")
            return {"changed": manage.configure_exposure(changes)}
        case _, ["agents", client, action]:
            return agent_action(method, valid_client(client), action, query, body)
        case "GET", ["clients", "other"]:
            detected = list(manage.discover_clients())
            return dict(detected=detected, targets=["Generic MCP", *detected, "VS Code format"],
                        sources=[c for c in manage.CLIENTS if manage.profile(c).is_file()])
        case "GET", ["clients", "other", "snippet"]:
            return {"snippet": manage.snippet(query.get("target", "Generic MCP"), valid_client(query.get("source")))}
        case ("POST", ["ports", "refresh"]) | ("PUT", ["ports", "mapping"]):
            rows = snapshot()[1]
            if method == "PUT":
                name, value = body.get("name"), body.get("value")
                require(isinstance(name, str) and name and isinstance(value, str), "Invalid mapping.", "value")
                require(not value or (name in rows and any(v and v["type"] == "STDIO"
                        for v in rows[name]["entries"].values())), "Select a stdio server.", "name")
                local_ports.set_source(name, value.strip())
            return {"ports": server.scanner.report(rows, refresh=True)}
        case "GET", [report] if report in ("usage", "recommendations"):
            client = query.get("client", "all")
            if client != "all":
                valid_client(client)
            days = query.get("days", "7" if report == "usage" else "30")
            require(days in ("7", "30") or (report == "usage" and days == "1"), "Invalid period.", "days")
            return (usage if report == "usage" else suggestions)(int(days), client)
        case "POST", ["recommendations", "apply"]:
            return apply_suggestion(body)
        case "POST", ["system", "pick-file"]:
            return {"path": pick_file(body.get("filter", body.get("kind", "any")))}
        case "POST", ["system", "pick-folder"]:
            return {"path": pick_folder()}
        case "POST", ["system", "reveal"]:
            reveal(body)
            return {}
        case "POST", ["system", "shutdown"]:
            return {}
    raise ApiError("Unknown API route.", status=404)


STATIC = {"/": ("index.html", "text/html"), "/index.html": ("index.html", "text/html"),
          "/styles.css": ("styles.css", "text/css"), "/i18n.js": ("i18n.js", "text/javascript"),
          "/app.js": ("app.js", "text/javascript"), "/favicon.ico": ("panel.ico", "image/x-icon")}


class PanelHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Windowed builds have no stderr. Request URLs are private.

    def send_data(self, status, data, mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime + ("" if mime.startswith("image/") else "; charset=utf-8"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store" if mime == "application/json" else "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def check_headers(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origins = {"http://" + h for h in hosts}
        if port == 80:
            hosts.update(("localhost", "127.0.0.1"))
        values = self.headers.get_all("Host", [])
        if len(values) != 1 or values[0] not in hosts:
            raise ApiError("Invalid Host.", status=403)
        if self.command not in ("GET", "HEAD"):
            for name, allowed in (("Origin", origins), ("Sec-Fetch-Site", {"same-origin", "none"})):
                values = self.headers.get_all(name, [])
                if len(values) > 1 or (values and values[0] not in allowed):
                    raise ApiError(f"Invalid {name}.", status=403)

    def read_body(self):
        lengths = self.headers.get_all("Content-Length", ["0"])
        require("Transfer-Encoding" not in self.headers and len(lengths) == 1 and lengths[0].isdecimal(),
                "Invalid request length.")
        size = int(lengths[0])
        if not size:
            return {}
        if size > 8 * 1024 * 1024:
            raise ApiError("Request body too large.", status=413)
        if len(self.headers.get_all("Content-Type", [])) != 1 or self.headers.get_content_type() != "application/json":
            raise ApiError("Expected application/json.", status=415)
        data = self.rfile.read(size)
        require(len(data) == size, "Incomplete request.")
        body = manage.parse("claude", data.decode("utf-8-sig"))
        require(isinstance(body, dict), "Expected a JSON object.")
        return body

    def dispatch(self):
        try:
            self.check_headers()
            url = urlsplit(self.path)
            path = unquote(url.path, errors="strict")
            require(not url.netloc and not url.scheme and "\\" not in path and ".." not in path.split("/"),
                    "Invalid path.")
            if path in STATIC and self.command in ("GET", "HEAD"):
                filename, mime = STATIC[path]
                base = resource_dir() if filename == "panel.ico" else self.server.web_dir
                file = base / filename
                if not file.is_file() or file.resolve().parent != base.resolve():
                    raise ApiError("Asset not found.", status=404)
                return self.send_data(200, file.read_bytes(), mime)
            if not path.startswith("/api/"):
                raise ApiError("Page not found.", status=404)
            query = dict(parse_qsl(url.query, keep_blank_values=True))
            body = self.read_body()
            method = "GET" if self.command == "HEAD" else self.command
            result = api(self.server, method, path, query, body)
            self.send_data(200, json.dumps({"ok": True, **result}, allow_nan=False).encode())
            if method == "POST" and path == "/api/system/shutdown":
                self.wfile.flush()
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        except ApiError as exc:
            status, error, field = exc.status, str(exc), exc.field
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except (ValueError, Failure, OSError, RecursionError) as exc:
            status, error, field = 400, str(exc) or "Invalid request.", None
        except Exception:
            status, error, field = 500, "Could not complete the panel request.", None
        result = {"ok": False, "error": error}
        if field:
            result["field"] = field
        self.send_data(status, json.dumps(result).encode())

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = dispatch


class PanelServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR could let two instances claim the same port.
    allow_reuse_address = os.name != "nt"

    def __init__(self, port=DEFAULT_PORT, web_dir=None):
        self.web_dir = Path(web_dir) if web_dir is not None else resource_dir() / "web"
        super().__init__(("127.0.0.1", port), PanelHandler)
        self.scanner = PortScanner()

    def server_close(self):
        if hasattr(self, "scanner"):
            self.scanner.close()
        super().server_close()

    def shutdown(self):
        self.scanner.close()
        super().shutdown()


def create_server(port=DEFAULT_PORT, web_dir=None):
    return PanelServer(port, web_dir)
