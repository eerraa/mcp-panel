//! The established mcp-remote adapter owns authentication. Paths stored in a
//! native profile are relative to the installation, not to the agent's cwd.
use crate::{
    Result,
    config::{http_url, text},
    paths::{ensure_directory, linked},
};
use serde_json::{Value, json};
use std::path::{Path, PathBuf};

pub const ADAPTER: &str = "@mcp-panel/oauth/node.exe";
pub const PROXY: &str = "node_modules/mcp-remote/dist/proxy.js";
pub const AUTH: &str = "MCP_REMOTE_CONFIG_DIR";
const PRIVATE: &str = "@mcp-panel/data/auth/";
const JS: &str = "@mcp-panel/oauth/node_modules/mcp-remote/dist/proxy.js";

pub fn valid_scope(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 64
        && s.as_bytes()[0].is_ascii_alphanumeric()
        && s.bytes()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || b"_-".contains(&c))
}
pub fn scope(cfg: &Value) -> Option<&str> {
    if cfg["command"] != ADAPTER || cfg["args"][0] != JS {
        return None;
    }
    text(&cfg["env"][AUTH])
        .strip_prefix(PRIVATE)
        .filter(|s| valid_scope(s))
}

pub fn registration(address: &str, scope: &str, transport: &str) -> Result<Value> {
    let err = "Invalid OAuth target.";
    let url = http_url(address).ok_or(err)?;
    if url.scheme() != "https"
        || url.query().is_some()
        || !valid_scope(scope)
        || !matches!(transport, "http-only" | "sse-only")
    {
        return Err(err.into());
    }
    Ok(
        json!({"command":ADAPTER,"args":[JS,address,"--transport",transport,"--auth-timeout","360","--silent"],
        "env":{(AUTH):format!("{PRIVATE}{scope}")},"startup_timeout_sec":380,"description":url.host_str()}),
    )
}

pub fn runtime(root: &Path) -> Result<(PathBuf, PathBuf)> {
    let node = root.join("oauth").join("node.exe");
    let js = root.join("oauth").join(PROXY);
    if !node.is_file() || !js.is_file() {
        return Err("Extract the complete ZIP including oauth/.".into());
    }
    Ok((node, js))
}

pub fn resolve(cfg: &Value) -> Result<Option<Value>> {
    if cfg["command"] != ADAPTER {
        return Ok(None);
    }
    let name = scope(cfg).ok_or("Invalid managed OAuth adapter.")?;
    let exe = std::env::current_exe().map_err(|_| "Cannot locate OAuth runtime.")?;
    let root = exe.parent().ok_or("Invalid application path.")?;
    let (node, js) = runtime(root)?;
    let data = root.join("data");
    if linked(&data) || !data.is_dir() {
        return Err("Invalid OAuth data directory.".into());
    }
    let auth = data.join("auth");
    let folder = auth.join(name);
    ensure_directory(&auth)
        .and_then(|_| ensure_directory(&folder))
        .map_err(|_| "Cannot access the OAuth data folder.")?;
    let mut out = cfg.clone();
    out["command"] = json!(node);
    out["args"][0] = json!(js);
    out["env"][AUTH] = json!(folder);
    Ok(Some(out))
}
