"""
REST API used by the dashboard.

Every endpoint that shows a current value or a forecast reads the same cached
snapshot (``forecasting.inference``), so pages cannot disagree. Timestamps are
explicit UTC ("...Z"). A value that is not known is ``null``, never 0 or a default.
"""
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app.core.database import SessionLocal, Station, StationReading, get_db
from backend.app.services import advisory
from backend.app.services.aqi import aqi_category, overall_aqi
from backend.app.services.enforcement.pipeline import run_enforcement_pipeline
from backend.app.services.forecasting import inference, monitoring
from backend.app.services.forecasting.inference import iso
from backend.app.services.ingestion import health, sync
from backend.app.services.intelligence.comparative import generate_comparative_analytics
from backend.app.services.intelligence.pipeline import analyse_station, build_context
from backend.app.services.ml import features as F

logger = logging.getLogger(__name__)
router = APIRouter()


def _station(db: Session, station_id: str) -> Station:
    station = db.query(Station).filter(Station.id == station_id).first()
    if not station:
        raise HTTPException(status_code=404, detail="Station not found")
    return station


def _round(x: Optional[float], n: int = 1) -> Optional[float]:
    return None if x is None or pd.isna(x) else round(float(x), n)


# -- stations -----------------------------------------------------------------------

@router.get("/stations", summary="All stations with their current air quality")
def get_stations(db: Session = Depends(get_db)) -> List[Dict[str, Any]]:
    snap = inference.snapshot(db)
    out = []
    for s in db.query(Station).all():
        entry = snap["stations"].get(s.id)
        if entry is None:
            continue
        c, w = entry["current"], entry["weather"] or {}
        out.append({
            "id": s.id, "name": s.name.strip(), "city": s.city, "state": s.state, "latitude": s.latitude,
            "longitude": s.longitude, "elevation": s.elevation, "aqi": _round(c["aqi"], 0), "category": c["category"],
            "pm25": _round(c["pm25"]), "no2": _round(c["no2"]), "pm25_24h": _round(c["pm25_24h"]), "no2_24h": _round(c["no2_24h"]),
            "temp": w.get("temperature"), "humidity": w.get("humidity"), "wind_speed": w.get("wind_speed"),
            "source": c["source"], "provider": c["provider"], "quality_status": c["quality"], "last_updated": iso(c["time"]),
            "data_age_minutes": None if c["age_h"] is None else round(c["age_h"] * 60),
            "forecast_aqi_24h": entry["forecast"][0]["predicted_aqi"] if entry["forecast"] else None,
        })
    return out


@router.get("/stations/{station_id}/history", summary="Hourly readings, ending at the latest one")
def get_station_history(station_id: str, days: int = Query(7, ge=1, le=90), db: Session = Depends(get_db)) -> List[Dict[str, Any]]:
    _station(db, station_id)
    last = db.query(func.max(StationReading.timestamp)).filter(
        StationReading.station_id == station_id, StationReading.pm25.isnot(None)).scalar()
    if last is None:
        return []
    start = last - timedelta(days=days)
    rows = db.query(StationReading).filter(
        StationReading.station_id == station_id, StationReading.timestamp > start - timedelta(hours=23),
        StationReading.timestamp <= last).order_by(StationReading.timestamp).all()
    raw = pd.DataFrame([{"timestamp": r.timestamp, "pm25": r.pm25, "no2": r.no2, "temp": r.temp, "humidity": r.humidity,
                         "wind_speed": r.wind_speed} for r in rows]).set_index("timestamp").astype(float)
    raw = raw[raw.index == raw.index.floor("h")]
    clean = F.clean_pollutants(raw)
    means = clean.rolling(24, min_periods=F.MIN_HOURS).mean()
    out = []
    for t in clean.index[clean.index > start]:
        met = raw.loc[t] if t in raw.index else {}
        aqi = overall_aqi(_round(means.at[t, "pm25"], 3), _round(means.at[t, "no2"], 3))
        out.append({"timestamp": iso(t), "pm25": _round(clean.at[t, "pm25"]), "no2": _round(clean.at[t, "no2"]),
                    "aqi": _round(aqi, 0), "category": aqi_category(aqi), "temp": _round(met.get("temp")),
                    "humidity": _round(met.get("humidity")), "wind_speed": _round(met.get("wind_speed"))})
    return out


@router.get("/stations/{station_id}/forecast", summary="24, 48 and 72 hour forecast with its likely range")
def get_station_forecast(station_id: str, db: Session = Depends(get_db)) -> List[Dict[str, Any]]:
    """Each value is the mean of one 24 h window. Empty if no forecast can be made now."""
    _station(db, station_id)
    return inference.snapshot(db)["stations"][station_id]["forecast"]


@router.get("/stations/{station_id}/explainability", summary="What moved this station's forecast (SHAP)")
def get_station_explainability(station_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    _station(db, station_id)
    entry = inference.snapshot(db)["stations"][station_id]
    return {"target": "PM2.5, next 24 hours", "drivers": entry["drivers"], "forecast": entry["forecast"][:1],
            "reference_pm25": _round(entry["current"]["pm25_24h"]),
            "method": "Exact SHAP values of the deployed model, summed by group. Each effect is the percentage change the "
                      "group makes to the forecast."}


# -- model --------------------------------------------------------------------------

@router.get("/feature-importance", summary="What the deployed model relies on overall")
def get_feature_importance() -> List[Dict[str, Any]]:
    try:
        gain = inference.get_model().importance("pm25", 24)
    except (OSError, RuntimeError, KeyError, ValueError):
        raise HTTPException(status_code=503, detail="The forecast model is not available.")
    g = gain.groupby(gain.index.map(inference.group_of)).sum().sort_values(ascending=False)
    return [{"feature": k, "importance": round(float(v), 4)} for k, v in g.items()]


@router.get("/monitoring", summary="Tested and live accuracy, data freshness and alerts")
def get_monitoring_stats(db: Session = Depends(get_db)) -> Dict[str, Any]:
    return monitoring.report(db)


class PredictRequest(BaseModel):
    station_id: str
    forecast_horizon: int = 24


@router.post("/predict", summary="Forecast for one station and horizon")
def predict_endpoint(payload: PredictRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    if payload.forecast_horizon not in F.HORIZONS:
        raise HTTPException(status_code=422, detail={"message": "forecast_horizon must be 24, 48 or 72"})
    _station(db, payload.station_id)
    entry = inference.snapshot(db)["stations"][payload.station_id]
    f = next((x for x in entry["forecast"] if x["horizon"] == payload.forecast_horizon), None)
    if f is None:
        raise HTTPException(status_code=503, detail={
            "message": entry["unavailable_reason"] or "A forecast cannot be made for this station right now."})
    return {**f, "pm25_24h": f["predicted_pm25"], "no2_24h": f["predicted_no2"], "aqi": f["predicted_aqi"]}


# -- live sync ----------------------------------------------------------------------

_sync_lock = threading.Lock()
_sync_state: Dict[str, Any] = {"status": "idle", "last_result": None, "started_at": None, "finished_at": None}


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_sync_and_log() -> Dict[str, Any]:
    result = sync.run_sync()
    if result["status"] == "success":
        db = SessionLocal()
        try:
            monitoring.log_forecasts(db)
        finally:
            db.close()
    return result


def _run_sync_in_background() -> None:
    try:
        result = run_sync_and_log()
        state = "failed" if result["status"] == "failed" else "completed"
    except Exception:
        logger.exception("Live sync failed")
        result, state = {"error": "The sync stopped because of an internal error. See the server log."}, "failed"
    _sync_state.update(status=state, last_result=result, finished_at=_utcnow())


@router.post("/aqi/sync", summary="Start a live data sync (returns at once)")
def sync_aqi_database() -> Dict[str, str]:
    with _sync_lock:
        if _sync_state["status"] == "running":
            return {"status": "already_running", "message": "A sync is already running."}
        _sync_state.update(status="running", started_at=_utcnow(), finished_at=None)
    threading.Thread(target=_run_sync_in_background, daemon=True).start()
    return {"status": "started", "message": "Sync started. Poll /api/aqi/sync/status."}


@router.get("/aqi/sync/status", summary="State of the last sync")
def get_sync_status() -> Dict[str, Any]:
    return dict(_sync_state)


@router.get("/v1/diagnostics/providers", summary="Health of each data provider")
def get_provider_diagnostics() -> Dict[str, Any]:
    return health.snapshot()


# -- interpretation -----------------------------------------------------------------

@router.get("/v1/intelligence/{station_id}", summary="Likely sources, risk, reasoning and briefings")
def get_station_intelligence(station_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    station = _station(db, station_id)
    snap = inference.snapshot(db)
    ctx = build_context(station, snap)
    if ctx.current["aqi"] is None and not ctx.forecast:
        raise HTTPException(status_code=422, detail={
            "status": "insufficient_data", "message": "There is no recent reading and no forecast for this station."})
    return {"issued": snap["issued"], "forecast": ctx.forecast, "intelligence": analyse_station(ctx)}


@router.get("/v1/enforcement", summary="Station priorities and suggested checks")
def get_municipal_enforcement_dashboard(station_id: Optional[str] = None, city: Optional[str] = None,
                                        db: Session = Depends(get_db)) -> Dict[str, Any]:
    if station_id:
        _station(db, station_id)
    return run_enforcement_pipeline(db, station_id=station_id, city=city)


@router.get("/v1/comparative", summary="City comparison from measured data")
def get_multi_city_comparative_analytics(db: Session = Depends(get_db)) -> Dict[str, Any]:
    return generate_comparative_analytics(db)


# -- citizen advisory ---------------------------------------------------------------

class CitizenChatRequest(BaseModel):
    station_id: str
    query: str = Field(min_length=1, max_length=1000)
    lang: Optional[str] = "en"


@router.post("/v1/advisories/chat", summary="Health question answered in the citizen's language")
def citizen_ai_chat(req: CitizenChatRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    return advisory.generate_chat_response(_station(db, req.station_id), req.query, req.lang, db)


@router.get("/v1/advisories", summary="Health advisory for a station in a regional language")
def get_station_regional_advisory(station_id: str, lang: Optional[str] = None, db: Session = Depends(get_db)) -> Dict[str, Any]:
    return advisory.generate_regional_advisory(_station(db, station_id), lang, db)
