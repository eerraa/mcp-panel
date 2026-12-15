"""Private daily aggregates. Never persist arguments, tool names or response contents."""
from contextlib import closing
from datetime import date, timedelta
import hashlib
import os
import sqlite3
import threading
import time

from transport import encode

_writer = threading.Lock()


def database(profile):
    key = hashlib.sha256(os.path.normcase(str(profile.resolve())).encode()).hexdigest()
    return profile.parent / ".panel-cache" / (key + ".sqlite3")


def record(profile, server, result, start, activity=None):
    """Only called for tools/call sent upstream. Metrics must not interrupt the reply."""
    try:
        elapsed = max(0, round((time.monotonic() - start) * 1000))
        path = database(profile)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        today = date.today()
        values = (today.isoformat(), server, int(result is None), int(bool(result and result.get("isError"))),
                  elapsed, len(encode(result)) if result else 0)
        with _writer, closing(sqlite3.connect(path, timeout=.5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS usage(
                day TEXT, server TEXT, calls INTEGER, uncertain INTEGER, errors INTEGER,
                ms INTEGER, bytes INTEGER, PRIMARY KEY(day,server))""")
            db.execute("""INSERT INTO usage VALUES(?,?,1,?,?,?,?)
                ON CONFLICT(day,server) DO UPDATE SET calls=calls+1,
                uncertain=uncertain+excluded.uncertain, errors=errors+excluded.errors,
                ms=ms+excluded.ms, bytes=bytes+excluded.bytes""", values)
            db.execute("DELETE FROM usage WHERE day < ?", ((today-timedelta(days=29)).isoformat(),))
            if activity and result is not None and not result.get("isError"):
                key,seen,pinned = activity
                db.execute("""CREATE TABLE IF NOT EXISTS read_activity(
                    day TEXT, key BLOB, calls INTEGER, discovered INTEGER, direct INTEGER,
                    PRIMARY KEY(day,key))""")
                db.execute("""INSERT INTO read_activity VALUES(?,?,1,?,?)
                    ON CONFLICT(day,key) DO UPDATE SET calls=calls+1,
                    discovered=discovered+excluded.discovered, direct=direct+excluded.direct""",
                    (today.isoformat(),key,seen,pinned))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='read_activity'").fetchone():
                db.execute("DELETE FROM read_activity WHERE day < ?", ((today-timedelta(days=29)).isoformat(),))
    except Exception:
        pass


def read_activity(profile, days):
    path = database(profile)
    if not path.is_file():
        return {}
    today = date.today()
    first = today - timedelta(days=days-1)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.3)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='read_activity'").fetchone():
            return {}
        return {key:(calls,active,seen,pinned) for key,calls,active,seen,pinned in db.execute(
            """SELECT key,sum(calls),count(*),sum(discovered),sum(direct) FROM read_activity
               WHERE day BETWEEN ? AND ? GROUP BY key""",(first.isoformat(),today.isoformat()))}


def saved(profile, server, original, delivered):
    """Measure JSON bytes only. Count all continuation pages against the initial reduction."""
    try:
        today = date.today()
        with _writer, closing(sqlite3.connect(database(profile),timeout=.5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS views(
                day TEXT, server TEXT, pages INTEGER, delta INTEGER, PRIMARY KEY(day,server))""")
            db.execute("""INSERT INTO views VALUES(?,?,1,?)
                ON CONFLICT(day,server) DO UPDATE SET pages=pages+1, delta=delta+excluded.delta""",
                (today.isoformat(),server,original-delivered))
            db.execute("DELETE FROM views WHERE day < ?", ((today-timedelta(days=29)).isoformat(),))
    except Exception:
        pass


def discovery(profile, server, detail):
    """Only the stdio MCP dispatch path records discovery. Offline measurements do not."""
    try:
        path = database(profile)
        path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        today = date.today()
        with _writer, closing(sqlite3.connect(path,timeout=.5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS discovery(
                day TEXT, server TEXT, searches INTEGER, details INTEGER, PRIMARY KEY(day,server))""")
            db.execute("""INSERT INTO discovery VALUES(?,?,?,?)
                ON CONFLICT(day,server) DO UPDATE SET searches=searches+excluded.searches,
                details=details+excluded.details""",(today.isoformat(),server,int(not detail),int(detail)))
            db.execute("DELETE FROM discovery WHERE day < ?", ((today-timedelta(days=29)).isoformat(),))
    except Exception:
        pass


def summary(profile, days=7):
    """Read an existing database only. Distinguish unavailable data from zero calls."""
    path = database(profile)
    if not path.is_file():
        return {}
    today = date.today()
    first = today - timedelta(days=days-1)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=.3)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        rows = {name: dict(calls=n, errors=e, uncertain=u, average_ms=round(ms/n), bytes=size,views=0,saved=0)
                for name, n, e, u, ms, size in db.execute("""
                    SELECT server, sum(calls), sum(errors), sum(uncertain), sum(ms), sum(bytes)
                    FROM usage WHERE day BETWEEN ? AND ? GROUP BY server""",
                    (first.isoformat(), today.isoformat()))} if 'usage' in tables else {}
        if "views" in tables:
            for name, pages, delta in db.execute("""
                    SELECT server,sum(pages),sum(delta) FROM views
                    WHERE day BETWEEN ? AND ? GROUP BY server""",(first.isoformat(),today.isoformat())):
                row = rows.setdefault(name,dict(calls=0, errors=0, uncertain=0, average_ms=0, bytes=0))
                row.update(views=pages,saved=delta)
        if "discovery" in tables:
            for name, searches, details in db.execute("""
                    SELECT server,sum(searches),sum(details) FROM discovery
                    WHERE day BETWEEN ? AND ? GROUP BY server""",(first.isoformat(),today.isoformat())):
                row = rows.setdefault(name,dict(calls=0,errors=0,uncertain=0,average_ms=0,bytes=0,views=0,saved=0))
                row.update(searches=searches,details=details)
        for row in rows.values():
            row.setdefault("searches",0)
            row.setdefault("details",0)
        return rows
