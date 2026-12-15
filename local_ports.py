"""Optional Windows listener status for active MCP registrations. No network probes."""
from collections import defaultdict
import ipaddress
import json
import ctypes
from functools import cache
from pathlib import Path
import socket
import connection_file
from urllib.parse import urlsplit

from gateway import save
from i18n import tr


SETTINGS = Path.home() / ".agents" / "mcp-panel" / "local-ports.json"
LABELS = {True: tr("Open"), False: tr("Closed"), None: tr("Unknown")}


def endpoint(url):
    if not isinstance(url, str):
        return None
    try:
        u = urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            return None
        port = u.port if u.port is not None else (443 if u.scheme == "https" else 80)
        if not port:
            return None
        if u.hostname.rstrip(".") == "localhost":
            return "localhost", port
        ip = ipaddress.ip_address(u.hostname)
        if ip.is_loopback:
            return str(ip), port
    except ValueError:
        pass
    return None


def load_settings():
    if not SETTINGS.is_file():
        return {}
    try:
        doc = json.loads(SETTINGS.read_text("utf-8-sig"))
    except RecursionError as exc:
        raise ValueError("Invalid local port settings.") from exc
    if not isinstance(doc, dict):
        raise ValueError("Expected local port settings.")
    for source in doc.values():
        if isinstance(source, str):
            validate_file(source)
        elif type(source) is not int or not 0 < source <= 65535:
            raise ValueError("Invalid port source.")
    return doc


def validate_file(value):
    path = Path(value)
    if ("\0" in value or not path.is_absolute() or path.drive.startswith("\\")
            or path.suffix.lower() != ".json"):
        raise ValueError("Choose a local JSON file.")
    return path


def set_source(name, value):
    doc = load_settings()
    if not value:
        doc.pop(name, None)
    elif value.isascii() and value.isdecimal():
        if not 0 < int(value) <= 65535:
            raise ValueError("Invalid port.")
        doc[name] = int(value)
    else:
        doc[name] = str(validate_file(value))
    save(SETTINGS, doc)


def resolve_port(value):
    try:
        if isinstance(value, tuple):
            url, _ = connection_file.read(dict(value), address_only=True)
            return endpoint(url)[1]
        if isinstance(value, str):
            with validate_file(value).open("rb") as f:
                data = f.read(65537)
                if len(data) > 65536:
                    return None
                value = json.loads(data)["port"]
        if type(value) is int and 0 < value <= 65535:
            return value
    except (ValueError, OSError, TypeError, KeyError, RecursionError):
        pass
    return None


def targets(rows, settings):
    """Group equivalent endpoints and keep different ports of the same name distinct."""
    groups = defaultdict(list)
    for name, row in rows.items():
        for app, item in row["entries"].items():
            if not item or item["off"]:
                continue
            address = item.get("endpoint")
            if item["type"] == "STDIO" and name in settings:
                address = ("localhost", settings[name])
            if address is not None:
                groups[(name, *address)].append(app)
    return {k:tuple(v) for k,v in groups.items()}


@cache
def _tcp_table_api():
    query = ctypes.WinDLL("iphlpapi.dll").GetExtendedTcpTable
    uint, addr6 = ctypes.c_uint32, ctypes.c_ubyte * 16
    query.argtypes = (ctypes.c_void_p, ctypes.POINTER(uint), ctypes.c_int, uint, uint, uint)
    query.restype = uint

    class Tcp4(ctypes.Structure):
        _fields_ = [("state",uint),("address",ctypes.c_ubyte * 4),("port",uint),
                    ("remote",uint),("remote_port",uint),("pid",uint)]

    class Tcp6(ctypes.Structure):
        _fields_ = [("address",addr6),("scope",uint),("port",uint),("remote",addr6),
                    ("remote_scope",uint),("remote_port",uint),("state",uint),("pid",uint)]

    return query, uint, Tcp4, Tcp6


def listeners(ports):
    """Read Windows TCP listener rows locally. Never connect to the registered services."""
    desired = {p for p in ports if type(p) is int and 0 < p <= 65535}
    if not desired:
        return set()
    query, uint, Tcp4, Tcp6 = _tcp_table_api()
    found = set()
    # TCP_TABLE_OWNER_PID_LISTENER (3) supports both IPv4 and IPv6.
    for family, row in ((socket.AF_INET,Tcp4),(socket.AF_INET6,Tcp6)):
        size = uint(4096)
        for _ in range(4):
            buf = ctypes.create_string_buffer(size.value)
            error = query(buf, ctypes.byref(size), False, family, 3, 0)
            if error != 122:  # ERROR_INSUFFICIENT_BUFFER
                break
        if error:
            raise ctypes.WinError(error)
        count = uint.from_buffer(buf).value
        rows = (row * count).from_buffer(buf, ctypes.sizeof(uint))
        for item in rows:
            port = socket.ntohs(item.port & 0xffff)
            if port in desired:
                found.add((socket.inet_ntop(family, bytes(item.address)),port))
    return found


def lookup(groups):
    state = {}
    for name, host, value in groups:
        port = resolve_port(value)
        state[(name, host, value)] = port, None
    try:
        ports = {port for port, _ in state.values() if port}
        if not ports:
            return state
        found = listeners(ports)
    except (OSError, AttributeError, ValueError):
        return state
    for key, (port, _) in state.items():
        if not port:
            continue
        host = key[1]
        if host == "localhost":
            valid = ("127.0.0.1", "0.0.0.0", "::1", "::")
        else:
            valid = (host, "::" if ":" in host else "0.0.0.0")
        state[key] = port, any((addr, port) in found for addr in valid)
    return state


def summary(state):
    if not state:
        return ""
    names = {key[0] for key in state}
    if len(names) == len(state) <= 2 and all(len(n) <= 16 for n in names):
        return tr("Local port   ") + "    ".join(
            f"{key[0]}  {LABELS[status]}" for key, (_, status) in state.items()) + "   ›"
    counts = [f"{label} {sum(s is status for _,s in state.values())}"
              for status, label in LABELS.items() if any(s is status for _,s in state.values())]
    return tr("{0} local ports   ").format(len(state)) + "  ·  ".join(counts) + "   ›"
