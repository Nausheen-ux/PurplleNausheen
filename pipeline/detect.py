"""
Main detection pipeline using YOLOv8 (CPU mode).
Processes video clips, emits structured events.

Staff heuristic: tracks that appear in >60% of frames (always present) = staff.
Zone assignment: based on vertical/horizontal position in frame.
"""

import cv2
import json
import uuid
import argparse
from pathlib import Path
from datetime import datetime, timezone, timedelta
import numpy as np

from tracker import CentroidTracker
from emit import make_event, write_events

# ---------------------------------------------------------------------------
# Try importing ultralytics; fall back to OpenCV background subtraction
# ---------------------------------------------------------------------------
try:
    from ultralytics import YOLO
    _YOLO_AVAILABLE = True
    print("[detect] YOLOv8 available ✓")
except ImportError:
    _YOLO_AVAILABLE = False
    print("[detect] YOLOv8 not found — using OpenCV MOG2 fallback")


FRAME_SKIP = 5          # process every Nth frame (speed vs accuracy)
CONF_THRESHOLD = 0.35
DWELL_INTERVAL_SEC = 30  # emit ZONE_DWELL every 30s

# Zone grid for a typical retail cam (fractions of frame width/height)
# Adjust per actual camera layout
ZONE_MAP = [
    {"name": "BILLING",   "x0": 0.6, "x1": 1.0, "y0": 0.0, "y1": 0.5},
    {"name": "MAKEUP",    "x0": 0.4, "x1": 0.6, "y0": 0.0, "y1": 0.5},
    {"name": "SKINCARE",  "x0": 0.0, "x1": 0.4, "y0": 0.0, "y1": 0.5},
    {"name": "FRAGRANCE", "x0": 0.0, "x1": 0.4, "y0": 0.5, "y1": 1.0},
    {"name": "HAIRCARE",  "x0": 0.4, "x1": 1.0, "y0": 0.5, "y1": 1.0},
]


def get_zone(cx: int, cy: int, frame_w: int, frame_h: int) -> str:
    rx, ry = cx / frame_w, cy / frame_h
    for z in ZONE_MAP:
        if z["x0"] <= rx < z["x1"] and z["y0"] <= ry < z["y1"]:
            return z["name"]
    return "FLOOR"


def frame_to_ts(base_dt: datetime, frame_num: int, fps: float) -> str:
    offset = timedelta(seconds=frame_num / fps)
    return (base_dt + offset).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def is_staff_heuristic(track_id: int, presence_counts: dict, total_frames: int) -> bool:
    """Tracks visible in >55% of frames are classified as staff."""
    ratio = presence_counts.get(track_id, 0) / max(total_frames, 1)
    return ratio > 0.55


def detect_with_yolo(frame, model):
    """Run YOLOv8, return list of (x,y,w,h,is_staff,conf) for class=person (0)."""
    results = model(frame, classes=[0], verbose=False)[0]
    detections = []
    for box in results.boxes:
        conf = float(box.conf[0])
        if conf < CONF_THRESHOLD:
            continue
        x1, y1, x2, y2 = map(int, box.xyxy[0])
        w, h = x2 - x1, y2 - y1
        detections.append((x1, y1, w, h, False, conf))
    return detections


def detect_with_mog2(frame, bg_sub):
    """OpenCV background subtraction fallback."""
    fg = bg_sub.apply(frame)
    _, thresh = cv2.threshold(fg, 128, 255, cv2.THRESH_BINARY)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    thresh = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    detections = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 1500:
            continue
        x, y, w, h = cv2.boundingRect(cnt)
        conf = min(0.5 + area / 50000, 0.85)
        detections.append((x, y, w, h, False, round(conf, 2)))
    return detections


def process_video(
    video_path: str,
    store_id: str,
    camera_id: str,
    camera_type: str,       # "entry", "zone", "billing"
    base_dt: datetime = None,
    model=None,
    bg_sub=None,
):
    print(f"\n[detect] Processing {video_path} | store={store_id} cam={camera_id} type={camera_type}")
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        print(f"[detect] ERROR: cannot open {video_path}")
        return []

    fps = cap.get(cv2.CAP_PROP_FPS) or 15
    total_raw_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    frame_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    frame_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    base_dt = base_dt or datetime(2026, 3, 8, 10, 0, 0, tzinfo=timezone.utc)

    print(f"[detect] {total_raw_frames} frames @ {fps:.1f}fps  {frame_w}x{frame_h}")

    tracker = CentroidTracker(
        max_disappeared=int(fps * 2),
        reentry_window_frames=int(fps * 30),
        fps=fps,
    )

    events = []
    presence_counts = {}      # track_id -> frames seen
    track_zones = {}          # track_id -> current zone
    track_seq = {}            # track_id -> session_seq counter
    zone_enter_frames = {}    # track_id -> frame when entered zone
    dwell_emit_frames = {}    # track_id -> last frame we emitted dwell
    entry_side = {}           # track_id -> first-seen y (for entry/exit direction)
    processed_entries = set() # visitor_ids already emitted ENTRY for
    processed_exits = set()   # track_ids already emitted EXIT for

    frame_num = 0
    processed = 0

    while True:
        ret, frame = cap.read()
        if not ret:
            break
        frame_num += 1
        if frame_num % FRAME_SKIP != 0:
            continue
        processed += 1

        # --- Detection ---
        if _YOLO_AVAILABLE and model is not None:
            detections = detect_with_yolo(frame, model)
        else:
            detections = detect_with_mog2(frame, bg_sub)

        # --- Tracking ---
        tracks = tracker.update(detections, frame_num)

        ts = frame_to_ts(base_dt, frame_num, fps)

        for t in tracks:
            tid = t["track_id"]
            vid = t["visitor_id"]
            is_staff = t["is_staff"]
            conf = t["confidence"]
            cx, cy = t["centroid"]

            presence_counts[tid] = presence_counts.get(tid, 0) + 1

            # --- ENTRY event (entry camera only, or first appearance) ---
            if t["is_new"] and vid not in processed_entries:
                processed_entries.add(vid)
                entry_side[tid] = cy
                evt_type = "ENTRY"
                if t["is_reentry"]:
                    evt_type = "REENTRY"
                events.append(make_event(
                    store_id=store_id, camera_id=camera_id,
                    visitor_id=vid, event_type=evt_type,
                    timestamp=ts, confidence=conf,
                    is_staff=is_staff, session_seq=1,
                ))
                track_seq[tid] = 1

            # --- Zone tracking (zone + billing cameras) ---
            if camera_type in ("zone", "billing"):
                current_zone = get_zone(cx, cy, frame_w, frame_h)
                prev_zone = track_zones.get(tid)

                if current_zone != prev_zone:
                    # ZONE_EXIT from previous
                    if prev_zone and prev_zone != "FLOOR":
                        enter_f = zone_enter_frames.get(tid, frame_num)
                        dwell_ms = int((frame_num - enter_f) / fps * 1000)
                        seq = track_seq.get(tid, 1) + 1
                        track_seq[tid] = seq
                        events.append(make_event(
                            store_id=store_id, camera_id=camera_id,
                            visitor_id=vid, event_type="ZONE_EXIT",
                            timestamp=ts, zone_id=prev_zone,
                            dwell_ms=dwell_ms, confidence=conf,
                            is_staff=is_staff, session_seq=seq,
                        ))

                    # ZONE_ENTER to new
                    if current_zone != "FLOOR":
                        zone_enter_frames[tid] = frame_num
                        dwell_emit_frames[tid] = frame_num
                        seq = track_seq.get(tid, 1) + 1
                        track_seq[tid] = seq

                        q_depth = None
                        if current_zone == "BILLING":
                            # Count others currently in billing
                            q_depth = sum(
                                1 for t2 in tracks
                                if t2["track_id"] != tid
                                and get_zone(t2["centroid"][0], t2["centroid"][1], frame_w, frame_h) == "BILLING"
                                and not t2["is_staff"]
                            )
                            evt = "BILLING_QUEUE_JOIN" if q_depth > 0 else "ZONE_ENTER"
                        else:
                            evt = "ZONE_ENTER"

                        events.append(make_event(
                            store_id=store_id, camera_id=camera_id,
                            visitor_id=vid, event_type=evt,
                            timestamp=ts, zone_id=current_zone,
                            confidence=conf, is_staff=is_staff,
                            queue_depth=q_depth, session_seq=seq,
                            sku_zone=current_zone,
                        ))

                    track_zones[tid] = current_zone

                # ZONE_DWELL every 30 seconds
                if current_zone and current_zone != "FLOOR":
                    last_dwell = dwell_emit_frames.get(tid, frame_num)
                    frames_since = frame_num - last_dwell
                    if frames_since >= fps * DWELL_INTERVAL_SEC:
                        dwell_emit_frames[tid] = frame_num
                        dwell_ms = int(frames_since / fps * 1000)
                        seq = track_seq.get(tid, 1) + 1
                        track_seq[tid] = seq
                        events.append(make_event(
                            store_id=store_id, camera_id=camera_id,
                            visitor_id=vid, event_type="ZONE_DWELL",
                            timestamp=ts, zone_id=current_zone,
                            dwell_ms=dwell_ms, confidence=conf,
                            is_staff=is_staff, session_seq=seq,
                        ))

        # --- Emit EXIT for tracks that disappeared ---
        exited = tracker.get_exits_since(frame_num - FRAME_SKIP - 1)
        for et in exited:
            if et.track_id in processed_exits:
                continue
            processed_exits.add(et.track_id)
            exit_ts = frame_to_ts(base_dt, et.exit_frame, fps)
            seq = track_seq.get(et.track_id, 1) + 1

            # Staff re-classification after full pass
            total_so_far = processed
            et.is_staff = is_staff_heuristic(et.track_id, presence_counts, total_so_far)

            events.append(make_event(
                store_id=store_id, camera_id=camera_id,
                visitor_id=et.visitor_id, event_type="EXIT",
                timestamp=exit_ts, is_staff=et.is_staff,
                confidence=0.9, session_seq=seq,
            ))

    cap.release()

    # Re-classify staff based on full presence data
    for ev in events:
        vid = ev["visitor_id"]
        for tid, track in tracker.tracks.items():
            if track.visitor_id == vid:
                if is_staff_heuristic(tid, presence_counts, processed):
                    ev["is_staff"] = True

    print(f"[detect] Done — {len(events)} events from {processed} frames")
    return events


def main():
    parser = argparse.ArgumentParser(description="Purplle CCTV Detection Pipeline")
    parser.add_argument("--layout", default="data/store_layout.json")
    parser.add_argument("--videos-dir", default="videos/")
    parser.add_argument("--store", default=None, help="Process only this store_id")
    args = parser.parse_args()

    with open(args.layout) as f:
        layout = json.load(f)

    # Load YOLO once (CPU)
    model = None
    bg_sub = None
    if _YOLO_AVAILABLE:
        print("[detect] Loading YOLOv8n (CPU)...")
        model = YOLO("yolov8n.pt")
        model.to("cpu")
    else:
        bg_sub = cv2.createBackgroundSubtractorMOG2(history=500, varThreshold=50)

    videos_dir = Path(args.videos_dir)

    for store_id, store_cfg in layout["stores"].items():
        if args.store and store_id != args.store:
            continue
        print(f"\n{'='*60}\nProcessing store: {store_id}\n{'='*60}")

        all_events = []
        for cam_id, cam_cfg in store_cfg["cameras"].items():
            video_file = videos_dir / cam_cfg["file"]
            if not video_file.exists():
                print(f"[detect] WARNING: {video_file} not found — skipping")
                continue

            evs = process_video(
                video_path=str(video_file),
                store_id=store_id,
                camera_id=cam_id,
                camera_type=cam_cfg["type"],
                model=model,
                bg_sub=bg_sub,
            )
            all_events.extend(evs)
            write_events(evs, store_id, cam_id)

        print(f"[detect] Store {store_id}: {len(all_events)} total events")

    print("\n[detect] Pipeline complete. Events in data/events_output/")


if __name__ == "__main__":
    main()