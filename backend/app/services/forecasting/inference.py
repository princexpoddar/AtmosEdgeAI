"""
inference.py
============
Live forecasts for every station, from the same feature code used in training.

``snapshot(db)`` returns the current state and the 24 / 48 / 72 h forecast of all
stations. It is computed for the whole network at once (neighbouring stations are
inputs to each other) and cached until the hour or the data changes, so every
endpoint and engine reads identical numbers.

If the model or an input is missing the forecast is reported as unavailable, with
the reason. There is no synthetic fallback.
"""
import logging
import math
import os
import threading
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from backend.app.core.database import Station, StationBulletin, StationReading
from backend.app.services.aqi import (
    NO2_BREAKPOINTS, PM25_BREAKPOINTS, aqi_category, concentration_from_sub_index, no2_aqi, overall_aqi, pm25_aqi,
)
from backend.app.services.data_pipeline import fires
from backend.app.services.ingestion import sync
from backend.app.services.ml import features as F
from backend.app.services.ml.dataset import with_forecast_leads
from backend.app.services.ml.forecast_model import MODEL_DIR, ForecastModel

logger = logging.getLogger(__name__)

HISTORY_DAYS = 9              # longest look-back is the 168 h mean
MAX_OBS_AGE_H = 96            # older hourly data is not used (as in training)
LIVE_AGE_H = 6                # OpenAQ normally lags about 3 h
BULLETIN_AGE_H = 12
SHOW_AGE_H = 48               # beyond this we say "no data" instead of an old AQI

_lock = threading.Lock()
_model: Optional[ForecastModel] = None
_clim: Optional[pd.DataFrame] = None
_cache: Dict[str, Any] = {"key": None, "value": None}


def iso(t: Optional[datetime]) -> Optional[str]:
    """Naive UTC -> explicit UTC string, so browsers do not read it as local time."""
    return None if t is None else pd.Timestamp(t).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_model() -> ForecastModel:
    global _model, _clim
    if _model is None:
        model = ForecastModel.load()
        _clim = pd.read_csv(os.path.join(MODEL_DIR, "climatology.csv"), dtype={"station_id": str})
        _model = model
    return _model


def _r(x: Optional[float], n: int = 1) -> Optional[float]:
    return None if x is None or not math.isfinite(x) else round(float(x), n)


# -- inputs -------------------------------------------------------------------------

def _recent_air_quality(db, since: datetime) -> Dict[str, pd.DataFrame]:
    q = db.query(StationReading.station_id, StationReading.timestamp, StationReading.pm25, StationReading.no2).filter(
        StationReading.timestamp >= since)
    df = pd.DataFrame(q.all(), columns=["station_id", "timestamp", "pm25", "no2"])
    if df.empty:
        return {}
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df[df["timestamp"] == df["timestamp"].dt.floor("h")].dropna(subset=["pm25", "no2"], how="all")
    return {sid: F.clean_pollutants(g.set_index("timestamp")[["pm25", "no2"]].astype(float))
            for sid, g in df.groupby("station_id") if len(g)}


def _to_issue_time(aq: pd.DataFrame, t: pd.Timestamp) -> pd.DataFrame:
    """Extend to the issue hour so look-backs are measured from now."""
    return aq.reindex(pd.date_range(min(aq.index.min(), t - pd.Timedelta(days=HISTORY_DAYS)), t, freq="h"))


def _current(aq: Optional[pd.DataFrame], bulletin: Optional[StationBulletin], now: datetime) -> Dict[str, Any]:
    """Best available present-day reading, with where it came from and how old it is."""
    out: Dict[str, Any] = {"pm25": None, "no2": None, "pm25_24h": None, "no2_24h": None, "time": None, "age_h": None,
                           "source": "NONE", "provider": "NONE", "quality": "UNAVAILABLE"}
    bulletin_ok = (bulletin is not None and bulletin.pm25 is not None
                   and now - bulletin.timestamp <= timedelta(hours=BULLETIN_AGE_H))
    last = aq["pm25"].last_valid_index() if aq is not None else None
    age = (now - last) / pd.Timedelta(hours=1) if last is not None else None

    if last is not None and age <= SHOW_AGE_H and (age <= BULLETIN_AGE_H or not bulletin_ok):
        window = aq.loc[last - pd.Timedelta(hours=23):last]
        means = {p: (float(window[p].mean()) if window[p].notna().sum() >= F.MIN_HOURS else None) for p in F.POLLUTANTS}
        no2 = window["no2"].dropna()
        out.update(pm25=float(aq.loc[last, "pm25"]), no2=float(no2.iloc[-1]) if len(no2) else None,
                   pm25_24h=means["pm25"], no2_24h=means["no2"], time=last, age_h=age, source="OPENAQ_HOURLY",
                   provider="OPENAQ", quality="LIVE" if age <= LIVE_AGE_H else "DELAYED" if age <= 24 else "STALE")
    if out["pm25_24h"] is None and bulletin_ok:        # feed down, or too few hours for a legal 24 h mean
        if out["pm25"] is None:
            out.update(time=bulletin.timestamp, age_h=(now - bulletin.timestamp) / timedelta(hours=1), quality="LIVE")
        out.update(pm25_24h=bulletin.pm25, no2_24h=bulletin.no2, source="CPCB_BULLETIN", provider="DATA_GOV_IN")
    out["aqi"] = overall_aqi(out["pm25_24h"], out["no2_24h"])
    out["category"] = aqi_category(out["aqi"])
    return out


def build_rows(stations: List[Station], aq: Dict[str, pd.DataFrame], bulletins: Dict[str, StationBulletin],
               weather: Dict[str, pd.DataFrame], fire_grid: Optional[pd.DataFrame], clim: pd.DataFrame,
               t: pd.Timestamp) -> pd.DataFrame:
    """One model input row per station that has weather, at issue time ``t``."""
    blocks = {sid: F.aq_block(_to_issue_time(a, t)) for sid, a in aq.items()}
    newest = {sid: a.dropna(how="all").index.max() for sid, a in aq.items()}
    # As in training: a neighbour counts as of its own latest reading, at most 6 h old.
    near = {sid: blocks[sid].loc[last] for sid, last in newest.items() if t - last <= pd.Timedelta(hours=6)}
    wide = {c: pd.DataFrame({sid: [r[c]] for sid, r in near.items()}) for c in F.NEIGHBOUR_COLS} if near else {}
    coords = {s.id: (s.latitude, s.longitude) for s in stations}
    when = pd.DatetimeIndex([t])
    columns = sorted({c for p in F.POLLUTANTS for h in F.HORIZONS for c in F.feature_names(p, h)})

    rows = {}
    for s in stations:
        wx = weather.get(s.id)
        if wx is None:
            continue
        row: Dict[str, float] = {}
        last = newest.get(s.id)
        age = (t - last) / pd.Timedelta(hours=1) if last is not None else None
        if age is not None and age <= MAX_OBS_AGE_H:
            row.update(blocks[s.id].loc[last].to_dict())
            row["obs_age"] = max(1.0, age)
        else:
            b = bulletins.get(s.id)
            if b is not None and t - b.timestamp <= pd.Timedelta(hours=BULLETIN_AGE_H):
                row.update({f"{p}_m24": v for p, v in (("pm25", b.pm25), ("no2", b.no2)) if v is not None})
        if wide:
            row.update(F.neighbour_block(wide, F.neighbour_weights(coords, s.id)).iloc[0].to_dict())
        row.update(F.climatology(clim, s.id, when).iloc[0].to_dict())
        row.update(F.calendar_block(when).iloc[0].to_dict())
        comp = fires.daily_components(fire_grid, s.latitude, s.longitude,
                                      pd.date_range(t.normalize() - pd.Timedelta(days=1), t.normalize())
                                      ) if fire_grid is not None and len(fire_grid) else None
        wb = F.weather_block(with_forecast_leads(wx), comp)
        if t not in wb.index or not np.isfinite(wb.at[t, "wind_f72"]):
            continue                                   # forecast does not reach far enough
        row.update(wb.loc[t].to_dict())
        row["latitude"], row["longitude"] = s.latitude, s.longitude
        rows[s.id] = row
    return pd.DataFrame.from_dict(rows, orient="index").reindex(columns=columns).astype("float32")


# -- outputs ------------------------------------------------------------------------

def _phi(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def category_confidence(lo: float, mid: float, hi: float, pollutant: str) -> float:
    """
    Probability that the outcome falls in the same AQI category as the median,
    from the forecast's own P10 / P50 / P90 (two-piece normal in log space).
    """
    table, to_aqi = ((PM25_BREAKPOINTS, pm25_aqi) if pollutant == "pm25" else (NO2_BREAKPOINTS, no2_aqi))
    x10, x50, x90 = (math.log(v + 5.0) for v in (lo, mid, hi))
    s_lo, s_hi = max((x50 - x10) / 1.2816, 1e-3), max((x90 - x50) / 1.2816, 1e-3)

    def cdf(conc: float) -> float:
        d = math.log(conc + 5.0) - x50
        return _phi(d / (s_lo if d < 0 else s_hi))

    label = aqi_category(to_aqi(mid))
    edges = [concentration_from_sub_index(i + 0.5, table) for i in (50, 100, 200, 300, 400)]
    labels = ["Good", "Satisfactory", "Moderate", "Poor", "Very Poor", "Severe"]
    k = labels.index(label)
    upper = 1.0 if k == 5 else cdf(edges[k])
    return max(0.0, min(1.0, upper - (0.0 if k == 0 else cdf(edges[k - 1]))))


DRIVER_GROUPS = (
    ("Recent levels at this station", lambda n: n.startswith(("pm25_", "no2_")) and not n.endswith("_clim")),
    ("Neighbouring stations", lambda n: n.startswith("nbr_")),
    ("Wind", lambda n: n.startswith("wind")),
    ("Rain and humidity", lambda n: n.startswith(("rain", "rh_"))),
    ("Temperature, sunlight and mixing", lambda n: n.startswith(("temp", "trange", "press", "sun", "pbl"))),
    ("Satellite-detected fires", lambda n: n.startswith("fire")),
    ("Season, day and festivals", lambda n: n.startswith(("doy", "hour", "dow", "diwali")) or n.endswith("_clim")),
    ("Location", lambda n: n in ("latitude", "longitude")),
    ("Age of latest reading", lambda n: n == "obs_age"),
)


def group_of(name: str) -> str:
    return next(label for label, test in DRIVER_GROUPS if test(name))


def _drivers(shap: pd.Series) -> List[Dict[str, Any]]:
    """Per-group push on the 24 h PM2.5 forecast, in percent."""
    g = shap.groupby(shap.index.map(group_of)).sum()
    return [{"driver": k, "effect_pct": round(float(np.expm1(v)) * 100, 1)}
            for k, v in g.reindex(g.abs().sort_values(ascending=False).index).items()]


def _forecast_records(q: Dict[tuple, np.ndarray], i: int, t: datetime) -> List[Dict[str, Any]]:
    out = []
    for h in F.HORIZONS:
        lo, pm, hi = (float(v) for v in q[("pm25", h)][i])
        nlo, no2, nhi = (float(v) for v in q[("no2", h)][i])
        aqi = overall_aqi(pm, no2)
        dominant = "pm25" if pm25_aqi(pm) >= no2_aqi(no2) else "no2"
        conf = category_confidence(lo, pm, hi, "pm25") if dominant == "pm25" else category_confidence(nlo, no2, nhi, "no2")
        out.append({
            "horizon": h, "window_start": iso(t + timedelta(hours=h - 24)), "forecast_time": iso(t + timedelta(hours=h)),
            "predicted_pm25": round(pm, 1), "pm25_lower": round(lo, 1), "pm25_upper": round(hi, 1),
            "predicted_no2": round(no2, 1), "no2_lower": round(nlo, 1), "no2_upper": round(nhi, 1),
            "predicted_aqi": round(aqi), "aqi_lower": round(overall_aqi(lo, nlo)), "aqi_upper": round(overall_aqi(hi, nhi)),
            "category": aqi_category(aqi), "dominant_pollutant": dominant, "confidence": round(conf, 2),
        })
    return out


def _compute(db, now: datetime) -> Dict[str, Any]:
    t = pd.Timestamp(now)
    stations = db.query(Station).all()
    aq = _recent_air_quality(db, now - timedelta(days=HISTORY_DAYS))
    bulletins = {b.station_id: b for b in db.query(StationBulletin).all()}
    weather = {s.id: w for s in stations if (w := sync.load_weather(s.id)) is not None}
    out: Dict[str, Any] = {"issued": iso(now), "stations": {}, "error": None, "rows": None}
    for s in stations:
        a = aq.get(s.id)
        wx = weather.get(s.id)
        here = wx.loc[t] if wx is not None and t in wx.index else None
        out["stations"][s.id] = {
            "current": _current(a, bulletins.get(s.id), now), "history": a,
            "weather": None if here is None else {
                "temperature": _r(here["temp"]), "humidity": _r(here["humidity"]), "wind_speed": _r(here["wind_speed"]),
                "wind_direction": _r(here["wind_deg"]), "pbl_height": _r(here["pbl_height"], 0)},
            "fires": None, "forecast": [], "drivers": [],
            "unavailable_reason": None if wx is not None else "No current weather forecast for this station."}

    try:
        model = get_model()
    except (OSError, RuntimeError, KeyError, ValueError) as exc:
        logger.error("Forecast model could not be loaded: %s", exc)
        out["error"] = "The forecast model is not available on this server."
        for e in out["stations"].values():
            e["unavailable_reason"] = out["error"]
        return out

    grid = fires.live_grid()
    rows = build_rows(stations, aq, bulletins, weather, grid, _clim, t)
    out["rows"] = rows
    if rows.empty:
        return out
    q = {(p, h): model.predict(rows, p, h) for p in F.POLLUTANTS for h in F.HORIZONS}
    for i, sid in enumerate(rows.index):
        e = out["stations"][sid]
        e["forecast"] = _forecast_records(q, i, now)
        e["drivers"] = _drivers(model.contributions(rows.loc[[sid]], "pm25", 24))
        total, upwind = rows.at[sid, "fire_total"], rows.at[sid, "fire_up24"]
        if np.isfinite(total):
            e["fires"] = {"nearby_index": _r(np.expm1(total)), "upwind_index": _r(np.expm1(upwind))}
    return out


def snapshot(db) -> Dict[str, Any]:
    now = sync.utc_hour()
    key = (now, sync.data_version())
    with _lock:
        if _cache["key"] != key:
            _cache["value"] = _compute(db, now)
            _cache["key"] = key
        return _cache["value"]


def clear_cache() -> None:
    with _lock:
        _cache["key"] = None
