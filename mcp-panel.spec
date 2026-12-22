# Both launchers use the same onedir runtime. Keep their Python imports separate
# so a stdio session does not need the panel's web server or tray code.
gateway = Analysis(["gateway.py"])
panel = Analysis(["panel.pyw"], datas=[("panel.ico", "."), ("web", "web")])


def launcher(analysis, name, version, console):
    return EXE(
        PYZ(analysis.pure), analysis.scripts,
        exclude_binaries=True, contents_directory="_internal",
        name=name, console=console, icon="panel.ico", version=version, upx=False,
    )


gateway_exe = launcher(gateway, "mcp-panel-gateway", "build/gateway-version.txt", True)
panel_exe = launcher(panel, "MCP Panel", "build/panel-version.txt", False)
bundle = COLLECT(
    gateway_exe, panel_exe, gateway.binaries, gateway.datas, panel.binaries, panel.datas,
    name="portable", upx=False,
)
