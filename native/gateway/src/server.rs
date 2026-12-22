use crate::{
    approval,
    transport::{CHANGED, Session, check},
    views::Pages,
};
use panel_core::{
    Result,
    config::{self, Servers, contains, permitted},
    discovery::{self, Index},
    store::{Catalog, Store, now},
    usage::{self, Event, Key},
};
use serde_json::{Value, json};
use std::{
    collections::HashSet,
    path::{Path, PathBuf},
    sync::{
        Mutex, RwLock,
        atomic::{AtomicBool, Ordering},
    },
    time::Instant,
};
use tokio_util::sync::CancellationToken;
use uuid::Uuid;

pub fn message(s: impl Into<String>, error: bool) -> Value {
    json!({"content":[{"type":"text","text":s.into()}],"isError":error})
}
pub fn output(v: &Value) -> Value {
    message(v.to_string(), false)
}
struct Live {
    session: Session,
    tools: Option<Servers>,
}
impl Live {
    async fn close(&mut self) {
        self.tools = None;
        self.session.close().await
    }
}

/// One immutable upstream identity. Replacing a configuration also replaces
/// its connection, continuation scope, and live definition checks.
pub struct Server {
    pub name: String,
    pub cfg: Value,
    pub id: Uuid,
    pub store: Store,
    profile: PathBuf,
    live: tokio::sync::Mutex<Live>,
    retired: AtomicBool,
    unsaved: RwLock<Option<Catalog>>,
}
pub struct Call<'a> {
    pub root: &'a Path,
    pub cancel: &'a CancellationToken,
    pub recent: &'a HashSet<Key>,
    pub pages: &'a Mutex<Pages>,
}
impl Server {
    pub fn new(path: &Path, name: &str, cfg: &Value) -> Self {
        Self {
            name: name.to_owned(),
            cfg: cfg.clone(),
            id: Uuid::new_v4(),
            store: Store::new(path, name, cfg),
            profile: path.to_owned(),
            live: tokio::sync::Mutex::new(Live {
                session: Session::new(cfg.clone()),
                tools: None,
            }),
            retired: AtomicBool::new(false),
            unsaved: RwLock::new(None),
        }
    }
    pub fn cached(&self) -> Option<Catalog> {
        self.unsaved
            .read()
            .unwrap()
            .clone()
            .or_else(|| self.store.read(&self.cfg))
    }
    fn current(&self) -> bool {
        !self.retired.load(Ordering::Acquire)
            && config::profile(&self.profile).is_ok_and(|s| s.get(&self.name) == Some(&self.cfg))
    }
    fn record(&self, state: &str) {
        let _ = self.store.update(state, None, || self.current());
    }
    /// Reject further opens through old registry snapshots, even if the user
    /// re-enables the same configuration. Idle, unopened servers need no task.
    pub fn retire(&self) -> bool {
        self.retired.store(true, Ordering::Release);
        match self.live.try_lock() {
            Ok(live) => live.session.is_open(),
            Err(_) => true,
        }
    }
    pub async fn close(&self) {
        self.live.lock().await.close().await
    }
    async fn refresh_live(&self, live: &mut Live, cancel: &CancellationToken) -> Result<Catalog> {
        check(cancel)?;
        if !self.current() {
            return Err("Profile changed. Refresh the panel.".into());
        }
        match live.session.catalog(cancel).await {
            Ok(tools) => {
                let cat = Catalog {
                    tools,
                    timestamp: now(),
                };
                let saved = self
                    .store
                    .update("indexed", Some(&cat), || self.current())
                    .is_ok();
                if !saved && !self.current() {
                    live.close().await;
                    return Err("Profile changed. Refresh the panel.".into());
                }
                live.tools = Some(cat.tools.clone());
                *self.unsaved.write().unwrap() = (!saved).then(|| cat.clone());
                Ok(cat)
            }
            Err(e) => {
                self.record("offline");
                live.close().await;
                Err(e)
            }
        }
    }
    pub async fn refresh(&self, cancel: &CancellationToken) -> Result<Catalog> {
        let mut live = self.live.lock().await;
        self.refresh_live(&mut live, cancel).await
    }
    fn allowed(&self, name: &str) -> Result<()> {
        if permitted(&self.cfg, name) {
            Ok(())
        } else {
            Err("Tool is not allowed in this profile.".into())
        }
    }
    fn lookup(&self, tools: &Servers, name: &str) -> Result<Value> {
        tools.get(name).cloned().ok_or_else(|| {
            let mut index = Index::new();
            index.insert(self.name.clone(), (String::new(), tools.clone()));
            let q = name.chars().take(128).collect::<String>().to_lowercase();
            let hits = discovery::ranked(&index, &q)
                .into_iter()
                .take(2)
                .map(|(_, n)| discovery::hint(&self.name, &tools[&n], &n))
                .collect::<Vec<_>>();
            if hits.is_empty() {
                "Unknown tool. No call sent. Search this server again.".into()
            } else {
                format!("Unknown tool. No call sent. Candidates: {}", json!(hits))
            }
        })
    }
    pub async fn describe(&self, name: &str, cancel: &CancellationToken) -> Result<Value> {
        self.allowed(name)?;
        if let Some(v) = self.cached().and_then(|c| c.tools.get(name).cloned()) {
            return Ok(v);
        }
        self.lookup(&self.refresh(cancel).await?.tools, name)
    }
    pub async fn definition(&self, name: &str, cancel: &CancellationToken) -> Result<Value> {
        self.allowed(name)?;
        let mut live = self.live.lock().await;
        self.live_item(&mut live, name, cancel).await
    }
    async fn live_item(
        &self,
        live: &mut Live,
        name: &str,
        cancel: &CancellationToken,
    ) -> Result<Value> {
        check(cancel)?;
        if self.retired.load(Ordering::Acquire) {
            return Err("Profile changed. Refresh the panel.".into());
        }
        match live.session.connect(cancel).await {
            Ok(true) => live.tools = None,
            Err(e) => {
                self.record("offline");
                live.close().await;
                return Err(e);
            }
            _ => (),
        }
        if !live.tools.as_ref().is_some_and(|t| t.contains_key(name)) {
            self.refresh_live(live, cancel).await?;
        }
        self.lookup(live.tools.as_ref().unwrap(), name)
    }
    pub fn cursor(&self, name: &str, args: &Value, call: &Call<'_>) -> Result<Value> {
        self.allowed(name)?;
        let value = call.pages.lock().unwrap().read(self.id, name, args)?;
        let result = output(&value);
        usage::record(
            &self.profile,
            &self.name,
            Event::View {
                original: 0,
                delivered: result.to_string().len(),
            },
        );
        Ok(result)
    }
    pub async fn execute(
        &self,
        name: &str,
        args: &Value,
        expected: Option<&Value>,
        view: Option<&Value>,
        reviewed: bool,
        call: &Call<'_>,
    ) -> Result<Value> {
        self.allowed(name)?;
        check(call.cancel)?;
        if !args.is_object() {
            return Err("Expected an argument object.".into());
        }
        if !self.current() {
            return Err("Profile changed. No tool call sent.".into());
        }
        let mut live = self.live.lock().await;
        let item = self.live_item(&mut live, name, call.cancel).await?;
        if expected.is_some_and(|v| *v != item) {
            return Err(
                "Tool definition changed. Reconnect MCP Panel before using this tool.".into(),
            );
        }
        if reviewed && !discovery::reviewed(&self.name, &item) {
            return Err("Tool definition changed. Review it before calling.".into());
        }
        if view.is_some()
            && !contains(&self.cfg["read_tools"], name)
            && !discovery::reviewed(&self.name, &item)
        {
            return Err("Result views require a reviewed read tool. No call sent.".into());
        }
        discovery::check_args(&item, args)?;
        let approvals = &self.cfg["confirm_tools"];
        if contains(approvals, name) || contains(approvals, "*") {
            let request = json!([
                self.profile
                    .file_stem()
                    .unwrap_or_default()
                    .to_string_lossy(),
                self.name,
                name,
                args
            ]);
            if !approval::ask(call.root, &request, call.cancel).await {
                self.record("declined");
                return Err("Local approval declined or timed out. Nothing was sent.".into());
            }
        }
        check(call.cancel)?;
        if !self.current() {
            return Err("Profile changed during setup. No tool call sent.".into());
        }
        let activity = discovery::eligible(&self.name, &self.cfg, &item).then(|| {
            let key = discovery::identity(&self.store.fingerprint, &self.name, &item);
            (
                key,
                expected.is_none() && call.recent.contains(&key),
                expected.is_some(),
            )
        });
        let start = Instant::now();
        let result = live
            .session
            .rpc(
                "tools/call",
                json!({"name":name,"arguments":args}),
                call.cancel,
            )
            .await
            .and_then(|v| {
                if v["content"].is_array() {
                    Ok(v)
                } else {
                    Err("Missing tool content.".into())
                }
            });
        if result.as_ref().is_err_and(|e| e == CHANGED) {
            live.close().await;
            return Err(format!("{CHANGED} No tool call sent."));
        }
        usage::record(
            &self.profile,
            &self.name,
            Event::Invocation {
                millis: start.elapsed().as_millis() as u64,
                response: result.as_ref().ok(),
                activity,
            },
        );
        match result {
            Ok(value) => {
                self.record(if value["isError"] == true {
                    "error"
                } else {
                    "success"
                });
                if let Some(options) = view
                    && self.current()
                {
                    let selected = call
                        .pages
                        .lock()
                        .unwrap()
                        .view(self.id, name, options, &value);
                    if let Some(rendered) = selected {
                        let short = output(&rendered);
                        usage::record(
                            &self.profile,
                            &self.name,
                            Event::View {
                                original: value.to_string().len(),
                                delivered: short.to_string().len(),
                            },
                        );
                        return Ok(short);
                    }
                }
                Ok(value)
            }
            Err(e) => {
                self.record("uncertain");
                live.close().await;
                Err(format!(
                    "{e} Execution outcome uncertain. Check state before retrying. MCP Panel did not replay this call."
                ))
            }
        }
    }
}

pub async fn refresh(
    profile: &Path,
    name: &str,
    cancel: &CancellationToken,
) -> Result<Vec<String>> {
    let cfg = config::profile(profile)?
        .shift_remove(name)
        .filter(config::enabled)
        .ok_or("Server disabled or unknown.")?;
    let server = Server::new(profile, name, &cfg);
    let result = server.refresh(cancel).await;
    server.close().await;
    let mut names = result?.tools.keys().cloned().collect::<Vec<_>>();
    names.sort_by_key(|v| v.to_lowercase());
    Ok(names)
}
