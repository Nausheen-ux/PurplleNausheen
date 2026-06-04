import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from app.db import init_db
from app.models import IngestRequest
from app.ingestion import ingest_events
from app.metrics import get_store_metrics
from app.funnel import get_funnel
from app.anomalies import get_anomalies
from app.health import get_health

logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
)
logger = logging.getLogger("purplle.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


app = FastAPI(
    title="Purplle Store Intelligence API",
    version="1.0.0",
    lifespan=lifespan,
)

# Serve dashboard
dashboard_path = Path("dashboard")
if dashboard_path.exists():
    app.mount("/dashboard", StaticFiles(directory="dashboard", html=True), name="dashboard")


# ── Middleware: structured logging ──────────────────────────────────────────
@app.middleware("http")
async def log_requests(request: Request, call_next):
    trace_id = str(uuid.uuid4())[:8]
    store_id = request.path_params.get("store_id", "-")
    start = time.time()
    try:
        response = await call_next(request)
    except Exception as exc:
        logger.error(f"trace_id={trace_id} unhandled error: {exc}")
        return JSONResponse(status_code=500, content={"error": "Internal server error"})
    latency = round((time.time() - start) * 1000, 1)
    logger.info(
        f"trace_id={trace_id} store_id={store_id} "
        f"method={request.method} path={request.url.path} "
        f"status={response.status_code} latency_ms={latency}"
    )
    return response


# ── Endpoints ────────────────────────────────────────────────────────────────

@app.post("/events/ingest", summary="Ingest up to 500 events")
async def ingest(req: IngestRequest):
    if len(req.events) > 500:
        raise HTTPException(422, "Batch size exceeds 500 events")
    return await ingest_events(req)


@app.get("/stores/{store_id}/metrics")
async def metrics(store_id: str, window_minutes: int = 1440):
    try:
        return await get_store_metrics(store_id, window_minutes)
    except Exception as e:
        logger.error(f"metrics error: {e}")
        raise HTTPException(503, {"error": "Service unavailable", "detail": str(e)})


@app.get("/stores/{store_id}/funnel")
async def funnel(store_id: str, window_minutes: int = 1440):
    try:
        return await get_funnel(store_id, window_minutes)
    except Exception as e:
        raise HTTPException(503, {"error": str(e)})


@app.get("/stores/{store_id}/heatmap")
async def heatmap(store_id: str):
    try:
        from app.db import get_db
        from app.models import HeatmapResponse, HeatmapZone
        db = await get_db()
        cur = await db.execute(
            """SELECT zone_id, COUNT(*) as visits, AVG(dwell_ms) as avg_dwell
               FROM events
               WHERE store_id=? AND zone_id IS NOT NULL AND is_staff=0
               GROUP BY zone_id""",
            (store_id,),
        )
        rows = await cur.fetchall()
        await db.close()

        if not rows:
            return HeatmapResponse(store_id=store_id, zones=[])

        max_v = max(r[1] for r in rows)
        zones = []
        for r in rows:
            norm = round(r[1] / max_v * 100, 1) if max_v > 0 else 0
            zones.append(HeatmapZone(
                zone_id=r[0],
                visit_count=r[1],
                avg_dwell_ms=round(r[2] or 0, 1),
                normalised_score=norm,
                data_confidence="HIGH" if r[1] >= 20 else "LOW",
            ))
        return HeatmapResponse(store_id=store_id, zones=zones)
    except Exception as e:
        raise HTTPException(503, {"error": str(e)})


@app.get("/stores/{store_id}/anomalies")
async def anomalies(store_id: str):
    try:
        return await get_anomalies(store_id)
    except Exception as e:
        raise HTTPException(503, {"error": str(e)})


@app.get("/health")
async def health():
    try:
        return await get_health()
    except Exception as e:
        return JSONResponse(status_code=503, content={"status": "ERROR", "detail": str(e)})


@app.get("/")
async def root():
    return {"message": "Purplle Store Intelligence API", "docs": "/docs", "dashboard": "/dashboard"}