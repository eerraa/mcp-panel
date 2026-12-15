# Builds local, unsigned Windows binaries. No user profiles or OAuth data are bundled.
$ErrorActionPreference = "Stop"
Push-Location -LiteralPath $PSScriptRoot
try {
    $python = (Get-Command python.exe).Source
    & $python -B package_windows.py --version-files
    if ($LASTEXITCODE -ne 0) { throw "Version metadata generation failed" }
    $common = @("run","--no-project","--python",$python,"--with","pyinstaller==6.22.3",
                "pyinstaller","--noconfirm","--log-level","WARN","--onefile","--noupx","--icon","panel.ico")
    & uv @common --name mcp-panel-gateway --version-file build/gateway-version.txt --console gateway.py
    if ($LASTEXITCODE -ne 0) { throw "Gateway build failed" }
    & uv @common --name "MCP Panel" --version-file build/panel-version.txt --windowed --add-data "panel.ico:." panel.pyw
    if ($LASTEXITCODE -ne 0) { throw "Panel build failed" }
    $version = & $python -B -c "from transport import VERSION; print(VERSION)"
    foreach ($exe in "dist\MCP Panel.exe", "dist\mcp-panel-gateway.exe") {
        $info = (Get-Item -LiteralPath $exe).VersionInfo
        if ($info.FileVersion -ne $version -or $info.ProductVersion -ne $version) {
            throw "Incorrect version metadata in $exe"
        }
    }
    Copy-Item -LiteralPath README.md,panel-example.png,NOTICE,LICENSE,profile.example.json -Destination dist
    & $python -B package_windows.py
    if ($LASTEXITCODE -ne 0) {throw "Portable OAuth packaging failed"}
    $run = Start-Process -FilePath "$PSScriptRoot\dist\MCP Panel.exe" -ArgumentList '--self-test' -PassThru -Wait -WindowStyle Hidden
    if ($run.ExitCode -ne 0) {throw "Panel self-test failed"}
    & ".\dist\mcp-panel-gateway.exe" --help
    if ($LASTEXITCODE -ne 0) {throw "Gateway self-test failed"}
} finally {
    Pop-Location
}
