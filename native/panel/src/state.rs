//! Read-only panel snapshots. Direct registrations are summarized without
//! returning their arguments, credentials, environment values or raw settings.
use crate::{
    agents::{self, Native, label},
    ports::Ports,
    profiles,
};
use panel_core::{
    VERSION,
    config::{self, CLIENTS, GATE, POLICIES, text, vars},
    paths::Paths,
    store::Store,
    usage,
};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use url::Url;

pub fn destination(cfg: &Value) -> String {
    if let Some(cmd) = cfg["connection_file"]["path"]
        .as_str()
        .or_else(|| cfg["command"].as_str())
    {
        return cmd.rsplit(['\\', '/']).next().unwrap_or("").to_owned();
    }
    let Some(url) = ["serverUrl", "url", "httpUrl"]
        .iter()
        .find_map(|k| cfg[*k].as_str())
        .and_then(|s| Url::parse(s).ok())
    else {
        return "Unknown host".into();
    };
    format!(
        "{}{}",
        url.host_str().unwrap_or("Unknown host"),
        url.port().map(|p| format!(":{p}")).unwrap_or_default()
    )
}
struct Entry {
    summary: Value,
    compare: Value,
}
fn entry(p: &Paths, id: &str, name: &str, cfg: &Value, managed: bool, ko: bool) -> Entry {
    let spec = &cfg["connection_file"];
    let typ = if !spec.is_null() {
        "JSON"
    } else if cfg["command"].is_string() {
        "STDIO"
    } else if cfg["type"] == "sse" {
        "SSE"
    } else if cfg["url"].is_string() || cfg["serverUrl"].is_string() || cfg["httpUrl"].is_string() {
        "HTTP"
    } else {
        "?"
    };
    let off = cfg["enabled"] == false || cfg["disabled"] == true;
    let oauth = cfg["env"].get("MCP_REMOTE_CONFIG_DIR").is_some();
    let mut auth = vec![];
    if spec.get("token").is_some() {
        auth.push(if spec.get("header").is_some() {
            "Custom header"
        } else {
            "Bearer"
        });
    }
    for (key, title) in [
        ("headersHelper", "Dynamic headers"),
        ("env_http_headers", "Env headers"),
        ("bearer_token_env_var", "Token variable"),
        ("oauth", "OAuth"),
        ("auth", "Auth config"),
        ("headers", "Custom headers"),
        ("http_headers", "Custom headers"),
    ] {
        if cfg
            .get(key)
            .is_some_and(|v| !v.is_null() && v != &json!({}) && v != "")
        {
            auth.push(title);
        }
    }
    if oauth {
        auth.push(if ko { "공유 OAuth" } else { "Shared OAuth" });
    }
    let mut extra = vec![];
    for (key, en, kr) in [
        ("env", "Environment variables", "환경 변수"),
        ("args", "Arguments", "인수"),
        ("enabled_tools", "Allowed tools", "허용 도구"),
        ("pinned_tools", "Pinned", "고정 도구"),
    ] {
        let n = cfg[key]
            .as_array()
            .map(Vec::len)
            .unwrap_or_else(|| vars(&cfg[key]).count());
        if n > 0 || key == "enabled_tools" && cfg[key].is_array() {
            extra.push(format!("{}  ·  {n}", if ko { kr } else { en }));
        }
    }
    for (key, en, kr) in [
        ("confirm_tools", "Per-call approval", "실행 전 승인"),
        ("disabled_tools", "Blocklist", "차단 목록"),
        ("read_tools", "Read filter", "읽기 필터"),
    ] {
        if cfg[key].as_array().is_some_and(|a| !a.is_empty()) {
            extra.push(if ko { kr } else { en }.to_string());
        }
    }
    let mut options = json!({});
    let mut policies = json!({});
    for (key, v) in vars(cfg) {
        if POLICIES.contains(&key.as_str())
            || matches!(
                key.as_str(),
                "toolExposure" | "exposure" | "omit_tools_from"
            )
        {
            if let Some(a) = v.as_array() {
                let set = a.iter().map(text).collect::<BTreeSet<_>>();
                policies[key] = json!(set);
            } else {
                policies[key] = v.clone();
            }
        } else if !matches!(
            key.as_str(),
            "type"
                | "url"
                | "serverUrl"
                | "httpUrl"
                | "command"
                | "args"
                | "env"
                | "env_vars"
                | "env_from"
                | "enabled"
                | "disabled"
                | "description"
                | "headers"
                | "http_headers"
                | "headersHelper"
                | "env_http_headers"
                | "bearer_token_env_var"
                | "auth"
                | "oauth"
                | "connection_file"
        ) {
            options[key] = v.clone();
        }
    }
    let target = if spec.is_object() {
        json!([spec["path"], spec["port"], spec["url"], spec["endpoint"]])
    } else if let Some(cmd) = cfg["command"].as_str() {
        json!(cmd.replace('/', "\\").to_lowercase())
    } else {
        json!([cfg["url"], cfg["serverUrl"], cfg["httpUrl"]])
    };
    let compare = json!({"general":[typ,target,cfg["description"],cfg["args"]],
        "env":[cfg["env"],cfg["env_vars"],cfg["env_from"],cfg["env_http_headers"],cfg["bearer_token_env_var"],auth,spec["token"],spec["header"]],
        "runtime":[off,options],"permissions":policies});
    let cat = if managed {
        Store::new(&p.profile(id), name, cfg).read(cfg)
    } else {
        None
    };
    let refreshed = cat
        .as_ref()
        .and_then(|c| chrono::DateTime::from_timestamp(c.timestamp as i64, 0))
        .map(|t| {
            t.with_timezone(&chrono::Local)
                .format("%Y-%m-%dT%H:%M:%S")
                .to_string()
        });
    let mut tools = cat
        .as_ref()
        .map(|c| c.tools.keys().collect::<Vec<_>>())
        .unwrap_or_default();
    tools.sort_by_key(|s| s.to_lowercase());
    let summary = json!({"managed":managed,"direct":!managed,"enabled":!off,"off":off,"type":typ,
        "dest":destination(cfg),"auth":auth.join(", "),"optionsSummary":extra,"isOauth":oauth,
        "toolsIndexed":cat.is_some(),"toolCount":cat.as_ref().map(|c|c.tools.len()),"tools":tools,
        "refreshedAt":refreshed,"stale":cat.is_some_and(|c|c.stale()),
        "revision":managed.then(||profiles::revision(cfg)),"config":managed.then(||profiles::display_config(cfg))});
    Entry { summary, compare }
}

fn row(name: &str, mut group: BTreeMap<String, Entry>, total: usize, ko: bool) -> Value {
    let keys = ["general", "env", "runtime", "permissions"];
    let first = &group.values().next().unwrap();
    let common = |k: &str| {
        if group.values().all(|e| e.summary[k] == first.summary[k]) {
            first.summary[k].clone()
        } else {
            json!("")
        }
    };
    let (typ, dest) = (common("type"), common("dest"));
    let sections = keys
        .iter()
        .filter(|k| group.values().any(|e| e.compare[**k] != first.compare[**k]))
        .copied()
        .collect::<Vec<_>>();
    let mut variants = vec![];
    let mut entries = json!({});
    let mut off = false;
    let mut managed = false;
    let count = group.len();
    let mut changed = BTreeSet::new();
    for e in group.values() {
        for (k, _) in vars(&e.compare["runtime"][1]).chain(vars(&e.compare["permissions"])) {
            if group.values().any(|o| {
                o.compare["runtime"][1].get(k) != e.compare["runtime"][1].get(k)
                    || o.compare["permissions"].get(k) != e.compare["permissions"].get(k)
            }) {
                changed.insert(k.clone());
            }
        }
    }
    for id in CLIENTS {
        let Some(entry) = group.remove(id) else {
            entries[id] = Value::Null;
            continue;
        };
        let index = variants
            .iter()
            .position(|v| v == &entry.compare)
            .unwrap_or_else(|| {
                variants.push(entry.compare);
                variants.len() - 1
            });
        let mut v = entry.summary;
        off |= v["off"] == true;
        managed |= v["managed"] == true;
        v["variant"] = char::from(b'A' + index as u8).to_string().into();
        let notes = changed
            .iter()
            .map(|k| {
                let field = &v["config"][k];
                match k.as_str() {
                    "startup_timeout_sec" | "tool_timeout_sec" if field.is_number() => format!(
                        "{}  ·  {field}s",
                        if k == "startup_timeout_sec" {
                            if ko {
                                "시작 제한 시간"
                            } else {
                                "Startup timeout"
                            }
                        } else if ko {
                            "호출 제한 시간"
                        } else {
                            "Call timeout"
                        }
                    ),
                    _ => format!(
                        "{}  ·  {k}",
                        if ko {
                            "옵션 차이"
                        } else {
                            "Option differs"
                        }
                    ),
                }
            })
            .collect::<Vec<_>>();
        v["notes"] = json!(notes);
        entries[id] = v;
    }
    json!({"name":name,"count":count,"totalClients":total,"missing":count<total,"hasDiffs":!sections.is_empty(),"diffSections":sections,
        "explanation":if ko{"같은 설정 문자는 비교한 설정이 같다는 뜻입니다."}else{"Same config letter means the compared settings match."},
        "anyOff":off,"managed":managed,"commonType":typ,"commonDest":dest,"entries":entries})
}
pub fn snapshot(p: &Paths, port: u16) -> Value {
    let mut clients = vec![];
    let mut rows: BTreeMap<String, BTreeMap<String, Entry>> = BTreeMap::new();
    let ko = p.language() == "ko";
    let mut ports = Ports::new(p);
    let mut total = 0;
    for id in CLIENTS {
        let profile = p.profile(id);
        let (mut connected, mut indexed, mut error) = (false, false, None);
        let mut entries = BTreeMap::new();
        let read_error = if ko {
            "설정 읽기 실패"
        } else {
            "Read failed"
        };
        if let Ok(native) = Native::read(p, id) {
            if let Some(reg) = native.registration() {
                connected = agents::managed(p, id, reg);
                indexed = connected && agents::is_indexed(id, reg);
                if !connected {
                    error = Some(if ko {
                        "등록된 게이트웨이 및 프로필 경로 확인"
                    } else {
                        "Check the registered gateway and profile paths"
                    });
                }
            }
            for (k, v) in native.entries {
                if k != GATE {
                    entries.insert(k, (v, false));
                }
            }
            if connected {
                match config::profile(&profile) {
                    Ok(servers) => {
                        for (name, cfg) in servers {
                            if let std::collections::btree_map::Entry::Vacant(e) =
                                entries.entry(name)
                            {
                                e.insert((cfg, true));
                            } else {
                                error = Some(if ko {
                                    "중복 항목"
                                } else {
                                    "Duplicate entry"
                                });
                            }
                        }
                    }
                    Err(_) => {
                        error = Some(read_error);
                        connected = false;
                        indexed = false;
                    }
                }
            }
        } else {
            error = Some(read_error);
        }
        total += usize::from(connected || !entries.is_empty());
        clients.push(json!({"id":id,"label":label(id),"color":(["#C16B41","#087967","#3574C6","#8263C8"][clients.len()]),
            "connected":connected,"indexed":indexed,"supportsIndexed":config::indexed(id),"configPath":p.native(id),"profilePath":profile,
            "error":error,"serverCount":entries.len()}));
        for (name, (cfg, managed)) in entries {
            ports.add(&name, id, &cfg);
            let e = entry(p, id, &name, &cfg, managed, ko);
            rows.entry(name).or_default().insert(id.into(), e);
        }
    }
    let servers = rows
        .into_iter()
        .map(|(k, v)| row(&k, v, total, ko))
        .collect::<Vec<_>>();
    json!({"version":VERSION,"port":port,"language":p.language(),"languagePreference":p.preference(),
        "checkedAt":chrono::Local::now().format("%H:%M:%S").to_string(),"clients":clients,"servers":servers,"ports":ports.report(ko)})
}

pub fn report(p: &Paths, client: &str, days: u64, suggestions: bool) -> Value {
    let mut unavailable = vec![];
    let mut rows = vec![];
    let mut totals = json!({"calls":0,"success":0,"errors":0,"uncertain":0});
    for id in CLIENTS {
        if client != "all" && id != client {
            continue;
        }
        if suggestions {
            if let Ok(choices) = profiles::choices(p, id, days) {
                for mut v in choices {
                    v["client"] = id.into();
                    v["clientLabel"] = label(id).into();
                    rows.push(v);
                }
            } else {
                unavailable.push(id);
            }
        } else if let Ok(stats) = usage::summary(&p.profile(id), days) {
            for (server, mut v) in stats {
                for key in ["calls", "success", "errors", "uncertain"] {
                    totals[key] = (totals[key].as_i64().unwrap_or_default()
                        + v[key].as_i64().unwrap_or_default())
                    .into();
                }
                v["client"] = id.into();
                v["clientLabel"] = label(id).into();
                v["server"] = if server == "(전체)" && p.language() == "en" {
                    "(All)".into()
                } else {
                    server.into()
                };
                rows.push(v);
            }
        } else {
            unavailable.push(id);
        }
    }
    if suggestions {
        rows.sort_by_key(|r| {
            (
                r["status"] != "Suggested",
                r["pinned"] != true,
                -r["discovered"].as_i64().unwrap_or(0),
                -r["calls"].as_i64().unwrap_or(0),
                r["size"].as_u64(),
            )
        });
        json!({"days":days,"suggestedCount":rows.iter().filter(|r|r["status"]=="Suggested").count(),"totalCount":rows.len(),"rows":rows,"unavailable":unavailable})
    } else {
        rows.sort_by_key(|r| -r["calls"].as_i64().unwrap_or_default());
        json!({"client":client,"days":days,"totals":totals,"rows":rows,"unavailable":unavailable})
    }
}
