//! Edit exclusively the mcp-panel registration. Preserve neighboring JSON
//! bytes, TOML comments, newline style, the UTF-8 BOM and agent-owned options.
use crate::files::{self, Change};
use panel_core::{
    Result,
    config::{CLIENTS, GATE, Servers, indexed, profile, text, vars},
    json::parse,
    paths::Paths,
};
use serde_json::{Value, json, value::RawValue};
use std::{
    collections::HashMap,
    path::{Path, PathBuf},
};

const BOM: &[u8] = b"\xef\xbb\xbf";
const INVALID: &str = "Invalid client configuration.";
pub fn label(client: &str) -> &'static str {
    match client {
        "claude" => "Claude Code",
        "codex" => "Codex",
        "pi" => "Pi",
        "antigravity" => "Antigravity",
        _ => "",
    }
}
pub fn key(client: &str) -> &'static str {
    if client == "codex" {
        "mcp_servers"
    } else {
        "mcpServers"
    }
}
pub fn is_indexed(client: &str, reg: &Value) -> bool {
    indexed(client)
        && reg["args"].as_array().is_some_and(|a| {
            a.len() >= 2 && a[a.len() - 2] == "--client" && a[a.len() - 1] == client
        })
}
pub fn registered_profile<'a>(client: &str, reg: &'a Value) -> Option<&'a Path> {
    let mut args = reg["args"].as_array()?.as_slice();
    if is_indexed(client, reg) {
        args = &args[..args.len() - 2]
    }
    if args.len() != 2
        || args[0] != "--profile"
        || !Path::new(text(&reg["command"]))
            .file_name()?
            .eq_ignore_ascii_case("mcp-panel-gateway.exe")
    {
        return None;
    }
    Some(Path::new(args[1].as_str()?))
}
pub fn managed(p: &Paths, client: &str, reg: &Value) -> bool {
    registered_profile(client, reg) == Some(p.profile(client).as_path())
        && Path::new(text(&reg["command"])) == p.gateway()
        && p.gateway().is_file()
}
pub fn with_exposure(client: &str, reg: &Value, on: bool) -> Result<Value> {
    let mut out = reg.clone();
    let indexed_before = is_indexed(client, reg);
    let a = out["args"].as_array_mut().ok_or(INVALID)?;
    if indexed_before {
        a.truncate(a.len() - 2);
    }
    if a.len() != 2 || a[0] != "--profile" {
        return Err(INVALID.into());
    }
    if on {
        if !indexed(client) {
            return Err("Unsupported native discovery.".into());
        }
        a.extend(["--client".into(), client.into()]);
    }
    if client == "codex" {
        if out
            .get("omit_tools_from")
            .is_some_and(|v| v != &json!(["direct"]))
        {
            return Err("Custom tool exposure.".into());
        }
        if on {
            out["omit_tools_from"] = json!(["direct"])
        } else {
            out.as_object_mut().unwrap().shift_remove("omit_tools_from");
        }
    }
    Ok(out)
}
pub fn entry(p: &Paths, client: &str, on: bool) -> Result<Value> {
    if !p.gateway().is_file() {
        return Err("Gateway executable missing.".into());
    }
    let mut reg = json!({"command":p.gateway(),"args":["--profile",p.profile(client)]});
    match client {
        "codex" => {
            reg["tool_timeout_sec"] = 1800.into();
            reg["startup_timeout_sec"] = 20.into();
        }
        "pi" => {
            reg["exposure"] = "direct".into();
            reg["timeout"] = 1800.into();
            reg["description"] = "MCP Panel: discover tools with search_tools.".into();
        }
        "claude" => reg["type"] = "stdio".into(),
        _ => (),
    }
    with_exposure(client, &reg, on)
}
fn block(reg: &Value) -> Result<String> {
    let mut result = String::from("[mcp_servers.mcp-panel]\n");
    for (k, v) in vars(reg) {
        if !k
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
        {
            return Err(INVALID.into());
        }
        let v = if let Some(a) = v.as_array() {
            format!(
                "[{}]",
                a.iter()
                    .map(|v| v.to_string())
                    .collect::<Vec<_>>()
                    .join(", ")
            )
        } else {
            v.to_string()
        };
        result.push_str(&format!("{k} = {v}\n"));
    }
    Ok(result)
}
pub fn snippet(p: &Paths, client: &str, on: bool) -> Result<String> {
    let reg = entry(p, client, on)?;
    if client == "codex" {
        block(&reg)
    } else {
        Ok(serde_json::to_string_pretty(&json!({"mcpServers":{(GATE):reg}})).unwrap())
    }
}
pub fn document(bytes: &[u8], toml: bool) -> Result<Value> {
    let raw = bytes.strip_prefix(BOM).unwrap_or(bytes);
    if toml {
        let doc: toml::Value =
            toml::from_str(std::str::from_utf8(raw).map_err(|_| INVALID)?).map_err(|_| INVALID)?;
        serde_json::to_value(doc).map_err(|_| INVALID.into())
    } else {
        parse(raw)
    }
}

pub struct Native {
    pub path: PathBuf,
    pub raw: Option<Vec<u8>>,
    pub entries: Servers,
    client: String,
}
impl Native {
    pub fn read(p: &Paths, client: &str) -> Result<Self> {
        let path = p.native(client);
        let raw = files::read(&path)?;
        let doc = if let Some(data) = &raw {
            document(data, client == "codex")?
        } else {
            json!({})
        };
        if !doc.is_object() {
            return Err(INVALID.into());
        }
        let entries = match doc.get(key(client)) {
            None => Servers::new(),
            Some(v) => v.as_object().ok_or(INVALID)?.clone(),
        };
        Ok(Self {
            path,
            raw,
            entries,
            client: client.into(),
        })
    }
    pub fn registration(&self) -> Option<&Value> {
        self.entries.get(GATE)
    }
    pub fn change(&self, registration: Option<&Value>) -> Result<Change> {
        let toml = self.client == "codex";
        let data = self
            .raw
            .as_deref()
            .unwrap_or(if toml { b"" } else { b"{}" });
        let raw = data.strip_prefix(BOM).unwrap_or(data);
        let original = std::str::from_utf8(raw).map_err(|_| INVALID)?;
        let eol = if original.contains("\r\n") {
            "\r\n"
        } else {
            "\n"
        };
        let changed = if toml {
            let replace = registration
                .map(block)
                .transpose()?
                .unwrap_or_default()
                .replace('\n', eol);
            if let Some(old) = self.registration() {
                let old = block(old)?.replace('\n', eol);
                let target = old.trim_end();
                let indices = original
                    .match_indices(target)
                    .filter(|(i, _)| {
                        (*i == 0 || original[..*i].ends_with('\n'))
                            && (original.len() == *i + target.len()
                                || original[*i + target.len()..].starts_with(eol))
                    })
                    .collect::<Vec<_>>();
                if indices.len() != 1 {
                    return Err("Review customized Codex block.".into());
                }
                let start = indices[0].0;
                format!(
                    "{}{}{}",
                    &original[..start],
                    replace.trim_end(),
                    &original[start + target.len()..]
                )
            } else {
                let separator = if original.is_empty() || original.ends_with('\n') {
                    ""
                } else {
                    eol
                };
                format!("{original}{separator}{replace}")
            }
        } else {
            edit_json(original, registration, eol)?
        };
        let mut expected = document(raw, toml)?;
        let section = key(&self.client);
        if let Some(reg) = registration {
            expected[section][GATE] = reg.clone()
        } else {
            expected[section]
                .as_object_mut()
                .ok_or(INVALID)?
                .shift_remove(GATE);
        }
        let mut actual = document(changed.as_bytes(), toml)?;
        if toml && actual.get(section).is_none() && expected[section] == json!({}) {
            actual[section] = json!({});
        }
        if actual != expected {
            return Err("Unexpected change outside the gateway registration.".into());
        }
        let mut after = if data.starts_with(BOM) {
            BOM.to_vec()
        } else {
            vec![]
        };
        after.extend_from_slice(changed.as_bytes());
        Ok(Change {
            path: self.path.clone(),
            before: self.raw.clone(),
            after,
        })
    }
}

fn edit_json(source: &str, registration: Option<&Value>, eol: &str) -> Result<String> {
    // Borrow raw JSON ranges to avoid rounding numbers or reformatting unrelated settings.
    type Members<'a> = HashMap<String, &'a RawValue>;
    let top: Members = serde_json::from_str(source).map_err(|_| INVALID)?;
    let root = top.get("mcpServers");
    let raw = root.map_or(source, |r| r.get());
    let map: Members = serde_json::from_str(raw).map_err(|_| INVALID)?;
    let start = raw.as_ptr() as usize - source.as_ptr() as usize;
    let render = |reg: &Value| {
        serde_json::to_string_pretty(reg)
            .unwrap()
            .replace('\n', &format!("{eol}    "))
    };
    if root.is_some()
        && let Some(old) = map.get(GATE)
    {
        let from = old.get().as_ptr() as usize - source.as_ptr() as usize;
        let end = from + old.get().len();
        if let Some(reg) = registration {
            return Ok(format!(
                "{}{}{}",
                &source[..from],
                render(reg),
                &source[end..]
            ));
        }
        let previous = map
            .values()
            .filter_map(|v| {
                let e = v.get().as_ptr() as usize - source.as_ptr() as usize + v.get().len();
                (e < from).then_some(e)
            })
            .max();
        let (cut_left, cut_right) = if let Some(prev) = previous {
            (prev, end)
        } else if map.len() == 1 {
            (start + 1, end)
        } else {
            (start + 1, end + source[end..].find(',').ok_or(INVALID)? + 1)
        };
        return Ok(format!("{}{}", &source[..cut_left], &source[cut_right..]));
    }
    let rendered = render(registration.ok_or(INVALID)?);
    let addition = if root.is_some() {
        format!("    \"mcp-panel\": {rendered}")
    } else {
        format!("  \"mcpServers\": {{{eol}    \"mcp-panel\": {rendered}{eol}  }}")
    };
    let end = start + raw.rfind('}').ok_or(INVALID)?;
    let indent = if root.is_some() { "  " } else { "" };
    let comma = if map.is_empty() { "" } else { "," };
    Ok(format!(
        "{}{comma}{eol}{addition}{eol}{indent}{}",
        source[..end].trim_end(),
        &source[end..]
    ))
}

pub fn connect(p: &Paths, client: &str, on: bool, index: bool) -> Result<()> {
    let native = Native::read(p, client)?;
    let mut changes = vec![];
    if on {
        if native.registration().is_some() {
            return Err("Gateway name already in use. Review the registered path.".into());
        }
        let file = p.profile(client);
        if file.exists() {
            if profile(&file)?
                .keys()
                .any(|k| native.entries.contains_key(k))
            {
                return Err("Duplicate server names.".into());
            }
        } else {
            changes.push(Change {
                path: file,
                before: None,
                after: br#"{"mcpServers":{}}"#.to_vec(),
            });
        }
        changes.push(native.change(Some(&entry(p, client, index)?))?);
    } else {
        if !native.registration().is_some_and(|r| managed(p, client, r)) {
            return Err("Gateway registration changed.".into());
        }
        changes.push(native.change(None)?);
    }
    files::commit(&changes)
}

pub fn exposure(p: &Paths, selection: &Value) -> Result<usize> {
    if !selection.is_object() {
        return Err(INVALID.into());
    }
    let mut changes = vec![];
    for (client, value) in vars(selection) {
        if !indexed(client) {
            return Err(INVALID.into());
        }
        let native = Native::read(p, client)?;
        let old = native
            .registration()
            .filter(|r| managed(p, client, r))
            .ok_or("Unknown gateway registration.")?;
        let reg = with_exposure(client, old, value.as_bool().ok_or(INVALID)?)?;
        if reg != *old {
            changes.push(native.change(Some(&reg))?);
        }
    }
    files::commit(&changes)?;
    Ok(changes.len())
}

pub fn other(p: &Paths) -> Value {
    let roaming = std::env::var_os("APPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| p.home.join("AppData/Roaming"));
    let paths = [
        ("Cursor", p.home.join(".cursor/mcp.json")),
        ("Windsurf", p.home.join(".codeium/windsurf/mcp_config.json")),
        ("VS Code", roaming.join("Code/User/mcp.json")),
        (
            "VS Code Insiders",
            roaming.join("Code - Insiders/User/mcp.json"),
        ),
        (
            "Claude Desktop",
            roaming.join("Claude/claude_desktop_config.json"),
        ),
        ("Gemini CLI", p.home.join(".gemini/settings.json")),
    ];
    let detected = paths
        .iter()
        .filter(|(_, file)| file.is_file())
        .map(|(s, _)| *s)
        .collect::<Vec<_>>();
    let targets = std::iter::once("Generic MCP")
        .chain(detected.iter().copied())
        .chain(["VS Code format"])
        .collect::<Vec<_>>();
    let sources = CLIENTS
        .iter()
        .filter(|c| p.profile(c).is_file())
        .collect::<Vec<_>>();
    json!({"detected":detected,"targets":targets,"sources":sources})
}
pub fn other_snippet(p: &Paths, source: &str, target: &str) -> Result<String> {
    if !p.profile(source).is_file() || !p.gateway().is_file() {
        return Err("Select an existing profile.".into());
    }
    let mut reg = json!({"command":p.gateway(),"args":["--profile",p.profile(source)]});
    let key = if target.starts_with("VS Code") {
        reg["type"] = "stdio".into();
        "servers"
    } else {
        "mcpServers"
    };
    Ok(serde_json::to_string_pretty(&json!({(key):{(GATE):reg}})).unwrap())
}
