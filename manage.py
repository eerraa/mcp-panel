"""Manage individual client registrations, profiles and shared OAuth providers."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import tempfile
import tomllib
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from gateway import load_profile, validate_profile, Failure
from exposure import INDEXED_CLIENTS
from configuration import imported, POLICIES, transport_kind

HOME = Path.home()
DATA = HOME / ".agents/mcp-panel"
CLIENTS = {"claude": ".claude.json", "codex": ".codex/config.toml",
           "pi": ".pi/agent/mcp.json", "antigravity": ".gemini/config/mcp_config.json"}
GATE = "mcp-panel"


def discover_clients():
    """Report user config file presence only. No project scan or credential reads."""
    appdata = Path(os.environ.get("APPDATA", HOME/"AppData/Roaming"))
    locations = {
        "Cursor": HOME/".cursor/mcp.json",
        "Windsurf": HOME/".codeium/windsurf/mcp_config.json",
        "VS Code": appdata/"Code/User/mcp.json",
        "VS Code Insiders": appdata/"Code - Insiders/User/mcp.json",
        "Claude Desktop": appdata/"Claude/claude_desktop_config.json",
        "Gemini CLI": HOME/".gemini/settings.json",
    }
    return {name: path for name, path in locations.items() if path.is_file()}


def launcher(source):
    require(source in CLIENTS, "Select a supported client.")
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).with_name("mcp-panel-gateway.exe")
        require(exe.is_file(), "Gateway executable missing.")
        entry = {"command": str(exe), "args": ["--profile", str(profile(source))]}
    else:
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe":
            exe = exe.with_name("python.exe")
        entry = {"command": str(exe), "args": ["-I","-B","-u",str(ROOT/"gateway.py"),
                                              "--profile",str(profile(source))]}
    return entry


def snippet(client, source):
    require(source in CLIENTS and profile(source).is_file(), "Select an existing profile.")
    entry = launcher(source)
    vscode = client.startswith("VS Code")
    if vscode:
        entry["type"] = "stdio"
    return json.dumps({"servers" if vscode else "mcpServers": {GATE: entry}}, ensure_ascii=False, indent=2)


def require(condition, reason):
    if not condition:
        raise Failure(reason)


def profile(client):
    return DATA / "profiles" / (client + ".json")


def create_profile(client):
    require(client in CLIENTS, "Select a supported client.")
    path = profile(client)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        f.write('{"mcpServers":{}}\n')


def registration(client, indexed=None):
    reg = launcher(client)
    if client == "codex":
        reg.update(tool_timeout_sec=1800, startup_timeout_sec=20)
    if client == "claude":
        reg.update(type="stdio")
    if client == "pi":
        reg.update(exposure="direct", timeout=1800, description="MCP Panel: discover tools with search_tools.")
    return with_exposure(client, reg, client in INDEXED_CLIENTS if indexed is None else indexed)


def native_snippet(client, indexed):
    reg = registration(client, indexed)
    if client == "codex":
        return gateway_block(reg)
    return json.dumps({"mcpServers":{GATE:reg}}, ensure_ascii=False, indent=2)


def with_exposure(client, reg, indexed):
    """Set just our own launch flags, leaving all other client options intact."""
    args = list(reg["args"])
    if "--client" in args:
        require(args[-2:] == ["--client", client], "Unexpected client override.")
        args = args[:-2]
    require(len(args)>=2 and args[-2]=="--profile" and Path(args[-1])==profile(client),
            "Unexpected gateway profile.")
    result = dict(reg, args=args)
    if indexed:
        require(client in INDEXED_CLIENTS, "Unsupported native discovery.")
        args.extend(["--client", client])
    if client == "codex":
        require(result.get("omit_tools_from", ["direct"]) == ["direct"], "Custom tool exposure.")
        if indexed:
            result["omit_tools_from"] = ["direct"]
        else:
            result.pop("omit_tools_from", None)
    return result


def is_indexed(client, entry):
    return client in INDEXED_CLIENTS and entry.get("args", [])[-2:] == ["--client", client]


def managed_entry(client, entry):
    """Identify this client's gateway from the actual registration, without stored state."""
    if not isinstance(entry, dict) or not isinstance(entry.get("command"), str):
        return False
    args = entry.get("args")
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        return False
    if is_indexed(client, entry):
        args = args[:-2]
    if len(args) < 2 or args[-2] != "--profile" or Path(args[-1]) != profile(client):
        return False
    if len(args) == 2:
        return Path(entry["command"]).name.lower() == "mcp-panel-gateway.exe"
    return (len(args) == 6 and args[:3] == ["-I", "-B", "-u"]
            and Path(args[3]).name.lower() == "gateway.py")


def configure_exposure(selection, *, dry=False, expected=None):
    """Change only requested, active registrations and check the complete result."""
    require(selection.keys() <= set(INDEXED_CLIENTS), "Unknown client.")
    changes = []
    for client, indexed in selection.items():
        source = sources(client)
        old = source[3].get(GATE)
        require(managed_entry(client, old) and type(indexed) is bool, "Unknown gateway registration.")
        if expected is not None:
            require(is_indexed(client, old) == expected[client], "The exposure setting changed.")
        reg = with_exposure(client, old, indexed)
        if reg != old:
            changes.append(registration_change(client, source, reg))
    if changes and not dry:
        commit(changes)
    return len(changes)


PROXY = Path("node_modules/mcp-remote/dist/proxy.js")


def oauth_runtime(*, source_install=False):
    if getattr(sys, "frozen", False) and not source_install:
        folder = Path(sys.executable).parent / "oauth"
        node = folder / "node.exe"
        require(node.is_file() and (folder/PROXY).is_file(),
                "Extract the complete ZIP including the oauth folder.")
        return str(node), folder/PROXY
    folder = HOME/".agents/bin/mcp-panel/oauth" if source_install else ROOT/"oauth"
    node = shutil.which("node")
    require(node and (folder/PROXY).is_file(), "Install the OAuth dependencies for the source edition.")
    return node, folder/PROXY


def oauth(url, scope, *, existing_proxy=None, transport='http-only'):
    require(transport in ('http-only','sse-only'), 'Unknown transport.')
    target = urlsplit(url)
    require(target.scheme == "https" and target.hostname and target.username is None
            and not target.query and not target.fragment and not any(c.isspace() for c in url)
            and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", scope), "Invalid OAuth target.")
    source_install = (getattr(sys, "frozen", False) and existing_proxy is not None and
                      Path(existing_proxy) == HOME/".agents/bin/mcp-panel/oauth"/PROXY)
    node, proxy = oauth_runtime(source_install=source_install)
    return {"command": node, "args": [str(proxy), url, "--transport", transport,
                                      "--auth-timeout", "360", "--silent"],
            "env": {"MCP_REMOTE_CONFIG_DIR": str(DATA / "auth" / scope)},
            "startup_timeout_sec": 380, "description": target.hostname}


def add_oauth(name, url, clients, *, transport='http-only'):
    """Register one shared login provider without opening a browser at startup."""
    require(name not in {GATE, "node_repl"} and clients and set(clients) <= CLIENTS.keys(),
            "Reserved name or empty selection.")
    cfg = oauth(url, name, transport=transport)
    changes = []
    for client in CLIENTS:
        path = profile(client)
        if not path.is_file() and client not in clients:
            continue
        raw = path.read_bytes()
        entries = load_profile(path)
        require(name not in entries, "That server name already exists. Copy its registration instead.")
        if client in clients:
            require(name not in sources(client)[3], "This client has a direct registration.")
            entries[name] = cfg
            changes.append((path, raw, json.dumps({"mcpServers": entries}, ensure_ascii=False).encode()))
    commit(changes)


def shared_login(name, client):
    """Snapshot only registrations that share a managed adapter, URL and login directory."""
    current = load_profile(profile(client))[name]
    folder = Path(current["env"]["MCP_REMOTE_CONFIG_DIR"])
    require(folder.parent == DATA/"auth" and folder == folder.resolve(), "Unmanaged login directory.")
    adapter = oauth(current["args"][1], folder.name, existing_proxy=current["args"][0], transport=current["args"][3])
    group = {}
    for c in CLIENTS:
        path = profile(c)
        if not path.is_file():
            continue
        raw = path.read_bytes()
        entries = validate_profile(json.loads(raw.decode("utf-8-sig")))
        for key, cfg in entries.items():
            if cfg.get("env", {}).get("MCP_REMOTE_CONFIG_DIR") != str(folder):
                continue
            require(key == name and all(cfg.get(k) == adapter[k] for k in ("command","args","env")),
                    "Conflicting shared login.")
            group[c] = raw
    require(client in group, "Shared login changed.")
    return folder, group


def login_saved(folder):
    # Do not read tokens or infer validity from a file's existence.
    return any(p.is_file() for p in (folder/"mcp-remote-v1").glob("*_tokens.json"))


def update_login(name, group, *, reconnect):
    """User-triggered only. Never edit the previous token store, even on failure."""
    from transport import Session
    changes = []
    replacement = None
    for client, raw in group.items():
        entries = validate_profile(json.loads(raw.decode("utf-8-sig")))
        cfg = entries[name]
        if reconnect:
            if replacement is None:
                replacement = oauth(cfg["args"][1], "login-" + secrets.token_hex(12),
                                    existing_proxy=cfg["args"][0], transport=cfg["args"][3])
            cfg["env"] = replacement["env"]
        else:
            cfg["enabled"] = False
        changes.append((profile(client), raw, json.dumps({"mcpServers":entries}, ensure_ascii=False).encode()))
    require(group and shared_login(name, next(iter(group)))[1] == group, "Login changed.")
    if reconnect:
        session = Session(replacement)
        try:
            session.catalog()
            require(login_saved(Path(replacement["env"]["MCP_REMOTE_CONFIG_DIR"])), "Login not saved.")
        finally:
            session.close()
        require(shared_login(name, next(iter(group)))[1] == group, "Login changed.")
    commit(changes)


def edit_profiles(name, clients, config, *, expected=None):
    """Create on selected profiles or change exactly one observed entry. None removes it."""
    require(name not in (GATE, "node_repl", ".", "..") and clients and
            len(set(clients)) == len(clients) and set(clients) <= CLIENTS.keys(), "Invalid selection.")
    if expected is not None:
        require(len(clients) == 1, "Edit one existing registration at a time.")
    if config is not None:
        validate_profile({"mcpServers": {name: config}})
        if "command" in config:
            require(config["command"].strip(), "Missing command.")
        elif "url" in config:
            from transport import HTTP
            HTTP(config)
    changes = []
    for client in clients:
        path = profile(client)
        raw = path.read_bytes()
        entries = validate_profile(json.loads(raw.decode("utf-8-sig")))
        require(entries.get(name) == expected, "Profile changed or name already in use.")
        if config is None:
            require(expected is not None, "Missing entry.")
            del entries[name]
        else:
            if expected is None:
                require(name not in sources(client)[3], "Already registered in the client.")
            entries[name] = config
        changes.append((path, raw, json.dumps({"mcpServers": entries}, ensure_ascii=False).encode()))
    commit(changes)


def assign_profiles(name, source, selected, expected):
    """Apply membership changes without replacing an existing client's settings."""
    require(name not in (GATE, "node_repl", ".", "..") and source in expected and
            expected[source] is not None and set(selected) <= expected.keys() <= CLIENTS.keys(),
            "Invalid assignment.")
    changes = []
    for client, old in expected.items():
        path = profile(client)
        raw = path.read_bytes()
        entries = validate_profile(json.loads(raw.decode("utf-8-sig")))
        require(entries.get(name) == old, "A registration changed. Refresh the panel.")
        if (client in selected) == (old is not None):
            continue
        native = sources(client)[3]
        require(name not in native and str(path) in native.get(GATE, {}).get("args", []),
                "Direct registration or unmanaged profile.")
        if client in selected:
            entries[name] = expected[source]
        else:
            del entries[name]
        validate_profile({"mcpServers": entries})
        changes.append((path, raw, json.dumps({"mcpServers": entries}, ensure_ascii=False).encode()))
    commit(changes)


def apply_recommendation(client, row, days):
    """Re-check the tool, evidence and configuration before changing just its pin."""
    from gateway import Gateway
    from recommendations import candidates
    require(client in CLIENTS and days in (7,30), "Invalid selection.")
    g = Gateway(profile(client))
    try:
        current = next((r for r in candidates(g,days) if r.key==row.key and
                        (r.server,r.name)==(row.server,row.name)),None)
        require(current and current.pinned==row.pinned and (current.pinned or current.status=="Suggested"),
                "Recommendation no longer available.")
        old = g.servers[row.server].cfg
        new = old.copy()
        pins = [k for k in old.get("pinned_tools",[]) if k!=row.name]
        if not current.pinned:
            pins.append(row.name)
        if pins:
            new["pinned_tools"] = pins
        else:
            new.pop("pinned_tools",None)
        edit_profiles(row.server,[client],new,expected=old)
    finally:
        g.close()


def import_candidates(path):
    return import_text(path.read_text("utf-8-sig"), toml=path.suffix.lower()==".toml")


def import_text(text, *, toml=False):
    """Preview entries only. Unknown options and unresolved placeholders are never dropped."""
    doc = parse("codex" if toml else "claude", text)
    require(isinstance(doc,dict), "Expected an object.")
    if "name" in doc and isinstance(doc["name"],str) and any(k in doc for k in ("command","url","httpUrl","serverUrl")):
        name = doc.pop("name")
        doc = {"mcpServers":{name:doc}}
    roots = [key for key in ("mcpServers","servers","mcp_servers","mcp") if key in doc]
    require(len(roots)==1 and isinstance(doc[roots[0]],dict), "Expected a single server map.")
    entries = doc[roots[0]]
    accepted = {}
    for name, entry in entries.items():
        if not isinstance(entry,dict) or name in (GATE,"node_repl",".",".."):
            continue
        try:
            cfg=imported(entry)
            validate_profile({"mcpServers":{name:cfg}})
        except (TypeError,AttributeError,ValueError,Failure):
            continue
        accepted[name]=dict(cfg,enabled=False)
    return accepted,len(entries)-len(accepted)


SYNC_FIELDS = ("startup_timeout_sec","tool_timeout_sec","enabled",*POLICIES)


def sync_options(name, source, targets, fields, expected, edited):
    """Commit source edits and only explicitly selected settings to matching managed servers."""
    require(source in expected and targets and source not in targets and fields and
            set(fields)<=set(SYNC_FIELDS) and set(targets)<=expected.keys()<=CLIENTS.keys(),
            "Invalid selection.")
    validate_profile({"mcpServers":{name:edited}})
    changes = []
    for client in [source,*dict.fromkeys(targets)]:
        path = profile(client)
        raw = path.read_bytes()
        entries = validate_profile(json.loads(raw))
        native = sources(client)[3]
        require(name not in native and managed_entry(client,native.get(GATE)) and
                name in entries and entries[name]==expected[client], "Configuration changed.")
        cfg = entries[name]
        if client==source:
            entries[name]=edited
        else:
            require(transport_kind(cfg)==transport_kind(edited) and
                    ("MCP_REMOTE_CONFIG_DIR" in cfg.get("env",{}))==("MCP_REMOTE_CONFIG_DIR" in edited.get("env",{})),
                    "Different transport.")
            for field in fields:
                if field in edited:
                    cfg[field]=edited[field]
                else:
                    cfg.pop(field,None)
        if entries[name]!=expected[client]:
            document={"mcpServers":entries}
            validate_profile(document)
            changes.append((path,raw,json.dumps(document,ensure_ascii=False).encode()))
    commit(changes)


def parse(client, text):
    def unique(pairs):
        result = dict(pairs)
        require(len(pairs) == len(result), "Duplicate JSON keys.")
        return result
    return tomllib.loads(text) if client == "codex" else json.loads(text, object_pairs_hook=unique)


def key(client):
    return "mcp_servers" if client == "codex" else "mcpServers"


def gateway_block(reg):
    return "[mcp_servers.mcp-panel]\n" + "".join(f"{k} = {json.dumps(v, ensure_ascii=False)}\n" for k, v in reg.items())


def sources(client, *, missing=False):
    require(client in CLIENTS, "Unknown client.")
    path = HOME / CLIENTS[client]
    require(not path.is_symlink(), "Please review symlinked config.")
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig")
    except FileNotFoundError:
        if not missing:
            raise
        raw, text = None, "" if client == "codex" else "{}"
    doc = parse(client, text)
    require(isinstance(doc, dict), "Invalid client configuration.")
    entries = doc.get(key(client), {})
    require(isinstance(entries, dict), "Invalid server map.")
    return path, raw, text, entries


def json_members(text, start):
    """Map object member names to key/value offsets in an already validated document."""
    decoder = json.JSONDecoder()
    token = re.compile(r'\s*("(?:[^"\\]|\\.)*")\s*:\s*')
    comma = re.compile(r"\s*,")
    pos = start + 1
    fields = {}
    while match := token.match(text, pos):
        _, end = decoder.raw_decode(text, match.end())
        fields[json.loads(match[1])] = (match.start(1), match.end(), end)
        delimiter = comma.match(text, end)
        if not delimiter:
            break
        pos = delimiter.end()
    return fields


def json_gateway(text, reg, eol):
    """Patch just the gateway. Preserve other registrations, numeric literals and whitespace."""
    top = json_members(text, text.index("{"))
    if "mcpServers" not in top:
        end = text.rindex("}")
        rendered = json.dumps({GATE:reg},ensure_ascii=False,indent=2).replace("\n",eol+"  ")
        return (text[:end].rstrip()+("," if top else "")+eol+'  "mcpServers": '+rendered
                +eol+text[end:])
    _, start, end = top["mcpServers"]
    members = json_members(text, start)
    rendered = json.dumps(reg,ensure_ascii=False,indent=2).replace("\n",eol+"    ")
    if GATE not in members:
        return (text[:end-1].rstrip()+("," if members else "")+eol+'    "mcp-panel": '
                +rendered+eol+"  "+text[end-1:])
    key_start, value_start, value_end = members[GATE]
    if reg is not None:
        return text[:value_start]+rendered+text[value_end:]
    names = list(members)
    index = names.index(GATE)
    if index:
        key_start = members[names[index-1]][2]
    elif len(names)>1:
        value_end = members[names[1]][0]
    return text[:key_start]+text[value_end:]


def registration_change(client, source, reg):
    path, raw, text, _ = source
    document = parse(client, text)
    current = document.setdefault(key(client), {})
    old = current.get(GATE)
    if reg is None:
        del current[GATE]
    else:
        current[GATE] = reg
    eol = "\r\n" if "\r\n" in text else "\n"
    if client == "codex":
        block = gateway_block(reg).replace("\n", eol) if reg is not None else ""
        if old is None:
            changed = text + (eol if text and not text.endswith("\n") else "") + block
        else:
            # Limit writes to generated TOML. Never remove neighboring comments or tables.
            original = gateway_block(old).replace("\n", eol).rstrip()
            match = list(re.finditer(r"(?m)^"+re.escape(original)+r"(?=\r?$)", text))
            require(len(match) == 1, "Review customized Codex block.")
            changed = text[:match[0].start()] + block.rstrip() + text[match[0].end():]
    else:
        changed = json_gateway(text, reg, eol)
    parsed = parse(client, changed)
    if client == "codex" and not current:
        parsed.setdefault(key(client), {})
    require(parsed == document, "Unexpected configuration change.")
    data = (b"\xef\xbb\xbf" if raw and raw.startswith(b"\xef\xbb\xbf") else b"") + changed.encode()
    return path, raw, data


def set_connected(client, connected, *, indexed=None, expected=None):
    """Explicitly add or remove just the gateway. Leave all profiles and other servers intact."""
    source = sources(client, missing=connected)
    path, raw, _, entries = source
    if connected:
        require(GATE not in entries, "Name already in use.")
        if profile(client).exists():
            require(not load_profile(profile(client)).keys() & entries.keys(), "Duplicate server names.")
        reg = registration(client, indexed)
    else:
        require(managed_entry(client, expected) and entries.get(GATE) == expected,
                "Gateway registration changed.")
        reg = None
    _, _, data = registration_change(client, source, reg)
    if connected and not profile(client).exists():
        create_profile(client)
    if raw is None:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(data)
    else:
        atomic(path, raw, data)


def atomic(path, expected, data):
    require(path.read_bytes() == expected, "Concurrent change detected.")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(data)
    try:
        shutil.copymode(path, temp)
        require(path.read_bytes() == expected, "Concurrent change detected.")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def commit(changes):
    done = []
    try:
        for path, raw, data in changes:
            atomic(path, raw, data)
            done.append((path, raw, data))
    except Exception:
        for path, raw, data in reversed(done):
            atomic(path, data, raw)
        raise


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=["check", "optimize", "common"])
    cli.add_argument("--client", choices=CLIENTS)
    cli.add_argument("--dry-run", action="store_true")
    a = cli.parse_args()
    selected = {}
    for client in ([a.client] if a.client else CLIENTS):
        entry = sources(client, missing=True)[3].get(GATE)
        if not managed_entry(client, entry):
            print(client, "not connected")
            continue
        if a.action == "check":
            print(client, len(load_profile(profile(client))), "servers",
                  "indexed" if is_indexed(client, entry) else "common")
        elif client in INDEXED_CLIENTS:
            selected[client] = a.action == "optimize"
    if a.action != "check":
        print("Registration changes:", configure_exposure(selected, dry=a.dry_run))


if __name__ == "__main__":
    main()
