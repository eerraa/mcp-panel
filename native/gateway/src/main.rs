use panel_core::{Result, VERSION, config::CLIENTS, json::parse};
use panel_gateway::{approval, refresh, router::Gateway, scheduler};
use std::{
    env,
    io::{self, Read},
    path::PathBuf,
    process::ExitCode,
    time::Duration,
};
use tokio_util::sync::CancellationToken;

const USAGE: &str = "Usage: mcp-panel-gateway --profile FILE [--client codex|claude|pi|antigravity] [--refresh SERVER | --measure QUERY]";

async fn run() -> Result<bool> {
    let mut args = env::args_os().skip(1);
    let root = env::current_exe()
        .map_err(|_| "Cannot find executable.")?
        .parent()
        .ok_or("Cannot find installation.")?
        .to_owned();
    let mut profile = None;
    let mut client = String::new();
    let mut server = None;
    let mut measurement = None;
    let cancel = CancellationToken::new();
    while let Some(option) = args.next() {
        match option.to_str() {
            Some("--help" | "-h") => {
                println!("{USAGE}");
                return Ok(true);
            }
            Some("--version") => {
                println!("mcp-panel-gateway {VERSION} (Rust)");
                return Ok(true);
            }
            Some("--approval") if profile.is_none() && args.len() == 0 => {
                #[cfg(windows)]
                panel_gateway::guard_gateway()?;
                let mut buf = vec![];
                io::stdin()
                    .take(8 * 1024 * 1024 + 1)
                    .read_to_end(&mut buf)
                    .map_err(|_| "Approval unavailable.")?;
                return Ok(approval::ask(&root, &parse(&buf)?, &cancel).await);
            }
            Some("--profile") => profile = Some(PathBuf::from(args.next().ok_or(USAGE)?)),
            Some("--client") => {
                client = args.next().ok_or(USAGE)?.into_string().map_err(|_| USAGE)?;
                if !CLIENTS.contains(&client.as_str()) {
                    return Err(USAGE.into());
                }
            }
            Some("--refresh") if measurement.is_none() && server.is_none() => {
                server = Some(args.next().ok_or(USAGE)?.into_string().map_err(|_| USAGE)?)
            }
            Some("--measure") if measurement.is_none() && server.is_none() => {
                measurement = Some(args.next().ok_or(USAGE)?.into_string().map_err(|_| USAGE)?)
            }
            _ => return Err(USAGE.into()),
        }
    }
    let path = std::path::absolute(profile.ok_or(USAGE)?).map_err(|_| "Invalid profile path.")?;
    #[cfg(windows)]
    panel_gateway::guard_gateway()?;
    if let Some(query) = measurement {
        let gateway = Gateway::new(path, root, client)?;
        println!("{}", gateway.measurement(&query).await?);
    } else if let Some(name) = server {
        let f = refresh(&path, &name, &cancel);
        tokio::pin!(f);
        tokio::select! {
            _=scheduler::signal()=>{cancel.cancel();let _=tokio::time::timeout(Duration::from_secs(2),f).await;}
            result=&mut f=>println!("{} tools indexed",result?.len()),
        }
    } else {
        scheduler::serve(Gateway::new(path, root, client)?).await?;
    }
    Ok(true)
}

fn main() -> ExitCode {
    let rt = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(2)
        .enable_all()
        .build()
        .expect("MCP runtime");
    let result = rt.block_on(run());
    rt.shutdown_timeout(Duration::from_millis(300));
    match result {
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::FAILURE,
        Err(e) => {
            eprintln!("{e}");
            ExitCode::FAILURE
        }
    }
}
