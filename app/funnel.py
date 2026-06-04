from datetime import datetime, timezone, timedelta
from app.db import get_db
from app.models import FunnelResponse, FunnelStage


async def get_funnel(store_id: str, window_minutes: int = 1440) -> FunnelResponse:
    db = await get_db()
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=window_minutes)).isoformat()

    try:
        # Stage 1: unique entry sessions (customer only, no re-entry double count)
        cur = await db.execute(
            """SELECT COUNT(DISTINCT visitor_id) FROM events
               WHERE store_id=? AND event_type='ENTRY'
               AND is_staff=0 AND timestamp >= ?""",
            (store_id, cutoff),
        )
        entries = (await cur.fetchone())[0] or 0

        # Stage 2: visitors who entered any zone
        cur = await db.execute(
            """SELECT COUNT(DISTINCT visitor_id) FROM events
               WHERE store_id=? AND event_type='ZONE_ENTER'
               AND is_staff=0 AND timestamp >= ?""",
            (store_id, cutoff),
        )
        zone_visits = (await cur.fetchone())[0] or 0

        # Stage 3: visitors who reached billing queue
        cur = await db.execute(
            """SELECT COUNT(DISTINCT visitor_id) FROM events
               WHERE store_id=? AND event_type IN ('BILLING_QUEUE_JOIN','ZONE_ENTER')
               AND zone_id='BILLING' AND is_staff=0 AND timestamp >= ?""",
            (store_id, cutoff),
        )
        billing = (await cur.fetchone())[0] or 0

        # Stage 4: completed purchase (billing but NOT abandoned)
        cur = await db.execute(
            """SELECT COUNT(DISTINCT visitor_id) FROM events
               WHERE store_id=? AND event_type='BILLING_QUEUE_JOIN'
               AND is_staff=0 AND timestamp >= ?""",
            (store_id, cutoff),
        )
        queue_joins = (await cur.fetchone())[0] or 0

        cur = await db.execute(
            """SELECT COUNT(DISTINCT visitor_id) FROM events
               WHERE store_id=? AND event_type='BILLING_QUEUE_ABANDON'
               AND is_staff=0 AND timestamp >= ?""",
            (store_id, cutoff),
        )
        abandons = (await cur.fetchone())[0] or 0
        purchases = max(0, queue_joins - abandons)

    finally:
        await db.close()

    def drop(a, b):
        return round((1 - b / a) * 100, 1) if a > 0 else 0.0

    stages = [
        FunnelStage(stage="ENTRY",        count=entries,     drop_off_pct=drop(entries, zone_visits)),
        FunnelStage(stage="ZONE_VISIT",   count=zone_visits, drop_off_pct=drop(zone_visits, billing)),
        FunnelStage(stage="BILLING_QUEUE",count=billing,     drop_off_pct=drop(billing, purchases)),
        FunnelStage(stage="PURCHASE",     count=purchases,   drop_off_pct=0.0),
    ]
    return FunnelResponse(store_id=store_id, stages=stages)