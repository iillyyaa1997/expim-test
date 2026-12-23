"""SQLite connection, schema and transactions."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
SQL_DIR = BACKEND_DIR / "sql"
SCHEMA_PATH = APP_DIR / "schema.sql"

MARKETPLACES = {"ozon": "Ozon", "wb": "WB"}


def db_path() -> str:
    return os.environ.get("EXPIM_DB", str(BACKEND_DIR / "expim.db"))


def connect(path: str | None = None) -> sqlite3.Connection:
    # isolation_level=None: transactions are opened explicitly with transaction()
    conn = sqlite3.connect(path or db_path(), isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT INTO marketplaces(code, name) VALUES (?, ?) ON CONFLICT(code) DO NOTHING",
        MARKETPLACES.items(),
    )


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def load_sql(name: str) -> str:
    return (SQL_DIR / name).read_text(encoding="utf-8")
