fn main() {
    println!("cargo:rerun-if-changed=../resources.rs");
    println!("cargo:rerun-if-changed=../../panel.ico");
    if std::env::var_os("CARGO_CFG_WINDOWS").is_none() {
        return;
    }
    let name = if env!("CARGO_PKG_NAME") == "panel-gateway" {
        "mcp-panel-gateway"
    } else {
        "MCP Panel"
    };
    let mut r = winresource::WindowsResource::new();
    r.set_icon("../../panel.ico")
        .set("ProductName", "MCP Panel")
        .set("FileDescription", name)
        .set("OriginalFilename", &format!("{name}.exe"))
        .set("FileVersion", env!("CARGO_PKG_VERSION"))
        .set("ProductVersion", env!("CARGO_PKG_VERSION"))
        .set_manifest(r#"<?xml version="1.0" encoding="utf-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <dependency><dependentAssembly>
    <assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0" processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*" />
  </dependentAssembly></dependency>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>
    <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
  </requestedPrivileges></security></trustInfo>
</assembly>"#)
        .compile().expect("Windows version and icon resources");
}
