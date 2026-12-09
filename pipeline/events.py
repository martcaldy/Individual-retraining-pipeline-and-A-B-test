import json
import random
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .data import SEED, STATE


def utc():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def database(write=False):
    STATE.mkdir(exist_ok=True)
    db = sqlite3.connect(STATE / "events.db", isolation_level=None, timeout=60)
    db.row_factory = sqlite3.Row
    try:
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        if write:
            db.commit()
    finally:
        db.close()


def init():
    with database() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
        CREATE TABLE IF NOT EXISTS experiments (
            id TEXT PRIMARY KEY, plan TEXT NOT NULL, status TEXT NOT NULL,
            weight INTEGER NOT NULL, arrivals INTEGER NOT NULL DEFAULT 0,
            clock_end TEXT, result TEXT);
        CREATE TABLE IF NOT EXISTS events (
            experiment TEXT, id TEXT, idx INTEGER, event_time TEXT, received TEXT,
            arm TEXT, version TEXT, features TEXT, probability REAL, action INTEGER,
            actual INTEGER, reaction TEXT, feedback_at TEXT, profit REAL,
            PRIMARY KEY(experiment,id));
        CREATE TABLE IF NOT EXISTS errors (
            ts TEXT, endpoint TEXT, message TEXT);
        """)


def assignment(index, weight):
    block, pos = divmod(index, 20)
    arms = ["A"] * weight + ["B"] * (20 - weight)
    random.Random(SEED + block).shuffle(arms)
    return arms[pos]


def lookup(db, exp):
    row = db.execute("SELECT * FROM experiments WHERE id=?", (exp,)).fetchone()
    if row is None:
        raise ValueError("Unknown experiment ID")
    return row
