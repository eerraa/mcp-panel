//! An installation owns one data directory. The OS home is only used for
//! agent registrations and for an explicit import of the previous edition.
use crate::{
    Result,
    json::{hash, parse},
};
use serde_json::Value;
use std::{
    env, fs,
    io::{self, Write},
    path::{Path, PathBuf},
};

#[derive(Clone)]
pub struct Paths {
    pub root: PathBuf,
    pub home: PathBuf,
}
impl Paths {
    pub fn current() -> Result<Self> {
        let exe = env::current_exe().map_err(|_| "Cannot locate executable.")?;
        let home = env::var_os(if cfg!(windows) { "USERPROFILE" } else { "HOME" })
            .map(PathBuf::from)
            .filter(|p| p.is_absolute())
            .ok_or("Cannot locate agent settings.")?;
        Ok(Self {
            root: exe.parent().ok_or("Invalid application path.")?.to_owned(),
            home,
        })
    }
    pub fn data(&self) -> PathBuf {
        self.root.join("data")
    }
    /// Distinguish two copies sharing a panel port without publishing paths.
    /// This is an instance label, not an authentication token.
    pub fn instance_id(&self) -> String {
        let mut key = self.root.as_os_str().as_encoded_bytes().to_vec();
        key.push(0);
        key.extend_from_slice(self.home.as_os_str().as_encoded_bytes());
        hash(key)
    }
    pub fn legacy(&self) -> PathBuf {
        self.home.join(".agents").join("mcp-panel")
    }
    pub fn profile(&self, client: &str) -> PathBuf {
        self.data().join("profiles").join(format!("{client}.json"))
    }
    pub fn gateway(&self) -> PathBuf {
        self.root.join(if cfg!(windows) {
            "mcp-panel-gateway.exe"
        } else {
            "mcp-panel-gateway"
        })
    }
    pub fn native(&self, client: &str) -> PathBuf {
        let name = match client {
            "claude" => ".claude.json",
            "codex" => ".codex/config.toml",
            "pi" => ".pi/agent/mcp.json",
            "antigravity" => ".gemini/config/mcp_config.json",
            _ => unreachable!("validated client ID"),
        };
        name.split('/').fold(self.home.clone(), |p, v| p.join(v))
    }
    pub fn prepare(&self) -> Result<()> {
        let p = self.data();
        private_directory(&p).map_err(
            |_| "Cannot create private data directory. Use a writable installation folder.",
        )?;
        for sub in ["profiles", "cache", "auth", "usage"] {
            ensure_directory(&p.join(sub))
                .map_err(|_| "Check data directory permissions and links.")?;
        }
        Ok(())
    }
    pub fn preference(&self) -> String {
        fs::read_to_string(self.data().join("language.txt"))
            .ok()
            .map(|s| s.trim().to_owned())
            .filter(|s| matches!(s.as_str(), "en" | "ko"))
            .unwrap_or_else(|| "system".into())
    }
    pub fn language(&self) -> &'static str {
        match self.preference().as_str() {
            "ko" => "ko",
            "en" => "en",
            #[cfg(windows)]
            _ if unsafe { windows_sys::Win32::Globalization::GetUserDefaultUILanguage() }
                & 0x3ff
                == 0x12 =>
            {
                "ko"
            }
            _ => "en",
        }
    }
}

pub fn linked(p: &Path) -> bool {
    let Ok(m) = p.symlink_metadata() else {
        return false;
    };
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        m.file_attributes() & 0x400 != 0
    }
    #[cfg(not(windows))]
    m.is_symlink()
}

pub fn ensure_directory(path: &Path) -> io::Result<()> {
    if !path.exists() {
        match fs::create_dir(path) {
            Ok(()) => (),
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => (),
            Err(e) => return Err(e),
        }
    }
    if linked(path) || !path.is_dir() {
        return Err(io::Error::other("Invalid data directory"));
    }
    Ok(())
}

/// A directory created on a shared drive must not inherit access for all users.
/// A pre-existing symlink, junction or regular file is never followed.
pub fn private_directory(path: &Path) -> io::Result<()> {
    if !path.exists() {
        #[cfg(unix)]
        let result = {
            use std::os::unix::fs::DirBuilderExt;
            fs::DirBuilder::new().mode(0o700).create(path)
        };
        #[cfg(windows)]
        let result = create_private_windows(path);
        if let Err(e) = result
            && e.kind() != io::ErrorKind::AlreadyExists
        {
            return Err(e);
        }
    }
    if linked(path) || !path.is_dir() {
        return Err(io::Error::other("Invalid private directory"));
    }
    Ok(())
}

#[cfg(windows)]
fn create_private_windows(path: &Path) -> io::Result<()> {
    use std::{os::windows::ffi::OsStrExt, ptr::null_mut};
    use windows_sys::Win32::{
        Foundation::{CloseHandle, LocalFree},
        Security::{
            Authorization::{
                ConvertSidToStringSidW, ConvertStringSecurityDescriptorToSecurityDescriptorW,
            },
            GetTokenInformation, SECURITY_ATTRIBUTES, TOKEN_QUERY, TOKEN_USER, TokenUser,
        },
        Storage::FileSystem::CreateDirectoryW,
        System::Threading::{GetCurrentProcess, OpenProcessToken},
    };
    let name: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
    // SAFETY: TOKEN_USER is aligned by the word array. Both allocated strings
    // are freed only after the API consuming them returns.
    unsafe {
        let mut token = null_mut();
        if OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut token) == 0 {
            return Err(io::Error::last_os_error());
        }
        let mut buf = [0usize; 128];
        let mut needed = 0;
        let ok = GetTokenInformation(
            token,
            TokenUser,
            buf.as_mut_ptr().cast(),
            size_of_val(&buf) as u32,
            &mut needed,
        );
        let err = io::Error::last_os_error();
        CloseHandle(token);
        if ok == 0 {
            return Err(err);
        }
        let user = &*buf.as_ptr().cast::<TOKEN_USER>();
        let mut sid = null_mut();
        if ConvertSidToStringSidW(user.User.Sid, &mut sid) == 0 {
            return Err(io::Error::last_os_error());
        }
        let mut len = 0;
        while *sid.add(len) != 0 {
            len += 1;
        }
        let id = String::from_utf16_lossy(std::slice::from_raw_parts(sid, len));
        LocalFree(sid.cast());
        let sddl: Vec<_> = format!("D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;{id})\0")
            .encode_utf16()
            .collect();
        let mut descriptor = null_mut();
        if ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl.as_ptr(),
            1,
            &mut descriptor,
            null_mut(),
        ) == 0
        {
            return Err(io::Error::last_os_error());
        }
        let attr = SECURITY_ATTRIBUTES {
            nLength: size_of::<SECURITY_ATTRIBUTES>() as u32,
            lpSecurityDescriptor: descriptor,
            bInheritHandle: 0,
        };
        let ok = CreateDirectoryW(name.as_ptr(), &attr);
        let err = io::Error::last_os_error();
        LocalFree(descriptor);
        if ok == 0 { Err(err) } else { Ok(()) }
    }
}

pub fn load(path: &Path) -> Option<Value> {
    parse(&fs::read(path).ok()?).ok()
}
pub fn save(path: &Path, value: &Value) -> Result<()> {
    write(
        path,
        &serde_json::to_vec(value).map_err(|_| "Invalid value.")?,
    )
}

/// Stage in the destination directory so replace is same-volume and never touches TEMP.
pub fn write(path: &Path, bytes: &[u8]) -> Result<()> {
    stage(path, bytes)?
        .persist(path)
        .map_err(|_| "Could not commit file.")?;
    Ok(())
}
pub fn stage(path: &Path, bytes: &[u8]) -> Result<tempfile::NamedTempFile> {
    let err = "Could not stage local settings.";
    let dir = path.parent().ok_or(err)?;
    if linked(path) || linked(dir) {
        return Err("Review linked configuration files first.".into());
    }
    let mut tmp = tempfile::Builder::new()
        .prefix(".mcp-panel-")
        .suffix(".tmp")
        .tempfile_in(dir)
        .map_err(|_| err)?;
    tmp.write_all(bytes)
        .and_then(|_| tmp.as_file().sync_all())
        .map_err(|_| err)?;
    Ok(tmp)
}
