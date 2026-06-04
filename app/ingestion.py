import logging
from datetime import datetime, timezone
from app.models import StoreEvent, IngestRequest, IngestResponse
from app.db import get_db

logger = logging.getLogger("purplle.ingestion")

VALID_EVENT_TYPES = {
    "ENTRY", "EXIT", "ZONE_ENTER", "ZONE_EXIT", "ZONE_DWELL",
    "BILLING_QUEUE_JOIN", "BILLING_QUEUE_ABANDON", "REENTRY",
}


def validate_event(ev: StoreEvent) -> str | None:
    """Return error string or None if valid."""
    if not ev.event_id:
        return "missing event_id"
    if not ev.store_id:
        return "missing store_id"
    if not ev.visitor_id:
        return "missing visitor_id"
    if ev.event_type.upper() not in VALID_EVENT_TYPES:
        return f"unknown event_type: {ev.event_type}"
    try:
        datetime.fromisoformat(ev.timestamp.replace("Z", "+00:00"))
    except ValueError:
        return f"invalid timestamp: {ev.timestamp}"
    return None


async def ingest_events(req: IngestRequest) -> IngestResponse:
    accepted = rejected = duplicate = 0
    errors = []

    db = await get_db()
    try:
        for ev in req.events:
            err = validate_event(ev)
            if err:
                rejected += 1
                errors.append({"event_id": ev.event_id, "error": err})
                continue

            # Idempotency: skip if already exists
            cur = await db.execute(
                "SELECT 1 FROM events WHERE event_id = ?", (ev.event_id,)
            )
            if await cur.fetchone():
                duplicate += 1
                continue

            await db.execute(
                """INSERT INTO events
                   (event_id, store_id, camera_id, visitor_id, event_type,
                    timestamp, zone_id, dwell_ms, is_staff, confidence,
                    queue_depth, sku_zone, session_seq)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    ev.event_id, ev.store_id, ev.camera_id, ev.visitor_id,
                    ev.event_type.upper(), ev.timestamp,
                    ev.zone_id, ev.dwell_ms,
                    1 if ev.is_staff else 0, ev.confidence,
                    ev.metadata.queue_depth, ev.metadata.sku_zone,
                    ev.metadata.session_seq,
                ),
            )
            accepted += 1

        await db.commit()
    finally:
        await db.close()

    logger.info(f"ingest: accepted={accepted} rejected={rejected} duplicate={duplicate}")
    return IngestResponse(
        accepted=accepted, rejected=rejected, duplicate=duplicate, errors=errors
    )