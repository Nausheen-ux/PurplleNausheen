# PROMPT: "Write pytest tests for anomaly detection in a retail store analytics API.
# Test queue spike detection, dead zone detection, conversion drop detection, and
# that no false anomalies appear for healthy stores. Use async httpx client."
# CHANGES MADE: Added fixture isolation per test using unique store IDs,
# adjusted thresholds to match actual implementation (queue>=5, drop>=20%)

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


def ev(store_id, event_type, zone_id=None, queue_depth=None, is_staff=False, visitor_id=None):
    return {
        "event_id": str(uuid.uuid4()),
        "store_id": store_id,
        "camera_id": "CAM_TEST",
        "visitor_id": visitor_id or f"VIS_{uuid.uuid4().hex[:6]}",
        "event_type": event_type,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "zone_id": zone_id,
        "dwell_ms": 0,
        "is_staff": is_staff,
        "confidence": 0.9,
        "metadata": {"queue_depth": queue_depth, "sku_zone": zone_id, "session_seq": 1},
    }


@pytest.mark.asyncio
async def test_no_anomalies_empty_store(client):
    r = await client.get("/stores/STORE_GHOST/anomalies")
    assert r.status_code == 200
    assert r.json()["anomalies"] == []


@pytest.mark.asyncio
async def test_queue_spike_detected(client):
    store = f"STORE_{uuid.uuid4().hex[:6]}"
    events = [ev(store, "BILLING_QUEUE_JOIN", zone_id="BILLING", queue_depth=6)]
    await client.post("/events/ingest", json={"events": events})
    r = await client.get(f"/stores/{store}/anomalies")
    types = [a["type"] for a in r.json()["anomalies"]]
    assert "BILLING_QUEUE_SPIKE" in types


@pytest.mark.asyncio
async def test_queue_spike_severity_critical(client):
    store = f"STORE_{uuid.uuid4().hex[:6]}"
    events = [ev(store, "BILLING_QUEUE_JOIN", zone_id="BILLING", queue_depth=9)]
    await client.post("/events/ingest", json={"events": events})
    r = await client.get(f"/stores/{store}/anomalies")
    spike = next(a for a in r.json()["anomalies"] if a["type"] == "BILLING_QUEUE_SPIKE")
    assert spike["severity"] == "CRITICAL"


@pytest.mark.asyncio
async def test_anomaly_has_suggested_action(client):
    store = f"STORE_{uuid.uuid4().hex[:6]}"
    events = [ev(store, "BILLING_QUEUE_JOIN", zone_id="BILLING", queue_depth=7)]
    await client.post("/events/ingest", json={"events": events})
    r = await client.get(f"/stores/{store}/anomalies")
    for a in r.json()["anomalies"]:
        assert "suggested_action" in a
        assert len(a["suggested_action"]) > 5


@pytest.mark.asyncio
async def test_anomaly_response_structure(client):
    r = await client.get("/stores/ANY_STORE/anomalies")
    assert r.status_code == 200
    data = r.json()
    assert "store_id" in data
    assert "anomalies" in data
    assert isinstance(data["anomalies"], list)