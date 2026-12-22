//! Offline discovery and session-stable names. Hints never grant permission.
use crate::{
    Result,
    config::{Servers, contains, strings, text, vars},
    json::{hash, hash_bytes, legacy},
};
use regex::Regex;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::sync::LazyLock;

pub fn reviewed(server: &str, item: &Value) -> bool {
    let expected = match (server, text(&item["name"])) {
        ("fusion-local", "fusion_mcp_read") => "fd9e51fa9ad37ae2a7938114",
        ("appsandbox", "api_version") => "3e149ff26bb926b58faccc6f",
        ("brw", "catalog") => "f885af373d512bfb7da069b4",
        ("context7", "resolve-library-id") => "6df4a9fc183aaa1fbcb7dfb0",
        ("context7", "query-docs") => "13e27de3d97610e526e93d37",
        _ => return false,
    };
    hash(json!([item["description"], item["inputSchema"]]).to_string()).starts_with(expected)
}
fn simple(s: &str) -> bool {
    s.bytes()
        .all(|c| c.is_ascii_alphanumeric() || b"_-".contains(&c))
}
pub fn alias(server: &str, name: Option<&str>) -> String {
    let tool = name.unwrap_or("index_tools");
    let plain = format!("{server}__{tool}");
    if name.is_some()
        && !tool.is_empty()
        && !server.contains("__")
        && !tool.contains("__")
        && !server.ends_with('_')
        && !tool.starts_with('_')
        && plain.len() <= 48
        && simple(&plain)
    {
        return plain;
    }
    static ESCAPE: LazyLock<Regex> = LazyLock::new(|| Regex::new("[^A-Za-z0-9-]+").unwrap());
    let digest = hash(legacy(&json!([server, name])));
    let stem = ESCAPE.replace_all(&plain, "_");
    format!(
        "{}___{}",
        stem[..stem.len().min(29)].trim_matches('_'),
        &digest[..16]
    )
}
pub fn eligible(server: &str, cfg: &Value, item: &Value) -> bool {
    let name = text(&item["name"]);
    !server.contains("__")
        && !name.contains("__")
        && simple(server)
        && simple(name)
        && server.len() + name.len() + 2 <= 48
        && (contains(&cfg["read_tools"], name) || reviewed(server, item))
}
pub fn shortcut(server: &str, item: &Value) -> Value {
    json!({"name":format!("{server}__{}",text(&item["name"])),"description":text(&item["description"]),"inputSchema":item["inputSchema"]})
}
pub fn identity(key: &str, server: &str, item: &Value) -> [u8; 32] {
    hash_bytes(json!([key, shortcut(server, item)]).to_string())
}
fn terms(s: &str) -> Vec<String> {
    s.to_lowercase()
        .split(|c: char| !c.is_alphanumeric())
        .filter(|s| !s.is_empty())
        .map(|s| {
            match s {
                "퓨전" => "fusion",
                "문서" | "documents" => "document",
                "열린" => "open",
                "버전" => "version",
                "블렌더" => "blender",
                "카탈로그" => "catalog",
                "프로필" => "profiles",
                "가상머신" => "vm",
                "목록" => "list",
                "검색" => "search",
                "라이브러리" | "libraries" => "library",
                "앱샌드박스" => "appsandbox",
                "브라우저" => "browser",
                "스크린샷" => "screenshot",
                "데스크톱" => "desktop",
                other => other,
            }
            .to_owned()
        })
        .collect()
}
pub type Index = BTreeMap<String, (String, Servers)>;
pub fn ranked(index: &Index, query: &str) -> Vec<(String, String)> {
    if query.is_empty() {
        let mut names: Vec<_> = index
            .iter()
            .flat_map(|(s, (_, tools))| tools.keys().map(|k| (s.clone(), k.clone())))
            .collect();
        names.sort();
        return names;
    }
    let words: BTreeSet<_> = terms(query).into_iter().collect();
    let mut rows = vec![];
    let mut freq = HashMap::<String, u64>::new();
    let mut length = 0;
    for (server, (description, tools)) in index {
        for (name, t) in tools {
            let desc: String = text(&t["description"]).chars().take(4096).collect();
            let label = name.to_lowercase();
            let props = vars(&t["inputSchema"]["properties"])
                .map(|(k, _)| k.as_str())
                .collect::<Vec<_>>()
                .join(" ");
            let corpus = format!("{server} {label} {desc} {description} {props}");
            let mut counts = BTreeMap::new();
            let mut size = 0;
            for (v, weight) in [(&corpus, 1), (&label, 4), (server, 2)] {
                for word in terms(v) {
                    size += weight;
                    if words.contains(&word) {
                        *counts.entry(word).or_insert(0) += weight;
                    }
                }
            }
            for k in counts.keys() {
                *freq.entry(k.clone()).or_default() += 1;
            }
            length += size;
            rows.push((
                server,
                name,
                label,
                counts,
                size,
                corpus.to_lowercase().contains(query),
            ));
        }
    }
    let n = rows.len() as f64;
    let mut result = vec![];
    for (server, name, label, counts, size, literal) in rows {
        if !literal && counts.is_empty() {
            continue;
        }
        let rank = if label == query {
            0
        } else if label.starts_with(query) {
            1
        } else if label.contains(query) {
            2
        } else {
            3
        };
        let score = counts
            .iter()
            .map(|(w, c)| {
                let c = *c as f64;
                ((n + 1.) / (freq[w] as f64 + 0.5)).ln() * c * 2.2
                    / (c + 1.2 * (0.25 + 0.75 * size as f64 * n / length.max(1) as f64))
            })
            .sum::<f64>();
        result.push((rank, counts.len(), score, server, name));
    }
    result.sort_by(|a, b| {
        a.0.cmp(&b.0)
            .then(b.1.cmp(&a.1))
            .then(b.2.total_cmp(&a.2))
            .then(a.3.cmp(b.3))
            .then(a.4.cmp(b.4))
    });
    result
        .into_iter()
        .map(|(_, _, _, s, n)| (s.clone(), n.clone()))
        .collect()
}

pub fn hint(server: &str, item: &Value, q: &str) -> Value {
    let desc = text(&item["description"])
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ");
    let mut h = json!({"server":server,"name":item["name"],"summary":desc.chars().take(120).collect::<String>()});
    if q.is_empty() {
        return h;
    }
    let words = terms(q);
    if server == "fusion-local"
        && reviewed(server, item)
        && ["document", "open"]
            .iter()
            .all(|s| words.iter().any(|w| w == s))
        && words.iter().all(|w| {
            matches!(
                w.as_str(),
                "document"
                    | "open"
                    | "fusion"
                    | "local"
                    | "list"
                    | "all"
                    | "show"
                    | "currently"
                    | "조회"
            )
        })
    {
        h["summary"] = "List all open Fusion documents.".into();
        h["example"] = json!({"queryType":"document","operation":"open"});
        return h;
    }
    let schema = &item["inputSchema"];
    if schema["type"] != "object"
        || (!schema["properties"].is_null() && !schema["properties"].is_object())
        || (!schema["required"].is_null() && !schema["required"].is_array())
    {
        h["needsDetail"] = true.into();
        return h;
    }
    let mut complex = vars(schema).any(|(k, _)| {
        !matches!(
            k.as_str(),
            "type" | "properties" | "required" | "title" | "additionalProperties" | "$schema"
        )
    });
    let mut fields = Servers::new();
    for (k, v) in vars(&schema["properties"]) {
        if !v["type"].is_string() || matches!(text(&v["type"]), "object" | "array") {
            complex = true;
            continue;
        }
        if vars(v).any(|(k, _)| !matches!(k.as_str(), "type" | "title" | "default" | "enum")) {
            complex = true;
        }
        let mut field = v.get("enum").unwrap_or(&v["type"]).clone();
        if let Some(d) = v.get("default") {
            field = json!({"values":field,"default":d});
        }
        fields.insert(k.clone(), field);
    }
    if fields.len() <= 14 && serde_json::to_vec(&fields).is_ok_and(|s| s.len() <= 540) {
        h["inputs"] = Value::Object(fields);
        if schema["required"].as_array().is_some_and(|a| !a.is_empty()) {
            h["required"] = schema["required"].clone();
        }
    } else {
        complex = true;
    }
    if complex
        || desc.chars().count() > 120
        || (!schema["additionalProperties"].is_null() && schema["additionalProperties"] != false)
    {
        h["needsDetail"] = true.into();
    }
    h
}

pub fn check_args(item: &Value, args: &Value) -> Result<()> {
    let schema = &item["inputSchema"];
    if !args.is_object() {
        return Err("Expected an argument object.".into());
    }
    let missing = strings(&schema["required"])
        .filter(|k| args.get(k).is_none())
        .collect::<Vec<_>>();
    if !missing.is_empty() {
        return Err(format!(
            "Missing required arguments: {}. No call sent.",
            missing.join(", ").chars().take(200).collect::<String>()
        ));
    }
    for (k, value) in vars(args) {
        let Some(spec) = schema["properties"].get(k) else {
            if schema["additionalProperties"] == false
                && vars(&schema["patternProperties"]).next().is_none()
            {
                return Err("Unexpected argument. Check the tool schema. No call sent.".into());
            }
            continue;
        };
        if let Some(choices) = spec["enum"].as_array()
            && !choices.contains(value)
        {
            return Err(format!("Invalid choice for {k}. No call sent."));
        }
        let kind = text(&spec["type"]);
        if !match kind {
            "string" => value.is_string(),
            "integer" => value.as_f64().is_some_and(|v| v.fract() == 0.),
            "number" => value.is_number(),
            "object" => value.is_object(),
            "array" => value.is_array(),
            "boolean" => value.is_boolean(),
            "null" => value.is_null(),
            _ => true,
        } {
            return Err(format!("Expected {kind} for {k}. No call sent."));
        }
    }
    Ok(())
}

pub fn library(result: &Value, requested: &str) -> Option<String> {
    let blocks = result["content"].as_array()?;
    if result["isError"] == true || blocks.len() != 1 || blocks[0]["type"] != "text" {
        return None;
    }
    let raw = blocks[0]["text"].as_str()?;
    let mut titles = raw.lines().filter_map(|s| s.strip_prefix("- Title:"));
    let mut ids = raw
        .lines()
        .filter(|s| s.to_lowercase().contains("library id:"));
    if titles.next()?.trim().to_lowercase() != requested.trim().to_lowercase()
        || titles.next().is_some()
    {
        return None;
    }
    let id = ids
        .next()?
        .strip_prefix("- Context7-compatible library ID: ")?;
    let parts: Vec<_> = id.strip_prefix('/')?.split('/').collect();
    (ids.next().is_none()
        && parts.len() == 2
        && parts.iter().all(|s| {
            !matches!(*s, "" | "." | "..")
                && s.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
        }))
    .then(|| id.to_owned())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn routing() {
        assert_eq!(alias("hello", Some("world")), "hello__world");
        assert_ne!(alias("a_", Some("b")), alias("a", Some("_b")));
        assert_ne!(alias("a", None), alias("a", Some("index_tools")));
        assert!(alias("한글", Some(&"x".repeat(100))).len() <= 48);
    }
    #[test]
    fn avoid_ambiguous_execution() {
        let t = json!({"inputSchema":{"type":"object","properties":{"a":{"type":"number"}},"required":["a"],"additionalProperties":false}});
        assert!(check_args(&t, &json!({"a":true})).is_err());
        assert!(check_args(&t, &json!({"a":1,"b":2})).is_err());
        assert!(check_args(&t, &json!({"a":1})).is_ok());
    }
}
