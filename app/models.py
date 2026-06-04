from pydantic import BaseModel, Field
from typing import Optional, List, Any
import uuid


class EventMetadata(BaseModel):
    queue_depth: Optional[int] = None
    sku_zone: Optional[str] = None
    session_seq: int = 1


class StoreEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    store_id: str
    camera_id: str
    visitor_id: str
    event_type: str
    timestamp: str
    zone_id: Optional[str] = None
    dwell_ms: int = 0
    is_staff: bool = False
    confidence: float = 0.85
    metadata: EventMetadata = Field(default_factory=EventMetadata)


class IngestRequest(BaseModel):
    events: List[StoreEvent]


class IngestResponse(BaseModel):
    accepted: int
    rejected: int
    duplicate: int
    errors: List[Any] = []


class ZoneMetric(BaseModel):
    zone_id: str
    visits: int
    avg_dwell_ms: float


class StoreMetrics(BaseModel):
    store_id: str
    unique_visitors: int
    conversion_rate: float
    avg_dwell_ms: float
    queue_depth: int
    abandonment_rate: float
    zones: List[ZoneMetric]
    window_minutes: int = 1440


class FunnelStage(BaseModel):
    stage: str
    count: int
    drop_off_pct: float


class FunnelResponse(BaseModel):
    store_id: str
    stages: List[FunnelStage]


class HeatmapZone(BaseModel):
    zone_id: str
    visit_count: int
    avg_dwell_ms: float
    normalised_score: float
    data_confidence: str   # "HIGH" / "LOW"


class HeatmapResponse(BaseModel):
    store_id: str
    zones: List[HeatmapZone]


class Anomaly(BaseModel):
    anomaly_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    type: str
    severity: str   # INFO / WARN / CRITICAL
    description: str
    suggested_action: str
    detected_at: str


class AnomalyResponse(BaseModel):
    store_id: str
    anomalies: List[Anomaly]


class HealthStore(BaseModel):
    store_id: str
    last_event_ts: Optional[str]
    status: str   # OK / STALE_FEED / NO_DATA


class HealthResponse(BaseModel):
    status: str
    stores: List[HealthStore]
    api_version: str = "1.0.0"