"""Async SQLite connection pool for FastAPI."""

import os
import aiosqlite
from pathlib import Path

# In production: DB_PATH env var points to the mounted volume file.
# Locally: defaults to the governance.db one level above backend/.
DB_PATH = Path(os.environ.get("DB_PATH", str(Path(__file__).parent.parent / "governance.db")))

_db: aiosqlite.Connection | None = None


async def get_db() -> aiosqlite.Connection:
    global _db
    if _db is None:
        _db = await aiosqlite.connect(str(DB_PATH))
        await _db.execute("PRAGMA journal_mode=WAL")
        await _db.execute("PRAGMA synchronous=NORMAL")
        await _db.execute("PRAGMA cache_size=-32000")
        _db.row_factory = aiosqlite.Row
    return _db


async def close_db() -> None:
    global _db
    if _db is not None:
        await _db.close()
        _db = None
