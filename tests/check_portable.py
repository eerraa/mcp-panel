"""Validate an extracted ZIP with only Windows on PATH and a local test issuer."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"tests")]
from test_auth import Auth
from gateway import save
from package_windows import FILES, VERSION, NODE_SHA, LICENSE_SHA, digest
from release_files import RESOURCES
import manage


def verify(archive):
    fixture = Auth()
    fixture.setUp()
    try:
        base = fixture.base/"MCP 테스트"
        checksum = archive.with_suffix(".zip.sha256")
        assert checksum.read_text("ascii").strip() == f"{digest(archive)}  {archive.name}"
        with zipfile.ZipFile(archive) as z:
            names = z.namelist()
            assert len(names) == len(set(names))
            assert {n for n in names if not n.startswith("oauth/")} == set(FILES)
            assert all(n in FILES or n in {"oauth/node.exe", "oauth/NODE-LICENSE.txt",
                       "oauth/package.json", "oauth/package-lock.json"}
                       or n.startswith("oauth/node_modules/") for n in names)
            assert all(not Path(n).is_absolute() and ".." not in Path(n).parts for n in names)
            for name in (*RESOURCES, "oauth/package.json", "oauth/package-lock.json"):
                assert z.read(name) == (ROOT/name).read_bytes()
            z.extractall(base)
        assert digest(base/"oauth/node.exe") == NODE_SHA
        assert digest(base/"oauth/NODE-LICENSE.txt") == LICENSE_SHA
        home = fixture.base/"home"
        home.mkdir()
        env = {k:os.environ[k] for k in ("SystemRoot","WINDIR","TEMP","TMP","COMSPEC")}
        env.update(PATH=str(Path(env["SystemRoot"])/"System32"), HOME=str(home),
                   USERPROFILE=str(home), APPDATA=str(home), LOCALAPPDATA=str(home))
        assert not shutil.which("node.exe",path=env["PATH"])

        def run(*cmd, payload=None):
            result = subprocess.run(cmd,env=env,cwd=base,timeout=30,check=True,
                                    creationflags=subprocess.CREATE_NO_WINDOW,capture_output=True,
                                    input=payload)
            return result.stdout

        panel = base/"MCP Panel.exe"
        run(panel,"--self-test")
        preference = home/".agents/mcp-panel/language.txt"
        preference.parent.mkdir(parents=True, exist_ok=True)
        for language in ("en", "ko"):
            preference.write_text(language, encoding="ascii")
            run(panel,"--self-test","--expect-language",language)
        with patch.object(sys,"frozen",True,create=True), patch.object(sys,"executable",str(panel)), \
                patch.object(manage,"HOME",home),patch.object(manage,"DATA",home/"data"):
            cfg = manage.oauth("https://example.org/mcp","fixture")
            registrations = {}
            for client in manage.CLIENTS:
                manage.set_connected(client, True)
                reg = manage.sources(client)[3][manage.GATE]
                assert Path(reg["command"]) == base/"mcp-panel-gateway.exe"
                registrations[client] = (reg, manage.profile(client))
        assert Path(cfg["command"]) == base/"oauth/node.exe"
        assert Path(cfg["args"][0]) == base/"oauth"/manage.PROXY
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
        local = home/"local.json"
        fixture.host.expected = "fixture-only"
        save(local, dict(port=fixture.host.server_port, auth={"value":fixture.host.expected}))
        save(profile,{"mcpServers":{"test":{"connection_file":{
            "path":str(local),"port":"/port","token":"/auth/value"}}}})
        assert b"1 tools indexed" in run(base/"mcp-panel-gateway.exe","--profile",profile,"--refresh","test")
        assert fixture.host.events.count("tools/list")==5
        print("ZIP passed: checksum, isolated GUI, dynamic HTTP, 4 registrations, offline discovery, shared OAuth, refresh, reauthorization")
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    verify(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/"dist"/f"mcp-panel-{VERSION}-windows-x64.zip")
