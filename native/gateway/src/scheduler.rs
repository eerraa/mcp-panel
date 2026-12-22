//! Commands to one server run FIFO. Neither a full pipe nor a slow upstream
//! blocks cancellation, other servers or the shutdown path.
use crate::{router::Gateway, server::message, transport::LIMIT};
use panel_core::{Result, config::text, json::parse};
use serde_json::{Value, json};
use std::{
    collections::{HashMap, HashSet, VecDeque},
    io::{self, BufRead, Read, Write},
    sync::Arc,
    time::Duration,
};
use tokio::{
    sync::{mpsc, oneshot},
    task::JoinSet,
    time::{interval, timeout},
};
use tokio_util::sync::CancellationToken;

const PARALLEL: usize = 8;
const MAX_PENDING: usize = 128;
// Cap queued and running tool calls by their combined wire size as well as
// their count. A single call can still use the full transport allowance.
const MAX_PENDING_BYTES: usize = LIMIT;
struct Pending {
    bytes: usize,
    cancel: CancellationToken,
}
struct Request {
    lane: String,
    id: Value,
    params: Value,
    cancel: CancellationToken,
}
type Response = (String, Value, Value);

fn error(id: &Value, code: i64, msg: &str) -> Value {
    json!({"jsonrpc":"2.0","id":id,"error":{"code":code,"message":msg}})
}
fn success(id: &Value, result: Value) -> Value {
    json!({"jsonrpc":"2.0","id":id,"result":result})
}

#[derive(Default)]
struct Scheduler {
    queue: VecDeque<Request>,
    active: HashSet<String>,
    pending: HashMap<Value, Pending>,
    tasks: JoinSet<Response>,
}
impl Scheduler {
    fn accept(&mut self, raw: &[u8], gateway: &Gateway) -> Option<Value> {
        let Ok(mut request) = parse(raw) else {
            return Some(error(&Value::Null, -32700, "Invalid JSON"));
        };
        if request["jsonrpc"] != "2.0"
            || !request["method"].is_string()
            || request
                .get("params")
                .is_some_and(|p| !p.is_object() && !p.is_null())
        {
            return Some(error(&Value::Null, -32602, "Invalid request parameters"));
        }
        let method = text(&request["method"]).to_owned();
        if request.get("id").is_none() {
            if method == "notifications/cancelled" {
                let id = &request["params"]["requestId"];
                if let Some(task) = self.pending.get(id) {
                    task.cancel.cancel();
                    // A queued call could otherwise retain its entire payload
                    // until an earlier call on the same server completes.
                    if let Some(i) = self.queue.iter().position(|r| r.id == *id) {
                        self.queue.remove(i);
                        self.pending.remove(id);
                    }
                }
            }
            return None;
        }
        let id = request["id"].take();
        if !id.is_string() && !id.is_i64() && !id.is_u64() {
            return Some(error(&Value::Null, -32602, "Invalid request ID"));
        }
        let params = if request["params"].is_null() {
            json!({})
        } else {
            request["params"].take()
        };
        if self.pending.contains_key(&id) {
            return Some(error(&id, -32600, "Duplicate request ID"));
        }
        if method != "tools/call" {
            return Some(match gateway.immediate(&method, &params) {
                None => error(&id, -32601, "Method not found"),
                Some(Err(_)) => error(&id, -32603, "Check the MCP Panel profile"),
                Some(Ok(v)) => success(&id, v),
            });
        }
        if !params["name"].is_string() {
            return Some(error(&id, -32602, "Invalid request parameters"));
        }
        let in_use = self.pending.values().map(|task| task.bytes).sum::<usize>();
        if self.pending.len() >= MAX_PENDING || raw.len() > MAX_PENDING_BYTES - in_use {
            return Some(error(&id, -32000, "Too many pending requests"));
        }
        let cancel = CancellationToken::new();
        let lane = gateway.lane(&params);
        self.pending.insert(
            id.clone(),
            Pending {
                bytes: raw.len(),
                cancel: cancel.clone(),
            },
        );
        self.queue.push_back(Request {
            lane,
            id,
            params,
            cancel,
        });
        None
    }
    fn start_ready(&mut self, gateway: &Arc<Gateway>) {
        while self.tasks.len() < PARALLEL {
            let Some(i) = self
                .queue
                .iter()
                .position(|r| !self.active.contains(&r.lane))
            else {
                break;
            };
            let Request {
                lane,
                id,
                params,
                cancel,
            } = self.queue.remove(i).unwrap();
            self.active.insert(lane.clone());
            let gateway = gateway.clone();
            self.tasks.spawn(async move {
                let reply = match gateway.invoke(&params, &cancel).await {
                    Ok(result) => success(&id, result),
                    Err(e) => success(&id, message(e, true)),
                };
                (lane, id, reply)
            });
        }
    }
    async fn shutdown(&mut self, gateway: &Gateway) {
        self.queue.clear();
        for task in self.pending.values() {
            task.cancel.cancel();
        }
        let close = async {
            while self.tasks.join_next().await.is_some() {}
            gateway.close().await;
        };
        if timeout(Duration::from_millis(2200), close).await.is_err() {
            self.tasks.shutdown().await;
        }
    }
}

pub async fn signal() {
    #[cfg(windows)]
    let signal = async {
        if let Ok(mut ctrl_break) = tokio::signal::windows::ctrl_break() {
            ctrl_break.recv().await;
            return;
        }
        std::future::pending::<()>().await
    };
    #[cfg(unix)]
    let signal = async {
        if let Ok(mut term) =
            tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())
        {
            term.recv().await;
            return;
        }
        std::future::pending::<()>().await
    };
    tokio::select! {_=signal=>(),Ok(())=tokio::signal::ctrl_c()=>()}
}

fn read_stdin(tx: mpsc::Sender<Vec<u8>>) {
    let mut input = io::stdin().lock();
    loop {
        let mut line = Vec::new();
        match input
            .by_ref()
            .take((LIMIT + 1) as u64)
            .read_until(b'\n', &mut line)
        {
            Ok(n) if n > 0 && n <= LIMIT => {
                if tx.blocking_send(line).is_err() {
                    break;
                }
            }
            _ => break,
        }
    }
}
fn write_stdout(mut rx: mpsc::Receiver<Value>, done: oneshot::Sender<()>) {
    let mut out = io::stdout().lock();
    while let Some(msg) = rx.blocking_recv() {
        if writeln!(out, "{msg}").and_then(|_| out.flush()).is_err() {
            break;
        }
    }
    let _ = done.send(());
}

pub async fn serve(gateway: Gateway) -> Result<()> {
    let gateway = Arc::new(gateway);
    // A single MCP message can contain tens of MiB of image data. Keep the
    // pipe buffers small when the other end stops reading.
    let (tx, mut input) = mpsc::channel(1);
    let (output, rx) = mpsc::channel(2);
    let (finished, mut done) = oneshot::channel();
    // Tokio's blocking stdin keeps runtime shutdown waiting on a pending read.
    // Dedicated OS threads let either stdio end disappear independently.
    std::thread::spawn(move || read_stdin(tx));
    std::thread::spawn(move || write_stdout(rx, finished));
    let mut scheduler = Scheduler::default();
    let mut reap = interval(Duration::from_secs(5));
    let signal = signal();
    tokio::pin!(signal);
    let mut drain = true;
    loop {
        scheduler.start_ready(&gateway);
        let reply = tokio::select! {
            biased;
            _=&mut signal=>break,
            _=&mut done=>{drain=false;break},
            task=scheduler.tasks.join_next(),if !scheduler.tasks.is_empty()=>{
                let Some(Ok((lane,id,reply)))=task else{break};
                scheduler.active.remove(&lane);
                scheduler.pending.remove(&id).filter(|task|!task.cancel.is_cancelled()).map(|_|reply)
            }
            _=reap.tick()=>{gateway.expire();None}
            line=input.recv()=>{
                let Some(line)=line else{break};
                scheduler.accept(&line,&gateway)
            }
        };
        if let Some(msg) = reply {
            // Apply bounded backpressure instead of treating a burst of replies
            // as a closed pipe. Keep cancellation via console signals live.
            tokio::select! {
                biased;
                _=&mut signal=>break,
                sent=timeout(Duration::from_secs(2),output.send(msg))=>{
                    if !matches!(sent,Ok(Ok(()))){break}
                },
            }
        }
    }
    drop(output);
    scheduler.shutdown(&gateway).await;
    if drain {
        let _ = timeout(Duration::from_millis(500), done).await;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pending_bytes_are_released_on_queued_cancellation() {
        let dir = tempfile::tempdir().unwrap();
        let profile = dir.path().join("test.json");
        std::fs::write(&profile, br#"{"mcpServers":{}}"#).unwrap();
        let gateway = Gateway::new(profile, dir.path().into(), String::new()).unwrap();
        let mut scheduler = Scheduler::default();
        let call = |id| {
            json!({"jsonrpc":"2.0","method":"tools/call","id":id,"params":{"name":"search_tools"}})
                .to_string()
        };
        assert!(scheduler.accept(call(1).as_bytes(), &gateway).is_none());
        // Simulate a full buffer without allocating 64 MiB in this test.
        scheduler.pending.get_mut(&json!(1)).unwrap().bytes = MAX_PENDING_BYTES;
        let rejected = scheduler.accept(call(2).as_bytes(), &gateway).unwrap();
        assert_eq!(rejected["error"]["code"], -32000);
        let cancel =
            br#"{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":1}}"#;
        assert!(scheduler.accept(cancel, &gateway).is_none());
        assert!(scheduler.queue.is_empty());
        assert!(scheduler.pending.is_empty());
        assert!(scheduler.accept(call(2).as_bytes(), &gateway).is_none());
    }
}
