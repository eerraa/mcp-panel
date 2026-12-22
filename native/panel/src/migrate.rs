//! Explicit, non-destructive upgrade. Old data stays readable by the fallback
//! build. Copy only managed profiles, live catalogs and referenced login stores.
use crate::{
    agents::{self, Native},
    files,
};
use panel_core::{
    Result,
    config::{self, CLIENTS, Servers, text},
    discovery::{eligible, identity},
    json::{hash, legacy, parse},
    oauth::{self, AUTH},
    paths::{Paths, linked, save},
    store::{Store, legacy_cache},
    usage,
};
use serde_json::{Value, json};
use std::{
    collections::BTreeSet,
    fs, io,
    path::{Path, PathBuf},
};

const CONFLICT: &str = "Existing portable data found. Import requires a clean destination.";
const UNMANAGED: &str = "Review the existing gateway registration before migrating.";
const AUTH_ERROR: &str = "Review the existing OAuth adapter path before migrating.";
const RECORD: &str = "migration.json";
const MODIFIED: &str = "Registration or profile changed since migration. Review the changes first.";

fn adapt_login(cfg: &mut Value, legacy: &Path) -> Result<Option<String>> {
    let Some(old) = cfg["env"].get(AUTH) else {
        return Ok(None);
    };
    let data = Path::new(text(old));
    let scope = data
        .file_name()
        .and_then(|s| s.to_str())
        .ok_or(AUTH_ERROR)?;
    let node = Path::new(text(&cfg["command"]));
    if data.parent() != Some(legacy.join("auth").as_path())
        || !node.ends_with("oauth/node.exe")
        || !node.is_absolute()
        || Path::new(text(&cfg["args"][0])) != node.with_file_name(oauth::PROXY)
    {
        return Err(AUTH_ERROR.into());
    }
    let adapter = oauth::registration(text(&cfg["args"][1]), scope, text(&cfg["args"][3]))?;
    if cfg["args"].as_array().ok_or(AUTH_ERROR)?[1..] != adapter["args"].as_array().unwrap()[1..] {
        return Err(AUTH_ERROR.into());
    }
    let name = scope.to_string();
    cfg["command"] = adapter["command"].clone();
    cfg["args"] = adapter["args"].clone();
    cfg["env"][AUTH] = adapter["env"][AUTH].clone();
    Ok(Some(name))
}

fn copy_checked(source: &Path, target: &Path) -> Result<()> {
    let err = "Cannot copy settings. Check file permissions and links.";
    if linked(source) {
        return Err(err.into());
    }
    if source.is_file() {
        // New files inherit the private destination ACL; never print login contents.
        let mut input = fs::File::open(source).map_err(|_| err)?;
        let mut output = fs::File::create_new(target).map_err(|_| err)?;
        io::copy(&mut input, &mut output).map_err(|_| err)?;
        output.sync_all().map_err(|_| err)?;
    } else {
        return Err(err.into());
    }
    Ok(())
}

// The pinned adapter can recreate discovery state. In-progress locks, device
// codes, verifier files and diagnostic logs do not belong to a new installation.
fn login_files(scope: &Path) -> Result<Vec<PathBuf>> {
    let folder = scope.join("mcp-remote-v1");
    if linked(scope) || linked(&folder) {
        return Err(AUTH_ERROR.into());
    }
    if !folder.try_exists().map_err(|_| AUTH_ERROR)? {
        return Ok(vec![]);
    }
    let mut files = vec![];
    for entry in fs::read_dir(folder).map_err(|_| AUTH_ERROR)? {
        let item = entry.map_err(|_| AUTH_ERROR)?;
        let name = item.file_name();
        let name = name.to_string_lossy();
        if name.ends_with("_client_info.json") || name.ends_with("_tokens.json") {
            let file = item.path();
            if linked(&file) || !file.is_file() {
                return Err(AUTH_ERROR.into());
            }
            files.push(file);
        }
    }
    Ok(files)
}

fn portable_registration(p: &Paths, client: &str, original: &Value) -> Value {
    let mut next = original.clone();
    next["command"] = json!(p.gateway());
    next["args"][1] = json!(p.profile(client));
    next
}

struct Source {
    path: PathBuf,
    raw: Vec<u8>,
    client: String,
    old: Servers,
    new: Servers,
}
impl Source {
    fn import(&self, p: &Paths) -> Result<usize> {
        let path = p.profile(&self.client);
        save(&path, &json!({"mcpServers":self.new}))?;
        if config::profile(&path)? != self.new {
            return Err("Migrated profile validation failed.".into());
        }
        let mut copied = 0;
        let mut keys = vec![];
        for (name, cfg) in &self.old {
            let previous = Store::new(&self.path, name, cfg);
            let next = Store::new(&path, name, &self.new[name]);
            if let Some(cat) = previous.read(cfg) {
                let key = legacy_cache(&self.path, name, cfg);
                let stem = key.file_stem().unwrap().to_string_lossy();
                for item in cat.tools.values().filter(|t| eligible(name, cfg, t)) {
                    keys.push((
                        identity(&stem, name, item),
                        identity(&next.fingerprint, name, item),
                    ));
                }
                next.put(&cat)?;
                copied += 1;
            }
            let history = previous.history();
            if !history.is_empty() {
                next.put_history(&history)?;
            }
        }
        usage::migrate(&self.path, &path, &keys)?;
        Ok(copied)
    }
}

fn empty_destination(path: &Path) -> Result<bool> {
    if linked(path) {
        return Err(CONFLICT.into());
    }
    if !path.exists() {
        return Ok(false);
    }
    for item in fs::read_dir(path).map_err(|_| CONFLICT)? {
        let f = item.map_err(|_| CONFLICT)?.path();
        if linked(&f)
            || !matches!(
                f.file_name().and_then(|s| s.to_str()),
                Some("auth" | "profiles" | "cache" | "usage")
            )
            || fs::read_dir(f).map_err(|_| CONFLICT)?.next().is_some()
        {
            return Err(CONFLICT.into());
        }
    }
    Ok(true)
}

pub fn migrate(p: &Paths, dry: bool) -> Result<Value> {
    if !p.gateway().is_file() {
        return Err("Missing native gateway.".into());
    }
    let old = p.legacy();
    let profiles = old.join("profiles");
    if !profiles.is_dir() || linked(&profiles) || linked(&old) || linked(&old.join("auth")) {
        return Err("Check source profile directory and links.".into());
    }
    empty_destination(&p.data())?;
    let mut sources = vec![];
    let mut scopes = BTreeSet::new();
    let mut changes = vec![];
    let mut journal = json!({"format":1, "registrations":{}});
    for client in CLIENTS {
        let path = profiles.join(format!("{client}.json"));
        let Some(raw) = files::read(&path)? else {
            continue;
        };
        let entries = config::validate(parse(&raw)?)?;
        let mut new = entries.clone();
        for cfg in new.values_mut() {
            if let Some(scope) = adapt_login(cfg, &old)? {
                scopes.insert(scope);
            }
            config::check(cfg).map_err(|_| "Invalid profile after conversion.")?;
        }
        let native = Native::read(p, client)?;
        if let Some(reg) = native.registration() {
            if agents::registered_profile(client, reg) != Some(&path)
                || !Path::new(text(&reg["command"])).is_absolute()
            {
                return Err(UNMANAGED.into());
            }
            let next = portable_registration(p, client, reg);
            changes.push(native.change(Some(&next))?);
            // Never copy arbitrary agent options or environment values into the journal.
            journal["registrations"][client] = json!({
                "command":reg["command"], "profile":reg["args"][1],
                "registrationHash":hash(legacy(reg)),
                "sourceHash":hash(&raw),
                "profileHash":hash(json!({"mcpServers":new}).to_string())
            });
        }
        sources.push(Source {
            path,
            raw,
            client: client.into(),
            old: entries,
            new,
        });
    }
    if sources.is_empty() {
        return Err("No legacy profiles found.".into());
    }
    if !scopes.is_empty() {
        oauth::runtime(&p.root)?;
    }
    let logins = scopes
        .iter()
        .map(|scope| login_files(&old.join("auth").join(scope)).map(|files| (scope, files)))
        .collect::<Result<Vec<_>>>()?;
    let mut report = json!({"dryRun":dry,"profiles":sources.len(),"registrations":changes.len(),"loginScopes":scopes.len()});
    if dry {
        return Ok(report);
    }
    let err = "Could not stage portable data. The legacy installation is intact.";
    let tmp = tempfile::Builder::new()
        .prefix(".mcp-panel-import-")
        .tempdir_in(&p.root)
        .map_err(|_| err)?;
    let stage = Paths {
        root: tmp.path().into(),
        home: p.home.clone(),
    };
    stage.prepare()?;
    let mut count = 0;
    for s in &sources {
        count += s.import(&stage)?;
    }
    for (scope, files) in &logins {
        if !files.is_empty() {
            let dest = stage.data().join("auth").join(scope).join("mcp-remote-v1");
            fs::create_dir_all(&dest).map_err(|_| AUTH_ERROR)?;
            for src in files {
                copy_checked(src, &dest.join(src.file_name().ok_or(AUTH_ERROR)?))?;
            }
        }
    }
    for file in ["local-ports.json", "language.txt"] {
        let src = old.join(file);
        if src.exists() {
            copy_checked(&src, &stage.data().join(file))?;
        }
    }
    save(&stage.data().join(RECORD), &journal)?;
    for s in &sources {
        if files::read(&s.path)?.as_ref() != Some(&s.raw) {
            return Err("Original profile changed during migration.".into());
        }
    }
    let empty = empty_destination(&p.data())?;
    let saved = tmp.path().join("empty");
    if empty {
        fs::rename(p.data(), &saved).map_err(|_| err)?;
    }
    if fs::rename(stage.data(), p.data()).is_err() {
        if empty {
            fs::rename(&saved, p.data()).map_err(|_| err)?;
        }
        return Err(err.into());
    }
    // The journal travels with the installed data even across an abrupt exit
    // between swaps on different volumes.
    files::commit(&changes).map_err(|e| format!(
        "{e} Portable data was staged. Inspect --resume-migration --dry-run or --restore-registrations --dry-run."
    ))?;
    report["catalogs"] = count.into();
    Ok(report)
}

pub enum Direction {
    Resume,
    Restore,
}

pub fn recover(p: &Paths, dry: bool, direction: Direction) -> Result<Value> {
    let resume = matches!(direction, Direction::Resume);
    if linked(&p.data()) || linked(&p.data().join("profiles")) || (resume && !p.gateway().is_file())
    {
        return Err("Check the installation and data folder.".into());
    }
    let journal = files::read(&p.data().join(RECORD))?.ok_or("No migration journal found.")?;
    let entries = parse(&journal)?;
    let records = entries["registrations"]
        .as_object()
        .filter(|v| entries["format"] == 1 && v.keys().all(|id| CLIENTS.contains(&id.as_str())))
        .ok_or("Invalid migration journal.")?;
    let mut changes = vec![];
    for client in CLIENTS {
        let Some(record) = records.get(client) else {
            continue;
        };
        let native = Native::read(p, client)?;
        let current = native.registration().ok_or(MODIFIED)?;
        agents::registered_profile(client, current).ok_or(MODIFIED)?;
        let source = p.legacy().join("profiles").join(format!("{client}.json"));
        let mut original = current.clone();
        original["command"] = record["command"].clone();
        original["args"][1] = record["profile"].clone();
        let portable = portable_registration(p, client, &original);
        if agents::registered_profile(client, &original) != Some(&source)
            || record["registrationHash"] != hash(legacy(&original))
            || !Path::new(text(&original["command"])).is_absolute()
            || (*current != original && *current != portable)
        {
            return Err(MODIFIED.into());
        }
        let next = if resume { &portable } else { &original };
        if current == next {
            continue;
        }
        if resume {
            for (path, field) in [(source, "sourceHash"), (p.profile(client), "profileHash")] {
                let bytes = files::read(&path)?.ok_or(MODIFIED)?;
                if record[field] != hash(bytes) {
                    return Err(MODIFIED.into());
                }
            }
        } else {
            config::profile(&source)?;
        }
        changes.push(native.change(Some(next))?);
    }
    if !dry {
        files::commit(&changes)?;
    }
    let field = if resume { "resumed" } else { "restored" };
    Ok(json!({"dryRun":dry,(field):changes.len()}))
}

pub fn relink(p: &Paths, dry: bool) -> Result<Value> {
    if !p.gateway().is_file() {
        return Err("Missing gateway.".into());
    }
    let mut changes = vec![];
    for client in CLIENTS {
        let native = Native::read(p, client)?;
        let Some(reg) = native.registration() else {
            continue;
        };
        if agents::managed(p, client, reg) {
            continue;
        }
        let old_exe = Path::new(text(&reg["command"]));
        let root = old_exe
            .parent()
            .filter(|_| old_exe.is_absolute())
            .ok_or(UNMANAGED)?;
        let previous = root
            .join("data")
            .join("profiles")
            .join(format!("{client}.json"));
        if agents::registered_profile(client, reg) != Some(&previous) {
            return Err(UNMANAGED.into());
        }
        config::profile(&p.profile(client))?;
        let mut next = reg.clone();
        next["command"] = json!(p.gateway());
        next["args"][1] = json!(p.profile(client));
        changes.push(native.change(Some(&next))?);
    }
    if !dry {
        files::commit(&changes)?;
    }
    Ok(json!({"dryRun":dry,"relinked":changes.len()}))
}
