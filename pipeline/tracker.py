"""
CPU-based centroid tracker with re-entry detection.
No GPU required. Uses IoU + distance matching.
"""
import math
import uuid
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Track:
    track_id: int
    visitor_id: str
    bbox: tuple          # (x, y, w, h)
    centroid: tuple      # (cx, cy)
    last_seen_frame: int
    first_seen_frame: int
    is_staff: bool = False
    zone: Optional[str] = None
    session_seq: int = 0
    exited: bool = False
    exit_frame: Optional[int] = None
    entry_side: Optional[str] = None   # "top" or "bottom" for entry/exit direction
    zone_enter_frame: Optional[int] = None
    dwell_emitted_at: Optional[int] = None


class CentroidTracker:
    def __init__(self, max_disappeared=45, reentry_window_frames=450, fps=15):
        self.next_track_id = 1
        self.tracks: dict = {}           # track_id -> Track
        self.disappeared: dict = {}      # track_id -> frames_missing
        self.max_disappeared = max_disappeared
        self.reentry_window = reentry_window_frames
        self.recent_exits: list = []     # [{visitor_id, centroid, frame}]
        self.fps = fps

    def _new_visitor_id(self) -> str:
        return f"VIS_{uuid.uuid4().hex[:6].upper()}"

    def _centroid(self, bbox):
        x, y, w, h = bbox
        return (int(x + w / 2), int(y + h / 2))

    def _dist(self, c1, c2):
        return math.sqrt((c1[0] - c2[0]) ** 2 + (c1[1] - c2[1]) ** 2)

    def _iou(self, b1, b2):
        x1, y1, w1, h1 = b1
        x2, y2, w2, h2 = b2
        ix = max(0, min(x1 + w1, x2 + w2) - max(x1, x2))
        iy = max(0, min(y1 + h1, y2 + h2) - max(y1, y2))
        inter = ix * iy
        union = w1 * h1 + w2 * h2 - inter
        return inter / union if union > 0 else 0.0

    def _check_reentry(self, centroid, frame) -> Optional[str]:
        """Return visitor_id if this looks like a re-entry."""
        for rec in self.recent_exits:
            if frame - rec["frame"] > self.reentry_window:
                continue
            if self._dist(centroid, rec["centroid"]) < 150:
                return rec["visitor_id"]
        return None

    def update(self, detections: list, frame_num: int) -> list:
        """
        detections: list of (x, y, w, h, is_staff, confidence)
        Returns list of dicts: {track_id, visitor_id, bbox, centroid,
                                is_new, is_reentry, is_staff, confidence, exited}
        """
        results = []
        active_ids = [tid for tid, t in self.tracks.items() if not t.exited]

        if not detections:
            # increment disappeared for all active
            for tid in list(active_ids):
                self.disappeared[tid] = self.disappeared.get(tid, 0) + 1
                if self.disappeared[tid] > self.max_disappeared:
                    self._mark_exit(tid, frame_num)
            return results

        # --- match detections to existing tracks via IoU then distance ---
        matched = {}      # det_idx -> track_id
        unmatched_dets = list(range(len(detections)))
        unmatched_tracks = list(active_ids)

        # IoU matching first
        for det_idx, det in enumerate(detections):
            best_iou, best_tid = 0, None
            for tid in unmatched_tracks:
                iou = self._iou(det[:4], self.tracks[tid].bbox)
                if iou > best_iou and iou > 0.3:
                    best_iou, best_tid = iou, tid
            if best_tid is not None:
                matched[det_idx] = best_tid
                unmatched_dets.remove(det_idx)
                unmatched_tracks.remove(best_tid)

        # Centroid distance fallback for remaining
        for det_idx in list(unmatched_dets):
            det = detections[det_idx]
            c = self._centroid(det[:4])
            best_dist, best_tid = 9999, None
            for tid in unmatched_tracks:
                d = self._dist(c, self.tracks[tid].centroid)
                if d < best_dist and d < 100:
                    best_dist, best_tid = d, tid
            if best_tid is not None:
                matched[det_idx] = best_tid
                unmatched_dets.remove(det_idx)
                unmatched_tracks.remove(best_tid)

        # Update matched tracks
        for det_idx, tid in matched.items():
            det = detections[det_idx]
            x, y, w, h, is_staff, conf = det
            c = self._centroid((x, y, w, h))
            t = self.tracks[tid]
            t.bbox = (x, y, w, h)
            t.centroid = c
            t.last_seen_frame = frame_num
            t.is_staff = is_staff
            self.disappeared[tid] = 0
            results.append({
                "track_id": tid, "visitor_id": t.visitor_id,
                "bbox": t.bbox, "centroid": c,
                "is_new": False, "is_reentry": False,
                "is_staff": is_staff, "confidence": conf,
                "exited": False, "session_seq": t.session_seq,
            })

        # Mark missing as disappeared or exited
        for tid in unmatched_tracks:
            self.disappeared[tid] = self.disappeared.get(tid, 0) + 1
            if self.disappeared[tid] > self.max_disappeared:
                self._mark_exit(tid, frame_num)

        # Create new tracks for unmatched detections
        for det_idx in unmatched_dets:
            x, y, w, h, is_staff, conf = detections[det_idx]
            c = self._centroid((x, y, w, h))
            tid = self.next_track_id
            self.next_track_id += 1

            # Re-entry check
            existing_vid = self._check_reentry(c, frame_num)
            is_reentry = existing_vid is not None
            visitor_id = existing_vid if is_reentry else self._new_visitor_id()

            track = Track(
                track_id=tid,
                visitor_id=visitor_id,
                bbox=(x, y, w, h),
                centroid=c,
                last_seen_frame=frame_num,
                first_seen_frame=frame_num,
                is_staff=is_staff,
                session_seq=1,
                entry_side="top" if c[1] < 100 else "bottom",
            )
            self.tracks[tid] = track
            self.disappeared[tid] = 0

            results.append({
                "track_id": tid, "visitor_id": visitor_id,
                "bbox": (x, y, w, h), "centroid": c,
                "is_new": True, "is_reentry": is_reentry,
                "is_staff": is_staff, "confidence": conf,
                "exited": False, "session_seq": 1,
            })

        return results

    def _mark_exit(self, tid: int, frame_num: int):
        if tid not in self.tracks:
            return
        t = self.tracks[tid]
        if not t.exited:
            t.exited = True
            t.exit_frame = frame_num
            self.recent_exits.append({
                "visitor_id": t.visitor_id,
                "centroid": t.centroid,
                "frame": frame_num,
            })
            # Purge old exits
            self.recent_exits = [
                r for r in self.recent_exits
                if frame_num - r["frame"] <= self.reentry_window
            ]

    def get_exits_since(self, last_checked_frame: int) -> list:
        """Return tracks that exited after last_checked_frame."""
        return [
            t for t in self.tracks.values()
            if t.exited and t.exit_frame and t.exit_frame > last_checked_frame
        ]