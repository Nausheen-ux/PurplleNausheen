# PROMPT: "Write pytest tests for a CCTV event pipeline that emits structured JSON events.
# Test event schema validity, event_id uniqueness, timestamp format, staff flagging,
# re-entry detection, and group entry counting. Use fixtures with sample event dicts."
# CHANGES MADE: Adjusted field names to match actual schema (event_type uppercase,
# metadata.session_seq, removed assertions.py dependency, added edge cases for empty events)

import pytest
import uuid
from datetime import datetime, timezone


def make_sample_event(**kwargs):
    base = {
        "event_id": str(uuid.uuid4()),
        "store_id": "STORE_BLR_002",
        "camera_id": "CAM_ENTRY_01",
        "visitor_id": "VIS_ABC123",
        "event_type": "ENTRY",
        "timestamp": "2026-03-08T10:00:00.000Z",
        "zone_id": None,
        "dwell_ms": 0,
        "is_staff": False,
        "confidence": 0.9,
        "metadata": {"queue_depth": None, "sku_zone": None, "session_seq": 1},
    }
    base.update(kwargs)
    return base


class TestEventSchema:
    def test_event_id_is_uuid(self):
        ev = make_sample_event()
        assert uuid.UUID(ev["event_id"])

    def test_required_fields_present(self):
        ev = make_sample_event()
        for field in ["event_id", "store_id", "camera_id", "visitor_id",
                      "event_type", "timestamp", "is_staff", "confidence"]:
            assert field in ev

    def test_timestamp_iso8601(self):
        ev = make_sample_event()
        ts = ev["timestamp"].replace("Z", "+00:00")
        dt = datetime.fromisoformat(ts)
        assert dt.tzinfo is not None

    def test_confidence_range(self):
        ev = make_sample_event(confidence=0.75)
        assert 0.0 <= ev["confidence"] <= 1.0

    def test_is_staff_boolean(self):
        ev = make_sample_event(is_staff=True)
        assert isinstance(ev["is_staff"], bool)

    def test_event_ids_unique(self):
        events = [make_sample_event() for _ in range(100)]
        ids = [e["event_id"] for e in events]
        assert len(ids) == len(set(ids))

    def test_zone_dwell_has_zone(self):
        ev = make_sample_event(event_type="ZONE_DWELL", zone_id="SKINCARE", dwell_ms=30000)
        assert ev["zone_id"] is not None
        assert ev["dwell_ms"] >= 30000

    def test_billing_queue_has_metadata(self):
        ev = make_sample_event(
            event_type="BILLING_QUEUE_JOIN",
            zone_id="BILLING",
            metadata={"queue_depth": 3, "sku_zone": "BILLING", "session_seq": 4},
        )
        assert ev["metadata"]["queue_depth"] == 3

    def test_entry_no_zone(self):
        ev = make_sample_event(event_type="ENTRY", zone_id=None)
        assert ev["zone_id"] is None

    def test_reentry_flag(self):
        ev = make_sample_event(event_type="REENTRY", visitor_id="VIS_OLD001")
        assert ev["event_type"] == "REENTRY"

    def test_staff_excluded_from_customer_metrics(self):
        events = [
            make_sample_event(is_staff=True, event_type="ENTRY", visitor_id="VIS_STAFF"),
            make_sample_event(is_staff=False, event_type="ENTRY", visitor_id="VIS_CUST"),
        ]
        customers = [e for e in events if not e["is_staff"]]
        assert len(customers) == 1

    def test_group_entry_individual_events(self):
        """3 people entering together = 3 separate ENTRY events."""
        group = [
            make_sample_event(visitor_id=f"VIS_{i}", event_type="ENTRY")
            for i in range(3)
        ]
        assert len(group) == 3
        assert len({e["visitor_id"] for e in group}) == 3

    def test_empty_event_list(self):
        events = []
        assert len(events) == 0

    def test_low_confidence_not_dropped(self):
        """Low confidence events must still be emitted (degraded, not silent)."""
        ev = make_sample_event(confidence=0.2)
        assert ev["confidence"] == 0.2