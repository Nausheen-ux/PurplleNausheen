# PROMPT: "Write async pytest tests for a FastAPI store metrics API. Test /events/ingest
# idempotency, /metrics returns correct visitor counts, conversion rate calculation,
# zero-purchase stores don't error, and /funnel has correct stage ordering."
# CHANGES MADE: Used in-memory SQLite via env var, added async fixtures with
# httpx.AsyncClient, fixed conversion rate edge case for zero visitors.

import pytest
import pytest_asyncio
import os
import uuid
from datetime import datetime, timezone

os.environ["DB_PATH"] = ":memory:"

import httpx
from app.main import app
from app.db import init_db


@pytest_asyncio.fixture
async def client():
    await init_db()
    async with httpx.AsyncClient(app=app, base_url="http://test") as c:
        yield c


def make_event(store_id="STORE_TEST", event_type="ENTRY", visitor_id=None,
               zone_id=None, is_staff=False, queue_depth=None):
    return {
        "event_id": str(uuid.uuid4()),
        "store_id": store_id,
        "camera_id": "CAM_TEST",
        "visitor_id": visitor_id or f"VIS_{uuid.uuid4().hex[:6]}",
        "event_type": event_type,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "zone_id": zone_id,
        "dwell_ms": 5000,
        "is_staff": is_staff,
        "confidence": 0.9,
        "metadata": {"queue_depth": queue_depth, "sku_zone": zone_id, "session_seq": 1},
    }


@pytest.mark.asyncio
async def test_ingest_accepts_events(client):
    events = [make_event() for _ in range(5)]
    r = await client.post("/events/ingest", json={"events": events})
    assert r.status_code == 200
    assert r.json()["accepted"] == 5


@pytest.mark.asyncio
async def test_ingest_idempotent(client):
    events = [make_event()]
    await client.post("/events/ingest", json={"events": events})
    r = await client.post("/events/ingest", json={"events": events})
    assert r.status_code == 200
    assert r.json()["duplicate"] == 1
    assert r.json()["accepted"] == 0


@pytest.mark.asyncio
async def test_metrics_zero_visitors(client):
    r = await client.get("/stores/STORE_EMPTY/metrics")
    assert r.status_code == 200
    data = r.json()
    assert data["unique_visitors"] == 0
    assert data["conversion_rate"] == 0.0


@pytest.mark.asyncio
async def test_metrics_counts_only_customers(client):
    store = "STORE_STAFF_TEST"
    events = [
        make_event(store, "ENTRY", is_staff=True),
        make_event(store, "ENTRY", is_staff=False),
        make_event(store, "ENTRY", is_staff=False),
    ]
    await client.post("/events/ingest", json={"events": events})
    r = await client.get(f"/stores/{store}/metrics")
    assert r.status_code == 200
    assert r.json()["unique_visitors"] == 2


@pytest.mark.asyncio
async def test_batch_limit(client):
    events = [make_event() for _ in range(501)]
    r = await client.post("/events/ingest", json={"events": events})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_funnel_stage_order(client):
    store = "STORE_FUNNEL"
    vid = f"VIS_{uuid.uuid4().hex[:6]}"
    events = [
        make_event(store, "ENTRY", visitor_id=vid),
        make_event(store, "ZONE_ENTER", visitor_id=vid, zone_id="SKINCARE"),
        make_event(store, "BILLING_QUEUE_JOIN", visitor_id=vid, zone_id="BILLING", queue_depth=1),
    ]
    await client.post("/events/ingest", json={"events": events})
    r = await client.get(f"/stores/{store}/funnel")
    assert r.status_code == 200
    stages = [s["stage"] for s in r.json()["stages"]]
    assert stages.index("ENTRY") < stages.index("BILLING_QUEUE")


@pytest.mark.asyncio
async def test_health_endpoint(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert "status" in r.json()


@pytest.mark.asyncio
async def test_heatmap_normalised(client):
    store = "STORE_HEAT"
    for zone in ["SKINCARE", "MAKEUP", "BILLING"]:
        for _ in range(25):
            await client.post("/events/ingest", json={"events": [
                make_event(store, "ZONE_ENTER", zone_id=zone)
            ]})
    r = await client.get(f"/stores/{store}/heatmap")
    assert r.status_code == 200
    scores = [z["normalised_score"] for z in r.json()["zones"]]
    assert max(scores) == 100.0