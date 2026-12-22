//! Loopback WebUI boundary. Only compiled-in assets are served. No request
//! bodies or query strings are logged, and writes are serialized across tabs.
use crate::{
    agents,
    error::{ApiError, Result, client, flag, selection, valid_name},
    import, ports, profiles, state, windows,
};
use axum::{
    Json, Router,
    body::{Body, to_bytes},
    extract::{Request, State},
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
};
use panel_core::{
    VERSION,
    config::{self, text},
    json::parse,
    paths::{self, Paths},
};
use serde_json::{Value, json};
use std::{collections::BTreeMap, path::PathBuf, sync::Arc, time::Duration};
use tokio::{net::TcpListener, sync::Mutex, time::timeout};
use tokio_util::sync::CancellationToken;

type Query = BTreeMap<String, String>;
pub struct App {
    pub paths: Paths,
    pub port: u16,
    pub stop: CancellationToken,
    writes: Mutex<()>,
}
impl App {
    pub fn new(paths: Paths, port: u16) -> Arc<Self> {
        Arc::new(Self {
            paths,
            port,
            stop: CancellationToken::new(),
            writes: Mutex::new(()),
        })
    }
    pub async fn serve(self: Arc<Self>, listener: TcpListener) -> std::io::Result<()> {
        let stop = self.stop.clone();
        let router = Router::new().fallback(handle).with_state(self);
        axum::serve(listener, router)
            .with_graceful_shutdown(stop.cancelled_owned())
            .await
    }
}

fn headers(h: &HeaderMap, method: &str, port: u16) -> Result<()> {
    let allowed = |name: &str, choices: &[&str], optional: bool| {
        let mut all = h.get_all(name).iter();
        let present = all.next();
        if all.next().is_some()
            || !present.map_or(optional, |v| v.to_str().is_ok_and(|s| choices.contains(&s)))
        {
            return Err(ApiError::new(403, "Invalid local request origin."));
        }
        Ok(())
    };
    let hosts = [format!("127.0.0.1:{port}"), format!("localhost:{port}")];
    let mut names = vec![hosts[0].as_str(), hosts[1].as_str()];
    if port == 80 {
        names.extend(["localhost", "127.0.0.1"]);
    }
    allowed("host", &names, false)?;
    if !matches!(method, "GET" | "HEAD") {
        allowed(
            "origin",
            &[
                &format!("http://{}", hosts[0]),
                &format!("http://{}", hosts[1]),
            ],
            true,
        )?;
        allowed("sec-fetch-site", &["same-origin", "none"], true)?;
    }
    Ok(())
}

fn asset(path: &str) -> Option<(&'static str, &'static [u8])> {
    Some(match path {
        "/" | "/index.html" => (
            "text/html; charset=utf-8",
            include_bytes!("../../../web/index.html"),
        ),
        "/styles.css" => (
            "text/css; charset=utf-8",
            include_bytes!("../../../web/styles.css"),
        ),
        "/app.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../../../web/app.js"),
        ),
        "/i18n.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../../../web/i18n.js"),
        ),
        "/favicon.ico" => ("image/x-icon", include_bytes!("../../../panel.ico")),
        _ => return None,
    })
}
async fn handle(State(app): State<Arc<App>>, req: Request) -> Response {
    let mut resp = match dispatch(&app, req).await {
        Ok(resp) => resp,
        Err(e) => (
            StatusCode::from_u16(e.status).unwrap_or(StatusCode::BAD_REQUEST),
            Json(e.json()),
        )
            .into_response(),
    };
    let h = resp.headers_mut();
    h.entry("cache-control")
        .or_insert("no-store".parse().unwrap());
    h.insert("x-content-type-options", "nosniff".parse().unwrap());
    h.insert("x-frame-options", "DENY".parse().unwrap());
    h.insert(
        "cross-origin-resource-policy",
        "same-origin".parse().unwrap(),
    );
    h.insert("referrer-policy", "no-referrer".parse().unwrap());
    h.insert("content-security-policy","default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'".parse().unwrap());
    resp
}
async fn dispatch(app: &App, req: Request) -> Result<Response> {
    let (parts, body) = req.into_parts();
    let h = &parts.headers;
    let method = parts.method.as_str();
    headers(h, method, app.port)?;
    let path = percent_encoding::percent_decode_str(parts.uri.path())
        .decode_utf8()
        .map_err(|_| "Invalid path.")?;
    if parts.uri.authority().is_some()
        || parts.uri.scheme().is_some()
        || path.contains(['\\', '\0'])
        || path.split('/').any(|c| c == "..")
    {
        return Err("Invalid path.".into());
    }
    let method = if method == "HEAD" { "GET" } else { method };
    if method == "GET"
        && let Some((mime, data)) = asset(&path)
    {
        return Ok(Response::builder()
            .header("content-type", mime)
            .header("cache-control", "no-cache")
            .body(Body::from(data))
            .unwrap());
    }
    let route = path
        .strip_prefix("/api/")
        .ok_or_else(|| ApiError::new(404, "Page not found."))?;
    let query = url::form_urlencoded::parse(parts.uri.query().unwrap_or("").as_bytes())
        .into_owned()
        .collect::<Query>();
    if h.contains_key("transfer-encoding") || h.get_all("content-length").iter().count() > 1 {
        return Err("Invalid request length.".into());
    }
    let length = h
        .get("content-length")
        .map(|v| {
            v.to_str()
                .ok()
                .and_then(|s| s.parse::<usize>().ok())
                .ok_or("Invalid request length.")
        })
        .transpose()?
        .unwrap_or(0);
    const LIMIT: usize = 8 * 1024 * 1024;
    if length > LIMIT {
        return Err(ApiError::new(413, "Request body too large."));
    }
    let data = if length == 0 {
        json!({})
    } else {
        if h.get_all("content-type").iter().count() != 1
            || !h
                .get("content-type")
                .and_then(|v| v.to_str().ok())
                .and_then(|s| s.split(';').next())
                .is_some_and(|s| s.trim().eq_ignore_ascii_case("application/json"))
        {
            return Err(ApiError::new(415, "Expected application/json."));
        }
        let bytes = timeout(Duration::from_secs(15), to_bytes(body, LIMIT))
            .await
            .map_err(|_| "Request timed out.")?
            .map_err(|_| "Invalid request body.")?;
        let parsed = parse(&bytes)?;
        if !parsed.is_object() || bytes.len() != length {
            return Err("Expected a JSON object.".into());
        }
        parsed
    };
    let mut result = route_api(app, method, route, &query, &data).await?;
    result["ok"] = true.into();
    Ok(Json(result).into_response())
}

async fn route_api(app: &App, method: &str, path: &str, q: &Query, body: &Value) -> Result<Value> {
    let p = &app.paths;
    let parts = path.split('/').collect::<Vec<_>>();
    let query = |key: &str| q.get(key).map(String::as_str).unwrap_or("");
    match (method, parts.as_slice()) {
        ("GET", ["health"]) => {
            return Ok(json!({
                "app":"mcp-panel", "version":VERSION, "runtime":"rust",
                "port":app.port, "instance":p.instance_id(),
                "language":p.language(), "languagePreference":p.preference()
            }));
        }
        ("GET", ["state"]) => return Ok(state::snapshot(p, app.port)),
        ("GET", ["agents", id, "snippet"]) => {
            let id = client(id)?;
            let indexed = match query("indexed") {
                "" => config::indexed(id),
                "true" => true,
                "false" => false,
                _ => return Err(ApiError::field("indexed", "Invalid exposure.")),
            };
            let file = p.profile(id);
            return Ok(
                json!({"client":id,"configPath":p.native(id),"profileExists":file.is_file(),"profileServerCount":if file.is_file(){config::profile(&file)?.len()}else{0},
                "supportsIndexed":config::indexed(id),"defaultIndexed":config::indexed(id),"snippet":agents::snippet(p,id,indexed)?}),
            );
        }
        ("GET", ["clients", "other"]) => return Ok(agents::other(p)),
        ("GET", ["clients", "other", "snippet"]) => {
            return Ok(
                json!({"snippet":agents::other_snippet(p,client(query("source"))?,query("target"))?}),
            );
        }
        ("GET", ["servers", name, "history"]) => {
            return profiles::history(p, valid_name(name)?, client(query("client"))?);
        }
        ("GET", [kind @ ("usage" | "recommendations")]) => {
            let suggest = *kind == "recommendations";
            let days = match query("days") {
                "" if suggest => 30,
                "" | "7" => 7,
                "1" if !suggest => 1,
                "30" => 30,
                _ => return Err(ApiError::field("days", "Invalid period.")),
            };
            let id = match query("client") {
                "" | "all" => "all",
                c => client(c)?,
            };
            return Ok(state::report(p, id, days, suggest));
        }
        ("POST", ["system", "shutdown"]) => {
            app.stop.cancel();
            return Ok(json!({}));
        }
        ("POST", ["system", "reveal"]) => return reveal(p, body),
        ("POST", ["system", action @ ("pick-folder" | "pick-file")]) => {
            let folder = *action == "pick-folder";
            let kind = body
                .get("filter")
                .or_else(|| body.get("kind"))
                .map(text)
                .unwrap_or("any")
                .to_owned();
            let answer = tokio::task::spawn_blocking(move || {
                if folder {
                    windows::pick_folder()
                } else {
                    windows::pick_file(&kind)
                }
            })
            .await
            .map_err(|_| "Windows dialog unavailable.")??;
            return Ok(json!({"path":answer}));
        }
        ("POST", ["ports", "refresh"]) => {
            return Ok(json!({"ports":state::snapshot(p,app.port)["ports"]}));
        }
        ("POST", ["import", "parse"]) => return import::preview(body),
        ("POST", ["servers", name, "refresh"]) => {
            let name = valid_name(name)?;
            let clients = profiles::refresh_selection(p, name, body)?;
            return Ok(json!({"results":profiles::refresh(p,name,&clients,&app.stop).await}));
        }
        ("POST", ["servers", name, "oauth"]) => {
            return profiles::update_login(p, valid_name(name)?, body, &app.stop, &app.writes)
                .await;
        }
        _ => (),
    }
    let guard = app.writes.lock().await;
    let mut result = match (method, parts.as_slice()) {
        ("PUT", ["settings", "language"]) => {
            let lang = text(&body["choice"]);
            if !matches!(lang, "en" | "ko" | "system") {
                return Err(ApiError::field("choice", "Unsupported language."));
            }
            paths::write(&p.data().join("language.txt"), lang.as_bytes())?;
            json!({"language":p.language(),"languagePreference":p.preference()})
        }
        ("POST", ["agents", id, action @ ("connect" | "disconnect")]) => {
            let id = client(id)?;
            agents::connect(
                p,
                id,
                *action == "connect",
                flag(body, "indexed", Some(config::indexed(id)))?,
            )?;
            json!({})
        }
        ("PUT", ["agents", "exposure"]) => json!({"changed":agents::exposure(p,&body["changes"])?}),
        ("POST", ["servers"]) => profiles::edit(p, valid_name(text(&body["name"]))?, body, true)?,
        ("POST", ["servers", "oauth"]) => {
            profiles::add_oauth(p, valid_name(text(&body["name"]))?, body)?
        }
        ("PUT", ["servers", name]) => profiles::edit(p, valid_name(name)?, body, false)?,
        ("POST", ["servers", name, "assign"]) => profiles::assign(p, valid_name(name)?, body)?,
        ("POST", ["servers", name, "toggle"]) => profiles::toggle(p, valid_name(name)?, body)?,
        ("DELETE", ["servers", name]) => profiles::remove(p, valid_name(name)?, q, body)?,
        ("POST", ["import", "commit"]) => import::commit(p, body)?,
        ("POST", ["recommendations", "apply"]) => profiles::apply(p, body)?,
        ("PUT", ["ports", "mapping"]) => {
            let name = text(&body["name"]);
            let value = body["value"].as_str().ok_or("Invalid port source.")?;
            if name.is_empty()
                || (!value.is_empty()
                    && !config::contains(
                        &state::snapshot(p, app.port)["ports"]["stdioServers"],
                        name,
                    ))
            {
                return Err(ApiError::field("name", "Select a stdio server."));
            }
            ports::update(p, name, value)?;
            json!({"ports":state::snapshot(p,app.port)["ports"]})
        }
        _ => return Err(ApiError::new(404, "Unknown API route.")),
    };
    drop(guard);
    if result.get("refreshResults").is_some() && body["refresh"] == true {
        let clients = selection(
            result.get("refreshClients").unwrap_or(&body["clients"]),
            true,
        )?;
        result["refreshResults"] = if let Some(names) = result["added"].as_array() {
            let mut all = json!({});
            if body["enable"] == true {
                for name in names {
                    all[text(name)] = profiles::refresh(p, text(name), &clients, &app.stop).await;
                }
            }
            all
        } else {
            profiles::refresh(p, text(&result["name"]), &clients, &app.stop).await
        };
    }
    Ok(result)
}
fn reveal(p: &Paths, body: &Value) -> Result<Value> {
    let file = if let Some(id) = body.get("client") {
        let id = client(text(id))?;
        let mut path = match text(&body["target"]) {
            "profile" => p.profile(id),
            "config" => p.native(id),
            _ => return Err(ApiError::field("target", "Choose profile or config.")),
        };
        while !path.exists() && path.pop() {}
        path
    } else {
        let path = text(&body["path"]);
        if !config::local_path(path) {
            return Err("Choose a local path.".into());
        }
        PathBuf::from(path)
    };
    if !file.exists() {
        return Err("The path does not exist.".into());
    }
    let mut cmd = std::process::Command::new("explorer.exe");
    if !file.is_dir() {
        cmd.arg("/select,");
    }
    cmd.arg(file).spawn().map_err(|_| "Cannot open Explorer.")?;
    Ok(json!({}))
}
