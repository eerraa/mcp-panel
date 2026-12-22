"""Assemble a Windows x64 ZIP from a clean npm install and a pinned Node runtime."""
import argparse
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
import zipfile

from transport import VERSION
from release_files import RESOURCES

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
BUNDLE = ROOT / "build" / "portable"
NODE = "24.18.0"
NODE_SHA = "9a4eb5f1c29c6a2e93852ead46b999e284a6a5ca8bab4d4e241d587d025a52de"
LICENSE_SHA = "148eacf7863ef4329224a29398623077200a27194aa075569faf4a0a85566ca5"
EXECUTABLES = ("MCP Panel.exe", "mcp-panel-gateway.exe")
FILES = (*EXECUTABLES, *RESOURCES)
RUST_LICENSES = "RUST-LICENSES.txt"
RUST_TARGET = "x86_64-pc-windows-msvc"
PANEL_ASSETS = ("panel.ico", "web/index.html", "web/app.js", "web/styles.css", "web/i18n.js")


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


def tree_files(folder):
    for file in sorted(folder.rglob("*")):
        if file.is_symlink():
            raise RuntimeError(f"Unexpected link in {folder.name}: {file}")
        if file.is_file():
            yield file.relative_to(folder.parent).as_posix(), file


def native_files(base):
    metadata = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--locked", "--offline", "--filter-platform", RUST_TARGET,
         "--format-version", "1"], cwd=ROOT))
    # License text comes from the exact crate sources resolved by Cargo.lock.
    notices = {}
    for package in sorted(metadata["packages"], key=lambda p: (p["name"], p["version"])):
        if package["id"] in metadata["workspace_members"]:
            if package["version"] != VERSION:
                raise RuntimeError("Cargo version differs from the gateway protocol version")
            continue
        folder = Path(package["manifest_path"]).parent
        documents = [item for item in sorted(folder.iterdir()) if item.is_file() and
                     item.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE", "COPYRIGHT", "UNLICENSE"))]
        if not documents:
            raise RuntimeError(f"Check license text for {package['name']}")
        label = f"{package['name']} {package['version']} ({package['license']})"
        for file in documents:
            notices.setdefault(file.read_text("utf-8").strip(), []).append(label + " / " + file.name)
    path = base/RUST_LICENSES
    with path.open("w", encoding="utf-8", newline="\n") as output:
        for body, sources in notices.items():
            output.write("\n".join(sources) + "\n\n" + body + "\n\n" + "-" * 72 + "\n\n")
    release = ROOT/"target/release"
    binaries = {EXECUTABLES[0]: release/"mcp-panel.exe", EXECUTABLES[1]: release/EXECUTABLES[1]}
    for binary in binaries.values():
        ensure_no_build_paths(binary.read_bytes())
    return {**binaries, RUST_LICENSES: path}


def ensure_no_build_paths(data):
    """Check embedded source paths in release binaries, including PE strings."""
    data = data.lower()
    for path in (Path.home(), ROOT):
        for spelling in (str(path), path.as_posix()):
            for encoding in ("utf-8", "utf-16-le"):
                if spelling.encode(encoding).lower() in data:
                    raise RuntimeError("Build path in release executable. Use build.ps1 to remap paths.")


def check_layout(names, runtime=None):
    native = RUST_LICENSES in names if runtime is None else runtime == "rust"
    required = {*FILES,
                "oauth/node.exe", "oauth/NODE-LICENSE.txt", "oauth/package.json", "oauth/package-lock.json",
                "oauth/node_modules/mcp-remote/dist/proxy.js"}
    allowed = ("oauth/node_modules/",)
    if native:
        required.add(RUST_LICENSES)
    else:
        allowed += ("_internal/",)
        required.update(("_internal/base_library.zip", "_internal/_tkinter.pyd",
                         "_internal/_tcl_data/init.tcl", "_internal/_tk_data/tk.tcl"))
        required.update("_internal/" + name for name in PANEL_ASSETS)
        for dll in ("tcl", "tk"):
            if not any(re.fullmatch(rf"_internal/{dll}\d+t?\.dll", name, re.I) for name in names):
                raise RuntimeError(f"Missing shared {dll} DLL")
        if not any(re.fullmatch(r"_internal/python3\d+t?\.dll", name, re.I) for name in names):
            raise RuntimeError("Missing shared Python DLL")
    if missing := required.difference(names):
        raise RuntimeError(f"Missing release files: {sorted(missing)}")
    if len(names) != len({name.casefold() for name in names}):
        raise RuntimeError("Duplicate Windows ZIP path")
    for name in names:
        if (PureWindowsPath(name).anchor or ":" in name or "\\" in name
                or any(not part or part.endswith((" ", ".")) for part in name.split("/"))
                or name not in required and not name.startswith(allowed)):
            raise RuntimeError(f"Unexpected ZIP path: {name}")
    return "rust" if native else "onedir"


def archive_path(runtime="rust"):
    if runtime == "rust":
        return DIST/"rust"/f"mcp-panel-{VERSION}-windows-x64.zip"
    return DIST/f"mcp-panel-{VERSION}-onedir-windows-x64.zip"


def build(runtime="rust"):
    target = archive_path(runtime)
    target.parent.mkdir(exist_ok=True, parents=True)
    (ROOT/"build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/"build") as tmp:
        base = Path(tmp)
        if runtime == "rust":
            files = native_files(base)
        else:
            files = {name: BUNDLE/name for name in EXECUTABLES}
            files.update(tree_files(BUNDLE/"_internal"))
        folder = base/"oauth"
        stage_oauth(folder)
        # Never collect from an installed copy, the whole workspace or dist/.
        files.update({name: ROOT/name for name in RESOURCES})
        files.update(tree_files(folder))
        check_layout(files, runtime)
        package = base/target.name
        with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, file in files.items():
                archive.write(file, name)
        with zipfile.ZipFile(package) as archive:
            if archive.namelist() != list(files) or archive.testzip():
                raise RuntimeError("ZIP integrity check failed")
            for name, source in files.items():
                with archive.open(name) as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != digest(source):
                        raise RuntimeError(f"ZIP content mismatch in {name}")
            archive.extractall(target.parent)
        package.replace(target)
    sha = digest(target)
    target.with_suffix(".zip.sha256").write_text(f"{sha}  {target.name}\n", encoding="ascii", newline="\n")
    print(target.name, sha)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version-files", action="store_true")
    parser.add_argument("--runtime", choices=("rust", "onedir"), default="rust")
    args = parser.parse_args()
    if args.version_files:
        version_files()
    else:
        build(args.runtime)
