//! Synchronous ordering within one server, asynchronous cancellation across
//! servers. A failed tools/call is never retried. Only discovery may reconnect.
use crate::process::{Owned, command};
use panel_core::{
    Result, VERSION,
    config::{Servers, Snapshot, local_snapshot, permitted, text, vars},
};
use reqwest::{Client, Response, redirect::Policy};
use serde_json::{Value, json};
use std::{env, time::Duration};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    process::ChildStdout,
    time::timeout,
};
use tokio_util::sync::CancellationToken;

pub const VERSIONS: [&str; 4] = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
pub const LIMIT: usize = 64 * 1024 * 1024;
pub const CHANGED: &str = "Local connection changed. Refresh the tool list.";
const CLOSED: &str = "Server closed the connection. Check the application and login.";
const TIMEOUT: &str = "Timed out waiting for the server.";
const CANCELLED: &str = "Request cancelled. Check state before retrying.";
const INVALID: &str = "Unexpected server response.";
const NETWORK: &str = "HTTP connection failed. Check the application and login.";

pub fn check(cancel: &CancellationToken) -> Result<()> {
    if cancel.is_cancelled() {
        Err(CANCELLED.into())
    } else {
        Ok(())
    }
}

struct Pipe {
    owner: Owned,
    lines: BufReader<ChildStdout>,
}
impl Pipe {
    fn new(cfg: &Value) -> Result<Self> {
        let mut owner = Owned::spawn(command(cfg)?)?;
        let lines = BufReader::new(owner.child.stdout.take().ok_or(CLOSED)?);
        Ok(Self { owner, lines })
    }
    async fn write(&mut self, request: &Value) -> Result<()> {
        let mut data = request.to_string().into_bytes();
        data.push(b'\n');
        let stdin = self.owner.child.stdin.as_mut().ok_or(CLOSED)?;
        stdin.write_all(&data).await.map_err(|_| CLOSED)?;
        stdin.flush().await.map_err(|_| CLOSED.into())
    }
    async fn read(&mut self) -> Result<Value> {
        let mut bytes = vec![];
        loop {
            let chunk = self.lines.fill_buf().await.map_err(|_| CLOSED)?;
            if chunk.is_empty() {
                return Err(CLOSED.into());
            }
            let end = chunk.iter().position(|c| *c == b'\n');
            let count = end.unwrap_or(chunk.len());
            if bytes.len() + count > LIMIT {
                return Err("Server response too large.".into());
            }
            bytes.extend_from_slice(&chunk[..count]);
            self.lines.consume(count + usize::from(end.is_some()));
            if end.is_none() {
                continue;
            }
            if bytes.iter().all(u8::is_ascii_whitespace) {
                bytes.clear();
                continue;
            }
            return serde_json::from_slice(&bytes).map_err(|_| INVALID.into());
        }
    }
    async fn send(&mut self, req: &Value) -> Result<Value> {
        self.write(req).await?;
        if req.get("id").is_none() {
            return Ok(Value::Null);
        }
        loop {
            let msg = self.read().await?;
            if !msg.is_object() {
                return Err(INVALID.into());
            }
            if let Some(method) = msg.get("method") {
                if let Some(id) = msg.get("id") {
                    let response = if method == "ping" {
                        json!({"id":id,"jsonrpc":"2.0","result":{}})
                    } else {
                        json!({"id":id,"jsonrpc":"2.0","error":{"code":-32601,"message":"Not supported"}})
                    };
                    self.write(&response).await?;
                }
            } else if msg["id"] == req["id"] {
                return Ok(msg);
            }
        }
    }
}

fn event(lines: &[u8], id: &Value) -> Result<Option<Value>> {
    let data = std::str::from_utf8(lines)
        .map_err(|_| INVALID)?
        .lines()
        .filter_map(|s| s.strip_prefix("data:"))
        .map(|s| s.strip_prefix(' ').unwrap_or(s))
        .collect::<Vec<_>>()
        .join("\n");
    if data.trim().is_empty() {
        return Ok(None);
    }
    let msg: Value = serde_json::from_str(&data).map_err(|_| INVALID)?;
    Ok((msg["id"] == *id && msg.get("method").is_none()).then_some(msg))
}
async fn body(mut resp: Response, id: &Value) -> Result<Value> {
    let sse = resp
        .headers()
        .get("content-type")
        .and_then(|v| v.to_str().ok())
        .is_some_and(|s| {
            s.split(';')
                .next()
                .unwrap_or("")
                .trim()
                .eq_ignore_ascii_case("text/event-stream")
        });
    let mut buf = Vec::new();
    let mut total = 0;
    while let Some(chunk) = resp.chunk().await.map_err(|_| NETWORK)? {
        total += chunk.len();
        if total > LIMIT {
            return Err("Server response too large.".into());
        }
        if !sse {
            buf.extend_from_slice(&chunk);
            continue;
        }
        for b in chunk {
            buf.push(b);
            if b == b'\n' && (buf.ends_with(b"\n\n") || buf.ends_with(b"\r\n\r\n")) {
                if let Some(msg) = event(&buf, id)? {
                    return Ok(msg);
                }
                buf.clear();
            }
        }
    }
    if sse {
        event(&buf, id)?.ok_or_else(|| "No matching SSE response.".into())
    } else {
        serde_json::from_slice(&buf).map_err(|_| INVALID.into())
    }
}

struct Http {
    client: Client,
    snapshot: Option<Snapshot>,
    session: Option<String>,
    version: Option<String>,
}
impl Http {
    fn new(snapshot: Option<Snapshot>) -> Result<Self> {
        let client = Client::builder()
            .no_proxy()
            .redirect(Policy::none())
            .retry(reqwest::retry::never())
            .build()
            .map_err(|_| NETWORK)?;
        Ok(Self {
            client,
            snapshot,
            session: None,
            version: None,
        })
    }
    async fn send(&mut self, cfg: &Value, req: &Value) -> Result<Value> {
        if let Some(s) = &self.snapshot
            && local_snapshot(&cfg["connection_file"], false).as_ref() != Some(s)
        {
            return Err(CHANGED.into());
        }
        let url = self
            .snapshot
            .as_ref()
            .map(|s| s.url.as_str())
            .unwrap_or_else(|| text(&cfg["url"]));
        let mut builder = if req.is_null() {
            self.client.delete(url)
        } else {
            self.client.post(url).json(req)
        };
        builder = builder.header("Accept", "application/json, text/event-stream");
        if let Some((k, v)) = self.snapshot.as_ref().and_then(|s| s.header.as_ref()) {
            builder = builder.header(k, v);
        }
        for (k, v) in vars(&cfg["env_http_headers"]) {
            let value = env::var(text(v))
                .ok()
                .filter(|s| !s.is_empty())
                .ok_or("A required header environment variable is missing.")?;
            builder = builder.header(k, value);
        }
        if let Some(key) = cfg["bearer_token_env_var"].as_str() {
            let value = env::var(key)
                .ok()
                .filter(|s| !s.is_empty())
                .ok_or("The bearer token environment variable is missing.")?;
            builder = builder.bearer_auth(value);
        }
        if let Some(session) = &self.session {
            builder = builder.header("Mcp-Session-Id", session);
        }
        if let Some(version) = &self.version {
            builder = builder.header("MCP-Protocol-Version", version);
        }
        let resp = builder.send().await.map_err(|_| NETWORK)?;
        if !resp.status().is_success() {
            if resp.status().as_u16() == 404 {
                self.session = None
            }
            return Err(format!(
                "HTTP {}. Check server availability and authentication.",
                resp.status().as_u16()
            ));
        }
        if req.get("id").is_none() {
            return Ok(Value::Null);
        }
        if req["method"] == "initialize" {
            self.session = resp
                .headers()
                .get("Mcp-Session-Id")
                .and_then(|v| v.to_str().ok())
                .map(str::to_owned);
        }
        body(resp, &req["id"]).await
    }
}

enum Connection {
    Pipe(Box<Pipe>),
    Http(Http),
}
pub struct Session {
    cfg: Value,
    conn: Option<Connection>,
    number: u64,
}
impl Session {
    pub fn new(cfg: Value) -> Self {
        Self {
            cfg,
            conn: None,
            number: 0,
        }
    }
    pub(crate) fn is_open(&self) -> bool {
        self.conn.is_some()
    }
    pub async fn close(&mut self) {
        match self.conn.take() {
            Some(Connection::Pipe(p)) => p.owner.stop().await,
            Some(Connection::Http(mut h)) if h.session.is_some() => {
                let _ = timeout(Duration::from_millis(650), h.send(&self.cfg, &Value::Null)).await;
            }
            _ => (),
        }
    }
    async fn send(
        &mut self,
        req: &Value,
        limit: Duration,
        cancel: &CancellationToken,
    ) -> Result<Value> {
        check(cancel)?;
        let conn = self.conn.as_mut().ok_or(CLOSED)?;
        let future = async {
            match conn {
                Connection::Pipe(p) => p.send(req).await,
                Connection::Http(h) => h.send(&self.cfg, req).await,
            }
        };
        let outcome = tokio::select! {
            biased;
            _=cancel.cancelled()=>Err(CANCELLED.into()),
            r=timeout(limit,future)=>r.unwrap_or_else(|_|Err(TIMEOUT.into())),
        };
        if outcome
            .as_ref()
            .is_err_and(|e| e == CANCELLED || e == TIMEOUT)
            && req["method"] != "initialize"
            && let Some(id) = req.get("id")
            && let Some(connection) = &mut self.conn
        {
            // Cancellation is a separate notification, never a repeat of the
            // interrupted call. The HTTP transport still checks its snapshot.
            let msg = json!({
                "jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":id}
            });
            let notify = async {
                match connection {
                    Connection::Pipe(p) => p.write(&msg).await,
                    Connection::Http(h) => h.send(&self.cfg, &msg).await.map(|_| ()),
                }
            };
            let _ = timeout(Duration::from_millis(150), notify).await;
        }
        outcome
    }
    pub async fn rpc(
        &mut self,
        method: &str,
        params: Value,
        cancel: &CancellationToken,
    ) -> Result<Value> {
        self.number += 1;
        let (key, default) = if method == "tools/call" {
            ("tool_timeout_sec", 120.)
        } else {
            ("startup_timeout_sec", 10.)
        };
        let limit = Duration::from_secs_f64(self.cfg[key].as_f64().unwrap_or(default));
        let req = json!({"jsonrpc":"2.0","id":self.number,"method":method,"params":params});
        let mut reply = self.send(&req, limit, cancel).await?;
        if reply["id"] != self.number {
            return Err(INVALID.into());
        }
        if reply.get("error").is_some() {
            let code = reply["error"]["code"].as_i64().unwrap_or(-32603);
            return Err(format!("Upstream {method} failed (RPC {code})."));
        }
        if !reply["result"].is_object() {
            return Err("Missing MCP result.".into());
        }
        Ok(reply["result"].take())
    }
    pub async fn connect(&mut self, cancel: &CancellationToken) -> Result<bool> {
        check(cancel)?;
        let snapshot = if let Some(spec) = self.cfg.get("connection_file") {
            Some(
                local_snapshot(spec, false)
                    .ok_or("Check the local service, connection file and JSON fields.")?,
            )
        } else {
            None
        };
        if let Some(Connection::Http(h)) = &self.conn
            && h.snapshot != snapshot
        {
            // The old address may have been reassigned. Do not send DELETE to it.
            self.conn = None;
        }
        if let Some(Connection::Pipe(p)) = &mut self.conn
            && p.owner.child.try_wait().ok().flatten().is_some()
        {
            self.conn = None
        }
        if self.conn.is_some() {
            return Ok(false);
        }
        self.conn = Some(if self.cfg.get("command").is_some() {
            Connection::Pipe(Box::new(Pipe::new(&self.cfg)?))
        } else {
            Connection::Http(Http::new(snapshot)?)
        });
        let init=self.rpc("initialize",json!({"protocolVersion":VERSIONS[1],"capabilities":{},"clientInfo":{"name":"mcp-panel","version":VERSION}}),cancel).await?;
        let version = text(&init["protocolVersion"]);
        if !VERSIONS.contains(&version) {
            return Err("Unsupported upstream protocol.".into());
        }
        if let Some(Connection::Http(h)) = &mut self.conn {
            h.version = Some(version.into());
        }
        self.send(
            &json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
            Duration::from_secs(5),
            cancel,
        )
        .await?;
        Ok(true)
    }
    pub async fn catalog(&mut self, cancel: &CancellationToken) -> Result<Servers> {
        let had_session = self.conn.is_some();
        let first = self.list(cancel).await;
        if had_session
            && first
                .as_ref()
                .is_err_and(|e| e.starts_with("HTTP 404") || e == NETWORK || e == CLOSED)
        {
            self.close().await;
            self.list(cancel).await
        } else {
            first
        }
    }
    async fn list(&mut self, cancel: &CancellationToken) -> Result<Servers> {
        self.connect(cancel).await?;
        let mut params = json!({});
        let mut tools = Servers::new();
        let mut seen = std::collections::HashSet::new();
        let mut bytes = 0;
        for _ in 0..100 {
            let mut result = self.rpc("tools/list", params, cancel).await?;
            let Value::Array(list) = result["tools"].take() else {
                return Err("Missing tools list.".into());
            };
            for item in list {
                let name = text(&item["name"]);
                if name.is_empty() || tools.contains_key(name) {
                    return Err("Invalid or duplicate tool name.".into());
                }
                bytes += item.to_string().len();
                if bytes > LIMIT {
                    return Err("Tool list too large.".into());
                }
                tools.insert(name.to_owned(), item);
            }
            let cursor = &result["nextCursor"];
            if cursor.is_null() || cursor == "" {
                tools.retain(|k, _| permitted(&self.cfg, k));
                return Ok(tools);
            }
            if !cursor.is_string() || !seen.insert(text(cursor).to_owned()) {
                break;
            }
            params = json!({"cursor":cursor});
        }
        Err("Invalid catalog pagination.".into())
    }
}
