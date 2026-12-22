"""Synchronous MCP upstream transports. A request is written at most once."""
import http.client
from contextvars import ContextVar
import json
import socket
import shutil
from pathlib import Path
import os
from queue import Empty, Queue
import subprocess
import threading
import time
from urllib.parse import urlsplit
import connection_file

LIMIT = 64 * 1024 * 1024
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
VERSION = "0.0.6"


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


class Failure(Exception):
    """Safe to report to callers. Never include headers, command lines or raw stderr."""


class ConnectionChanged(Failure):
    """The request has not left the gateway."""


class Cancellation:
    def __init__(self):
        self.cancelled = False
        self.socket = None
        self.guard = threading.Lock()

    def check(self):
        if self.cancelled:
            raise Failure("Request cancelled. Check state before retrying.")

    def attach(self, sock):
        with self.guard:
            self.socket = sock
            if sock is not None:
                self.check()

    def stop(self):
        with self.guard:
            self.cancelled = True
            if self.socket is not None:
                try:
                    self.socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass


current_request = ContextVar("panel_request", default=None)


def environment(config):
    inherited = {"SYSTEMROOT", "WINDIR", "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
                 "PATH", "PATHEXT", "TMP", "TEMP", "TMPDIR", "COMSPEC", "SYSTEMDRIVE",
                 "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
                 "LOCALAPPDATA", "APPDATA", "USERNAME", "USER", "LANG", "LC_ALL",
                 "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "PUBLIC",
                 "COMPUTERNAME", "XDG_RUNTIME_DIR", "DISPLAY", "SHELL"}
    env = {k: v for k, v in os.environ.items() if k.upper() in inherited}
    for key in config.get("env_vars", []):
        if key in os.environ:
            env[key] = os.environ[key]
    for key,source in config.get("env_from",{}).items():
        if source not in os.environ:
            raise Failure("A required environment variable is missing.")
        env[key]=os.environ[source]
    env.update(config.get("env", {}))
    return env


def launch_args(config):
    command = config["command"]
    args = config.get("args", [])
    # Avoid the Windows .cmd shim and preserve individual argument boundaries.
    if os.name=="nt" and Path(command).name.lower() in ("npx","npx.cmd"):
        shim = shutil.which(command)
        if shim:
            folder = Path(shim).parent
            cli = folder/"node_modules/npm/bin/npx-cli.js"
            node = folder/"node.exe"
            if cli.is_file() and node.is_file():
                return [str(node), str(cli), *args]
    return [command, *args]


class Pipe:
    def __init__(self, config):
        self.process = subprocess.Popen(
            launch_args(config), cwd=config.get("cwd"),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=environment(config), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.lines = Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            while line := self.process.stdout.readline(LIMIT + 1):
                if len(line) > LIMIT:
                    break
                if line.strip():
                    self.lines.put(json.loads(line))
        except (ValueError, OSError):
            pass
        finally:
            self.lines.put(None)

    def write(self, obj):
        self.process.stdin.write(encode(obj) + b"\n")
        self.process.stdin.flush()

    def send(self, obj, timeout):
        token = current_request.get()
        if token:
            token.check()
        self.write(obj)
        if "id" not in obj:
            return
        deadline = time.monotonic() + timeout
        while True:
            try:
                if token and token.cancelled:
                    if obj.get("method") != "initialize":
                        self.write({"jsonrpc": "2.0", "method": "notifications/cancelled",
                                    "params": {"requestId": obj["id"]}})
                    token.check()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise Failure("Timed out waiting for the server.")
                msg = self.lines.get(timeout=min(.1, remaining))
            except Empty:
                continue
            if not isinstance(msg, dict):
                raise Failure("Server closed the connection. Check the application and login.")
            if "method" in msg:
                if "id" in msg:
                    reply = {"id": msg["id"], "jsonrpc": "2.0"}
                    if msg["method"] == "ping":
                        reply["result"] = {}
                    else:
                        reply["error"] = {"code": -32601, "message": "Not supported"}
                    self.write(reply)
                continue
            if msg.get("id") == obj["id"]:
                return msg

    def close(self):
        p = self.process
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(1)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        p.stdout.close()


def sse_reply(response, request_id, deadline):
    fields, total = [], 0
    while time.monotonic() < deadline:
        raw = response.readline(LIMIT + 1)
        total += len(raw)
        if total > LIMIT:
            raise Failure("SSE response too large.")
        line = raw.rstrip(b"\r\n")
        if line.startswith(b"data:"):
            fields.append(line[5:].lstrip(b" "))
        if not line and fields:
            msg = json.loads(b"\n".join(fields))
            if msg.get("id") == request_id and "method" not in msg:
                return msg
            fields.clear()
        if not raw:
            break
    raise Failure("No matching SSE response.")


def local_snapshot(config):
    try:
        return connection_file.read(config["connection_file"])
    except ValueError:
        raise ConnectionChanged("Check the local service, connection file and JSON fields.") from None


class HTTP:
    def __init__(self, config, snapshot=None):
        self.snapshot = snapshot
        self.url = urlsplit(snapshot[0] if snapshot else config["url"])
        self.config = config
        self.session = self.version = None
        if (not self.url.hostname or self.url.username is not None or self.url.fragment
                or self.url.scheme not in ("http", "https")
                or (self.url.scheme == "http" and self.url.hostname not in ("localhost", "127.0.0.1", "::1"))):
            raise Failure("Use HTTPS or loopback HTTP.")

    def send(self, obj, timeout):
        url = self.url
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        if self.snapshot is not None:
            # Do not send a reviewed call or DELETE to a different service after rotation.
            if local_snapshot(self.config) != self.snapshot:
                raise ConnectionChanged("Local connection changed. Refresh the tool list.")
            headers.update(self.snapshot[1])
        for header, key in self.config.get("env_http_headers", {}).items():
            if not os.environ.get(key):
                raise Failure("A required header environment variable is missing.")
            headers[header] = os.environ[key]
        bearer = self.config.get("bearer_token_env_var")
        if bearer:
            if not os.environ.get(bearer):
                raise Failure("The bearer token environment variable is missing.")
            headers["Authorization"] = "Bearer " + os.environ[bearer]
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        if self.version:
            headers["MCP-Protocol-Version"] = self.version
        cls = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        conn = cls(url.hostname, url.port, timeout=timeout)
        token = current_request.get()
        try:
            if token:
                token.check()
                conn.connect()
                token.attach(conn.sock)
            path = (url.path or "/") + ("?" + url.query if url.query else "")
            conn.request("POST" if obj else "DELETE", path, encode(obj) if obj else None, headers)
            with conn.getresponse() as response:
                if not 200 <= response.status < 300:
                    if response.status == 404:
                        self.session = None
                    raise Failure(f"HTTP {response.status}. Check server availability and authentication.")
                if not obj or "id" not in obj:
                    return
                if obj["method"] == "initialize":
                    self.session = response.getheader("Mcp-Session-Id")
                if response.headers.get_content_type() == "text/event-stream":
                    return sse_reply(response, obj["id"], time.monotonic() + timeout)
                data = response.read(LIMIT + 1)
                if len(data) > LIMIT:
                    raise Failure("Response too large.")
                return json.loads(data)
        finally:
            if token:
                token.attach(None)
            conn.close()

    def close(self):
        if self.session:
            try:
                self.send(None, 2)
            except Exception:
                pass
            self.session = None


class Session:
    def __init__(self, config):
        self.config = config
        self.transport = None
        self.number = 0

    def close(self):
        transport, self.transport = self.transport, None
        if transport:
            transport.close()

    def connect(self):
        token = current_request.get()
        if token:
            token.check()
        if self.transport and isinstance(self.transport, Pipe) and self.transport.process.poll() is not None:
            self.close()
        snapshot = None
        if "connection_file" in self.config:
            snapshot = local_snapshot(self.config)
            if self.transport and self.transport.snapshot != snapshot:
                # Abandon the old session. Its port may already belong to another process.
                self.transport = None
        if self.transport:
            return False
        self.transport = Pipe(self.config) if "command" in self.config else HTTP(self.config, snapshot)
        init = self.rpc("initialize", {"protocolVersion": VERSIONS[1], "capabilities": {},
                                       "clientInfo": {"name": "mcp-panel", "version": VERSION}})
        if init.get("protocolVersion") not in VERSIONS:
            raise Failure("Unsupported upstream protocol.")
        self.transport.version = init["protocolVersion"]
        self.transport.send({"jsonrpc": "2.0", "method": "notifications/initialized"}, 5)
        return True

    def rpc(self, method, params):
        self.number += 1
        key, default = ("tool_timeout_sec", 120) if method == "tools/call" else ("startup_timeout_sec", 10)
        reply = self.transport.send({"jsonrpc": "2.0", "method": method, "id": self.number,
                                     "params": params}, self.config.get(key, default))
        if not isinstance(reply, dict) or reply.get("id") != self.number:
            raise Failure("Unexpected server response.")
        if "error" in reply:
            code = reply["error"].get("code")
            raise Failure(f"Upstream {method} failed (RPC {code if type(code) is int else 'error'}).")
        if not isinstance(reply.get("result"), dict):
            raise Failure("Missing MCP result.")
        return reply["result"]

    def catalog(self):
        self.connect()
        params, tools, seen = {}, {}, set()
        for _ in range(100):
            result = self.rpc("tools/list", params)
            if not isinstance(result.get("tools"), list):
                raise Failure("Missing tools list.")
            for item in result["tools"]:
                name = item["name"]
                if not isinstance(name, str) or not name or name in tools:
                    raise Failure("Invalid or duplicate tool name.")
                tools[name] = item
            cursor = result.get("nextCursor")
            if not cursor:
                return tools
            if not isinstance(cursor, str) or cursor in seen:
                break
            seen.add(cursor)
            params = {"cursor": cursor}
        raise Failure("Invalid catalog pagination.")
