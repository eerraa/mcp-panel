#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]
mod agents;
mod api;
mod error;
mod files;
mod import;
mod migrate;
mod ports;
mod profiles;
mod state;
mod windows;

use panel_core::{Result, VERSION, json::parse, paths::Paths};
use std::{
    io::{self, Read},
    process::ExitCode,
    time::Duration,
};
use tokio::{net::TcpListener, time::timeout};

const USAGE: &str = "MCP Panel [--port PORT] [--no-tray] [--no-browser] [--self-test] [--expect-language en|ko]\nMCP Panel --migrate|--resume-migration|--relink|--restore-registrations [--dry-run]";
async fn panel(paths: Paths, args: &[String]) -> Result<()> {
    let (mut port, mut tray, mut browser, mut test) = (22234u16, true, true, false);
    let mut iter = args.iter();
    while let Some(arg) = iter.next() {
        match arg.as_str() {
            "--port" => port = iter.next().ok_or(USAGE)?.parse().map_err(|_| USAGE)?,
            "--no-tray" => tray = false,
            "--no-browser" => browser = false,
            "--self-test" => test = true,
            "--expect-language" => {
                if iter.next().ok_or(USAGE)? != paths.language() {
                    return Err("Language check failed.".into());
                }
            }
            "--version" => {
                println!("MCP Panel {VERSION} (Rust)");
                return Ok(());
            }
            "--help" | "-h" => {
                println!("{USAGE}");
                return Ok(());
            }
            _ => return Err(USAGE.into()),
        }
    }
    let http = reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(Duration::from_secs(5))
        .build()
        .map_err(|_| "Cannot start local HTTP client.")?;
    if test {
        port = 0;
        tray = false;
        browser = false;
    }
    let listener = match TcpListener::bind(("127.0.0.1", port)).await {
        Ok(socket) => socket,
        Err(_) => {
            let busy = "Panel port in use. Check the other application or choose another port.";
            let info = http
                .get(format!("http://127.0.0.1:{port}/api/health"))
                .send()
                .await
                .map_err(|_| busy)?
                .json::<serde_json::Value>()
                .await
                .map_err(|_| busy)?;
            if info["app"] != "mcp-panel" || info["instance"] != paths.instance_id() {
                return Err(busy.into());
            }
            if browser {
                windows::open(port);
            }
            return Ok(());
        }
    };
    port = listener
        .local_addr()
        .map_err(|_| "Invalid panel address.")?
        .port();
    if !test {
        paths.prepare()?;
    }
    let ko = paths.language() == "ko";
    let app = api::App::new(paths, port);
    let stop = app.stop.clone();
    let mut server = tokio::spawn(app.clone().serve(listener));
    let mut tray_thread = None;
    if tray {
        let token = stop.clone();
        tray_thread = Some(std::thread::spawn(move || windows::tray(port, token, ko)));
    }
    if browser {
        windows::open(port);
    }
    if test {
        let failed = "Panel self-test failed.";
        if !app.paths.gateway().is_file() {
            return Err("Gateway missing.".into());
        }
        for path in [
            "health",
            "state",
            "usage",
            "recommendations",
            "clients/other",
        ] {
            let v = http
                .get(format!("http://127.0.0.1:{port}/api/{path}"))
                .send()
                .await
                .map_err(|_| failed)?
                .json::<serde_json::Value>()
                .await
                .map_err(|_| failed)?;
            if v["ok"] != true
                || path == "health"
                    && (v["language"] != app.paths.language()
                        || v["app"] != "mcp-panel"
                        || v["instance"] != app.paths.instance_id())
            {
                return Err(failed.into());
            }
        }
        for asset in ["/", "/app.js", "/i18n.js", "/styles.css", "/favicon.ico"] {
            let r = http
                .get(format!("http://127.0.0.1:{port}{asset}"))
                .send()
                .await
                .map_err(|_| failed)?;
            if !r.status().is_success() || r.bytes().await.map_err(|_| failed)?.is_empty() {
                return Err(failed.into());
            }
        }
        stop.cancel();
    }
    tokio::select! {
        biased;
        _=stop.cancelled()=>(),
        _=panel_gateway::scheduler::signal()=>stop.cancel(),
        result=&mut server=>{
            let expected=stop.is_cancelled();
            stop.cancel();
            if expected&&matches!(result,Ok(Ok(()))){return Ok(())}
            return Err("The panel stopped unexpectedly.".into())
        },
    }
    let _ = timeout(Duration::from_secs(2), server).await;
    if let Some(thread) = tray_thread {
        let _ = thread.join();
    }
    Ok(())
}
fn run() -> Result<bool> {
    let paths = Paths::current()?;
    let args: Vec<_> = std::env::args().skip(1).collect();
    if args == ["--approval"] {
        let mut bytes = vec![];
        io::stdin()
            .take(8 * 1024 * 1024 + 1)
            .read_to_end(&mut bytes)
            .map_err(|_| "Cannot read approval.")?;
        if bytes.len() > 8 * 1024 * 1024 {
            return Ok(false);
        }
        return Ok(windows::approve(&parse(&bytes)?, paths.language() == "ko"));
    }
    let dry = args.iter().any(|s| s == "--dry-run");
    if let Some(cmd) = args.first()
        && matches!(
            cmd.as_str(),
            "--migrate" | "--resume-migration" | "--relink" | "--restore-registrations"
        )
    {
        if args.len() != 1 + usize::from(dry) {
            return Err("Unexpected migration arguments.".into());
        }
        let report = match cmd.as_str() {
            "--migrate" => migrate::migrate(&paths, dry),
            "--relink" => migrate::relink(&paths, dry),
            "--resume-migration" => migrate::recover(&paths, dry, migrate::Direction::Resume),
            _ => migrate::recover(&paths, dry, migrate::Direction::Restore),
        }?;
        println!("{report}");
        return Ok(true);
    }
    let rt = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(4)
        .enable_all()
        .build()
        .map_err(|_| "Cannot start panel runtime.")?;
    let result = rt.block_on(panel(paths, &args));
    rt.shutdown_timeout(Duration::from_millis(500));
    result?;
    Ok(true)
}
fn main() -> ExitCode {
    match run() {
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::FAILURE,
        Err(e) => {
            eprintln!("{e}");
            if std::env::args_os().len() == 1 {
                windows::alert(&e)
            }
            ExitCode::FAILURE
        }
    }
}
