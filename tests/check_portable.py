"""Validate an extracted ZIP with only Windows on PATH and a local test issuer."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
from queue import Queue
import re
import shutil
import subprocess
import sys
import threading
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"tests")]
from test_auth import Auth
from native_dialog import check_denial
from gateway import save
from package_windows import (VERSION, NODE_SHA, LICENSE_SHA, PANEL_ASSETS, RUST_LICENSES,
                             archive_path, check_layout, digest, ensure_no_build_paths)
from release_files import RESOURCES
import manage


@contextmanager
def no_temp_directories(scratch):
    # Watch even short-lived directories that onefile could remove on normal exit.
    FILE_NOTIFY_CHANGE_DIR_NAME = 0x2
    WAIT_TIMEOUT = 258
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.FindFirstChangeNotificationW.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel.FindFirstChangeNotificationW(str(scratch), False, FILE_NOTIFY_CHANGE_DIR_NAME))
    if handle.value == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
        assert kernel.WaitForSingleObject(handle, 0) == WAIT_TIMEOUT, "Bundle created a TEMP directory"
    finally:
        kernel.FindCloseChangeNotification(handle)


def check_headless(pid, native):
    """Check the modules loaded by this initialized child, before teardown."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    # PROCESS_QUERY_INFORMATION | PROCESS_VM_READ for PSAPI module enumeration.
    handle = wintypes.HANDLE(kernel.OpenProcess(0x410, False, pid))
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        modules = (wintypes.HMODULE * 512)()
        size = wintypes.DWORD()
        if not psapi.EnumProcessModules(handle, modules, ctypes.sizeof(modules), ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        assert 0 < size.value <= ctypes.sizeof(modules)
        loaded = set()
        for module in modules[:size.value // ctypes.sizeof(wintypes.HMODULE)]:
            buf = ctypes.create_unicode_buffer(512)
            if not psapi.GetModuleBaseNameW(handle, wintypes.HMODULE(module), buf, len(buf)):
                raise ctypes.WinError(ctypes.get_last_error())
            loaded.add(buf.value.lower())
        assert "mcp-panel-gateway.exe" in loaded
        assert not any(re.fullmatch(r"(tcl|tk)\d+t?\.dll|_tkinter\.pyd", m) for m in loaded), loaded
        assert any(re.fullmatch(r"python3\d+t?\.dll", m) for m in loaded) != native
    finally:
        kernel.CloseHandle(handle)


def check_gateway_lifecycle(base, home, env):
    scratch = Path(env["TEMP"])
    profile = home/"empty.json"
    save(profile, {"mcpServers": {}})
    cmd = [base/"mcp-panel-gateway.exe", "--profile", profile]
    for force in (False, True) * 3:
        with subprocess.Popen(cmd, cwd=base, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            try:
                proc.stdin.write(b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n')
                proc.stdin.flush()
                replies = Queue()
                threading.Thread(target=lambda: replies.put(proc.stdout.readline()), daemon=True).start()
                reply = json.loads(replies.get(timeout=10))
                assert reply["result"]["serverInfo"]["version"] == VERSION
                assert proc.poll() is None
                check_headless(proc.pid, (base/RUST_LICENSES).exists())
                assert not list(scratch.glob("_MEI*")), "Live gateway extracted a onefile runtime"
                if force:
                    proc.kill()  # Windows TerminateProcess, with stdin still open.
                else:
                    proc.stdin.close()
                code = proc.wait(timeout=5)
                assert (code != 0) == force, (force, code)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        assert not list(scratch.glob("_MEI*")), "Gateway left a temporary runtime"


def verify(archive):
    fixture = Auth()
    fixture.setUp()
    try:
        base = fixture.base/"MCP 테스트"
        checksum = archive.with_suffix(".zip.sha256")
        assert checksum.read_text("ascii").strip() == f"{digest(archive)}  {archive.name}"
        with zipfile.ZipFile(archive) as z:
            native = check_layout(z.namelist()) == "rust"
            assert z.testzip() is None
            for name in (*RESOURCES, "oauth/package.json", "oauth/package-lock.json"):
                assert z.read(name) == (ROOT/name).read_bytes()
            if native:
                assert b"rusqlite " in z.read(RUST_LICENSES)
                for filename in ("MCP Panel.exe", "mcp-panel-gateway.exe"):
                    data = z.read(filename)
                    ensure_no_build_paths(data)
                    assert data[:2] == b"MZ"
                    offset = int.from_bytes(data[60:64], "little")
                    assert data[offset:offset+6] == b"PE\x00\x00\x64\x86", "Expected Windows x64"
                    assert b"VCRUNTIME140.dll\x00" not in data
                assert not any(n.startswith(("data/", "_internal/")) for n in z.namelist())
            else:
                for name in PANEL_ASSETS:
                    assert z.read("_internal/" + name) == (ROOT/name).read_bytes()
            z.extractall(base)
        assert digest(base/"oauth/node.exe") == NODE_SHA
        assert digest(base/"oauth/NODE-LICENSE.txt") == LICENSE_SHA
        home = fixture.base/"home"
        home.mkdir()
        scratch = fixture.base/"temp"
        scratch.mkdir()
        env = {k:os.environ[k] for k in ("SystemRoot","WINDIR","COMSPEC")}
        env.update(PATH=str(Path(env["SystemRoot"])/"System32"), HOME=str(home),
                   TEMP=str(scratch), TMP=str(scratch), TMPDIR=str(scratch),
                   USERPROFILE=str(home), APPDATA=str(home), LOCALAPPDATA=str(home))
        assert not shutil.which("node.exe",path=env["PATH"])
        assert not shutil.which("python.exe",path=env["PATH"])

        def run(*cmd, payload=None):
            result = subprocess.run(cmd,env=env,cwd=base,timeout=30,check=True,
                                    creationflags=subprocess.CREATE_NO_WINDOW,capture_output=True,
                                    input=payload)
            return result.stdout

        panel = base/"MCP Panel.exe"
        with no_temp_directories(scratch):
            run(panel,"--self-test")
            assert b"--profile" in run(base/"mcp-panel-gateway.exe", "--help")
            if native:
                assert b"(Rust)" in run(base/"mcp-panel-gateway.exe", "--version")
                assert b"--migrate" in run(panel,"--help")
            check_gateway_lifecycle(base, home, env)
            check_denial(base/"mcp-panel-gateway.exe", home, env)
        print("Bundle passed: panel, headless gateway, approval denial, 3 EOF exits, 3 TerminateProcess exits, zero TEMP directories created")
        legacy = home/".agents/mcp-panel"
        if native:
            assert not legacy.exists()
            assert not (base/"data").exists()
        with patch.object(sys,"frozen",True,create=True), patch.object(sys,"executable",str(panel)), \
                patch.object(manage,"HOME",home),patch.object(manage,"DATA",legacy):
            cfg = manage.oauth("https://example.org/mcp","fixture")
            assert Path(cfg["command"]) == base/"oauth/node.exe"
            assert Path(cfg["args"][0]) == base/"oauth"/manage.PROXY
            registrations = {}
            for client in manage.CLIENTS:
                manage.set_connected(client, True)
                save(manage.profile(client),{"mcpServers":{"fixture":cfg}})
            if native:
                assert json.loads(run(panel, "--migrate"))["registrations"] == 4
                cfg = json.loads((base/"data/profiles/pi.json").read_bytes())["mcpServers"]["fixture"]
                assert cfg["command"] == "@mcp-panel/oauth/node.exe"
                assert cfg["env"]["MCP_REMOTE_CONFIG_DIR"] == "@mcp-panel/data/auth/fixture"
            for client in manage.CLIENTS:
                reg = manage.sources(client)[3][manage.GATE]
                assert Path(reg["command"]) == base/"mcp-panel-gateway.exe"
                profile = base/"data/profiles"/(client+".json") if native else manage.profile(client)
                assert Path(reg["args"][1]) == profile
                registrations[client] = (reg, profile)
        preference = (base/"data" if native else legacy)/"language.txt"
        for language in ("en", "ko"):
            preference.write_text(language, encoding="ascii")
            run(panel,"--self-test","--expect-language",language)
        # The local test issuer issues only fake device codes. Do not open a browser.
        cfg["args"][1] = fixture.host.base+"/mcp"
        cfg["args"].append("--device-code")
        for client, (reg, profile) in registrations.items():
            if client == "pi":
                assert fixture.host.events.count("device")==1
                assert fixture.host.events.count("refresh")==1
                fixture.host.expected = "expired"
                fixture.host.revoked = True
            save(profile,{"mcpServers":{"fixture":cfg}})
            assert b"1 tools indexed" in run(base/"mcp-panel-gateway.exe","--profile",profile,
                                             "--refresh","fixture")
            events = list(fixture.host.events)
            payload = b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n' \
                      b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n' \
                      b'{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n'
            replies = [json.loads(line) for line in run(reg["command"], *reg["args"],
                                                       payload=payload).splitlines()]
            results = {r["id"]: r["result"] for r in replies}
            assert results[1]["serverInfo"]["version"] == VERSION
            tools = {tool["name"] for tool in results[2]["tools"]}
            expected = ({"fixture__status"} if client in manage.INDEXED_CLIENTS else
                        {"search_tools", "describe_tool", "call_tool"})
            assert tools == expected, (client, tools)
            assert fixture.host.events == events, "Startup contacted an upstream server"
        assert fixture.host.events.count("device")==2
        assert fixture.host.events.count("refresh")>=2
        assert fixture.host.events.count("tools/list")==4
        if native:
            assert list((base/"data/auth/fixture").rglob("*_tokens.json"))
            assert not (legacy/"auth").exists()
            assert not list(home.rglob(".panel-cache"))
            assert not list(home.rglob(".mcp-auth"))
        local = home/"local.json"
        fixture.host.expected = "fixture-only"
        save(local, dict(port=fixture.host.server_port, auth={"value":fixture.host.expected}))
        save(profile,{"mcpServers":{"test":{"connection_file":{
            "path":str(local),"port":"/port","token":"/auth/value"}}}})
        if native:
            # A regular file makes all user-home and temp paths unusable as
            # directories. A native refresh still writes into the bundle.
            blocked = fixture.base/"no-writable-home"
            blocked.write_bytes(b"file")
            env.update({k:str(blocked) for k in ("USERPROFILE","APPDATA","LOCALAPPDATA","HOME","TEMP","TMP","TMPDIR")})
        assert b"1 tools indexed" in run(base/"mcp-panel-gateway.exe","--profile",profile,"--refresh","test")
        assert fixture.host.events.count("tools/list")==5
        if native:
            assert blocked.read_bytes() == b"file"
            assert not list((base/"data/cache").rglob("*.pending"))
            assert not list((base/"data/cache").rglob("*.tmp"))
            print("Native refresh passed with unusable user home and TEMP directories")
        print("ZIP passed: checksum, isolated GUI, dynamic HTTP, 4 registrations, offline discovery, shared OAuth, refresh, reauthorization")
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    verify(Path(sys.argv[1]) if len(sys.argv)>1 else archive_path())
