import sqlite3
from contextlib import contextmanager
from pathlib import Path
import os
# ...
DB_PATH = Path(os.getenv("DB_PATH", Path(__file__).parent / "reader.db"))



@contextmanager
def get_db():
    """Bazaga ulanadi, ish tugagach saqlaydi va ulanishni yopadi."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row          # natijani dict kabi o'qish uchun
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created       REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token   TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS notebooks (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name    TEXT NOT NULL,
    created REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    notebook_id INTEGER NOT NULL REFERENCES notebooks(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL CHECK (kind IN ('word', 'sentence')),
    text        TEXT NOT NULL,
    meaning     TEXT NOT NULL,
    context     TEXT,
    source_url  TEXT,
    created     REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS reviews (
    item_id  INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    reps     INTEGER NOT NULL DEFAULT 0,
    interval INTEGER NOT NULL DEFAULT 0,
    ease     REAL    NOT NULL DEFAULT 2.5,
    due      REAL    NOT NULL
);

CREATE TABLE IF NOT EXISTS cache (
    key       TEXT PRIMARY KEY,
    value     TEXT NOT NULL,
    last_used REAL NOT NULL,
    expires   REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_items_notebook  ON items(notebook_id);
CREATE INDEX IF NOT EXISTS idx_reviews_due     ON reviews(due);
CREATE INDEX IF NOT EXISTS idx_cache_last_used ON cache(last_used);
"""


def init_db():
    with get_db() as db:
        db.execute("PRAGMA journal_mode=WAL")   # o'qish va yozish bir-birini to'smaydi
        db.executescript(SCHEMA)
