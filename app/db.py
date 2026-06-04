import aiosqlite
import os
from pathlib import Path

DB_PATH = os.environ.get("DB_PATH", "data/store_intelligence.db")
Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)


async def get_db():
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    return db


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            event_id     TEXT PRIMARY KEY,
            store_id     TEXT NOT NULL,
            camera_id    TEXT NOT NULL,
            visitor_id   TEXT NOT NULL,
            event_type   TEXT NOT NULL,
            timestamp    TEXT NOT NULL,
            zone_id      TEXT,
            dwell_ms     INTEGER DEFAULT 0,
            is_staff     INTEGER DEFAULT 0,
            confidence   REAL DEFAULT 0.85,
            queue_depth  INTEGER,
            sku_zone     TEXT,
            session_seq  INTEGER DEFAULT 1,
            ingested_at  TEXT DEFAULT (datetime('now'))
        );

        CREATE INDEX IF NOT EXISTS idx_events_store    ON events(store_id);
        CREATE INDEX IF NOT EXISTS idx_events_ts       ON events(timestamp);
        CREATE INDEX IF NOT EXISTS idx_events_visitor  ON events(visitor_id);
        CREATE INDEX IF NOT EXISTS idx_events_type     ON events(event_type);
        CREATE INDEX IF NOT EXISTS idx_events_zone     ON events(zone_id);

        CREATE TABLE IF NOT EXISTS pos_transactions (
            order_id     TEXT PRIMARY KEY,
            store_id     TEXT NOT NULL,
            order_ts     TEXT NOT NULL,
            amount       REAL
        );

        CREATE INDEX IF NOT EXISTS idx_pos_store ON pos_transactions(store_id);
        CREATE INDEX IF NOT EXISTS idx_pos_ts    ON pos_transactions(order_ts);
        """)
        await db.commit()
    print(f"[db] Initialised at {DB_PATH}")