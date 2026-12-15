**English** | [한국어](development.ko.md)

[MCP Panel](../README.md) · [Start](start.md) · [Usage](usage.md) · [Configuration](configuration.md) · [Troubleshooting](troubleshooting.md)

# Build and test MCP Panel

Use this guide for source installs, local changes and release checks. For the downloadable Windows app, see [Get started](start.md).

## Requirements

To build the ZIP, use Windows x64, Python 3.11 or later with Tk, uv, Node.js and npm. The build uses PyInstaller 6.22.3 and needs internet access to download packages and Node.js. Run everything from the repository root in PowerShell.

Run `python -I -B panel.pyw` to open the app directly from source.

## Install from source and update

You need Python 3.11 or later with Tk. For OAuth from a source install, you also need Node.js and npm. Run these commands from the repository root.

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
.\build.ps1
python -B -m unittest discover -s tests -v
python -I -B panel.pyw --self-test
python -I -B tests/check_portable.py
~~~

- **`build.ps1`** builds unsigned PyInstaller executables and the shared OAuth runtime, checks both executables, and writes the ZIP and its `.sha256` file to `dist`. Node.js 24.18.0 and its license are verified against fixed SHA-256 hashes. `npm ci` installs only the runtime dependencies pinned in the lock file and runs no install scripts. User profiles and login data are never included.
- **Unit and integration tests** use temporary settings to cover connecting and disconnecting clients, importing configs, per-agent assignment and selective apply, exposure modes, approval, search, cache, cancellation and errors. Build the runtime first so the bundled SSE tests run as well.
- **`check_portable.py`** checks the checksum and file list, extracts the ZIP into a temporary folder whose path contains Korean characters and spaces, removes system Node.js from `PATH`, and runs the GUI self-test and gateway in a temporary home folder. Keep the `.sha256` file next to the ZIP.
- **OAuth tests** use a local mock server to check sharing across four profiles, refresh after expiry and re-approval. No real account is used. Browser approval, pre-registration and account policy for each provider must be checked with that service.

When adding or renaming a guide, edit both languages, update `release_files.py` and run `python -B -m unittest discover -s tests -p test_docs.py`. The same resource list feeds the source installer and ZIP. Test both from a clean checkout.

## Optional checks

~~~powershell
uv run --no-project --with psutil python -B tests/soak.py --seconds 60
~~~

Eight mock servers handle concurrent requests and deliberate connection drops. Check request counts, expected failures, leftover child processes and memory use.

Run these checks in a separate Windows account or a disposable environment.

1. Add a server to an empty profile and confirm the gateway starts even with a disabled server.
2. Start the server, refresh its tool list and run one read.
3. Assign a server with the same name to two profiles, change only one timeout and confirm **Differences** shows it.
4. Disconnect and confirm other settings and the user profile remain.

## Measuring tokens

See [Tool exposure and tokens](tokens.md#measure-your-profile).
