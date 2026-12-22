//! Reject ambiguous input at configuration boundaries. Preserve object order for
//! tool fingerprints and support the exact legacy Python on-disk cache keys.
use serde::de::{self, Deserialize, Deserializer, MapAccess, SeqAccess, Visitor};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};
use std::fmt::{self, Write};

struct Unique(Value);
struct UniqueVisitor;
impl<'de> Deserialize<'de> for Unique {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        d.deserialize_any(UniqueVisitor)
    }
}

impl<'de> Visitor<'de> for UniqueVisitor {
    type Value = Unique;
    fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("JSON")
    }
    fn visit_unit<E>(self) -> Result<Unique, E> {
        Ok(Unique(Value::Null))
    }
    fn visit_bool<E>(self, v: bool) -> Result<Unique, E> {
        Ok(Unique(v.into()))
    }
    fn visit_i64<E>(self, v: i64) -> Result<Unique, E> {
        Ok(Unique(v.into()))
    }
    fn visit_u64<E>(self, v: u64) -> Result<Unique, E> {
        Ok(Unique(v.into()))
    }
    fn visit_f64<E>(self, v: f64) -> Result<Unique, E> {
        Ok(Unique(v.into()))
    }
    fn visit_str<E>(self, v: &str) -> Result<Unique, E> {
        Ok(Unique(v.into()))
    }
    fn visit_seq<A: SeqAccess<'de>>(self, mut s: A) -> Result<Unique, A::Error> {
        let mut a = vec![];
        while let Some(Unique(v)) = s.next_element()? {
            a.push(v);
        }
        Ok(Unique(Value::Array(a)))
    }
    fn visit_map<A: MapAccess<'de>>(self, mut m: A) -> Result<Unique, A::Error> {
        let mut map = Map::new();
        while let Some((k, Unique(v))) = m.next_entry::<String, Unique>()? {
            if map.insert(k, v).is_some() {
                return Err(de::Error::custom("Duplicate JSON key"));
            }
        }
        Ok(Unique(Value::Object(map)))
    }
}

pub fn parse(bytes: &[u8]) -> crate::Result<Value> {
    serde_json::from_slice::<Unique>(bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(bytes))
        .map(|v| v.0)
        .map_err(|_| "Invalid JSON or duplicate key.".into())
}

pub fn hash(data: impl AsRef<[u8]>) -> String {
    format!("{:x}", Sha256::digest(data))
}
pub fn hash_bytes(data: impl AsRef<[u8]>) -> [u8; 32] {
    Sha256::digest(data).into()
}

/// Python json.dumps(..., sort_keys=True), including its ASCII string escaping.
pub fn legacy(v: &Value) -> String {
    match v {
        Value::Object(obj) => {
            let mut pairs: Vec<_> = obj.iter().collect();
            pairs.sort_by_key(|(k, _)| *k);
            let parts: Vec<_> = pairs
                .into_iter()
                .map(|(k, v)| format!("{}: {}", legacy(&Value::from(k.as_str())), legacy(v)))
                .collect();
            format!("{{{}}}", parts.join(", "))
        }
        Value::Array(a) => format!("[{}]", a.iter().map(legacy).collect::<Vec<_>>().join(", ")),
        Value::String(_) => {
            let mut s = String::new();
            for unit in v.to_string().encode_utf16() {
                if unit < 127 {
                    s.push(unit as u8 as char)
                } else {
                    write!(s, "\\u{unit:04x}").unwrap()
                }
            }
            s
        }
        Value::Number(n) if n.is_f64() => {
            let s = format!("{:?}", n.as_f64().unwrap());
            if let Some((mantissa, exp)) = s.split_once('e') {
                format!("{mantissa}e{:+03}", exp.parse::<i32>().unwrap())
            } else {
                s
            }
        }
        _ => v.to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn keys_and_hashing() {
        assert!(parse(br#"{"a":{"a":1,"a":2}}"#).is_err());
        assert_eq!(
            legacy(&serde_json::json!({"b":"한글","a":[0.000001,"x"]})),
            r#"{"a": [1e-06, "x"], "b": "\ud55c\uae00"}"#
        );
    }
}
