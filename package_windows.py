"""Assemble a Windows x64 ZIP from a clean npm install and a pinned Node runtime."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
import zipfile

from transport import VERSION
from release_files import RESOURCES

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
NODE = "24.18.0"
NODE_SHA = "9a4eb5f1c29c6a2e93852ead46b999e284a6a5ca8bab4d4e241d587d025a52de"
LICENSE_SHA = "148eacf7863ef4329224a29398623077200a27194aa075569faf4a0a85566ca5"
FILES = ("MCP Panel.exe", "mcp-panel-gateway.exe", *RESOURCES)


def version_files():
    folder = ROOT / "build"
    folder.mkdir(exist_ok=True)
    version = tuple(map(int, VERSION.split("."))) + (0,)
    for target, exe in (("panel", "MCP Panel"), ("gateway", "mcp-panel-gateway")):
        metadata = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={version}, prodvers={version}, mask=63, flags=0,
                    OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('FileDescription', '{exe}'),
      StringStruct('FileVersion', '{VERSION}'),
      StringStruct('OriginalFilename', '{exe}.exe'),
      StringStruct('ProductName', 'MCP Panel'),
      StringStruct('ProductVersion', '{VERSION}')
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ])
"""
        (folder / f"{target}-version.txt").write_text(metadata, encoding="utf-8")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def asset(name, url, expected, local=None):
    cache = ROOT / "build" / ("node-" + NODE)
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / name
    if path.is_file() and digest(path) == expected:
        return path
    if local and digest(Path(local)) == expected:
        return Path(local)
    with urlopen(url, timeout=90) as response, path.open("wb") as f:
        shutil.copyfileobj(response, f)
    if digest(path) != expected:
        raise RuntimeError(f"Unexpected SHA-256 for {name}")
    return path


def stage_oauth(folder):
    folder.mkdir()
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(ROOT / "oauth" / name, folder / name)
    npm = shutil.which("npm.cmd")
    if not npm:
        raise RuntimeError("The build machine needs npm.")
    subprocess.run([npm, "ci", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund",
                    "--no-bin-links", "--prefer-offline"], cwd=folder, check=True)
    lock = json.loads((folder / "package-lock.json").read_bytes())
    for item, info in lock["packages"].items():
        if item and json.loads((folder/item/"package.json").read_bytes())["version"] != info["version"]:
            raise RuntimeError(f"Dependency version mismatch in {item}")
    node = asset("node.exe", f"https://nodejs.org/dist/v{NODE}/win-x64/node.exe",
                 NODE_SHA, shutil.which("node.exe"))
    license_file = asset("NODE-LICENSE.txt",
                         f"https://raw.githubusercontent.com/nodejs/node/v{NODE}/LICENSE", LICENSE_SHA)
    shutil.copyfile(node, folder / "node.exe")
    shutil.copyfile(license_file, folder / "NODE-LICENSE.txt")
    subprocess.run([folder/"node.exe", "--input-type=module", "-e",
                    "await Promise.all(['express','open','undici','strict-url-sanitise'].map(n=>import(n)))"],
                   cwd=folder, check=True)


def build():
    for name in RESOURCES:
        (DIST/name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT/name, DIST/name)
    target = DIST / f"mcp-panel-{VERSION}-windows-x64.zip"
    with tempfile.TemporaryDirectory(dir=ROOT/"build") as tmp:
        base = Path(tmp)
        folder = base/"oauth"
        stage_oauth(folder)
        package = base/target.name
        with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name in FILES:
                archive.write(DIST/name, name)
            for file in sorted(folder.rglob("*")):
                if file.is_symlink():
                    raise RuntimeError("Unexpected link in npm install")
                if file.is_file():
                    archive.write(file, file.relative_to(base))
        with zipfile.ZipFile(package) as archive:
            if archive.testzip():
                raise RuntimeError("ZIP integrity check failed")
        shutil.copytree(folder, DIST/"oauth", dirs_exist_ok=True)
        package.replace(target)
    sha = digest(target)
    target.with_suffix(".zip.sha256").write_text(f"{sha}  {target.name}\n", encoding="ascii", newline="\n")
    print(target.name, sha)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version-files", action="store_true")
    if parser.parse_args().version_files:
        version_files()
    else:
        build()
