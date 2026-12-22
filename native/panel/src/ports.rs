//! Listener status comes only from local OS tables. Resolving the address
//! of a dynamic service never reads its token into the API response.
use crate::{
    error::{ApiError, Result},
    windows,
};
use panel_core::{
    config::{self, local_snapshot, text},
    paths::{self, Paths},
};
use serde_json::{Value, json};
use std::collections::{BTreeMap, HashSet};
use url::Url;

// Merge only registrations with the same server, host and port source.
type ListenerKey = (String, String, String);
type ListenerGroup = (Option<u16>, Vec<String>);

#[derive(Default)]
pub struct Ports {
    settings: Value,
    invalid: bool,
    servers: Vec<String>,
    groups: BTreeMap<ListenerKey, ListenerGroup>,
}
fn port(v: &Value) -> Option<u16> {
    v.as_u64()
        .and_then(|n| n.try_into().ok())
        .filter(|n| *n != 0)
}
fn valid(v: &Value) -> bool {
    port(v).is_some() || config::json_path(text(v))
}
fn settings(p: &Paths) -> Option<Value> {
    let path = p.data().join("local-ports.json");
    if !path.exists() {
        return Some(json!({}));
    }
    paths::load(&path).filter(|v| v.as_object().is_some_and(|map| map.values().all(valid)))
}
pub fn update(p: &Paths, name: &str, v: &str) -> Result<()> {
    let mut map = settings(p).ok_or("Invalid port settings.")?;
    let value = v.trim();
    if value.is_empty() {
        map.as_object_mut().unwrap().shift_remove(name);
    } else {
        let next = value
            .parse::<u16>()
            .map(Value::from)
            .unwrap_or_else(|_| Value::from(value));
        if !valid(&next) {
            return Err(ApiError::field(
                "value",
                "Choose a valid port or absolute JSON path.",
            ));
        }
        map[name] = next;
    }
    paths::save(&p.data().join("local-ports.json"), &map)?;
    Ok(())
}
impl Ports {
    pub fn new(p: &Paths) -> Self {
        let config = settings(p);
        Self {
            invalid: config.is_none(),
            settings: config.unwrap_or(json!({})),
            ..Default::default()
        }
    }
    pub fn add(&mut self, name: &str, client: &str, cfg: &Value) {
        let off = cfg["enabled"] == false || cfg["disabled"] == true;
        let (host, source, port) = if cfg.get("command").is_some() {
            if !self.servers.iter().any(|s| s == name) {
                self.servers.push(name.into());
            }
            let v = &self.settings[name];
            if v.is_null() || off {
                return;
            }
            let port = port(v).or_else(|| {
                let raw = config::read_limited(std::path::Path::new(text(v)), 65536).ok()?;
                port(&panel_core::json::parse(&raw).ok()?["port"])
            });
            ("localhost".to_string(), v.to_string(), port)
        } else if off {
            return;
        } else if let Some(spec) = cfg.get("connection_file") {
            let mut key = spec.clone();
            if let Some(v) = key.as_object_mut() {
                v.shift_remove("token");
                v.shift_remove("header");
            }
            key.sort_all_objects();
            let port = local_snapshot(spec, true)
                .and_then(|s| Url::parse(&s.url).ok()?.port_or_known_default());
            ("localhost".to_string(), key.to_string(), port)
        } else {
            let Some(raw) = ["url", "httpUrl", "serverUrl"]
                .iter()
                .find_map(|k| cfg[*k].as_str())
            else {
                return;
            };
            let Ok(url) = Url::parse(raw) else { return };
            let Some(host) = url
                .host_str()
                .filter(|s| matches!(*s, "localhost" | "127.0.0.1" | "[::1]"))
            else {
                return;
            };
            let port = url.port_or_known_default();
            (
                host.trim_matches(['[', ']']).to_owned(),
                format!("{port:?}"),
                port,
            )
        };
        self.groups
            .entry((name.into(), host, source))
            .or_insert_with(|| (port, vec![]))
            .1
            .push(client.into());
    }
    pub fn report(&self, ko: bool) -> Value {
        let ports = self
            .groups
            .values()
            .filter_map(|(p, _)| *p)
            .collect::<HashSet<_>>();
        let listeners = windows::listeners(&ports);
        let mut items = vec![];
        let mut counts = [0; 3];
        for ((name, host, _), (port, clients)) in &self.groups {
            let addr = if host.contains(':') {
                format!("[{host}]")
            } else {
                host.clone()
            };
            let address = format!("{}:{}", addr, port.map_or("?".into(), |n| n.to_string()));
            let state = if let (Some(port), Some(found)) = (port, &listeners) {
                if found.iter().any(|(s, n)| {
                    n == port
                        && match host.as_str() {
                            "localhost" => {
                                matches!(s.as_str(), "127.0.0.1" | "0.0.0.0" | "::1" | "::")
                            }
                            "::1" => matches!(s.as_str(), "::1" | "::"),
                            _ => s == host || s == "0.0.0.0",
                        }
                }) {
                    0
                } else {
                    1
                }
            } else {
                2
            };
            counts[state] += 1;
            items.push(json!({"name":name,"host":host,"port":port,"address":address,"state":(["open","closed","unknown"][state]),"clients":clients}));
        }
        let mut mappings = json!({});
        for (k, v) in config::vars(&self.settings) {
            mappings[k] = v
                .as_str()
                .map(str::to_owned)
                .unwrap_or_else(|| v.to_string())
                .into();
        }
        let labels = if ko {
            ["열림", "닫힘", "미확인"]
        } else {
            ["Open", "Closed", "Unknown"]
        };
        let summary = if items.is_empty() {
            String::new()
        } else {
            let details = counts
                .iter()
                .enumerate()
                .filter(|(_, n)| **n > 0)
                .map(|(i, n)| format!("{} {n}", labels[i]))
                .collect::<Vec<_>>();
            format!(
                "{} {}   {}   ›",
                items.len(),
                if ko { "로컬 포트" } else { "local ports" },
                details.join(" · ")
            )
        };
        json!({"error":self.invalid,"checking":false,"summary":summary,"items":items,"stdioServers":self.servers,"stdioMappings":mappings})
    }
}
