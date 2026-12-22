//! Shared on-disk and wire contracts. Errors exposed to clients never contain
//! raw configuration, command lines, upstream stderr or authentication values.
pub mod config;
pub mod discovery;
pub mod json;
pub mod oauth;
pub mod paths;
pub mod store;
pub mod usage;

pub const VERSION: &str = env!("CARGO_PKG_VERSION");

pub type Result<T> = std::result::Result<T, String>;
