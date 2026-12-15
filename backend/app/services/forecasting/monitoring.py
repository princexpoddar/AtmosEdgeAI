"""
Is the forecaster still working? Two honest answers:

* the score on a full unseen year, measured before release (metrics.json)
* the score of the forecasts this server actually issued, once their outcome is known
"""
import json
import os
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd
from sqlalchemy import func

from backend.app.core.database import ForecastLog, StationReading
from backend.app.services.forecasting import inference
from backend.app.services.ml import features as F
from backend.app.services.ml.forecast_model import MODEL_DIR

LOG_EVERY = timedelta(hours=6)


def test_metrics() -> Optional[Dict[str, Any]]:
    path = os.path.join(MODEL_DIR, "metrics.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def log_forecasts(db) -> int:
    """Stores the current forecasts, at most every six hours, to score them later."""
    snap = inference.snapshot(db)
    issued = pd.Timestamp(snap["issued"]).tz_localize(None).to_pydatetime()
    last = db.query(func.max(ForecastLog.issued)).scalar()
    if last and issued - last < LOG_EVERY:
        return 0
    rows = [ForecastLog(station_id=sid, issued=issued, horizon=f["horizon"], pm25=f["predicted_pm25"],
                        pm25_lower=f["pm25_lower"], pm25_upper=f["pm25_upper"], no2=f["predicted_no2"],
                        reference=e["current"]["pm25_24h"])
            for sid, e in snap["stations"].items() for f in e["forecast"]]
    db.add_all(rows)
    db.commit()
    return len(rows)


def live_scores(db, days: int = 30) -> Dict[str, Any]:
    """Issued forecasts against what was then measured."""
    now = inference.sync.utc_hour()
    since = now - timedelta(days=days)
    log = pd.DataFrame(
        db.query(ForecastLog.station_id, ForecastLog.issued, ForecastLog.horizon, ForecastLog.pm25, ForecastLog.pm25_lower,
                 ForecastLog.pm25_upper, ForecastLog.reference).filter(ForecastLog.issued >= since).all(),
        columns=["station_id", "issued", "horizon", "pm25", "lo", "hi", "ref"])
    log = log[log["issued"] + pd.to_timedelta(log["horizon"], unit="h") <= now] if len(log) else log
    if log.empty:
        return {"scored_forecasts": 0}
    obs = pd.DataFrame(
        db.query(StationReading.station_id, StationReading.timestamp, StationReading.pm25).filter(
            StationReading.timestamp >= since, StationReading.pm25.isnot(None)).all(),
        columns=["station_id", "t", "y"])
    parts = []
    for sid, g in log.groupby("station_id"):
        s = obs[obs["station_id"] == sid].set_index("t")["y"]
        if s.empty:
            continue
        s = s[~s.index.duplicated()].sort_index()
        hourly = s.reindex(pd.date_range(s.index.min(), now, freq="h"))
        mean = hourly.rolling(24, min_periods=F.MIN_HOURS).mean()
        ends = pd.DatetimeIndex(g["issued"] + pd.to_timedelta(g["horizon"], unit="h"))
        parts.append(g.assign(y=mean.reindex(ends).to_numpy()))
    if not parts:
        return {"scored_forecasts": 0}
    d = pd.concat(parts).dropna(subset=["y"])
    if d.empty:
        return {"scored_forecasts": 0}
    d24 = d[d["horizon"] == 24]
    both = d24.dropna(subset=["ref"])
    return {"scored_forecasts": int(len(d)), "window_days": days,
            "pm25_24h_mae": round(float((d24["pm25"] - d24["y"]).abs().mean()), 1) if len(d24) else None,
            "persistence_24h_mae": round(float((both["ref"] - both["y"]).abs().mean()), 1) if len(both) else None,
            "interval_coverage": round(float(((d["y"] >= d["lo"]) & (d["y"] <= d["hi"])).mean()), 2)}


def input_drift(snap: Dict[str, Any]) -> Optional[float]:
    """
    Share of today's model inputs outside the 5-95 % range seen in training.
    About 10 % is expected; season alone moves it, so read it as a rough signal.
    """
    rows = snap["rows"]
    if rows is None or rows.empty:
        return None
    ref = inference.get_model().meta.get("reference", {})
    out = []
    for c, q in ref.items():
        if c in rows and q[0] < q[4]:
            v = rows[c].dropna()
            out.append(((v < q[0]) | (v > q[4])).to_numpy())
    return round(float(np.concatenate(out).mean()), 3) if out else None


def report(db) -> Dict[str, Any]:
    snap = inference.snapshot(db)
    m = test_metrics()
    live = live_scores(db)
    states = [e["current"]["quality"] for e in snap["stations"].values()]
    with_fc = sum(bool(e["forecast"]) for e in snap["stations"].values())
    alerts = []
    if snap["error"]:
        alerts.append(snap["error"])
    fresh = sum(s in ("LIVE", "DELAYED") for s in states)
    if states and fresh < 0.7 * len(states):
        alerts.append(f"Only {fresh} of {len(states)} stations have a reading from the last 24 hours.")
    if states and with_fc < len(states):
        alerts.append(f"{len(states) - with_fc} of {len(states)} stations have no forecast right now.")
    if live.get("pm25_24h_mae") and m and live["scored_forecasts"] >= 500 and \
            live["pm25_24h_mae"] > 1.5 * m["targets"]["pm25_24h"]["model"]["mae"]:
        alerts.append("Live error is more than 1.5 times the tested error.")
    t = m["targets"] if m else {}
    model_meta = {} if snap["error"] else inference.get_model().meta
    return {
        "status": "UNAVAILABLE" if snap["error"] else "ATTENTION" if alerts else "HEALTHY", "alerts": alerts,
        "model_type": model_meta.get("name"), "model_version": model_meta.get("version"),
        "train_rows": model_meta.get("train_rows"), "train_end": model_meta.get("train_end"),
        "current_mae": round(t["pm25_24h"]["model"]["mae"], 1) if t else None,
        "current_rmse": round(t["pm25_24h"]["model"]["rmse"], 1) if t else None,
        "test": {k: {"mae": round(v["model"]["mae"], 1), "persistence_mae": round(v["persistence"]["mae"], 1),
                     "r2": round(v["model"]["r2"], 2), "category_accuracy": round(v["model"]["category_accuracy"], 2),
                     "interval_coverage": round(v["model"]["interval_coverage"], 2)} for k, v in t.items()},
        "test_period": m["protocol"]["test"] if m else None, "test_rows": m["protocol"]["test_rows"] if m else None,
        "last_evaluation": m["evaluated_at"] if m else None,
        "live": live, "feature_drift": None if snap["error"] else input_drift(snap),
        "stations_fresh": fresh, "stations_with_forecast": with_fc, "stations_total": len(states), "issued": snap["issued"],
    }
