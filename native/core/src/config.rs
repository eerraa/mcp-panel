use crate::{Result, json::parse};
use regex::Regex;
use serde_json::{Map, Value, json};
use std::{collections::HashSet, fs::File, io::Read, path::Path, sync::LazyLock};
use url::Url;

pub type Servers = Map<String, Value>;
pub const POLICIES: &[&str] = &[
    "enabled_tools",
    "disabled_tools",
    "confirm_tools",
    "read_tools",
    "pinned_tools",
];
pub const STDIO: &[&str] = &["command", "args", "env", "env_vars", "env_from", "cwd"];
pub const HTTP: &[&str] = &["url", "env_http_headers", "bearer_token_env_var"];
pub const OPTIONS: &[&str] = &[
    "description",
    "enabled",
    "startup_timeout_sec",
    "tool_timeout_sec",
];
pub const CLIENTS: [&str; 4] = ["claude", "codex", "pi", "antigravity"];
pub const GATE: &str = "mcp-panel";
const RESERVED: &[&str] = &[
    "host",
    "content-length",
    "transfer-encoding",
    "connection",
    "accept",
    "content-type",
    "mcp-session-id",
    "mcp-protocol-version",
    "upgrade",
    "proxy-authorization",
];
static VARIABLE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^[A-Za-z_][A-Za-z0-9_]*$").unwrap());
static HEADER: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^[A-Za-z0-9_!#$%&'*+.^\x60|~-]+$").unwrap());

pub fn defaults() -> Value {
    json!({"command":"","args":[],"cwd":"","url":"","connection_file":null,"env":{},"env_vars":[],
        "env_from":{},"env_http_headers":{},"bearer_token_env_var":"","description":"",
        "enabled_tools":null,"disabled_tools":[],"read_tools":[],"confirm_tools":[],"pinned_tools":[],
        "startup_timeout_sec":10,"tool_timeout_sec":120,"enabled":true})
}
pub fn indexed(client: &str) -> bool {
    matches!(client, "codex" | "antigravity")
}
pub fn valid_name(s: &str) -> bool {
    !s.is_empty()
        && s.chars().count() <= 100
        && s.chars().all(|c| c.is_alphanumeric() || "_.-".contains(c))
}
pub fn enabled(cfg: &Value) -> bool {
    cfg["enabled"] != false
}
pub fn contains(a: &Value, v: &str) -> bool {
    a.as_array().is_some_and(|a| a.iter().any(|k| k == v))
}
pub fn permitted(cfg: &Value, name: &str) -> bool {
    enabled(cfg)
        && (cfg.get("enabled_tools").is_none() || contains(&cfg["enabled_tools"], name))
        && !contains(&cfg["disabled_tools"], name)
}
pub fn vars(v: &Value) -> impl Iterator<Item = (&String, &Value)> {
    v.as_object().into_iter().flatten()
}
pub fn strings(v: &Value) -> impl Iterator<Item = &str> {
    v.as_array().into_iter().flatten().filter_map(Value::as_str)
}
pub fn text(v: &Value) -> &str {
    v.as_str().unwrap_or_default()
}
pub fn read_limited(path: &Path, limit: u64) -> Result<Vec<u8>> {
    let err = "Cannot read file.";
    if !path.is_file() {
        return Err(err.into());
    }
    let mut buf = Vec::new();
    File::open(path)
        .map_err(|_| err)?
        .take(limit + 1)
        .read_to_end(&mut buf)
        .map_err(|_| err)?;
    if buf.len() as u64 > limit {
        return Err("File too large.".into());
    }
    Ok(buf)
}
pub fn profile(path: &Path) -> Result<Servers> {
    validate(parse(&read_limited(path, 16 * 1024 * 1024)?)?)
}
pub fn validate(mut doc: Value) -> Result<Servers> {
    if doc.as_object().is_none_or(|o| o.len() != 1) || !doc["mcpServers"].is_object() {
        return Err("Expected a profile containing mcpServers.".into());
    }
    let Value::Object(entries) = doc["mcpServers"].take() else {
        unreachable!()
    };
    for (name, cfg) in &entries {
        if !valid_name(name) {
            return Err("Invalid server name.".into());
        }
        check(cfg).map_err(|field| format!("Invalid server field: {field}."))?;
    }
    Ok(entries)
}

fn valid_header(k: &str) -> bool {
    HEADER.is_match(k) && !RESERVED.contains(&k.to_ascii_lowercase().as_str())
}
pub fn valid_pointer(p: &str) -> bool {
    p.starts_with('/')
        && p.chars().count() <= 512
        && p.match_indices('~')
            .all(|(i, _)| matches!(p.as_bytes().get(i + 1), Some(b'0' | b'1')))
}
pub fn local_path(p: &str) -> bool {
    let path = Path::new(p);
    path.is_absolute()
        && !p.starts_with('\\')
        && !p.starts_with("//")
        && !p.contains('\0')
        && !p
            .trim_start_matches(|c: char| c.is_ascii_alphabetic())
            .strip_prefix(':')
            .unwrap_or(p)
            .contains(':')
}
pub fn json_path(p: &str) -> bool {
    local_path(p) && p.to_ascii_lowercase().ends_with(".json")
}
fn endpoint(p: &str) -> bool {
    p.starts_with('/')
        && !p.starts_with("//")
        && p.bytes()
            .all(|b| b.is_ascii_graphic() && !b"?#\\".contains(&b))
}
fn local_spec(s: &Value) -> bool {
    s.is_object()
        && vars(s).all(|(k, v)| {
            matches!(
                k.as_str(),
                "path" | "port" | "url" | "endpoint" | "token" | "header"
            ) && v.is_string()
        })
        && json_path(text(&s["path"]))
        && (s.get("port").is_some() != s.get("url").is_some())
        && s.get("endpoint")
            .is_none_or(|v| s.get("port").is_some() && endpoint(text(v)))
        && ["port", "url", "token"]
            .iter()
            .all(|k| s.get(k).is_none_or(|v| valid_pointer(text(v))))
        && s.get("header")
            .is_none_or(|v| s.get("token").is_some() && valid_header(text(v)))
}

pub fn http_url(address: &str) -> Option<Url> {
    if address.contains(['#', '\\']) || address.chars().any(|c| c.is_whitespace() || c.is_control())
    {
        return None;
    }
    let u = Url::parse(address).ok()?;
    let authority = address.split_once("://")?.1.split(['/', '?']).next()?;
    if authority.is_empty() || authority.contains('@') || u.port() == Some(0) || !u.has_host() {
        return None;
    }
    if u.scheme() == "https"
        || (u.scheme() == "http" && matches!(u.host_str()?, "127.0.0.1" | "[::1]" | "localhost"))
    {
        Some(u)
    } else {
        None
    }
}
pub fn check(cfg: &Value) -> std::result::Result<(), &'static str> {
    let o = cfg.as_object().ok_or("config")?;
    if o.keys().any(|k| {
        ![STDIO, HTTP, POLICIES, OPTIONS, &["connection_file"]]
            .iter()
            .any(|keys| keys.contains(&k.as_str()))
    }) {
        return Err("config");
    }
    if o.contains_key("enabled") && !cfg["enabled"].is_boolean() {
        return Err("enabled");
    }
    for k in ["startup_timeout_sec", "tool_timeout_sec"] {
        if o.contains_key(k) && !cfg[k].as_f64().is_some_and(|n| n > 0. && n <= 86400.) {
            return Err("timeouts");
        }
    }
    for k in [
        "description",
        "command",
        "cwd",
        "url",
        "bearer_token_env_var",
    ] {
        if o.contains_key(k) && cfg[k].as_str().is_none_or(|s| s.contains('\0')) {
            return Err(k);
        }
    }
    for &k in POLICIES.iter().chain(["args", "env_vars"].iter()) {
        if o.contains_key(k)
            && cfg[k].as_array().is_none_or(|a| {
                a.iter()
                    .any(|v| v.as_str().is_none_or(|s| s.contains('\0')))
            })
        {
            return Err(k);
        }
        if matches!(k, "read_tools" | "pinned_tools") && contains(&cfg[k], "*") {
            return Err(k);
        }
    }
    for k in ["env", "env_from", "env_http_headers"] {
        if o.contains_key(k)
            && (!cfg[k].is_object()
                || vars(&cfg[k]).any(|(_, v)| v.as_str().is_none_or(|s| s.contains('\0'))))
        {
            return Err(k);
        }
    }
    if let Some(spec) = o.get("connection_file") {
        if STDIO.iter().chain(HTTP).any(|&k| o.contains_key(k)) || !local_spec(spec) {
            return Err("connection_file");
        }
    } else if o.contains_key("command") {
        if text(&cfg["command"]).trim().is_empty() {
            return Err("command");
        }
        if HTTP.iter().any(|&k| o.contains_key(k)) {
            return Err("url");
        }
        let mut names = HashSet::new();
        for name in vars(&cfg["env"])
            .chain(vars(&cfg["env_from"]))
            .map(|(k, _)| k.as_str())
            .chain(strings(&cfg["env_vars"]))
        {
            if name.is_empty() || name.contains(['=', '\0']) || !names.insert(name.to_lowercase()) {
                return Err("env");
            }
        }
        if strings(&cfg["env_vars"])
            .chain(vars(&cfg["env_from"]).map(|(_, v)| text(v)))
            .any(|n| !VARIABLE.is_match(n))
        {
            return Err("env");
        }
    } else {
        if STDIO.iter().any(|&k| o.contains_key(k)) || http_url(text(&cfg["url"])).is_none() {
            return Err("url");
        }
        let mut names = HashSet::new();
        for (k, v) in vars(&cfg["env_http_headers"]) {
            if !valid_header(k)
                || !names.insert(k.to_ascii_lowercase())
                || !VARIABLE.is_match(text(v))
            {
                return Err("env_http_headers");
            }
        }
        if let Some(v) = o.get("bearer_token_env_var")
            && (names.contains("authorization") || !VARIABLE.is_match(text(v)))
        {
            return Err("bearer_token_env_var");
        }
    }
    Ok(())
}

/// Values are deliberately not Debug or Serialize. A snapshot binds one request
/// to the exact local endpoint and header reviewed during the handshake.
#[derive(Clone, PartialEq, Eq)]
pub struct Snapshot {
    pub url: String,
    pub header: Option<(String, String)>,
}
pub fn local_snapshot(spec: &Value, address_only: bool) -> Option<Snapshot> {
    if !local_spec(spec) {
        return None;
    }
    let data = parse(&read_limited(Path::new(text(&spec["path"])), 65536).ok()?).ok()?;
    let get = |k: &str| data.pointer(text(&spec[k]));
    let url = if spec.get("url").is_some() {
        static LOCAL: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(
                r"(?i)^https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]+)?(?:/[^ ?#\\]*)?$",
            )
            .unwrap()
        });
        let raw = get("url")?.as_str()?;
        if !LOCAL.is_match(raw) || !raw.is_ascii() || !endpoint(http_url(raw)?.path()) {
            return None;
        }
        raw.to_owned()
    } else {
        let p = get("port")?;
        let n = if let Some(s) = p.as_str() {
            if s.len() > 5 || !s.bytes().all(|b| b.is_ascii_digit()) {
                return None;
            }
            s.parse::<u16>().ok()?
        } else {
            u16::try_from(p.as_u64()?).ok()?
        };
        if n == 0 {
            return None;
        }
        format!(
            "http://127.0.0.1:{n}{}",
            spec["endpoint"].as_str().unwrap_or("/mcp")
        )
    };
    let header = if !address_only && spec.get("token").is_some() {
        let token = get("token")?.as_str()?;
        if token.is_empty()
            || token.len() > 8192
            || !token.is_ascii()
            || token.trim() != token
            || token.bytes().any(|b| b.is_ascii_control())
        {
            return None;
        }
        Some(if let Some(k) = spec["header"].as_str() {
            (k.to_string(), token.to_owned())
        } else {
            ("Authorization".into(), format!("Bearer {token}"))
        })
    } else {
        None
    };
    Some(Snapshot { url, header })
}
