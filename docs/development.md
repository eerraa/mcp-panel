**English** | [한국어](development.ko.md)

[MCP Panel](../README.md) · [Start](start.md) · [Usage](usage.md) · [Configuration](configuration.md) · [Troubleshooting](troubleshooting.md)

# Build and test MCP Panel

Use this guide for source installs, local changes and release checks. For the downloadable Windows app, see [Get started](start.md).

## Requirements

Build on Windows x64 with stable Rust (MSVC toolchain, Rust 1.91 or later), Visual Studio C++ Build Tools and the Windows SDK, Python 3.11 or later, Node.js and npm. Add `rustfmt` and `clippy` with `rustup component add rustfmt clippy`. Run the commands below in PowerShell at the repository root. The first build downloads locked dependencies.

Rust runs both Windows executables. Python handles packaging, comparison tests and optional measurement. The Rust ZIP includes its OAuth adapter and uses Windows for TLS, approval dialogs and the tray. The Python fallback build also needs Tk and uv.

## Install from source and update

This section applies to the previous Python implementation. Run `python -I -B panel.pyw` to open it directly. You need Python 3.11 or later with Tk. For OAuth from a source install, you also need Node.js and npm. Run these commands from the repository root.

~~~powershell
python -I -B install.py          # install or update
python -I -B install.py --check  # compare installed file hashes
~~~

New installs and updates work the same way. The installer replaces code and docs in `~\.agents\bin\mcp-panel` and keeps your profiles. If you edited installed files, check the conflict report first. Use `--offline` to skip npm installation and keep any existing modules.

Check connections or change the exposure mode from the command line. Without `--client`, `optimize` and `common` affect connected Codex and Antigravity profiles. `--dry-run` shows the expected number of changes without saving.

~~~powershell
$panel = Join-Path $HOME '.agents\bin\mcp-panel'
python -I -B "$panel\manage.py" check
python -I -B "$panel\manage.py" optimize --client codex --dry-run
python -I -B "$panel\manage.py" common --client antigravity --dry-run
~~~

[Disconnect and remove a source installation](configuration.md#disconnect-and-remove).

## Build and test

~~~powershell
npm ci --prefix oauth --ignore-scripts --no-audit --no-fund
cargo fmt --all -- --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --locked --workspace
.\build.ps1
$env:MCP_PANEL_TEST_BUNDLE = (Resolve-Path '.\dist\rust').Path
python -I -B tests/check_native.py
python -I -B tests/check_portable.py
python -B -m unittest discover -s tests -v
python -I -B panel.pyw --self-test
~~~

- **Rust workspace** — `native/core` owns configuration, catalog storage, usage statistics and discovery. `native/gateway` implements stdio, HTTP, cancellation, the scheduler and result views. `native/panel` embeds the files in `web/` and handles the loopback API, Windows UI, registration and migration. Run `cargo build --workspace --locked` for the debug binaries. Omit `MCP_PANEL_TEST_BUNDLE` to test that build.
- **Windows package** — `build.ps1` runs Cargo in release mode with `Cargo.lock`, checks version resources and original filenames, and runs the panel's `--self-test` and the gateway's `--help`. The executable names at the ZIP root remain `MCP Panel.exe` and `mcp-panel-gateway.exe`. Static CRT linking avoids a separate redistributable. The gateway starts the panel only when local approval is required.
- **Integrity and privacy** — `package_windows.py` uses an explicit file list, a clean `npm ci` with scripts disabled, pinned Node.js 24.18.0 and verified license files. It checks ZIP paths, duplicate names, CRCs and per-file SHA-256, then writes the extracted app, ZIP and checksum to `dist/rust/`. Cargo dependency notices go into `RUST-LICENSES.txt`. Never zip a running installation. The release excludes `data/`, profiles, credentials and caches.
- **Tests** — `check_native.py` uses isolated homes, fake servers and a private Windows desktop for a synthetic approval refusal. It checks registration, migration recovery, the WebUI API, cancellation and process trees. `check_portable.py` extracts into a path containing Korean characters and spaces, limits PATH to Windows system tools, and watches a separate TEMP directory for even transient directory creation during three EOF exits and three calls to `TerminateProcess`. A local issuer tests shared OAuth, expiry and reauthorization. No live account is required. Keep the matching `.sha256` file beside the ZIP.

When changing gateway shutdown, run `check_native.py NativeRuntime` to cover profile changes during a session. The tests check EOF on disable, HTTP session deletion on removal, isolation of late responses from the new history and termination of descendants during forced shutdown.

### Python recovery build

~~~powershell
.\build.ps1 -Runtime Onedir
python -I -B tests/check_portable.py .\dist\mcp-panel-0.0.6-onedir-windows-x64.zip
~~~

PyInstaller 6.22.3 uses `mcp-panel.spec` and a single `COLLECT` to create the onedir bundle in `build/portable/`. The two root executables share Python, web assets and the Tcl/Tk approval runtime in `_internal/`. The fallback and its ZIP go to `dist/`. Neither runtime extracts to `%TEMP%\_MEI*`. The Python edition reads the old user-home data layout. [Restore the old registrations](configuration.md#update-the-windows-zip) before reverting executables.

When adding or renaming a guide, edit both languages, update `release_files.py` and run `python -B -m unittest discover -s tests -p test_docs.py`. The same resource list feeds the source installer and ZIP. Test both from a clean checkout.

## Optional checks

With Microsoft Edge installed, exercise the embedded UI in a headless browser. The test uses an isolated installation to check stale previews, conflicting edits, activation and approval indicators. Set `MCP_PANEL_BROWSER` to `chrome` to use Chrome.

~~~powershell
uv run --no-project --with playwright python -B tests/check_webui.py
~~~

~~~powershell
uv run --no-project --with psutil python -B tests/soak.py --gateway .\dist\rust\mcp-panel-gateway.exe --interrupt-startup 30 --seconds 120
~~~

The test kills the gateway 30 times as its first child starts. It then sends concurrent requests to eight mock servers for two minutes and injects connection drops. Check request counts, expected failures, leftover child processes and memory use.

Run these checks in a separate Windows account or a disposable environment.

1. Add a server to an empty profile and confirm the gateway starts even with a disabled server.
2. Start the server, refresh its tool list and run one read.
3. Assign a server with the same name to two profiles, change only one timeout and confirm **Differences** shows it.
4. Disconnect and confirm other settings and the user profile remain.

## Measuring tokens

See [Tool exposure and tokens](tokens.md#measure-your-profile).
