from datetime import datetime, timezone, timedelta
from app.db import get_db
from app.models import HealthResponse, HealthStore


async def get_health() -> HealthResponse:
    db = await get_db()
    stores = []
    stale_cutoff = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()

    try:
        cur = await db.execute(
            "SELECT store_id, MAX(timestamp) as last_ts FROM events GROUP BY store_id"
        )
        rows = await cur.fetchall()

        for row in rows:
            sid, last_ts = row[0], row[1]
            if last_ts is None:
                status = "NO_DATA"
            elif last_ts < stale_cutoff:
                status = "STALE_FEED"
            else:
                status = "OK"
            stores.append(HealthStore(store_id=sid, last_event_ts=last_ts, status=status))

    except Exception:
        pass
    finally:
        await db.close()

    overall = "OK"
    if any(s.status == "STALE_FEED" for s in stores):
        overall = "DEGRADED"
    if not stores:
        overall = "NO_DATA"

    return HealthResponse(status=overall, stores=stores)