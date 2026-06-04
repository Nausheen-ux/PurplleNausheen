from datetime import datetime, timezone, timedelta
from app.db import get_db
from app.models import StoreMetrics, ZoneMetric


async def get_store_metrics(store_id: str, window_minutes: int = 1440) -> StoreMetrics:
    db = await get_db()
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=window_minutes)).isoformat()

        # Unique customer visitors (exclude staff, exclude re-entry double-count)
        cur = await db.execute(
            """SELECT COUNT(DISTINCT visitor_id) FROM events
               WHERE store_id=? AND event_type='ENTRY'
               AND is_staff=0 AND timestamp >= ?""",
            (store_id, cutoff),
        )
        row = await cur.fetchone()
        unique_visitors = row[0] if row else 0

        # Conversion: visitors who reached BILLING zone
        cur = await db.execute(
            """SELECT COUNT(DISTINCT visitor_id) FROM events
               WHERE store_id=? AND zone_id='BILLING'
               AND is_staff=0 AND timestamp >= ?""",
            (store_id, cutoff),
        )
        row = await cur.fetchone()
        billing_visitors = row[0] if row else 0

        conversion_rate = (billing_visitors / unique_visitors) if unique_visitors > 0 else 0.0

        # Average dwell across all zones
        cur = await db.execute(
            """SELECT AVG(dwell_ms) FROM events
               WHERE store_id=? AND event_type IN ('ZONE_EXIT','ZONE_DWELL')
               AND is_staff=0 AND timestamp >= ?""",
            (store_id, cutoff),
        )
        row = await cur.fetchone()
        avg_dwell = row[0] or 0.0

        # Current queue depth (most recent billing event)
        cur = await db.execute(
            """SELECT queue_depth FROM events
               WHERE store_id=? AND zone_id='BILLING' AND queue_depth IS NOT NULL
               ORDER BY timestamp DESC LIMIT 1""",
            (store_id,),
        )
        row = await cur.fetchone()
        queue_depth = row[0] if row else 0

        # Abandonment rate
        cur = await db.execute(
            """SELECT COUNT(*) FROM events
               WHERE store_id=? AND event_type='BILLING_QUEUE_ABANDON'
               AND timestamp >= ?""",
            (store_id, cutoff),
        )
        row = await cur.fetchone()
        abandons = row[0] if row else 0

        cur = await db.execute(
            """SELECT COUNT(*) FROM events
               WHERE store_id=? AND event_type IN ('BILLING_QUEUE_JOIN','BILLING_QUEUE_ABANDON')
               AND timestamp >= ?""",
            (store_id, cutoff),
        )
        row = await cur.fetchone()
        total_queue = row[0] if row else 0
        abandonment_rate = (abandons / total_queue) if total_queue > 0 else 0.0

        # Per-zone stats
        cur = await db.execute(
            """SELECT zone_id, COUNT(*) as visits, AVG(dwell_ms) as avg_dwell
               FROM events
               WHERE store_id=? AND event_type IN ('ZONE_ENTER','ZONE_EXIT','ZONE_DWELL')
               AND is_staff=0 AND zone_id IS NOT NULL AND timestamp >= ?
               GROUP BY zone_id""",
            (store_id, cutoff),
        )
        zone_rows = await cur.fetchall()
        zones = [
            ZoneMetric(zone_id=r[0], visits=r[1], avg_dwell_ms=round(r[2] or 0, 1))
            for r in zone_rows
        ]

    finally:
        await db.close()

    return StoreMetrics(
        store_id=store_id,
        unique_visitors=unique_visitors,
        conversion_rate=round(conversion_rate, 4),
        avg_dwell_ms=round(avg_dwell, 1),
        queue_depth=queue_depth or 0,
        abandonment_rate=round(abandonment_rate, 4),
        zones=zones,
        window_minutes=window_minutes,
    )