//! MCP transport and gateway sessions.
pub mod approval;
mod process;
pub mod router;
pub mod scheduler;
mod server;
pub mod transport;
mod views;
#[cfg(windows)]
pub use process::guard_gateway;
pub use server::refresh;
