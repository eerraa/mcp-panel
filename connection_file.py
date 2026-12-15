"""Local Streamable HTTP discovery. Profiles contain field selectors, never live values."""
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


def valid_path(value):
    path = Path(value)
    return (path.is_absolute() and not path.drive.startswith("\\") and
            not value.startswith(("//", "\\")) and "\0" not in value and
            path.suffix.lower() == ".json" and ":" not in value[len(path.drive):])


def valid_pointer(value):
    return value.startswith("/") and len(value) <= 512 and not re.search(r"~(?![01])", value)


def valid_endpoint(path):
    return (path.startswith("/") and not path.startswith("//") and path.isascii()
            and path.isprintable() and not any(c in path for c in " ?#\\"))


def field(data, pointer):
    for part in pointer[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(data, list) and re.fullmatch(r"0|[1-9][0-9]*", key):
            data = data[int(key)]
        elif isinstance(data, dict):
            data = data[key]
        else:
            raise ValueError()
    return data


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError()
    return obj


def read(spec, *, address_only=False):
    """Resolve a single snapshot. Do not propagate file contents or parser details."""
    try:
        path = Path(spec["path"])
        if not valid_path(spec["path"]) or not path.is_file():
            raise ValueError()
        with path.open("rb") as f:
            raw = f.read(65537)
        if len(raw) > 65536:
            raise ValueError()
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
        if "url" in spec:
            url = field(doc, spec["url"])
            if (not isinstance(url, str) or not url.isascii() or not url.isprintable()
                    or any(c in url for c in " ?#\\")):
                raise ValueError()
            u = urlsplit(url)
            if (u.scheme not in ("http", "https") or u.username is not None or u.port == 0
                    or not re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]+)?",
                                        u.netloc.lower()) or not valid_endpoint(u.path or "/")):
                raise ValueError()
        else:
            port = field(doc, spec["port"])
            if isinstance(port, str) and re.fullmatch("[0-9]{1,5}", port):
                port = int(port)
            endpoint = spec.get("endpoint", "/mcp")
            if type(port) is not int or not 1 <= port <= 65535 or not valid_endpoint(endpoint):
                raise ValueError()
            url = f"http://127.0.0.1:{port}{endpoint}"
        headers = {}
        if not address_only and "token" in spec:
            value = field(doc, spec["token"])
            if (not isinstance(value, str) or not value or len(value) > 8192
                    or not value.isascii() or not value.isprintable() or value != value.strip()):
                raise ValueError()
            if "header" in spec:
                headers[spec["header"]] = value
            else:
                headers["Authorization"] = "Bearer " + value
        return url, headers
    except (OSError, ValueError, KeyError, IndexError, TypeError, RecursionError, OverflowError):
        raise ValueError("Local connection file unavailable or invalid.") from None
