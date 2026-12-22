# Builds local, unsigned Windows x64 binaries. -Runtime Onedir builds the Python fallback.
param([ValidateSet('Rust', 'Onedir')][string]$Runtime = 'Rust')
$ErrorActionPreference = "Stop"
Push-Location -LiteralPath $PSScriptRoot
try {
    $python = (Get-Command python.exe).Source
    if ($Runtime -eq "Rust") {
        # Source locations in panic messages must not disclose the build user's
        # home. Cargo appends these flags to the target's static CRT setting.
        $cargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $HOME ".cargo" }
        $remap = @(
            "--remap-path-prefix=$HOME=/home",
            "--remap-path-prefix=$cargoHome=/cargo",
            "--remap-path-prefix=$PSScriptRoot=/mcp-panel"
        )
        $config = Join-Path $PSScriptRoot "build\release-paths.toml"
        $null = [IO.Directory]::CreateDirectory((Split-Path -Parent $config))
        $flags = ConvertTo-Json -InputObject $remap -Compress
        [IO.File]::WriteAllText($config, "target.x86_64-pc-windows-msvc.rustflags = $flags")
        & cargo build --workspace --release --locked --target-dir target --config $config
        if ($LASTEXITCODE -ne 0) { throw "Native build failed" }
        $folder = Join-Path $PSScriptRoot "dist\rust"
        $binaries = @("target\release\mcp-panel.exe", "target\release\mcp-panel-gateway.exe")
    } else {
        & $python -B package_windows.py --version-files
        if ($LASTEXITCODE -ne 0) { throw "Version metadata generation failed" }
        & uv run --no-project --python $python --with pyinstaller==6.22.3 pyinstaller `
            --noconfirm --log-level WARN --distpath build mcp-panel.spec
        if ($LASTEXITCODE -ne 0) { throw "Portable bundle build failed" }
        $folder = Join-Path $PSScriptRoot "dist"
        $binaries = @("build\portable\MCP Panel.exe", "build\portable\mcp-panel-gateway.exe")
    }
    $version = & $python -B -c "from transport import VERSION; print(VERSION)"
    if ($LASTEXITCODE -ne 0) { throw "Cannot read release version" }
    $filenames = @("MCP Panel.exe", "mcp-panel-gateway.exe")
    for ($i = 0; $i -lt $binaries.Length; $i++) {
        $exe = $binaries[$i]
        $info = (Get-Item -LiteralPath $exe).VersionInfo
        if ($info.FileVersion -ne $version -or $info.ProductVersion -ne $version -or
            $info.ProductName -cne "MCP Panel" -or $info.OriginalFilename -cne $filenames[$i]) {
            throw "Incorrect version metadata in $exe"
        }
    }
    & $python -B package_windows.py --runtime $Runtime.ToLowerInvariant()
    if ($LASTEXITCODE -ne 0) {throw "Portable ZIP packaging failed"}
    $run = Start-Process -FilePath "$folder\MCP Panel.exe" -ArgumentList '--self-test' -PassThru -Wait -WindowStyle Hidden
    if ($run.ExitCode -ne 0) {throw "Panel self-test failed"}
    & "$folder\mcp-panel-gateway.exe" --help
    if ($LASTEXITCODE -ne 0) {throw "Gateway self-test failed"}
} finally {
    Pop-Location
}
