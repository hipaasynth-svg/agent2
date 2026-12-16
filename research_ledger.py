"""Single-host ledger for provisioned durable volumes. Never bootstrap on request."""
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

LIMIT = 20_000_000  # micro USD
ZONE = ZoneInfo("America/Chicago")


def provision(path):
    """Explicit offline installation only. Never overwrite or recreate a missing runtime ledger."""
    path = Path(path)
    if os.getenv("VERCEL") or not path.is_absolute():
        raise RuntimeError("Persistent single-host volume required")
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE charges (
                request_id TEXT PRIMARY KEY NOT NULL, month TEXT NOT NULL, provider TEXT NOT NULL,
                bound INTEGER NOT NULL CHECK(bound BETWEEN 1 AND 20000000),
                actual INTEGER CHECK(actual BETWEEN 0 AND bound)
            ) STRICT;
            CREATE INDEX by_month ON charges(month);
        """)


@contextmanager
def transaction(path):
    if os.getenv("VERCEL") or not Path(path).is_absolute():
        raise RuntimeError("Persistent single-host volume required")
    with closing(sqlite3.connect(Path(path).as_uri() + "?mode=rw", uri=True, timeout=10)) as db, db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        yield db


def summary(db, month):
    paid, pending = db.execute("""
        SELECT coalesce(sum(actual),0), coalesce(sum(CASE WHEN actual IS NULL THEN bound END),0)
        FROM charges WHERE month=?
    """, (month,)).fetchone()
    total = paid + pending
    return {"month": month, "spent_microusd": paid, "reserved_microusd": pending,
            "remaining_microusd": LIMIT - total,
            "warnings_usd": [n for n in (10, 15, 18) if total >= n * 1_000_000]}


def reserve(path, request_id, provider, upper_bound):
    if type(upper_bound) is not int or upper_bound <= 0 or not request_id or not provider:
        raise ValueError("Missing identity or price ceiling")
    with transaction(path) as db:
        month = datetime.now(ZONE).strftime("%Y-%m")
        if upper_bound > summary(db, month)["remaining_microusd"]:
            raise PermissionError("Monthly research ceiling exceeded")
        db.execute("INSERT INTO charges VALUES (?,?,?,?,NULL)", (request_id, month, provider, upper_bound))
        return summary(db, month)


def reconcile(path, request_id, actual):
    """Unknown costs stay fully reserved, including ambiguous network failures."""
    if type(actual) is not int or actual < 0:
        raise ValueError("Invalid actual cost")
    with transaction(path) as db:
        query = "SELECT month, bound, actual FROM charges WHERE request_id=?"
        row = db.execute(query, (request_id,)).fetchone()
        if not row or actual > row[1] or row[2] not in (None, actual):
            raise ValueError("Unknown, over-bound or conflicting settlement")
        db.execute("UPDATE charges SET actual=? WHERE request_id=?", (actual, request_id))
        return summary(db, row[0])


def require_paid_backend():
    """No deployment currently has a verified shared ledger and bounded provider transport."""
    raise PermissionError("Paid research requires a shared ledger and verified provider pricing")
