//! Own only processes explicitly launched for this upstream. Descendants must
//! not hold stdout open indefinitely, even when the gateway itself is killed.
use panel_core::{
    Result,
    config::{strings, text, vars},
};
use serde_json::Value;
use std::{
    env,
    ffi::OsString,
    path::{Path, PathBuf},
    process::Stdio,
    time::Duration,
};
use tokio::{
    process::{Child, Command},
    time::timeout,
};

pub(crate) struct Owned {
    pub child: Child,
    _tree: Tree,
}

impl Owned {
    pub fn spawn(mut command: Command) -> Result<Self> {
        command
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .kill_on_drop(true);
        #[cfg(windows)]
        command.creation_flags(
            windows_sys::Win32::System::Threading::CREATE_NO_WINDOW
                | windows_sys::Win32::System::Threading::CREATE_SUSPENDED,
        );
        #[cfg(unix)]
        command.process_group(0);
        let mut child = command
            .spawn()
            .map_err(|_| "Cannot launch MCP process. Check the command and working directory.")?;
        match Tree::attach(&child) {
            Ok(tree) => Ok(Self { child, _tree: tree }),
            Err(_) => {
                let _ = child.start_kill();
                Err("Cannot supervise the MCP process tree.".into())
            }
        }
    }
    pub async fn stop(mut self) {
        // Closing the last stdin writer is the MCP shutdown handshake.
        self.child.stdin.take();
        if timeout(Duration::from_millis(850), self.child.wait())
            .await
            .is_err()
        {
            let _ = self.child.start_kill();
            let _ = timeout(Duration::from_millis(150), self.child.wait()).await;
        }
        // The private job closes here, including any grandchild with a pipe copy.
    }
}

const INHERITED: &[&str] = &[
    "SYSTEMROOT",
    "WINDIR",
    "HOME",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "PATH",
    "PATHEXT",
    "TMP",
    "TEMP",
    "TMPDIR",
    "COMSPEC",
    "SYSTEMDRIVE",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMW6432",
    "LOCALAPPDATA",
    "APPDATA",
    "USERNAME",
    "USER",
    "LANG",
    "LC_ALL",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "OS",
    "PUBLIC",
    "COMPUTERNAME",
    "XDG_RUNTIME_DIR",
    "DISPLAY",
    "SHELL",
];

pub fn command(cfg: &Value) -> Result<Command> {
    let resolved = panel_core::oauth::resolve(cfg)?;
    let cfg = resolved.as_ref().unwrap_or(cfg);
    let requested = Path::new(text(&cfg["command"]));
    let mut cmd = if cfg!(windows)
        && requested
            .file_name()
            .is_some_and(|s| s.eq_ignore_ascii_case("npx") || s.eq_ignore_ascii_case("npx.cmd"))
    {
        let dirs = if requested.is_absolute() {
            vec![requested.parent().unwrap_or(Path::new(".")).to_owned()]
        } else {
            env::split_paths(&env::var_os("PATH").unwrap_or_default()).collect()
        };
        let cli = PathBuf::from("node_modules/npm/bin/npx-cli.js");
        if let Some(dir) = dirs
            .iter()
            .find(|p| p.join("node.exe").is_file() && p.join(&cli).is_file())
        {
            let mut npx = Command::new(dir.join("node.exe"));
            npx.arg(dir.join(cli));
            npx
        } else {
            Command::new(requested)
        }
    } else {
        Command::new(requested)
    };
    cmd.args(strings(&cfg["args"])).env_clear();
    if let Some(cwd) = cfg["cwd"].as_str() {
        cmd.current_dir(cwd);
    }
    for (key, value) in env::vars_os() {
        if INHERITED.contains(&key.to_string_lossy().to_ascii_uppercase().as_str()) {
            cmd.env(key, value);
        }
    }
    for k in strings(&cfg["env_vars"]) {
        if let Some(v) = env::var_os(k) {
            cmd.env(k, v);
        }
    }
    for (k, var) in vars(&cfg["env_from"]) {
        let v: OsString =
            env::var_os(text(var)).ok_or("A required environment variable is missing.")?;
        cmd.env(k, v);
    }
    for (k, v) in vars(&cfg["env"]) {
        cmd.env(k, text(v));
    }
    Ok(cmd)
}

#[cfg(unix)]
struct Tree(i32);
#[cfg(unix)]
impl Tree {
    fn attach(child: &Child) -> std::io::Result<Self> {
        Ok(Self(child.id().ok_or(std::io::ErrorKind::NotFound)? as i32))
    }
}
#[cfg(unix)]
impl Drop for Tree {
    fn drop(&mut self) {
        // SAFETY: process_group(0) made the spawned child leader of a fresh group.
        unsafe {
            libc::kill(-self.0, libc::SIGKILL);
        }
    }
}

#[cfg(windows)]
use windows::Tree;
#[cfg(windows)]
pub use windows::guard_gateway;

#[cfg(windows)]
mod windows {
    use std::{
        io,
        os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle},
        ptr::null,
    };
    use tokio::process::Child;
    use windows_sys::Win32::{
        Foundation::{HANDLE, INVALID_HANDLE_VALUE},
        System::{
            Diagnostics::ToolHelp::*,
            JobObjects::*,
            Threading::{GetCurrentProcess, OpenThread, ResumeThread, THREAD_SUSPEND_RESUME},
        },
    };
    pub(super) struct Tree {
        _job: OwnedHandle,
    }
    fn owned(handle: HANDLE) -> io::Result<OwnedHandle> {
        if handle.is_null() || handle == INVALID_HANDLE_VALUE {
            return Err(io::Error::last_os_error());
        }
        // SAFETY: called only with a fresh, valid handle returned by the Win32 APIs below.
        Ok(unsafe { OwnedHandle::from_raw_handle(handle) })
    }
    fn job_for(process: HANDLE) -> io::Result<OwnedHandle> {
        // SAFETY: process is borrowed from Child or the current-process pseudo
        // handle. The new job handle is private and never inherited by a child.
        unsafe {
            let job = owned(CreateJobObjectW(null(), null()))?;
            let mut info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            if SetInformationJobObject(
                job.as_raw_handle(),
                JobObjectExtendedLimitInformation,
                (&raw const info).cast(),
                size_of_val(&info) as u32,
            ) == 0
                || AssignProcessToJobObject(job.as_raw_handle(), process) == 0
            {
                return Err(io::Error::last_os_error());
            }
            Ok(job)
        }
    }

    /// Only for the standalone gateway. A child belongs to the outer job at
    /// birth, even if the agent kills us between CreateProcess and assigning
    /// its individual server job. The OS releases the static handle on exit.
    /// The panel must never attach itself: it also opens the user's browser.
    pub fn guard_gateway() -> panel_core::Result<()> {
        use std::sync::OnceLock;
        static LIFETIME: OnceLock<io::Result<OwnedHandle>> = OnceLock::new();
        LIFETIME
            .get_or_init(|| job_for(unsafe { GetCurrentProcess() }))
            .as_ref()
            .map(|_| ())
            .map_err(|_| "Cannot supervise gateway descendants.".into())
    }

    impl Tree {
        pub(super) fn attach(child: &Child) -> io::Result<Self> {
            let pid = child.id().ok_or(io::ErrorKind::NotFound)?;
            let process = child.raw_handle().ok_or(io::ErrorKind::NotFound)?;
            // SAFETY: all handles are owned for the entire call. The child is
            // suspended until the non-inheritable job is attached, so it cannot
            // launch an untracked descendant before assignment. std::process
            // closes the primary thread handle, hence the lookup by child PID.
            unsafe {
                let job = job_for(process)?;
                let threads = owned(CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0))?;
                let mut thread = THREADENTRY32 {
                    dwSize: size_of::<THREADENTRY32>() as u32,
                    ..Default::default()
                };
                let mut found = Thread32First(threads.as_raw_handle(), &mut thread);
                while found != 0 {
                    if thread.th32OwnerProcessID == pid {
                        let h = owned(OpenThread(THREAD_SUSPEND_RESUME, 0, thread.th32ThreadID))?;
                        if ResumeThread(h.as_raw_handle()) == u32::MAX {
                            return Err(io::Error::last_os_error());
                        }
                        return Ok(Self { _job: job });
                    }
                    found = Thread32Next(threads.as_raw_handle(), &mut thread);
                }
                Err(io::ErrorKind::NotFound.into())
            }
        }
    }
}
