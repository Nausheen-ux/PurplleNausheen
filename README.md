# PurplleNausheen — Store Intelligence API

## Setup (5 commands)

```bash
git clone <your-repo-url> PurplleNausheen
cd PurplleNausheen
mkdir -p videos data/events_output
# Copy your video files into the videos/ directory
docker compose up --build
```

## Run Detection Pipeline

Place all `.mp4` video files in the `videos/` directory, then:

```bash
# From project root (outside Docker, with Python env active):
pip install -r requirements.txt
VIDEOS_DIR=videos/ bash pipeline/run.sh
```

Or run against a single store:
```bash
STORE=STORE_BLR_002 VIDEOS_DIR=videos/ bash pipeline/run.sh
```

Events are written to `data/events_output/` and auto-ingested into the API.

## API Endpoints

| Endpoint | Description |
|---|---|
| `POST /events/ingest` | Ingest up to 500 events |
| `GET /stores/{id}/metrics` | Visitors, conversion, dwell, queue |
| `GET /stores/{id}/funnel` | Entry → Zone → Billing → Purchase |
| `GET /stores/{id}/heatmap` | Zone visit frequency heatmap |
| `GET /stores/{id}/anomalies` | Active anomalies with severity |
| `GET /health` | Feed staleness + service status |

**Live Dashboard:** http://localhost:8000/dashboard

**API Docs:** http://localhost:8000/docs

## Run Tests

```bash
pip install -r requirements.txt
pytest tests/ -v --tb=short
```

## Quick API Test

```bash
# Ingest sample events
curl -X POST http://localhost:8000/events/ingest \
  -H "Content-Type: application/json" \
  -d '{"events": [{
    "event_id": "test-001",
    "store_id": "STORE_BLR_002",
    "camera_id": "CAM_ENTRY_01",
    "visitor_id": "VIS_TEST01",
    "event_type": "ENTRY",
    "timestamp": "2026-03-08T10:00:00Z",
    "is_staff": false,
    "confidence": 0.9,
    "metadata": {"session_seq": 1}
  }]}'

# Get metrics
curl http://localhost:8000/stores/STORE_BLR_002/metrics

# Dashboard (open in browser)
open http://localhost:8000/dashboard
```

## Architecture