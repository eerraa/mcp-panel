use panel_core::config::CLIENTS;
use serde_json::{Value, json};

pub type Result<T> = std::result::Result<T, ApiError>;
#[derive(Debug)]
pub struct ApiError {
    pub status: u16,
    pub field: Option<&'static str>,
    pub message: String,
}
impl ApiError {
    pub fn new(status: u16, msg: impl Into<String>) -> Self {
        Self {
            status,
            field: None,
            message: msg.into(),
        }
    }
    pub fn field(k: &'static str, msg: impl Into<String>) -> Self {
        Self {
            status: 400,
            field: Some(k),
            message: msg.into(),
        }
    }
    pub fn json(&self) -> Value {
        let mut value = json!({"ok":false,"error":self.message});
        if let Some(field) = self.field {
            value["field"] = field.into()
        }
        value
    }
}
impl From<String> for ApiError {
    fn from(e: String) -> Self {
        Self::new(400, e)
    }
}
impl From<&str> for ApiError {
    fn from(e: &str) -> Self {
        Self::new(400, e)
    }
}

pub fn client(s: &str) -> Result<&'static str> {
    CLIENTS
        .into_iter()
        .find(|c| *c == s)
        .ok_or_else(|| ApiError::field("client", "Select a supported client."))
}
pub fn selection(v: &Value, empty: bool) -> Result<Vec<&'static str>> {
    let err = || ApiError::field("clients", "Select valid clients without duplicates.");
    let list = v.as_array().ok_or_else(err)?;
    if list.is_empty() && !empty {
        return Err(err());
    }
    let mut selected = vec![];
    for item in list {
        let name = client(item.as_str().ok_or_else(err)?).map_err(|_| err())?;
        if selected.contains(&name) {
            return Err(err());
        }
        selected.push(name);
    }
    Ok(selected)
}
pub fn flag(body: &Value, key: &'static str, default: Option<bool>) -> Result<bool> {
    body.get(key)
        .map_or(default, Value::as_bool)
        .ok_or_else(|| ApiError::field(key, "Expected true or false."))
}
pub fn valid_name(name: &str) -> Result<&str> {
    if !panel_core::config::valid_name(name)
        || matches!(name, "mcp-panel" | "node_repl" | "." | "..")
    {
        Err(ApiError::field("name", "Choose a unique server name."))
    } else {
        Ok(name)
    }
}
