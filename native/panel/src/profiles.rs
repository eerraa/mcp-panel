use crate::{
    agents::{self, Native},
    error::{ApiError, Result, client, flag, selection},
    files::{self, Change},
};
use panel_core::{
    config::{self, CLIENTS, HTTP, OPTIONS, POLICIES, STDIO, Servers, defaults, text, vars},
    json::{hash, legacy, parse},
    oauth::{self, AUTH},
    paths::Paths,
    store::{Store, catalog_config},
    usage,
};
use serde_json::{Value, json};
use std::{collections::BTreeMap, fs, path::PathBuf};
use tokio_util::sync::CancellationToken;

pub struct Profile {
    pub client: &'static str,
    path: PathBuf,
    raw: Vec<u8>,
    native: Servers,
    pub entries: Servers,
}
impl Profile {
    fn read(p: &Paths, id: &'static str, connected: bool) -> Result<Option<Self>> {
        let path = p.profile(id);
        let native = Native::read(p, id)?;
        if connected
            && !native
                .registration()
                .is_some_and(|r| agents::managed(p, id, r))
        {
            return Ok(None);
        }
        let Some(raw) = files::read(&path)? else {
            return Ok(None);
        };
        let entries = config::validate(parse(&raw)?)?;
        Ok(Some(Self {
            client: id,
            path,
            raw,
            native: native.entries,
            entries,
        }))
    }
    fn has(&self, name: &str) -> bool {
        self.entries.contains_key(name) && !self.native.contains_key(name)
    }
}

fn profiles(
    p: &Paths,
    clients: Option<&[&'static str]>,
    name: Option<&str>,
) -> Result<Vec<Profile>> {
    let mut list = vec![];
    for &c in clients.unwrap_or(&CLIENTS) {
        let available = Profile::read(p, c, true)?.filter(|f| name.is_none_or(|n| f.has(n)));
        if let Some(profile) = available {
            list.push(profile);
        } else if clients.is_some() {
            return Err(ApiError::field(
                "clients",
                "Check the selected agents and registrations.",
            ));
        }
    }
    if list.is_empty() {
        return Err(ApiError::field(
            "clients",
            "Connect the selected agents first.",
        ));
    }
    Ok(list)
}
pub fn commit(list: Vec<Profile>) -> Result<()> {
    let mut changes = vec![];
    let mut retired = vec![];
    for f in list {
        let old = config::validate(parse(&f.raw)?)?;
        if old == f.entries {
            continue;
        }
        for (name, cfg) in old {
            if f.entries
                .get(&name)
                .is_none_or(|new| catalog_config(new) != catalog_config(&cfg))
            {
                retired.push(Store::new(&f.path, &name, &cfg));
            }
        }
        let doc = json!({"mcpServers":f.entries});
        config::validate(doc.clone())?;
        changes.push(Change {
            path: f.path,
            before: Some(f.raw),
            after: doc.to_string().into_bytes(),
        });
    }
    files::commit(&changes)?;
    for store in retired {
        store.remove();
    }
    Ok(())
}

fn options(cfg: &Value, original: Option<&Value>) -> Result<Value> {
    let mut out = original.cloned().unwrap_or(json!({}));
    let defaults = defaults();
    for &k in OPTIONS.iter().chain(POLICIES) {
        if let Some(value) = cfg.get(k) {
            if k == "enabled_tools" && value.is_null() {
                out.as_object_mut().unwrap().shift_remove(k);
            } else if *value != defaults[k] || out.get(k).is_some() {
                out[k] = value.clone();
            }
        }
    }
    Ok(out)
}
fn check(cfg: &Value) -> Result<()> {
    config::check(cfg)
        .map_err(|field| ApiError::field(field, "Check the selected field and connection type."))
}
pub fn configuration(kind: &str, cfg: &Value) -> Result<Value> {
    if !cfg.is_object() {
        return Err(ApiError::field(
            "config",
            "Expected a configuration object.",
        ));
    }
    let fields = match kind {
        "stdio" => STDIO,
        "http" => HTTP,
        "json" => &["connection_file"][..],
        _ => return Err(ApiError::field("kind", "Select a connection type.")),
    };
    let defaults = defaults();
    let mut out = options(cfg, None)?;
    for (k, v) in vars(cfg) {
        if defaults.get(k).is_none() {
            return Err(ApiError::field("config", "Unknown configuration property."));
        }
        if !fields.contains(&k.as_str())
            && !OPTIONS.contains(&k.as_str())
            && !POLICIES.contains(&k.as_str())
            && v != &defaults[k]
        {
            return Err(ApiError::field(
                if k == "url" { "url" } else { fields[0] },
                "Some items don't match the connection type.",
            ));
        }
    }
    for &k in fields {
        if k == fields[0] || cfg.get(k).is_some_and(|v| v != &defaults[k]) {
            out[k] = cfg[k].clone();
        }
    }
    check(&out)?;
    if out["command"] == oauth::ADAPTER || out["env"].get(AUTH).is_some() {
        return Err(ApiError::field("command", "Use the managed OAuth form."));
    }
    Ok(out)
}
pub fn add(p: &Paths, items: &Servers, clients: &[&'static str]) -> Result<()> {
    let mut list = profiles(p, Some(clients), None)?;
    for profile in &mut list {
        for (name, cfg) in items {
            if profile.entries.contains_key(name) || profile.native.contains_key(name) {
                return Err(ApiError::field("name", "That name is already registered."));
            }
            profile.entries.insert(name.clone(), cfg.clone());
        }
    }
    commit(list)
}
pub fn revision(cfg: &Value) -> String {
    hash(legacy(cfg))
}

// The file check in commit covers the write itself. These tokens also cover
// time spent editing a form, without conflicting on unrelated server changes.
fn check_revisions(body: &Value, list: &[Profile], name: &str) -> Result<()> {
    let Some(expected) = body.get("revisions") else {
        return Ok(());
    };
    let mut current = json!({});
    for f in list.iter().filter(|f| f.has(name)) {
        current[f.client] = revision(&f.entries[name]).into();
    }
    if *expected != current {
        return Err(ApiError::new(
            409,
            "The configuration changed. Reload it before saving.",
        ));
    }
    Ok(())
}

pub fn edit(p: &Paths, name: &str, body: &Value, new: bool) -> Result<Value> {
    let clients = selection(&body["clients"], false)?;
    let refresh = flag(body, "refresh", Some(false))?;
    let preserve = flag(body, "preserveEnabled", Some(false))?;
    let cfg = &body["config"];
    if !cfg.is_object() {
        return Err(ApiError::field(
            "config",
            "Expected a configuration object.",
        ));
    }
    let mode = body.get("mode").map(text).unwrap_or("replace");
    if !matches!(mode, "replace" | "patch_options") {
        return Err(ApiError::field("mode", "Invalid edit mode."));
    }
    let mut result = json!({"name":name,"refreshResults":null});
    if new {
        let value = configuration(text(&body["kind"]), cfg)?;
        if refresh && !config::enabled(&value) {
            result["refreshClients"] = json!([]);
        }
        add(p, &Servers::from_iter([(name.into(), value)]), &clients)?;
    } else {
        let mut list = profiles(p, Some(&clients), Some(name))?;
        check_revisions(body, &list, name)?;
        for profile in &mut list {
            let old = &profile.entries[name];
            let mut next = if mode == "patch_options" || old["env"].get(AUTH).is_some() {
                options(cfg, Some(old))?
            } else {
                configuration(text(&body["kind"]), cfg)?
            };
            if preserve {
                if let Some(enabled) = old.get("enabled") {
                    next["enabled"] = enabled.clone();
                } else {
                    next.as_object_mut().unwrap().shift_remove("enabled");
                }
            }
            check(&next)?;
            if display_config(&next) != display_config(old) {
                profile.entries.insert(name.into(), next);
            }
        }
        if refresh {
            result["refreshClients"] = list
                .iter()
                .filter(|profile| config::enabled(&profile.entries[name]))
                .map(|profile| Value::from(profile.client))
                .collect();
        }
        commit(list)?;
        result["updated"] = json!(clients);
    }
    Ok(result)
}
pub fn display_config(cfg: &Value) -> Value {
    let mut v = defaults();
    for (k, val) in vars(cfg) {
        v[k] = val.clone();
    }
    v
}

pub fn toggle(p: &Paths, name: &str, body: &Value) -> Result<Value> {
    let clients = body
        .get("clients")
        .map(|v| selection(v, false))
        .transpose()?;
    let mut list = profiles(p, clients.as_deref(), Some(name))?;
    check_revisions(body, &list, name)?;
    let enabled = flag(body, "enabled", None)?;
    for f in &mut list {
        f.entries.get_mut(name).unwrap()["enabled"] = enabled.into();
    }
    let result = json!({"updated":list.iter().map(|f|f.client).collect::<Vec<_>>()});
    commit(list)?;
    Ok(result)
}
pub fn remove(
    p: &Paths,
    name: &str,
    query: &BTreeMap<String, String>,
    body: &Value,
) -> Result<Value> {
    if vars(body).any(|(k, _)| !matches!(k.as_str(), "clients" | "revisions"))
        || query.keys().any(|k| k != "client")
        || query.contains_key("client") && body.get("clients").is_some()
    {
        return Err(ApiError::field(
            "clients",
            "Choose a single way to specify clients.",
        ));
    }
    let clients = if let Some(id) = query.get("client") {
        Some(vec![client(id)?])
    } else {
        body.get("clients")
            .map(|v| selection(v, false))
            .transpose()?
    };
    let mut list = profiles(p, clients.as_deref(), Some(name))?;
    check_revisions(body, &list, name)?;
    for f in &mut list {
        f.entries.shift_remove(name);
    }
    let result = json!({"removed":list.iter().map(|f|f.client).collect::<Vec<_>>()});
    commit(list)?;
    Ok(result)
}
pub fn assign(p: &Paths, name: &str, body: &Value) -> Result<Value> {
    let clients = selection(&body["clients"], true)?;
    let source = client(text(&body["source"]))?;
    let mut list = profiles(p, None, None)?;
    check_revisions(body, &list, name)?;
    if let Some(initial) = body.get("expected") {
        let expected = selection(initial, true)?;
        let current = list
            .iter()
            .filter(|f| f.has(name))
            .map(|f| f.client)
            .collect::<Vec<_>>();
        if current.len() != expected.len() || current.iter().any(|c| !expected.contains(c)) {
            return Err(ApiError::field(
                "clients",
                "A registration changed. Refresh the panel.",
            ));
        }
    }
    let get = |c: &str| {
        list.iter()
            .find(|f| f.client == c && !f.native.contains_key(name))
    };
    let cfg = get(source)
        .and_then(|f| f.entries.get(name))
        .ok_or("Invalid assignment source.")?
        .clone();
    if clients.iter().any(|c| get(c).is_none()) {
        return Err("Check direct registrations and connected clients.".into());
    }
    for f in &mut list {
        if f.native.contains_key(name) {
            continue;
        }
        if clients.contains(&f.client) {
            f.entries.entry(name).or_insert_with(|| cfg.clone());
        } else {
            f.entries.shift_remove(name);
        }
    }
    commit(list)?;
    Ok(json!({}))
}
pub fn refresh_selection(p: &Paths, name: &str, body: &Value) -> Result<Vec<&'static str>> {
    let clients = body
        .get("clients")
        .map(|v| selection(v, true))
        .transpose()?
        .unwrap_or_default();
    let list = profiles(
        p,
        (!clients.is_empty()).then_some(clients.as_slice()),
        Some(name),
    )?;
    Ok(list
        .into_iter()
        .filter(|f| config::enabled(&f.entries[name]))
        .map(|f| f.client)
        .collect())
}

pub async fn refresh(
    p: &Paths,
    name: &str,
    clients: &[&'static str],
    stop: &CancellationToken,
) -> Value {
    let mut jobs = tokio::task::JoinSet::new();
    for &c in clients {
        let profile = p.profile(c);
        let name = name.to_owned();
        let cancel = stop.child_token();
        jobs.spawn(async move {
            let outcome = panel_gateway::refresh(&profile, &name, &cancel).await;
            let row = match outcome {
                Ok(tools) => json!({"ok":true,"toolCount":tools.len(),"tools":tools,"error":null}),
                Err(error) => json!({"ok":false,"toolCount":0,"tools":[],"error":error}),
            };
            (c, row)
        });
    }
    let mut results = json!({});
    while let Some(job) = jobs.join_next().await {
        if let Ok((client, row)) = job {
            results[client] = row;
        }
    }
    results
}
pub fn add_oauth(p: &Paths, name: &str, body: &Value) -> Result<Value> {
    if !oauth::valid_scope(name) {
        return Err(ApiError::field(
            "name",
            "Use a lowercase OAuth name up to 64 characters.",
        ));
    }
    let clients = selection(&body["clients"], false)?;
    let mode = body.get("transport").map(text).unwrap_or("http-only");
    if !matches!(mode, "http-only" | "sse-only") {
        return Err(ApiError::field("transport", "Invalid OAuth transport."));
    }
    oauth::runtime(&p.root)?;
    let cfg = oauth::registration(text(&body["url"]), name, mode)
        .map_err(|e| ApiError::field("url", e))?;
    // A scope is shared deliberately. Do not silently bind the same folder to a second service.
    for c in CLIENTS {
        if p.profile(c).is_file()
            && config::profile(&p.profile(c))?
                .iter()
                .any(|(k, v)| k == name || oauth::scope(v) == Some(name))
        {
            return Err(ApiError::field(
                "name",
                "An existing OAuth registration must be assigned to the new agent.",
            ));
        }
    }
    add(p, &Servers::from_iter([(name.into(), cfg)]), &clients)?;
    Ok(json!({"name":name}))
}
fn shared(p: &Paths, name: &str, c: &'static str) -> Result<(String, Vec<Profile>)> {
    let cfg = profiles(p, Some(&[c]), Some(name))?
        .remove(0)
        .entries
        .shift_remove(name)
        .unwrap();
    let scope = oauth::scope(&cfg)
        .ok_or("Unmanaged login directory.")?
        .to_owned();
    let expected = oauth::registration(text(&cfg["args"][1]), &scope, text(&cfg["args"][3]))?;
    let mut group = vec![];
    for id in CLIENTS {
        if !p.profile(id).is_file() {
            continue;
        }
        let Some(f) = Profile::read(p, id, false)? else {
            continue;
        };
        let mut matched = false;
        for (k, v) in &f.entries {
            if v["env"][AUTH] != expected["env"][AUTH] {
                continue;
            }
            if k != name
                || ["command", "env", "args"]
                    .iter()
                    .any(|key| v[key] != expected[key])
            {
                return Err("Conflicting shared login.".into());
            }
            matched = true;
        }
        if matched {
            group.push(f);
        }
    }
    if !group.iter().any(|f| f.client == c) {
        return Err("Shared login changed.".into());
    }
    Ok((scope, group))
}
fn login_saved(p: &Paths, scope: &str) -> bool {
    fs::read_dir(p.data().join("auth").join(scope).join("mcp-remote-v1"))
        .into_iter()
        .flatten()
        .flatten()
        .any(|file| {
            file.file_name().to_string_lossy().ends_with("_tokens.json") && file.path().is_file()
        })
}
pub fn history(p: &Paths, name: &str, c: &'static str) -> Result<Value> {
    let f = profiles(p, Some(&[c]), Some(name))?.remove(0);
    let cfg = &f.entries[name];
    let items = Store::new(&f.path, name, cfg)
        .history()
        .into_iter()
        .map(|item| {
            let time = chrono::DateTime::from_timestamp(item[0].as_i64().unwrap_or_default(), 0)
                .map(|v| {
                    v.with_timezone(&chrono::Local)
                        .format("%m/%d  %H:%M:%S")
                        .to_string()
                });
            let label = match text(&item[1]) {
                "indexed" => "Refresh list",
                "offline" => "Connection failed",
                "success" => "Call succeeded",
                "error" => "Tool errors",
                "declined" => "Approval denied",
                "uncertain" => "Result needs checking",
                _ => "Other",
            };
            json!({"timestamp":item[0],"timeLabel":time,"kind":item[1],"label":label})
        })
        .collect::<Vec<_>>();
    let login = if cfg["env"].get(AUTH).is_some() {
        let (scope, group) = shared(p, name, c)?;
        json!({"sharedClients":group.iter().map(|f|f.client).collect::<Vec<_>>(),"loginSaved":login_saved(p,&scope)})
    } else {
        Value::Null
    };
    Ok(json!({"client":c,"events":items,"oauth":login}))
}
pub async fn update_login(
    p: &Paths,
    name: &str,
    body: &Value,
    cancel: &CancellationToken,
    writes: &tokio::sync::Mutex<()>,
) -> Result<Value> {
    let c = client(text(&body["client"]))?;
    let (_, mut group) = shared(p, name, c)?;
    let mut staged = None;
    match text(&body["action"]) {
        "disable_all" => {
            for f in &mut group {
                f.entries.get_mut(name).unwrap()["enabled"] = false.into()
            }
        }
        "reconnect" => {
            let new = format!("login-{}", uuid::Uuid::new_v4().simple());
            let cfg = &group[0].entries[name];
            let adapter = oauth::registration(text(&cfg["args"][1]), &new, text(&cfg["args"][3]))?;
            let auth = p.data().join("auth");
            if panel_core::paths::linked(&auth) || panel_core::paths::linked(&p.data()) {
                return Err("Review the OAuth data directory.".into());
            }
            // Own only this new directory. Drop it on cancellation or failed
            // sign-in without changing a previous login used by other agents.
            staged = Some(
                tempfile::Builder::new()
                    .prefix(&new)
                    .rand_bytes(0)
                    .tempdir_in(auth)
                    .map_err(|_| "Cannot create a private login directory.")?,
            );
            let mut session = panel_gateway::transport::Session::new(adapter.clone());
            let catalog = session.catalog(cancel).await;
            session.close().await;
            catalog?;
            if !login_saved(p, &new) {
                return Err("Login not saved.".into());
            }
            for f in &mut group {
                f.entries.get_mut(name).unwrap()["env"] = adapter["env"].clone();
            }
        }
        _ => return Err(ApiError::field("action", "Invalid OAuth action.")),
    }
    // Do not hold the edit lock during a browser sign-in. Re-read the full
    // group before commit so a new assignment cannot split a shared login.
    let _guard = writes.lock().await;
    let (_, current) = shared(p, name, c)?;
    if cancel.is_cancelled()
        || !current
            .iter()
            .map(|f| (f.client, &f.raw))
            .eq(group.iter().map(|f| (f.client, &f.raw)))
    {
        return Err("Shared login changed. Review the selected agents.".into());
    }
    commit(group)?;
    if let Some(dir) = staged {
        let _ = dir.keep();
    }
    Ok(json!({}))
}

pub fn choices(p: &Paths, id: &str, days: u64) -> Result<Vec<Value>> {
    let path = p.profile(id);
    if !path.is_file() {
        return Ok(vec![]);
    }
    if Native::read(p, id)?
        .registration()
        .is_some_and(|r| agents::managed(p, id, r) && agents::is_indexed(id, r))
    {
        return Ok(vec![]);
    }
    usage::recommendations(&path, &config::profile(&path)?, days)
        .map_err(|_| "Usage unavailable.".into())
}
pub fn apply(p: &Paths, body: &Value) -> Result<Value> {
    let id = client(text(&body["client"]))?;
    let days = body
        .get("days")
        .map_or(Some(30), Value::as_u64)
        .filter(|d| matches!(d, 7 | 30))
        .ok_or("Invalid period.")?;
    let name = text(&body["server"]);
    let tool = text(&body["tool"]);
    let mut profiles = profiles(p, Some(&[id]), Some(name))?;
    let row = choices(p, id, days)?
        .into_iter()
        .find(|r| r["key"] == body["key"] && r["server"] == name && r["tool"] == tool)
        .filter(|r| r["pinned"] == true || r["status"] == "Suggested")
        .ok_or_else(|| ApiError::field("key", "Recommendation no longer available."))?;
    let cfg = profiles[0].entries.get_mut(name).unwrap();
    let mut pins = config::strings(&cfg["pinned_tools"])
        .filter(|t| *t != tool)
        .map(str::to_owned)
        .collect::<Vec<_>>();
    if row["pinned"] == false {
        pins.push(tool.into())
    }
    if pins.is_empty() {
        cfg.as_object_mut().unwrap().shift_remove("pinned_tools");
    } else {
        cfg["pinned_tools"] = pins.into();
    }
    commit(profiles)?;
    Ok(json!({"pinned":row["pinned"]==false}))
}
