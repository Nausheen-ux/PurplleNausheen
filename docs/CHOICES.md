# CHOICES.md — Three Key Design Decisions

## 1. Detection Model: YOLOv8n

**Options considered:**
- YOLOv8n (nano) — CPU-compatible, ~3fps on batch video
- YOLOv8s (small) — better accuracy, ~1.5fps CPU
- RT-DETR — transformer-based, GPU strongly preferred
- OpenCV MOG2 background subtraction — no ML, very fast, poor in crowded scenes
- MediaPipe — good for real-time but weaker on occlusion

**What AI suggested:** Claude suggested YOLOv8s for better accuracy on partial 
occlusion cases (the billing queue scenario). It noted that nano model struggles 
when people overlap or are partially behind displays.

**What I chose and why:** YOLOv8n with CPU fallback to MOG2. The challenge 
specifies no GPU (nvidia-smi not available). YOLOv8n with frame skipping (every 5th 
frame) gives ~5fps equivalent throughput on CPU, which is sufficient for 20-minute 
batch clips. For production with GPU, I would switch to YOLOv8s or YOLOv8m.

**Trade-off accepted:** Lower detection accuracy on partial occlusion. Mitigated by 
confidence flagging — low-confidence detections are emitted with their actual 
confidence score rather than dropped.

---

## 2. Event Schema Design

**Options considered:**
- Follow sample_events.jsonl exactly (two separate schemas for entry/zone/queue)
- Unified schema with all fields present (nulls for inapplicable fields)
- Problem statement's target schema with metadata object

**What AI suggested:** AI suggested a strict union of the sample schema and the 
problem statement schema, keeping both `id_token`/`store_code` (sample) and 
`visitor_id`/`store_id` (spec) for compatibility.

**What I chose and why:** Used the problem statement's target schema as primary 
(with `event_id`, `visitor_id`, `store_id`, `metadata` object). The sample_events.jsonl 
uses different field names (`id_token`, `store_code`) — these are the *input* sample 
format, not the output format. Our pipeline emits the spec-compliant format which 
the API ingests. This is cleaner and avoids dual-schema maintenance.

**Key schema decision:** `event_type` is always uppercase (`ENTRY`, `ZONE_ENTER`, etc.) 
for consistent SQL filtering. The sample uses lowercase — normalised on ingest.

---

## 3. API Architecture: SQLite + FastAPI vs PostgreSQL + Redis

**Options considered:**
- FastAPI + SQLite (aiosqlite) — zero external deps, single file DB
- FastAPI + PostgreSQL + Redis — production-grade, complex setup
- FastAPI + DuckDB — analytics-optimised, less common
- Flask + SQLite — simpler but no async

**What AI suggested:** PostgreSQL with a Redis cache for metric queries, arguing 
that real-time queries on 40 stores would hit SQLite concurrency limits.

**What I chose and why:** SQLite with aiosqlite for this challenge. Reasoning:
1. `docker compose up` works with zero extra services
2. The challenge dataset is one store's 20-minute clips — SQLite handles millions 
   of rows comfortably with proper indexes
3. The acceptance gate requires the API to start without manual steps
4. If scaling to 40 live stores: add PostgreSQL as a compose service (one line change 
   in db.py connection string)

**Where AI was right:** For production at 40 stores with concurrent writes from 
real-time camera feeds, PostgreSQL + connection pooling would be necessary. I 
documented this in DESIGN.md as the natural upgrade path.