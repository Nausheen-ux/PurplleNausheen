from datetime import datetime, timezone, timedelta
from app.db import get_db
from app.models import AnomalyResponse, Anomaly


async def get_anomalies(store_id: str) -> AnomalyResponse:
    db = await get_db()
    anomalies = []
    now = datetime.now(timezone.utc)
    now_str = now.isoformat()

    try:
        # 1. BILLING_QUEUE_SPIKE: queue_depth > 5 in last 10 min
        cutoff_10 = (now - timedelta(minutes=10)).isoformat()
        cur = await db.execute(
            """SELECT MAX(queue_depth) FROM events
               WHERE store_id=? AND zone_id='BILLING'
               AND queue_depth IS NOT NULL AND timestamp >= ?""",
            (store_id, cutoff_10),
        )
        row = await cur.fetchone()
        max_q = row[0] if row and row[0] else 0
        if max_q >= 5:
            anomalies.append(Anomaly(
                type="BILLING_QUEUE_SPIKE",
                severity="CRITICAL" if max_q >= 8 else "WARN",
                description=f"Queue depth reached {max_q} in last 10 minutes",
                suggested_action="Open additional billing counter or redirect customers",
                detected_at=now_str,
            ))

        # 2. DEAD_ZONE: a zone with zero visits in 30 min (but store has traffic)
        cutoff_30 = (now - timedelta(minutes=30)).isoformat()
        cur = await db.execute(
            """SELECT COUNT(*) FROM events
               WHERE store_id=? AND is_staff=0 AND timestamp >= ?""",
            (store_id, cutoff_30),
        )
        has_traffic = (await cur.fetchone())[0] > 0

        if has_traffic:
            known_zones = ["SKINCARE", "MAKEUP", "FRAGRANCE", "HAIRCARE", "BILLING"]
            cur = await db.execute(
                """SELECT DISTINCT zone_id FROM events
                   WHERE store_id=? AND is_staff=0
                   AND zone_id IS NOT NULL AND timestamp >= ?""",
                (store_id, cutoff_30),
            )
            active_zones = {r[0] for r in await cur.fetchall()}
            for z in known_zones:
                if z not in active_zones:
                    anomalies.append(Anomaly(
                        type="DEAD_ZONE",
                        severity="INFO",
                        description=f"Zone {z} had zero visits in the last 30 minutes",
                        suggested_action=f"Check if {z} display is visible; consider repositioning signage",
                        detected_at=now_str,
                    ))

        # 3. CONVERSION_DROP: compare last 60 min vs prior 60 min
        cutoff_60 = (now - timedelta(minutes=60)).isoformat()
        cutoff_120 = (now - timedelta(minutes=120)).isoformat()

        async def conversion_in_window(start, end):
            cur = await db.execute(
                """SELECT COUNT(DISTINCT visitor_id) FROM events
                   WHERE store_id=? AND event_type='ENTRY' AND is_staff=0
                   AND timestamp BETWEEN ? AND ?""",
                (store_id, start, end),
            )
            v = (await cur.fetchone())[0] or 0
            cur = await db.execute(
                """SELECT COUNT(DISTINCT visitor_id) FROM events
                   WHERE store_id=? AND zone_id='BILLING' AND is_staff=0
                   AND timestamp BETWEEN ? AND ?""",
                (store_id, start, end),
            )
            b = (await cur.fetchone())[0] or 0
            return b / v if v > 0 else None

        curr_conv = await conversion_in_window(cutoff_60, now_str)
        prev_conv = await conversion_in_window(cutoff_120, cutoff_60)

        if curr_conv is not None and prev_conv is not None and prev_conv > 0:
            drop_pct = (prev_conv - curr_conv) / prev_conv * 100
            if drop_pct >= 20:
                anomalies.append(Anomaly(
                    type="CONVERSION_DROP",
                    severity="CRITICAL" if drop_pct >= 40 else "WARN",
                    description=f"Conversion dropped {drop_pct:.1f}% vs prior hour",
                    suggested_action="Review staffing, checkout queue, and promotional messaging",
                    detected_at=now_str,
                ))

        # 4. HIGH_ABANDONMENT: abandonment rate > 30% in last 60 min
        cur = await db.execute(
            """SELECT COUNT(*) FROM events
               WHERE store_id=? AND event_type='BILLING_QUEUE_ABANDON'
               AND timestamp >= ?""",
            (store_id, cutoff_60),
        )
        abands = (await cur.fetchone())[0] or 0
        cur = await db.execute(
            """SELECT COUNT(*) FROM events
               WHERE store_id=? AND event_type IN ('BILLING_QUEUE_JOIN','BILLING_QUEUE_ABANDON')
               AND timestamp >= ?""",
            (store_id, cutoff_60),
        )
        total_q = (await cur.fetchone())[0] or 0
        if total_q > 0 and abands / total_q >= 0.3:
            anomalies.append(Anomaly(
                type="HIGH_ABANDONMENT",
                severity="WARN",
                description=f"{abands}/{total_q} customers abandoned billing queue",
                suggested_action="Reduce wait time; consider express checkout",
                detected_at=now_str,
            ))

    finally:
        await db.close()

    return AnomalyResponse(store_id=store_id, anomalies=anomalies)