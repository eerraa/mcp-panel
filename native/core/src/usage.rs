//! Store daily counters only. Caller arguments and results stay in memory.
//! A busy, missing or read-only stats database must never break an MCP call.
use crate::{
    Result,
    config::{Servers, contains, enabled, text},
    discovery::{eligible, identity, shortcut},
    paths::{self, ensure_directory},
    store::{Store, database},
};
use chrono::{Days, Local};
use rusqlite::{Connection, OpenFlags, params};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, HashMap},
    path::Path,
    time::Duration,
};

pub type Key = [u8; 32];
pub fn key_hex(key: &Key) -> String {
    key.iter().map(|b| format!("{b:02x}")).collect()
}
pub enum Event<'a> {
    Invocation {
        millis: u64,
        response: Option<&'a Value>,
        activity: Option<(Key, bool, bool)>,
    },
    Discovery {
        detail: bool,
    },
    View {
        original: usize,
        delivered: usize,
    },
}
fn since(days: u64) -> String {
    (Local::now().date_naive() - Days::new(days - 1)).to_string()
}

fn write(profile: &Path, server: &str, event: Event<'_>) -> rusqlite::Result<()> {
    let path = database(profile);
    if ensure_directory(path.parent().unwrap()).is_err() || paths::linked(&path) {
        return Ok(());
    }
    let mut db = Connection::open(path)?;
    db.busy_timeout(Duration::from_millis(250))?;
    let tx = db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    tx.execute_batch("CREATE TABLE IF NOT EXISTS usage(day TEXT,server TEXT,calls INTEGER,uncertain INTEGER,errors INTEGER,ms INTEGER,bytes INTEGER,PRIMARY KEY(day,server));
        CREATE TABLE IF NOT EXISTS read_activity(day TEXT,key BLOB,calls INTEGER,discovered INTEGER,direct INTEGER,PRIMARY KEY(day,key));
        CREATE TABLE IF NOT EXISTS discovery(day TEXT,server TEXT,searches INTEGER,details INTEGER,PRIMARY KEY(day,server));
        CREATE TABLE IF NOT EXISTS views(day TEXT,server TEXT,pages INTEGER,delta INTEGER,PRIMARY KEY(day,server));")?;
    let day = since(1);
    match event {
        Event::Invocation {
            millis,
            response,
            activity,
        } => {
            let bytes = response.map_or(0, |r| r.to_string().len());
            let error = response.is_some_and(|r| r["isError"] == true);
            tx.execute("INSERT INTO usage VALUES(?1,?2,1,?3,?4,?5,?6) ON CONFLICT(day,server) DO UPDATE SET
                calls=calls+1,uncertain=uncertain+excluded.uncertain,errors=errors+excluded.errors,ms=ms+excluded.ms,bytes=bytes+excluded.bytes",
                params![day,server,response.is_none(),error,millis as i64,bytes as i64])?;
            if response.is_some()
                && !error
                && let Some((key, seen, pinned)) = activity
            {
                tx.execute("INSERT INTO read_activity VALUES(?1,?2,1,?3,?4) ON CONFLICT(day,key) DO UPDATE SET
                    calls=calls+1,discovered=discovered+excluded.discovered,direct=direct+excluded.direct", params![day,&key[..],seen,pinned])?;
            }
        }
        Event::Discovery { detail } => {
            tx.execute(
                "INSERT INTO discovery VALUES(?1,?2,?3,?4) ON CONFLICT(day,server) DO UPDATE SET
                searches=searches+excluded.searches,details=details+excluded.details",
                params![day, server, !detail, detail],
            )?;
        }
        Event::View {
            original,
            delivered,
        } => {
            tx.execute(
                "INSERT INTO views VALUES(?1,?2,1,?3) ON CONFLICT(day,server) DO UPDATE SET
                pages=pages+1,delta=delta+excluded.delta",
                params![day, server, original as i64 - delivered as i64],
            )?;
        }
    }
    let first = since(30);
    for t in ["usage", "views", "discovery", "read_activity"] {
        tx.execute(&format!("DELETE FROM {t} WHERE day < ?1"), [&first])?;
    }
    tx.commit()
}
pub fn record(profile: &Path, server: &str, event: Event<'_>) {
    let _ = write(profile, server, event);
}

fn open(profile: &Path) -> rusqlite::Result<Option<Connection>> {
    let path = database(profile);
    if !path.is_file() {
        return Ok(None);
    }
    let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
    db.busy_timeout(Duration::from_millis(300))?;
    Ok(Some(db))
}
fn exists(db: &Connection, t: &str) -> rusqlite::Result<bool> {
    db.query_row(
        "SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE type='table' AND name=?1)",
        [t],
        |r| r.get(0),
    )
}
pub fn summary(profile: &Path, days: u64) -> rusqlite::Result<BTreeMap<String, Value>> {
    let mut counters = BTreeMap::<String, [i64; 9]>::new();
    if let Some(db) = open(profile)? {
        for (table, fields, offset, n) in [
            (
                "usage",
                "sum(calls),sum(errors),sum(uncertain),sum(ms),sum(bytes)",
                0,
                5,
            ),
            ("views", "sum(pages),sum(delta)", 5, 2),
            ("discovery", "sum(searches),sum(details)", 7, 2),
        ] {
            if !exists(&db, table)? {
                continue;
            }
            let mut stmt = db.prepare(&format!(
                "SELECT server,{fields} FROM {table} WHERE day BETWEEN ?1 AND ?2 GROUP BY server"
            ))?;
            let mut rows = stmt.query([since(days), since(1)])?;
            while let Some(r) = rows.next()? {
                let row = counters.entry(r.get(0)?).or_default();
                for i in 0..n {
                    row[offset + i] = r.get(i + 1)?;
                }
            }
        }
    }
    Ok(counters.into_iter().map(|(k,[calls,e,u,ms,bytes,views,saved,searches,details])|(k,json!({
        "calls":calls,"success":calls-e-u,"errors":e,"uncertain":u,"averageMs":(ms as f64/(calls.max(1) as f64)).round() as i64,
        "rawKiB":bytes as f64/1024.0,"views":views,"savedKiB":saved as f64/1024.0,"searches":searches,"details":details
    }))).collect())
}

pub fn recommendations(
    profile: &Path,
    servers: &Servers,
    days: u64,
) -> rusqlite::Result<Vec<Value>> {
    let mut counts: HashMap<Key, [i64; 4]> = HashMap::new();
    if let Some(db) = open(profile)?
        && exists(&db, "read_activity")?
    {
        let mut stmt=db.prepare("SELECT key,sum(calls),count(*),sum(discovered),sum(direct) FROM read_activity WHERE day BETWEEN ?1 AND ?2 GROUP BY key")?;
        let mut rows = stmt.query([since(days), since(1)])?;
        while let Some(r) = rows.next()? {
            counts.insert(r.get(0)?, [r.get(1)?, r.get(2)?, r.get(3)?, r.get(4)?]);
        }
    }
    let estimates =
        paths::load(&database(profile).with_extension("o200k.json")).unwrap_or_default();
    let mut choices = vec![];
    for (name, cfg) in servers {
        if !enabled(cfg) {
            continue;
        }
        let store = Store::new(profile, name, cfg);
        let Some(cat) = store.read(cfg) else { continue };
        for item in cat.tools.values().filter(|t| eligible(name, cfg, t)) {
            let tool = text(&item["name"]);
            let key = identity(&store.fingerprint, name, item);
            let [calls, active, seen, direct] = counts.get(&key).copied().unwrap_or_default();
            let key = key_hex(&key);
            let pinned = contains(&cfg["pinned_tools"], tool);
            let size = shortcut(name, item).to_string().len() + 1;
            let status = if pinned {
                "Pinned"
            } else if cat.stale() {
                "Needs list refresh"
            } else if size > 1024 {
                "Large declaration"
            } else if calls < 5 || active < 2 {
                "Too few samples"
            } else if seen < 3 {
                "Rarely searched"
            } else {
                "Suggested"
            };
            choices.push(json!({"server":name,"tool":tool,"key":key,"calls":calls,"days":active,"discovered":seen,"direct":direct,
                "size":size,"tokens":estimates[&key].as_u64(),"pinned":pinned,"status":status}));
        }
    }
    Ok(choices)
}

/// SQLite online backup takes a consistent snapshot even with another client running.
pub fn migrate(profile: &Path, target: &Path, keys: &[(Key, Key)]) -> Result<()> {
    let path = database(profile);
    let dest = database(target);
    let err = "Unable to migrate usage totals.";
    if paths::linked(&path) || paths::linked(path.parent().ok_or(err)?) {
        return Err(err.into());
    }
    let estimates = path.with_extension("o200k.json");
    if !paths::linked(&estimates)
        && let Some(values) = paths::load(&estimates)
    {
        let mut migrated = json!({});
        for (old, new) in keys {
            if let Some(n) = values[key_hex(old)].as_u64().filter(|n| *n > 0) {
                migrated[key_hex(new)] = n.into();
            }
        }
        if migrated != json!({}) {
            paths::save(&dest.with_extension("o200k.json"), &migrated)?;
        }
    }
    if !path.is_file() {
        return Ok(());
    }
    let src =
        Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY).map_err(|_| err)?;
    src.backup(rusqlite::MAIN_DB, &dest, None)
        .map_err(|_| err)?;
    let mut db = Connection::open(dest).map_err(|_| err)?;
    if exists(&db, "read_activity").map_err(|_| err)? {
        let tx = db.transaction().map_err(|_| err)?;
        for (old, new) in keys {
            tx.execute(
                "UPDATE read_activity SET key=?1 WHERE key=?2",
                params![&new[..], &old[..]],
            )
            .map_err(|_| err)?;
        }
        tx.commit().map_err(|_| err)?;
    }
    Ok(())
}
