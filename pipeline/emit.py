import uuid
import json
from datetime import datetime, timezone
from pathlib import Path

OUTPUT_DIR = Path("data/events_output")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def make_event(
    store_id: str,
    camera_id: str,
    visitor_id: str,
    event_type: str,
    timestamp: str,
    zone_id: str = None,
    dwell_ms: int = 0,
    is_staff: bool = False,
    confidence: float = 0.85,
    queue_depth: int = None,
    sku_zone: str = None,
    session_seq: int = 1,
) -> dict:
    return {
        "event_id": str(uuid.uuid4()),
        "store_id": store_id,
        "camera_id": camera_id,
        "visitor_id": visitor_id,
        "event_type": event_type,
        "timestamp": timestamp,
        "zone_id": zone_id,
        "dwell_ms": dwell_ms,
        "is_staff": is_staff,
        "confidence": confidence,
        "metadata": {
            "queue_depth": queue_depth,
            "sku_zone": sku_zone,
            "session_seq": session_seq,
        },
    }


def write_events(events: list, store_id: str, camera_id: str):
    out_file = OUTPUT_DIR / f"{store_id}_{camera_id}.jsonl"
    with open(out_file, "a") as f:
        for ev in events:
            f.write(json.dumps(ev) + "\n")
    print(f"[emit] Wrote {len(events)} events → {out_file}")


def load_all_events(directory: str = None) -> list:
    """Load all JSONL events from output directory."""
    d = Path(directory) if directory else OUTPUT_DIR
    events = []
    for f in d.glob("*.jsonl"):
        with open(f) as fh:
            for line in fh:
                line = line.strip()
                if line:
                    events.append(json.loads(line))
    return events