//! A single replaceable catalog per server. A changed endpoint or policy
//! invalidates the contents without allocating more filenames.
use crate::{
    Result,
    config::{Servers, permitted},
    json::{hash, legacy},
    paths::{ensure_directory, linked, load},
};
use serde_json::{Value, json};
use std::{
    fs::{self, File, TryLockError},
    io::{self, Write},
    path::{Path, PathBuf},
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

/// A cache directory belongs to one profile, but can have many gateway
/// processes. Serialize its short write operations with a kernel lock. On
/// abrupt process exit the OS releases the lock. The next write can reuse the
/// single reserved staging name without scanning or pruning any other files.
struct CacheWriter {
    _lock: File,
    staging: PathBuf,
}

impl CacheWriter {
    fn acquire(dir: &Path) -> io::Result<Self> {
        let name = dir.join(".mcp-panel-cache.lock");
        let staging = dir.join(".mcp-panel-cache.pending");
        if linked(&name) || linked(&staging) {
            return Err(io::Error::other("Invalid cache path"));
        }
        let lock = File::options()
            .create(true)
            .truncate(false)
            .read(true)
            .write(true)
            .open(name)?;
        let start = Instant::now();
        loop {
            match lock.try_lock() {
                Ok(()) => break,
                Err(TryLockError::WouldBlock) if start.elapsed() < Duration::from_millis(200) => {
                    std::thread::sleep(Duration::from_millis(3));
                }
                Err(e) => return Err(e.into()),
            }
        }
        Ok(Self {
            _lock: lock,
            staging,
        })
    }

    fn replace(&self, path: &Path, value: &Value) -> Result<()> {
        let err = "Cannot save the local tool cache.";
        if linked(path) || linked(&self.staging) {
            return Err(err.into());
        }
        // Never truncate an existing file, which could have other hard links.
        if let Err(e) = fs::remove_file(&self.staging)
            && e.kind() != io::ErrorKind::NotFound
        {
            return Err(err.into());
        }
        let data = serde_json::to_vec(value).map_err(|_| err)?;
        let mut file = File::create_new(&self.staging).map_err(|_| err)?;
        file.write_all(&data)
            .and_then(|_| file.sync_all())
            .map_err(|_| err)?;
        drop(file);
        fs::rename(&self.staging, path).map_err(|_| err.into())
    }
}

pub fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
}

pub fn portable_data(profile: &Path) -> Option<&Path> {
    let parent = profile.parent()?;
    let data = parent.parent()?;
    (parent.ends_with("profiles") && data.ends_with("data")).then_some(data)
}

pub fn profile_key(path: &Path) -> String {
    let name = if portable_data(path).is_some() {
        path.file_name().unwrap_or_default().to_string_lossy()
    } else {
        path.to_string_lossy()
    };
    hash(if cfg!(windows) {
        name.to_lowercase()
    } else {
        name.into_owned()
    })
}
pub fn cache_dir(profile: &Path) -> PathBuf {
    let base = portable_data(profile)
        .map(|p| p.join("cache"))
        .unwrap_or_else(|| profile.with_file_name(".panel-cache"));
    base.join(profile_key(profile))
}
pub fn database(profile: &Path) -> PathBuf {
    let base = portable_data(profile)
        .map(|p| p.join("usage"))
        .unwrap_or_else(|| profile.with_file_name(".panel-cache"));
    base.join(format!("{}.sqlite3", profile_key(profile)))
}

pub fn catalog_config(config: &Value) -> Value {
    let mut v = config.clone();
    if let Some(o) = v.as_object_mut() {
        for k in ["read_tools", "pinned_tools"] {
            o.shift_remove(k);
        }
        v.sort_all_objects();
    }
    v
}
pub fn legacy_cache(profile: &Path, server: &str, cfg: &Value) -> PathBuf {
    let key = hash(legacy(&json!([profile, server, catalog_config(cfg)])));
    profile
        .with_file_name(".panel-cache")
        .join(format!("{key}.json"))
}

#[derive(Clone)]
pub struct Catalog {
    pub tools: Servers,
    pub timestamp: u64,
}
impl Catalog {
    pub fn stale(&self) -> bool {
        now().saturating_sub(self.timestamp) > 7 * 86400
    }
}

#[derive(Clone)]
pub struct Store {
    path: PathBuf,
    pub fingerprint: String,
    legacy: Option<PathBuf>,
}
impl Store {
    pub fn new(profile: &Path, name: &str, cfg: &Value) -> Self {
        let path = cache_dir(profile).join(format!("{}.json", hash(name)));
        let fingerprint = hash(json!([name, catalog_config(cfg)]).to_string());
        let legacy = portable_data(profile)
            .is_none()
            .then(|| legacy_cache(profile, name, cfg));
        Self {
            path,
            fingerprint,
            legacy,
        }
    }
    fn writer(&self) -> Result<CacheWriter> {
        let dir = self.path.parent().unwrap();
        let base = dir.parent().unwrap();
        ensure_directory(base)
            .and_then(|_| ensure_directory(dir))
            .and_then(|_| CacheWriter::acquire(dir))
            .map_err(|_| "Cache directory unavailable.".to_string())
    }
    fn filter(tools: &Value, cfg: &Value) -> Option<Servers> {
        let map = tools.as_object()?;
        if !map.iter().all(|(k, v)| v["name"] == *k && v.is_object()) {
            return None;
        }
        Some(
            map.iter()
                .filter(|(k, _)| permitted(cfg, k))
                .map(|(k, v)| (k.clone(), v.clone()))
                .collect(),
        )
    }
    pub fn read(&self, cfg: &Value) -> Option<Catalog> {
        if self.path.exists() {
            let doc = load(&self.path)?;
            if doc["fingerprint"] != self.fingerprint {
                return None;
            }
            return Some(Catalog {
                tools: Self::filter(&doc["tools"], cfg)?,
                timestamp: doc["timestamp"].as_u64()?,
            });
        }
        let path = self.legacy.as_ref()?;
        let tools = Self::filter(&load(path)?, cfg)?;
        let timestamp = path
            .metadata()
            .ok()?
            .modified()
            .ok()?
            .duration_since(UNIX_EPOCH)
            .ok()?
            .as_secs();
        Some(Catalog { tools, timestamp })
    }
    pub fn put(&self, cat: &Catalog) -> Result<()> {
        self.write_catalog(&self.writer()?, cat)
    }
    fn write_catalog(&self, writer: &CacheWriter, cat: &Catalog) -> Result<()> {
        writer.replace(
            &self.path,
            &json!({"fingerprint":self.fingerprint,"timestamp":cat.timestamp,"tools":cat.tools}),
        )
    }
    pub fn history(&self) -> Vec<Value> {
        let doc = load(&self.path.with_extension("history"));
        let values = match doc {
            Some(v) if v["fingerprint"] == self.fingerprint => v["items"].clone(),
            None => self
                .legacy
                .as_ref()
                .and_then(|p| load(&p.with_extension("history")))
                .unwrap_or_default(),
            _ => Value::Null,
        };
        values
            .as_array()
            .into_iter()
            .flatten()
            .filter(|e| e[0].is_u64() && e[1].is_string())
            .take(12)
            .cloned()
            .collect()
    }
    pub fn put_history(&self, items: &[Value]) -> Result<()> {
        self.write_history(&self.writer()?, items)
    }
    fn write_history(&self, writer: &CacheWriter, items: &[Value]) -> Result<()> {
        writer.replace(
            &self.path.with_extension("history"),
            &json!({"fingerprint":self.fingerprint,"items":items}),
        )
    }
    /// Check the profile after acquiring the same lock used for retirement.
    /// A late RPC must not replace the history or catalog of its successor.
    pub fn update(
        &self,
        state: &str,
        catalog: Option<&Catalog>,
        current: impl FnOnce() -> bool,
    ) -> Result<()> {
        let writer = self.writer()?;
        if !current() {
            return Err("Profile changed. Refresh the panel.".into());
        }
        if let Some(cat) = catalog {
            self.write_catalog(&writer, cat)?;
        }
        let mut h = self.history();
        h.insert(0, json!([now(), state]));
        h.truncate(12);
        self.write_history(&writer, &h)
    }
    pub fn remove(&self) {
        if !self.path.parent().unwrap().is_dir() {
            return;
        }
        let Ok(_writer) = self.writer() else { return };
        for p in [&self.path, &self.path.with_extension("history")] {
            if !linked(p) && load(p).is_some_and(|v| v["fingerprint"] == self.fingerprint) {
                let _ = fs::remove_file(p);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn interrupted_cache_write_reuses_one_slot_and_preserves_last_good_value() {
        let root = tempfile::tempdir().unwrap();
        let profile = root.path().join("profile.json");
        let store = Store::new(&profile, "demo", &json!({}));
        let dir = cache_dir(&profile);
        let pending = dir.join(".mcp-panel-cache.pending");
        store.update("indexed", None, || true).unwrap();
        let other = dir.join("unrelated.tmp");
        fs::write(&other, b"keep").unwrap();
        for _ in 0..4 {
            fs::write(&pending, b"partial").unwrap();
            assert!(!store.history().is_empty());
            store.update("success", None, || true).unwrap();
            assert!(!pending.exists());
        }
        assert_eq!(store.history().len(), 5);
        assert_eq!(fs::read(&other).unwrap(), b"keep");
        assert_eq!(fs::read_dir(dir).unwrap().count(), 3);
    }

    #[test]
    fn concurrent_writers_do_not_drop_recent_history() {
        let root = tempfile::tempdir().unwrap();
        let profile = root.path().join("profile.json");
        let store = Store::new(&profile, "demo", &json!({}));
        std::thread::scope(|s| {
            for _ in 0..6 {
                s.spawn(|| store.update("success", None, || true).unwrap());
            }
        });
        assert_eq!(store.history().len(), 6);
    }

    #[test]
    fn stale_updates_cannot_republish_or_replace_a_new_catalog() {
        let root = tempfile::tempdir().unwrap();
        let profile = root.path().join("profile.json");
        let old = Store::new(&profile, "demo", &json!({"command":"old"}));
        let cfg = json!({"command":"new"});
        let new = Store::new(&profile, "demo", &cfg);
        let catalog = Catalog {
            tools: Servers::new(),
            timestamp: 100,
        };
        new.update("indexed", Some(&catalog), || true).unwrap();
        assert!(old.update("offline", None, || false).is_err());
        assert!(old.update("indexed", Some(&catalog), || false).is_err());
        old.remove();
        assert_eq!(new.read(&cfg).unwrap().timestamp, 100);
        assert_eq!(new.history()[0][1], "indexed");
        new.remove();
        assert!(old.update("success", None, || false).is_err());
        assert!(!new.path.exists());
        assert!(!new.path.with_extension("history").exists());
    }
}
