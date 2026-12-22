//! Optimistic, staged updates for profiles and native client registrations.
//! All replacements are prepared before committing the first one.
use panel_core::{
    Result,
    paths::{linked, stage, write},
};
use std::{
    fs,
    path::{Path, PathBuf},
};
use tempfile::NamedTempFile;

const CONFLICT: &str = "Settings changed. Reload before saving.";
pub struct Change {
    pub path: PathBuf,
    pub before: Option<Vec<u8>>,
    pub after: Vec<u8>,
}
pub fn read(path: &Path) -> Result<Option<Vec<u8>>> {
    if linked(path) {
        return Err("Please review linked settings.".into());
    }
    match fs::read(path) {
        Ok(bytes) => Ok(Some(bytes)),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
        _ => Err("Cannot read settings.".into()),
    }
}
impl Change {
    fn verify(&self) -> Result<()> {
        if read(&self.path)? != self.before {
            return Err(CONFLICT.into());
        }
        Ok(())
    }
    fn stage(&self) -> Result<NamedTempFile> {
        self.verify()?;
        fs::create_dir_all(self.path.parent().ok_or("Invalid file path.")?)
            .map_err(|_| "Cannot create settings directory.")?;
        stage(&self.path, &self.after)
    }
    fn replace(&self, file: NamedTempFile) -> Result<()> {
        self.verify()?;
        if self.before.is_some() {
            file.persist(&self.path)
        } else {
            file.persist_noclobber(&self.path)
        }
        .map_err(|_| "Cannot save settings.")?;
        Ok(())
    }
    fn restore(&self) -> Result<()> {
        if read(&self.path)?.as_ref() != Some(&self.after) {
            return Err(CONFLICT.into());
        }
        if let Some(raw) = &self.before {
            write(&self.path, raw)
        } else {
            fs::remove_file(&self.path).map_err(|_| "Cannot roll back settings.".into())
        }
    }
}

pub fn commit(changes: &[Change]) -> Result<()> {
    let mut seen = std::collections::HashSet::new();
    if changes.iter().any(|c| !seen.insert(&c.path)) {
        return Err("Duplicate change.".into());
    }
    let files = changes
        .iter()
        .map(Change::stage)
        .collect::<Result<Vec<_>>>()?;
    for (n, (change, file)) in changes.iter().zip(files).enumerate() {
        if let Err(err) = change.replace(file) {
            let mut ok = true;
            for previous in changes[..n].iter().rev() {
                ok &= previous.restore().is_ok();
            }
            if !ok {
                return Err(
                    "Settings changed during rollback. Review the affected client registrations."
                        .into(),
                );
            }
            return Err(err);
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn concurrent_change_leaves_originals_intact() {
        let dir = tempfile::tempdir().unwrap();
        let paths = [dir.path().join("a"), dir.path().join("b")];
        let changes = paths
            .iter()
            .map(|path| Change {
                path: path.clone(),
                before: None,
                after: vec![1],
            })
            .collect::<Vec<_>>();
        fs::write(&paths[1], b"changed").unwrap();
        assert!(commit(&changes).is_err());
        assert!(!paths[0].exists());
        assert_eq!(fs::read(&paths[1]).unwrap(), b"changed");
    }
}
