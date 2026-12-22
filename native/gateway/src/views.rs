//! Per-session pages for explicitly reviewed reads. Ambiguous or annotated
//! responses are always returned unchanged. Page lookups never issue an RPC.
use panel_core::{
    Result,
    config::{text, valid_pointer, vars},
    json::parse,
};
use regex::Regex;
use serde_json::{Value, json};
use std::{
    collections::VecDeque,
    sync::LazyLock,
    time::{Duration, Instant},
};
use uuid::Uuid;

const CAPACITY: usize = 32 * 1024 * 1024;
const EXPIRED: &str = "Result expired or unavailable. No tool was called.";
pub const OPTIONS: [&str; 4] = ["select", "page_size", "cursor", "find"];
pub fn validate(args: &Value) -> Result<()> {
    if let Some(v) = args.get("select")
        && v.as_array().is_none_or(|a| {
            !(1..=32).contains(&a.len()) || a.iter().any(|p| !valid_pointer(text(p)))
        })
    {
        return Err("Use 1–32 JSON pointers, e.g. ['/version']. No call sent.".into());
    }
    if let Some(v) = args.get("page_size")
        && !v.as_u64().is_some_and(|n| (256..=16384).contains(&n))
    {
        return Err("page_size must be 256–16384 characters. No call sent.".into());
    }
    if let Some(v) = args.get("find")
        && !(1..=160).contains(&text(v).chars().count())
    {
        return Err("Expected a short literal search string. No call sent.".into());
    }
    if let Some(v) = args.get("cursor")
        && (!v.is_string() || text(v).len() > 100 || args.get("arguments").is_some())
    {
        return Err("Invalid cursor or unexpected arguments. No call sent.".into());
    }
    Ok(())
}
fn protected(v: &Value) -> bool {
    vars(v).any(|(k, v)| {
        matches!(
            k.to_lowercase().as_str(),
            "error"
                | "errors"
                | "warning"
                | "warnings"
                | "units"
                | "unit"
                | "source"
                | "sources"
                | "citations"
                | "iserror"
                | "truncated"
                | "nextcursor"
        ) || protected(v)
    }) || v.as_array().is_some_and(|a| a.iter().any(protected))
}

fn extract(result: &Value) -> Option<(&str, bool)> {
    if result["isError"] == true
        || vars(result)
            .any(|(k, _)| !matches!(k.as_str(), "content" | "isError" | "structuredContent"))
    {
        return None;
    }
    let [block] = result["content"].as_array()?.as_slice() else {
        return None;
    };
    if block["type"] != "text" || block.as_object()?.len() != 2 {
        return None;
    }
    let raw = block["text"].as_str()?;
    static WARN: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"(?im)^\s*(warning|error|경고|오류)\s*[:：]").unwrap());
    if raw.len() > CAPACITY || WARN.is_match(raw) {
        return None;
    }
    match parse(raw.as_bytes()) {
        Ok(doc) => {
            if protected(&doc) || result.get("structuredContent").is_some_and(|v| *v != doc) {
                return None;
            }
            // Do not coerce arbitrary-precision numeric literals during a read projection.
            if !exact_numbers(raw) {
                return None;
            }
            Some((raw, true))
        }
        Err(_) => {
            if result.get("structuredContent").is_some() || raw.trim_start().starts_with(['{', '['])
            {
                return None;
            }
            Some((raw, false))
        }
    }
}
fn exact_numbers(raw: &str) -> bool {
    static PARTS: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r#""(?:\\.|[^"\\])*"|-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?"#).unwrap()
    });
    PARTS.find_iter(raw).map(|m| m.as_str()).all(|part| {
        part.starts_with('"')
            || serde_json::from_str::<serde_json::Number>(part).is_ok_and(|n| n.to_string() == part)
    })
}
struct Item {
    key: String,
    scope: (Uuid, String),
    raw: String,
    json: bool,
    size: usize,
    until: Instant,
}
#[derive(Default)]
pub struct Pages {
    items: VecDeque<Item>,
    bytes: usize,
}
impl Pages {
    pub fn expire(&mut self) {
        while self
            .items
            .front()
            .is_some_and(|i| i.until <= Instant::now())
        {
            self.pop();
        }
    }
    fn pop(&mut self) {
        if let Some(i) = self.items.pop_front() {
            self.bytes -= i.raw.len();
        }
    }
    pub fn invalidate(&mut self, id: Uuid) {
        self.items.retain(|i| i.scope.0 != id);
        self.bytes = self.items.iter().map(|i| i.raw.len()).sum();
    }
    pub fn read(&mut self, id: Uuid, name: &str, args: &Value) -> Result<Value> {
        self.expire();
        let (key, pos) = text(&args["cursor"]).split_once('.').ok_or(EXPIRED)?;
        if pos.len() > 9 || !pos.bytes().all(|b| b.is_ascii_digit()) {
            return Err(EXPIRED.into());
        }
        let pos = pos.parse().map_err(|_| EXPIRED)?;
        let it = self
            .items
            .iter()
            .find(|it| it.key == key && it.scope.0 == id && it.scope.1 == name)
            .ok_or(EXPIRED)?;
        let transform = args.get("select").is_some() || args.get("find").is_some();
        let resume = (!transform).then_some((key, pos));
        self.render(
            it.scope.clone(),
            it.raw.clone(),
            it.json,
            args,
            it.size,
            resume,
        )
    }
    pub fn view(&mut self, id: Uuid, name: &str, args: &Value, result: &Value) -> Option<Value> {
        let (raw, is_json) = extract(result)?;
        self.render((id, name.into()), raw.into(), is_json, args, 4096, None)
            .ok()
    }
    fn render(
        &mut self,
        scope: (Uuid, String),
        mut raw: String,
        mut is_json: bool,
        args: &Value,
        default_size: usize,
        resume: Option<(&str, usize)>,
    ) -> Result<Value> {
        let size = args["page_size"]
            .as_u64()
            .map(|v| v as usize)
            .unwrap_or(default_size);
        if let Some(pointers) = args["select"].as_array() {
            if !is_json {
                return Err("Result is not JSON.".into());
            }
            let doc = parse(raw.as_bytes())?;
            let mut fields = json!({});
            let mut bytes = 0;
            for p in pointers {
                let field = doc
                    .pointer(text(p))
                    .ok_or("Field missing. Use the original result.")?;
                bytes += field.to_string().len();
                if bytes > CAPACITY {
                    return Err("Result exceeds memory limit.".into());
                }
                fields[text(p)] = field.clone();
            }
            raw = json!({"selected":fields}).to_string();
        }
        if let Some(find) = args["find"].as_str() {
            let needle = find.to_lowercase();
            let lines = raw
                .lines()
                .filter(|l| l.to_lowercase().contains(&needle))
                .collect::<Vec<_>>();
            raw = json!({"matchingLines":lines.len(),"lines":lines}).to_string();
            is_json = true;
        }
        let len = raw.chars().count();
        if len <= size && resume.is_none() && args.get("page_size").is_none() {
            return parse(raw.as_bytes());
        }
        let pos = resume.map_or(0, |(_, p)| p);
        if pos > len {
            return Err("Invalid result position.".into());
        }
        let end = len.min(pos + size);
        let part = raw.chars().skip(pos).take(size).collect::<String>();
        let mut page = json!({"text":part,"offset":pos,"totalChars":len,"more":end<len});
        if end < len {
            let key = if let Some((k, _)) = resume {
                k.to_owned()
            } else {
                if raw.len() > CAPACITY {
                    return Err("Result exceeds memory limit.".into());
                }
                self.expire();
                while self.bytes + raw.len() > CAPACITY || self.items.len() >= 64 {
                    self.pop();
                }
                let key = Uuid::new_v4().simple().to_string();
                self.bytes += raw.len();
                self.items.push_back(Item {
                    scope,
                    raw,
                    json: is_json,
                    size,
                    key: key.clone(),
                    until: Instant::now() + Duration::from_secs(300),
                });
                key
            };
            page["cursor"] = format!("{key}.{end}").into();
        }
        Ok(page)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn scope_and_safe_fallback() {
        let mut pages = Pages::default();
        let id = Uuid::new_v4();
        let response = |s: String| json!({"content":[{"type":"text","text":s}]});
        let view = json!({"page_size":256});
        for raw in [
            r#"{"warning":1}"#,
            r#"{"n":5,"n":6}"#,
            r#"{"n":1.00000000000000000001}"#,
            "경고: check",
        ] {
            assert!(
                pages
                    .view(id, "read", &view, &response(raw.into()))
                    .is_none()
            )
        }
        let first = pages
            .view(id, "read", &view, &response("한".repeat(300)))
            .unwrap();
        let more = json!({"cursor":first["cursor"]});
        assert!(pages.read(id, "other", &more).is_err());
        assert_eq!(
            pages.read(id, "read", &more).unwrap()["text"],
            "한".repeat(44)
        );
        pages.invalidate(id);
        assert!(pages.read(id, "read", &more).is_err());
    }
}
