//! Preview and commit share the same parser. Only named environment references
//! are accepted, and preview never starts a service or expands a secret.
use crate::{
    agents,
    error::{ApiError, Result, flag, selection, valid_name},
    profiles,
};
use panel_core::{
    config::{self, Servers, strings, text, vars},
    oauth,
    paths::Paths,
};
use serde_json::{Value, json};
use std::{collections::BTreeSet, path::Path};

fn reference(v: &str) -> Option<&str> {
    let inner = v.strip_suffix('}')?;
    let name = inner
        .strip_prefix("${env:")
        .or_else(|| inner.strip_prefix("{env:"))
        .or_else(|| inner.strip_prefix("${"))?;
    if name.is_empty()
        || name.starts_with(|c: char| c.is_ascii_digit())
        || !name.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_')
    {
        return None;
    }
    Some(name)
}
fn normalize(value: &Value) -> Option<Value> {
    let mut cfg = value.as_object()?.clone();
    if cfg.contains_key("connection_file")
        || ["read_tools", "pinned_tools"]
            .iter()
            .any(|k| cfg.get(*k).is_some_and(|v| v != &json!([])))
    {
        return None;
    }
    if cfg.get("disabled").is_some_and(Value::is_boolean) {
        cfg.shift_remove("disabled");
    }
    let kind = cfg.shift_remove("type");
    if cfg.contains_key("command") {
        if kind.is_some_and(|k| !matches!(text(&k), "local" | "stdio")) {
            return None;
        }
        if let Some(cmd) = cfg["command"].as_array() {
            if cmd.is_empty() || cfg.contains_key("args") {
                return None;
            }
            let (exe, args) = (cmd[0].clone(), cmd[1..].to_vec());
            cfg.insert("command".into(), exe);
            cfg.insert("args".into(), args.into());
        }
        if cfg["command"] == oauth::ADAPTER {
            return None;
        }
        for k in ["environment", "env"] {
            if let Some(map) = cfg.shift_remove(k) {
                for (key, value) in map.as_object()? {
                    let name = reference(value.as_str()?)?;
                    if key == name {
                        cfg.entry("env_vars")
                            .or_insert(json!([]))
                            .as_array_mut()?
                            .push(key.as_str().into());
                    } else if cfg
                        .entry("env_from")
                        .or_insert(json!({}))
                        .as_object_mut()?
                        .insert(key.clone(), name.into())
                        .is_some()
                    {
                        return None;
                    }
                }
            }
        }
        if cfg
            .get("env_vars")
            .into_iter()
            .flat_map(strings)
            .chain(
                cfg.get("env_from")
                    .into_iter()
                    .flat_map(vars)
                    .map(|(k, _)| k.as_str()),
            )
            .any(|name| name.eq_ignore_ascii_case(oauth::AUTH))
        {
            return None;
        }
    } else {
        if kind.is_some_and(|k| {
            !matches!(
                text(&k),
                "http" | "streamable-http" | "streamable_http" | "remote"
            )
        }) {
            return None;
        }
        let mut urls = ["url", "httpUrl", "serverUrl"]
            .into_iter()
            .filter_map(|k| cfg.shift_remove(k));
        let url = urls.next()?;
        if urls.next().is_some() || text(&url).contains('?') {
            return None;
        }
        cfg.insert("url".into(), url);
        for k in ["http_headers", "headers"] {
            if let Some(map) = cfg.shift_remove(k) {
                for (header, v) in map.as_object()? {
                    let raw = v.as_str()?;
                    if header.eq_ignore_ascii_case("authorization")
                        && raw.to_ascii_lowercase().starts_with("bearer ")
                    {
                        if cfg
                            .insert("bearer_token_env_var".into(), reference(&raw[7..])?.into())
                            .is_some()
                        {
                            return None;
                        }
                    } else if cfg
                        .entry("env_http_headers")
                        .or_insert(json!({}))
                        .as_object_mut()?
                        .insert(header.clone(), reference(raw)?.into())
                        .is_some()
                    {
                        return None;
                    }
                }
            }
        }
    }
    let mut cfg = Value::Object(cfg);
    if ["command", "cwd", "url"]
        .iter()
        .map(|k| text(&cfg[k]))
        .chain(strings(&cfg["args"]))
        .any(|v| v.contains("${") || v.contains("{env:"))
    {
        return None;
    }
    config::check(&cfg).ok()?;
    cfg["enabled"] = false.into();
    Some(cfg)
}

pub fn preview(body: &Value) -> Result<Value> {
    let doc = if let Some(path) = body.get("filePath") {
        let value = text(path);
        if !config::local_path(value) {
            return Err(ApiError::field(
                "filePath",
                "Choose an absolute local path.",
            ));
        }
        let bytes = config::read_limited(Path::new(value), 8 * 1024 * 1024)?;
        agents::document(&bytes, value.to_lowercase().ends_with(".toml"))?
    } else {
        let raw = text(&body["text"]).trim();
        let toml = match body.get("format").map(text).unwrap_or("auto") {
            "auto" => !raw.starts_with('{'),
            "toml" => true,
            "json" => false,
            _ => return Err(ApiError::field("format", "Unsupported format.")),
        };
        agents::document(raw.as_bytes(), toml)?
    };
    let entries = if doc["name"].is_string()
        && ["command", "url", "httpUrl", "serverUrl"]
            .iter()
            .any(|k| doc.get(k).is_some())
    {
        let mut value = doc.as_object().unwrap().clone();
        let name = value.shift_remove("name").unwrap();
        Servers::from_iter([(text(&name).to_owned(), Value::Object(value))])
    } else {
        let roots = ["mcpServers", "servers", "mcp_servers", "mcp"]
            .into_iter()
            .filter_map(|k| doc.get(k))
            .collect::<Vec<_>>();
        if roots.len() != 1 || !roots[0].is_object() {
            return Err("Expected a single server map.".into());
        }
        roots[0].as_object().unwrap().clone()
    };
    let mut candidates = vec![];
    for (name, v) in &entries {
        if valid_name(name).is_err() {
            continue;
        }
        if let Some(cfg) = normalize(v) {
            let mut refs = strings(&cfg["env_vars"]).collect::<BTreeSet<_>>();
            for k in ["env_from", "env_http_headers"] {
                refs.extend(vars(&cfg[k]).map(|(_, v)| text(v)));
            }
            if let Some(v) = cfg["bearer_token_env_var"].as_str() {
                refs.insert(v);
            }
            let kind = if cfg["command"].is_string() {
                "stdio"
            } else {
                "http"
            };
            let dest = crate::state::destination(&cfg);
            candidates.push(
                json!({"name":name,"kind":kind,"dest":dest,"requiredEnvVars":refs,"config":cfg}),
            );
        }
    }
    Ok(json!({"skipped":entries.len()-candidates.len(),"candidates":candidates}))
}
pub fn commit(p: &Paths, body: &Value) -> Result<Value> {
    let clients = selection(&body["clients"], false)?;
    let enable = flag(body, "enable", Some(false))?;
    flag(body, "refresh", Some(false))?;
    let mut configs = Servers::new();
    for item in body["items"]
        .as_array()
        .filter(|v| !v.is_empty())
        .ok_or("Select servers to import.")?
    {
        let name = valid_name(text(&item["name"]))?;
        let mut cfg = normalize(&item["config"]).ok_or_else(|| {
            ApiError::field(
                "config",
                "Unsupported import. Use environment references for credentials.",
            )
        })?;
        cfg["enabled"] = enable.into();
        if configs.insert(name.into(), cfg).is_some() {
            return Err(ApiError::field("name", "Duplicate server name."));
        }
    }
    profiles::add(p, &configs, &clients)?;
    Ok(json!({"added":configs.keys().collect::<Vec<_>>(),"refreshResults":null}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn preserve_references_never_import_live_credentials() {
        let cfg = normalize(&json!({"command":"test","env":{"TOKEN":"{env:KEY}"}})).unwrap();
        assert_eq!(cfg["env_from"]["TOKEN"], "KEY");
        assert!(normalize(&json!({"command":"test","env":{"TOKEN":"literal"}})).is_none());
        assert!(
            normalize(&json!({"command":"test","env_from":{"MCP_REMOTE_CONFIG_DIR":"DIR"}}))
                .is_none()
        );
        assert!(
            normalize(
                &json!({"url":"https://example.org","headers":{"Authorization":"Bearer plain"}})
            )
            .is_none()
        );
    }
}
