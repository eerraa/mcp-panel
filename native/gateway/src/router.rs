//! Stable public tool names for each stdio session, fresh policy on each call.
use crate::{
    server::{Call, Server, message, output},
    transport::{VERSIONS, check},
    views::{self, Pages},
};
use panel_core::{
    Result, VERSION,
    config::{self, contains, text, vars},
    discovery::{self, Index},
    usage::{self, Event, Key},
};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, HashSet},
    path::PathBuf,
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};
use tokio::task::JoinSet;
use tokio_util::sync::CancellationToken;

type Registry = BTreeMap<String, Arc<Server>>;

#[derive(Default)]
struct Upstreams {
    current: Registry,
    closing: JoinSet<()>,
}
impl Upstreams {
    fn retire(&mut self, server: Arc<Server>) {
        // The per-server lock lets an already dispatched call finish. Never
        // wait for its RPC, child exit or HTTP DELETE in the input loop.
        if server.retire() {
            self.closing.spawn(async move { server.close().await });
        }
    }
}

struct Route {
    server: String,
    item: Option<Value>,
    cfg: Value,
}
impl Route {
    fn declaration(&self, alias: &str, indexed: bool) -> Value {
        let Some(item) = &self.item else {
            return json!({"name":alias,"description":format!("Connect to {} to index its tools. Reconnect MCP Panel afterwards.",self.server),
            "inputSchema":{"type":"object","properties":{},"additionalProperties":false}});
        };
        if !indexed {
            return discovery::shortcut(&self.server, item);
        }
        let mut result = item.clone();
        result["name"] = alias.into();
        let label = text(&item["name"])
            .split(['_', '-'])
            .filter(|s| !s.is_empty())
            .collect::<Vec<_>>()
            .join(" ");
        result["title"] = format!("{} {label} {}", self.server, text(&item["title"]))
            .trim()
            .into();
        result
    }
}
pub struct Gateway {
    profile: PathBuf,
    root: PathBuf,
    client: String,
    indexed: bool,
    servers: Mutex<Upstreams>,
    routes: BTreeMap<String, Route>,
    recent: Mutex<(Instant, HashSet<Key>)>,
    pages: Mutex<Pages>,
}
impl Gateway {
    pub fn new(profile: PathBuf, root: PathBuf, client: String) -> Result<Self> {
        let indexed = config::indexed(&client);
        let mut g = Self {
            profile,
            root,
            client,
            indexed,
            servers: Mutex::default(),
            routes: BTreeMap::new(),
            recent: Mutex::new((Instant::now(), HashSet::new())),
            pages: Mutex::new(Pages::default()),
        };
        for (name, s) in g.reload()? {
            let cache = s.cached();
            let mut add = |alias: String, item: Option<Value>| -> Result<()> {
                let route = Route {
                    server: name.clone(),
                    item,
                    cfg: s.cfg.clone(),
                };
                if g.routes.insert(alias, route).is_some() {
                    return Err("Conflicting indexed tool names.".into());
                }
                Ok(())
            };
            if let Some(cat) = cache {
                for (key, item) in cat.tools {
                    if indexed {
                        add(discovery::alias(&name, Some(&key)), Some(item))?;
                    } else if contains(&s.cfg["pinned_tools"], &key)
                        && discovery::eligible(&name, &s.cfg, &item)
                    {
                        add(format!("{name}__{key}"), Some(item))?;
                    }
                }
            } else if indexed && !s.cfg["enabled_tools"].as_array().is_some_and(Vec::is_empty) {
                add(discovery::alias(&name, None), None)?;
            }
        }
        Ok(g)
    }
    fn reload(&self) -> Result<Registry> {
        let mut pool = self.servers.lock().unwrap();
        let configs = config::profile(&self.profile)?;
        while pool.closing.try_join_next().is_some() {}
        let mut current = std::mem::take(&mut pool.current);
        let mut next = Registry::new();
        for (name, cfg) in configs.into_iter().filter(|(_, cfg)| config::enabled(cfg)) {
            let server = if current.get(&name).is_some_and(|s| s.cfg == cfg) {
                current.remove(&name).unwrap()
            } else {
                Arc::new(Server::new(&self.profile, &name, &cfg))
            };
            next.insert(name, server);
        }
        for previous in current.into_values() {
            self.pages.lock().unwrap().invalidate(previous.id);
            pool.retire(previous);
        }
        pool.current = next.clone();
        Ok(next)
    }
    pub fn expire(&self) {
        self.pages.lock().unwrap().expire()
    }
    pub async fn close(&self) {
        let mut pool = std::mem::take(&mut *self.servers.lock().unwrap());
        for server in std::mem::take(&mut pool.current).into_values() {
            pool.retire(server);
        }
        while pool.closing.join_next().await.is_some() {}
    }
    pub fn lane(&self, params: &Value) -> String {
        self.routes
            .get(text(&params["name"]))
            .map(|r| r.server.clone())
            .unwrap_or_else(|| text(&params["arguments"]["server"]).to_owned())
    }
    fn list(&self) -> Result<Vec<Value>> {
        let servers = self.reload()?;
        let mut tools = if self.indexed || servers.is_empty() {
            vec![]
        } else {
            serde_json::from_str(include_str!("tools.json")).unwrap()
        };
        let catalogs: BTreeMap<_, _> = servers.iter().map(|(name, s)| (name, s.cached())).collect();
        for (alias, r) in &self.routes {
            let Some(s) = servers.get(&r.server) else {
                continue;
            };
            if s.cfg != r.cfg {
                continue;
            }
            if let Some(item) = &r.item
                && catalogs[&r.server]
                    .as_ref()
                    .and_then(|c| c.tools.get(text(&item["name"])))
                    != Some(item)
            {
                continue;
            }
            tools.push(r.declaration(alias, self.indexed));
        }
        Ok(tools)
    }
    pub fn immediate(&self, method: &str, params: &Value) -> Option<Result<Value>> {
        Some(match method {
            "initialize" => {
                let requested = text(&params["protocolVersion"]);
                let v = if VERSIONS.contains(&requested) {
                    requested
                } else {
                    VERSIONS[0]
                };
                let names = self
                    .servers
                    .lock()
                    .unwrap()
                    .current
                    .keys()
                    .cloned()
                    .collect::<Vec<_>>()
                    .join(", ");
                let instructions = if self.client == "codex" {
                    format!(
                        "Available integrations: {names}. Search for the exact integration name and action together with tool_search (limit 2 initially). Broaden only if needed. Call the matching tool directly."
                    )
                } else if self.indexed {
                    format!("Tools are named integration__action. Integrations: {names}")
                } else {
                    format!(
                        "Use call_tool for exact names. If unsure search_tools first. For needsDetail check describe_tool. Servers: {names}"
                    )
                };
                Ok(
                    json!({"protocolVersion":v,"capabilities":{"tools":{"listChanged":false}},"serverInfo":{"name":"mcp-panel","version":VERSION},"instructions":instructions}),
                )
            }
            "tools/list" => self.list().map(|tools| json!({"tools":tools})),
            "ping" => Ok(json!({})),
            "resources/list" => Ok(json!({"resources":[]})),
            "resources/templates/list" => Ok(json!({"resourceTemplates":[]})),
            "prompts/list" => Ok(json!({"prompts":[]})),
            _ => return None,
        })
    }
    /// Snapshot for the optional tokenizer. Search without a selected server
    /// is strictly offline and does not update the usage ledger.
    pub async fn measurement(&self, query: &str) -> Result<Value> {
        let servers = self.reload()?;
        let search = self
            .search(
                &json!({"query":query,"limit":1}),
                &servers,
                &CancellationToken::new(),
            )
            .await?;
        let mut catalogs = json!({});
        let mut pins = json!({});
        let mut description = Value::Null;
        for (name, server) in &servers {
            let Some(cat) = server.cached() else { continue };
            for (tool, item) in &cat.tools {
                if search["tools"][0]["server"] == *name && search["tools"][0]["name"] == *tool {
                    description = output(item);
                }
                if discovery::eligible(name, &server.cfg, item) {
                    let key = discovery::identity(&server.store.fingerprint, name, item);
                    pins[usage::key_hex(&key)] = discovery::shortcut(name, item);
                }
            }
            catalogs[name] = Value::Array(cat.tools.into_iter().map(|(_, v)| v).collect());
        }
        let ready = self
            .immediate("initialize", &json!({}))
            .ok_or("Cannot initialize.")??;
        Ok(json!({
            "catalogs":catalogs, "pins":pins, "instructions":ready["instructions"],
            "tools":{"tools":self.list()?}, "search":output(&search), "description":description,
            "profileKey":panel_core::store::profile_key(&self.profile)
        }))
    }
    pub async fn invoke(&self, params: &Value, cancel: &CancellationToken) -> Result<Value> {
        let method = params["name"].as_str().ok_or("Expected a tool name.")?;
        let empty = json!({});
        let args = params.get("arguments").unwrap_or(&empty);
        if !args.is_object() {
            return Err("Expected an argument object.".into());
        }
        let servers = self.reload()?;
        let recent = {
            let mut r = self.recent.lock().unwrap();
            let keys = std::mem::take(&mut r.1);
            if r.0.elapsed() < Duration::from_secs(120) {
                keys
            } else {
                HashSet::new()
            }
        };
        let call = Call {
            root: &self.root,
            cancel,
            recent: &recent,
            pages: &self.pages,
        };
        check(cancel)?;
        if let Some(route) = self.routes.get(method) {
            let s = servers
                .get(&route.server)
                .filter(|s| s.cfg == route.cfg)
                .ok_or("Profile changed. Reconnect MCP Panel.")?;
            if let Some(item) = &route.item {
                let name = text(&item["name"]);
                if s.cached().and_then(|c| c.tools.get(name).cloned()).as_ref() != Some(item) {
                    return Err("Catalog changed. Reconnect MCP Panel.".into());
                }
                return s.execute(name, args, Some(item), None, false, &call).await;
            }
            if vars(args).next().is_some() {
                return Err("Indexing takes no arguments.".into());
            }
            let count = s.refresh(cancel).await?.tools.len();
            return Ok(message(
                format!("Indexed {count} tools. Reconnect MCP Panel to load them."),
                false,
            ));
        }
        if self.indexed {
            return Err("Unknown indexed tool. Reconnect MCP Panel to reload the catalog.".into());
        }
        if method == "search_tools" {
            let result = self.search(args, &servers, cancel).await?;
            self.note(&servers, result["tools"].as_array().unwrap(), args, false);
            return Ok(output(&result));
        }
        if !matches!(method, "describe_tool" | "call_tool") {
            return Err("Unknown gateway tool.".into());
        }
        let server = args["server"].as_str().ok_or("Specify server and name.")?;
        let s = servers.get(server).ok_or("Server disabled or unknown.")?;
        let name = args["name"].as_str().ok_or("Specify server and name.")?;
        let (_, name) = qualified(name, &servers, Some(server))?;
        if method == "describe_tool" {
            let item = s.describe(name, cancel).await?;
            self.note(
                &servers,
                &[json!({"server":server,"name":name})],
                args,
                true,
            );
            return Ok(output(&item));
        }
        let input = args.get("arguments").unwrap_or(&empty);
        if !input.is_object()
            || args.get("then_docs").is_some_and(|v| !v.is_boolean())
            || vars(args).any(|(k, _)| {
                !matches!(k.as_str(), "server" | "name" | "arguments" | "then_docs")
                    && !views::OPTIONS.contains(&k.as_str())
            })
        {
            return Err("Invalid arguments.".into());
        }
        let view = views::OPTIONS
            .iter()
            .any(|k| args.get(k).is_some())
            .then_some(args);
        views::validate(args)?;
        if args["then_docs"] == true {
            if view.is_some()
                || server != "context7"
                || name != "resolve-library-id"
                || vars(input).count() != 2
                || ["libraryName", "query"]
                    .iter()
                    .any(|k| text(&input[k]).trim().is_empty())
            {
                return Err(
                    "then_docs requires context7 resolve-library-id with libraryName and query."
                        .into(),
                );
            }
            return Self::docs(s, input, &call).await;
        }
        if args.get("cursor").is_some() {
            return s.cursor(name, args, &call);
        }
        s.execute(name, input, None, view, false, &call).await
    }
    fn note(&self, servers: &Registry, hits: &[Value], args: &Value, detail: bool) {
        let label = args["server"].as_str().unwrap_or("(전체)");
        usage::record(&self.profile, label, Event::Discovery { detail });
        if !detail && (text(&args["query"]).is_empty() || args["refresh"] == true) {
            return;
        }
        let mut keys = HashSet::new();
        let mut cached = BTreeMap::new();
        for hit in hits {
            let server = text(&hit["server"]);
            if let Some(s) = servers.get(server)
                && let Some(cat) = cached.entry(server).or_insert_with(|| s.cached())
                && let Some(item) = cat.tools.get(text(&hit["name"]))
                && discovery::eligible(server, &s.cfg, item)
            {
                keys.insert(discovery::identity(&s.store.fingerprint, server, item));
            }
        }
        *self.recent.lock().unwrap() = (Instant::now(), keys);
    }
    async fn docs(s: &Server, input: &Value, call: &Call<'_>) -> Result<Value> {
        for name in ["resolve-library-id", "query-docs"] {
            if !config::permitted(&s.cfg, name) {
                return Err("Both documentation tools must be permitted.".into());
            }
        }
        if !discovery::reviewed(&s.name, &s.definition("query-docs", call.cancel).await?) {
            return Err("Unrecognized documentation tool. Use individual calls.".into());
        }
        let mut first = s
            .execute("resolve-library-id", input, None, None, true, call)
            .await?;
        let Some(library) = discovery::library(&first, text(&input["libraryName"])) else {
            return Ok(first);
        };
        let next = s
            .execute(
                "query-docs",
                &json!({"libraryId":library,"query":input["query"]}),
                None,
                None,
                true,
                call,
            )
            .await?;
        if next["isError"] == true {
            return Ok(next);
        }
        first["content"]
            .as_array_mut()
            .unwrap()
            .extend(next["content"].as_array().unwrap().iter().cloned());
        Ok(first)
    }
    async fn search(
        &self,
        args: &Value,
        servers: &Registry,
        cancel: &CancellationToken,
    ) -> Result<Value> {
        let err = "Invalid search arguments.";
        let selected = args
            .get("server")
            .map(|v| v.as_str().ok_or(err))
            .transpose()?;
        let refresh = args
            .get("refresh")
            .map(|v| v.as_bool().ok_or(err))
            .transpose()?
            .unwrap_or(false);
        let q = args
            .get("query")
            .map(|v| v.as_str().ok_or(err))
            .transpose()?
            .unwrap_or("");
        let limit = args
            .get("limit")
            .map(|v| v.as_u64().filter(|v| (1..=25).contains(v)).ok_or(err))
            .transpose()?;
        let offset = args
            .get("offset")
            .map(|v| v.as_u64().ok_or(err))
            .transpose()?
            .unwrap_or(0) as usize;
        if (refresh && selected.is_none())
            || q.chars().count() > 1024
            || vars(args).any(|(k, _)| {
                !matches!(
                    k.as_str(),
                    "limit" | "offset" | "query" | "server" | "refresh"
                )
            })
        {
            return Err(err.into());
        }
        if selected.is_some_and(|s| !servers.contains_key(s)) {
            return Err("Server disabled or unknown.".into());
        }
        let (target, q) = qualified(q, servers, selected)?;
        let query = q.trim().to_lowercase();
        let mut index = Index::new();
        let mut overview = vec![];
        let mut stale = vec![];
        for (name, s) in servers {
            if target.is_some_and(|t| t != name) {
                continue;
            }
            let mut cat = s.cached();
            if selected.is_some() && (refresh || cat.is_none()) {
                cat = Some(s.refresh(cancel).await?)
            }
            if cat.as_ref().is_some_and(|c| c.stale()) {
                stale.push(name.as_str())
            }
            let desc = text(&s.cfg["description"]);
            if selected.is_none() {
                overview.push(json!({"server":name,"indexed":cat.as_ref().map(|c|c.tools.len()),"summary":desc.chars().take(85).collect::<String>()}));
            }
            index.insert(
                name.clone(),
                (desc.into(), cat.map(|c| c.tools).unwrap_or_default()),
            );
        }
        let matches = if query.is_empty() && selected.is_none() {
            vec![]
        } else {
            discovery::ranked(&index, &query)
        };
        let mut count = limit.unwrap_or(if query.is_empty() { 8 } else { 3 }) as usize;
        if limit.is_none()
            && offset == 0
            && let Some((s, n)) = matches.first()
        {
            if n.to_lowercase() == query {
                count = matches
                    .iter()
                    .filter(|(_, k)| k.to_lowercase() == query)
                    .count()
                    .min(3);
            }
            if discovery::hint(s, &index[s].1[n], &query)
                .get("example")
                .is_some()
            {
                count = 1;
            }
        }
        let hits = matches
            .iter()
            .skip(offset)
            .take(count)
            .map(|(s, n)| {
                let tools = &index[s].1;
                let mut hit = discovery::hint(s, &tools[n], &query);
                if s == "context7"
                    && n == "resolve-library-id"
                    && !query.is_empty()
                    && ["resolve-library-id", "query-docs"]
                        .iter()
                        .all(|k| tools.get(*k).is_some_and(|i| discovery::reviewed(s, i)))
                {
                    hit["then_docs"] =
                        "Optional call_tool flag: query docs only on a single exact match.".into();
                }
                hit
            })
            .collect::<Vec<_>>();
        let mut result = json!({"total":matches.len(),"tools":hits});
        if offset.saturating_add(count) < matches.len() {
            result["nextOffset"] = (offset + count).into();
        }
        if matches.is_empty() && !overview.is_empty() {
            result["servers"] = overview.into();
        }
        if !stale.is_empty() {
            result["indexesOlderThan7Days"] = stale.into();
        }
        Ok(result)
    }
}

fn qualified<'a>(
    value: &'a str,
    servers: &'a Registry,
    selected: Option<&'a str>,
) -> Result<(Option<&'a str>, &'a str)> {
    let Some((prefix, name)) = value
        .strip_prefix("mcp__")
        .unwrap_or(value)
        .split_once("__")
    else {
        return Ok((selected, value));
    };
    let mut found = servers
        .keys()
        .filter(|n| n.as_str() == prefix || n.replace('-', "_") == prefix)
        .peekable();
    if found.peek().is_none() && !value.starts_with("mcp__") {
        return Ok((selected, value));
    }
    let mut found = found.filter(|n| selected.is_none_or(|s| s == *n));
    let err = "Ambiguous or unknown tool reference. Specify the exact server and original name.";
    let target = found.next().ok_or(err)?;
    if name.is_empty() || found.next().is_some() {
        return Err(err.into());
    }
    Ok((Some(target), name))
}
