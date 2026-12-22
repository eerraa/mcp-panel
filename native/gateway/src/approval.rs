//! Only the panel process loads the native approval dialog. No arguments,
//! configuration or API credentials are copied onto its command line.
use crate::process::Owned;
use serde_json::Value;
use std::{path::Path, time::Duration};
use tokio::{io::AsyncWriteExt, process::Command, time::timeout};
use tokio_util::sync::CancellationToken;

pub async fn ask(root: &Path, request: &Value, cancel: &CancellationToken) -> bool {
    let panel = root.join(if cfg!(windows) {
        "MCP Panel.exe"
    } else {
        "mcp-panel"
    });
    let mut command = Command::new(panel);
    command.arg("--approval");
    let Ok(mut p) = Owned::spawn(command) else {
        return false;
    };
    let Some(mut input) = p.child.stdin.take() else {
        return false;
    };
    let bytes = request.to_string();
    let result = async {
        if input.write_all(bytes.as_bytes()).await.is_err() {
            return false;
        }
        drop(input);
        p.child.wait().await.is_ok_and(|exit| exit.success())
    };
    tokio::select! {
        biased;
        _=cancel.cancelled()=>false,
        allowed=timeout(Duration::from_secs(91),result)=>allowed.unwrap_or(false),
    }
}
