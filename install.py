"""Local, repeatable install. User-owned profiles and OAuth data are never replaced."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent
sys.path.insert(0, str(SOURCE))
from release_files import RESOURCES

FILES = ("gateway.py", "configuration.py", "exposure.py", "local_ports.py", "scheduler.py", "transport.py", "approval.py", "editor.py", "manage.py", "operations.py",
         "discovery.py", "result_view.py", "recommendations.py", "connection_file.py", "panel.pyw", "ui_kit.py", "panel.ico",
         "web_server.py", "web/index.html", "web/styles.css", "web/i18n.js", "web/app.js",
         "i18n.py", "translations.py", *RESOURCES, "measure.py", "oauth/package-lock.json", "oauth/package.json")
DEST = Path.home()/".agents/bin/mcp-panel"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def put(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as tmp:
        temp = Path(tmp.name)
        tmp.write(data)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def install(dest, check=False, offline=False):
    if dest.resolve() == SOURCE or dest.resolve() != dest.absolute():
        raise SystemExit("Choose an independent local installation directory without symlinks.")
    manifest = dest/"installed-files.json"
    old = json.loads(manifest.read_text("utf8")) if manifest.exists() else {}
    planned = {name:digest(SOURCE/name) for name in FILES}
    if None in planned.values():
        raise SystemExit("Missing source files.")
    for name in (*FILES, manifest.name):
        if (dest/name).resolve() != dest.resolve()/name:
            raise SystemExit("Refusing to change linked installation files.")
    changed = [name for name,h in planned.items() if digest(dest/name)!=h]
    for name in changed:
        if name in old and (dest/name).exists() and digest(dest/name)!=old[name]:
            raise SystemExit(f"Local edits detected in {name}. Review them first.")
    if check:
        if changed:
            raise SystemExit("Out of date: "+", ".join(changed))
        print("Installation matches all",len(planned),"source files")
        return
    saved = {name:(dest/name).read_bytes() if (dest/name).exists() else None for name in changed}
    proxy = dest/"oauth/node_modules/mcp-remote/dist/proxy.js"
    try:
        for name in changed:
            put(dest/name,(SOURCE/name).read_bytes())
        if not offline and (not proxy.exists() or "oauth/package-lock.json" in changed):
            npm = shutil.which("npm.cmd" if os.name=="nt" else "npm")
            if not npm:
                raise RuntimeError("Install npm or select --offline.")
            subprocess.run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
                           cwd=dest/"oauth",check=True)
        subprocess.run([sys.executable,"-I","-B",str(dest/"gateway.py"),"--help"],
                       stdout=subprocess.DEVNULL,check=True,timeout=20)
        if os.name == "nt":
            subprocess.run([sys.executable,"-I","-B",str(dest/"panel.pyw"),"--self-test"],
                           check=True,timeout=20)
        put(manifest,json.dumps(planned,indent=2).encode())
    except BaseException:
        for name,data in saved.items():
            if digest(dest/name)!=planned[name]:
                continue
            if data is None:
                (dest/name).unlink()
            else:
                put(dest/name,data)
        raise
    print("Installed",len(changed),"updated files. OAuth adapter available:",proxy.is_file())


def remove():
    sys.path.insert(0, str(SOURCE))
    import manage
    for client in manage.CLIENTS:
        servers = manage.sources(client, missing=True)[3]
        if any(any(Path(arg) == DEST/"gateway.py" for arg in cfg.get("args", []) if isinstance(arg,str))
               for cfg in servers.values() if isinstance(cfg,dict)):
            raise SystemExit(f"Disconnect the Python gateway in {client} before removing MCP Panel.")
    manifest = DEST/"installed-files.json"
    installed = json.loads(manifest.read_text("utf8"))
    for name in FILES:
        path = DEST/name
        if (name in installed and path.resolve()==DEST.absolute()/name
                and path.is_file() and digest(path)==installed[name]):
            path.unlink()
    manifest.unlink()
    print("Removed unchanged tracked files. Profiles, logins, local changes and npm packages remain.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--check",action="store_true")
    mode.add_argument("--remove",action="store_true")
    cli.add_argument("--offline",action="store_true",help="Keep the optional npm adapter as installed.")
    args=cli.parse_args()
    if args.remove:
        remove()
    else:
        install(DEST,args.check,args.offline)
