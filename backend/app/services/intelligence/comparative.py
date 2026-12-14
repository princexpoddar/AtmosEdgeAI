"""
City comparison from measured data only.

``change_pct`` compares the last 12 months with the same calendar months of
2018-2019 (geometric monthly means, only months present in both, at least six).
It describes what happened. It says nothing about why.
"""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from backend.app.config.intelligence_rules import PM25_DAILY_STANDARD
from backend.app.core.database import Station, StationReading
from backend.app.services.aqi import aqi_category, overall_aqi
from backend.app.services.forecasting import inference

WINDOW_DAYS = 30


def _daily_means(db: Session, since: datetime) -> pd.DataFrame:
    q = db.query(StationReading.station_id, StationReading.timestamp, StationReading.pm25).filter(
        StationReading.timestamp >= since, StationReading.pm25.isnot(None))
    df = pd.DataFrame(q.all(), columns=["station_id", "timestamp", "pm25"])
    if df.empty:
        return pd.DataFrame(columns=["station_id", "day", "pm25"])
    df["day"] = (pd.to_datetime(df["timestamp"]) + pd.Timedelta(hours=5, minutes=30)).dt.normalize()
    g = df.groupby(["station_id", "day"])["pm25"].agg(["mean", "count"]).reset_index()
    return g[g["count"] >= 16].rename(columns={"mean": "pm25"})


def long_term_change(clim: pd.DataFrame, station_ids: List[str], now: datetime) -> Optional[float]:
    t = clim[clim["station_id"].isin(station_ids) & (clim["pollutant"] == "pm25") & (clim["count"] >= 240)]
    month = t["year"] * 12 + t["month"] - 1
    this = now.year * 12 + now.month - 1
    recent = t[(month > this - 12) & (month <= this)]
    base = t[t["year"].isin((2018, 2019))]
    changes = []
    for sid in station_ids:
        a, b = (x[x["station_id"] == sid].groupby("month")[["sum", "count"]].sum() for x in (recent, base))
        both = a.index.intersection(b.index)
        if len(both) >= 6:
            level = [np.expm1(x.loc[both, "sum"] / x.loc[both, "count"]).mean() for x in (a, b)]
            changes.append(100 * (level[0] / level[1] - 1))
    return round(float(np.mean(changes)), 1) if changes else None


def generate_comparative_analytics(db: Session) -> Dict[str, Any]:
    snap = inference.snapshot(db)
    now = pd.Timestamp(snap["issued"]).tz_localize(None).to_pydatetime()
    daily = _daily_means(db, now - timedelta(days=WINDOW_DAYS))
    clim = inference._clim
    cities: Dict[str, List[Station]] = {}
    for s in db.query(Station).all():
        cities.setdefault(s.city or "Unknown", []).append(s)

    rows = []
    for city, stations in cities.items():
        ids = [s.id for s in stations]
        cur = [snap["stations"][i]["current"] for i in ids]
        aqi = [c["aqi"] for c in cur if c["aqi"] is not None]
        tomorrow = [snap["stations"][i]["forecast"][0]["predicted_aqi"] for i in ids if snap["stations"][i]["forecast"]]
        d = daily[daily["station_id"].isin(ids)]
        pm30 = float(d["pm25"].mean()) if len(d) >= 10 else None
        rows.append({
            "city": city, "state": stations[0].state, "station_count": len(ids),
            "avg_aqi": round(float(np.mean(aqi))) if aqi else None,
            "category": aqi_category(float(np.mean(aqi))) if aqi else "Unavailable",
            "forecast_aqi_24h": round(float(np.mean(tomorrow))) if tomorrow else None,
            "avg_pm25_30d": None if pm30 is None else round(pm30, 1),
            "days_within_standard_pct": round(100 * float((d["pm25"] <= PM25_DAILY_STANDARD).mean())) if pm30 is not None else None,
            "change_vs_2018_19_pct": long_term_change(clim, ids, now) if clim is not None else None,
        })
    rows.sort(key=lambda r: (r["avg_pm25_30d"] is None, r["avg_pm25_30d"] or 0))
    ranked = [r for r in rows if r["avg_pm25_30d"] is not None]
    changed = sorted((r for r in rows if r["change_vs_2018_19_pct"] is not None), key=lambda r: r["change_vs_2018_19_pct"])
    return {"city_rankings": rows, "best_performing_city": ranked[0]["city"] if ranked else None,
            "highest_risk_city": ranked[-1]["city"] if ranked else None,
            "long_term_changes": [{"city": r["city"], "change_pct": r["change_vs_2018_19_pct"]} for r in changed],
            "window_days": WINDOW_DAYS, "daily_standard": PM25_DAILY_STANDARD}
