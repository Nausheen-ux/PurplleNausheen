#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/.."

echo "=== Purplle Detection Pipeline ==="
echo "Videos dir: ${VIDEOS_DIR:-videos/}"
echo "Store layout: data/store_layout.json"

mkdir -p data/events_output

python pipeline/detect.py \
    --layout data/store_layout.json \
    --videos-dir "${VIDEOS_DIR:-videos/}" \
    ${STORE:+--store "$STORE"}

echo ""
echo "=== Ingesting events into API ==="
EVENTS_DIR="data/events_output"
API_URL="${API_URL:-http://localhost:8000}"

for f in "$EVENTS_DIR"/*.jsonl; do
    [ -f "$f" ] || continue
    echo "Ingesting $f..."
    python - <<EOF
import json, httpx, sys
events = []
with open("$f") as fh:
    for line in fh:
        line = line.strip()
        if line:
            events.append(json.loads(line))
if not events:
    print("No events in $f")
    sys.exit(0)
# Send in batches of 500
batch_size = 500
for i in range(0, len(events), batch_size):
    batch = events[i:i+batch_size]
    r = httpx.post("$API_URL/events/ingest", json={"events": batch}, timeout=60)
    print(f"Batch {i//batch_size+1}: {r.status_code} — {r.json().get('accepted',0)} accepted")
EOF
done

echo ""
echo "=== Done. Dashboard: $API_URL/dashboard ==="