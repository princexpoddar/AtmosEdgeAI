"""
fires.py
========
Satellite fire activity (NASA FIRMS, VIIRS on NOAA-20) as a compact daily grid,
and the upwind fire index derived from it. Used identically in training and live.

The index for a given day only uses the two *previous* complete UTC days, so it
is always available at forecast time.
"""
import io
import glob
import logging
import os
import threading
import time
from datetime import date, datetime, timedelta
from typing import Optional

import numpy as np
import pandas as pd
import requests

from backend.app.services.ml.config import BASE_DIR

logger = logging.getLogger(__name__)

API = "https://firms.modaps.eosdis.nasa.gov/api"
BBOX = "68,8,98,38"                       # west,south,east,north (India and surroundings)
ARCHIVE_GLOB = os.path.join(BASE_DIR, "data", "firms", "viirs-jpss1_*_India.csv")
GRID_PATH = os.path.join(BASE_DIR, "data", "hourly", "fires_daily.parquet")
CELL = 0.25
RADIUS_KM = 500.0
DECAY_KM = 150.0
GRID_COLS = ["date", "lat", "lon", "frp", "n"]


class FirmsError(RuntimeError):
    pass


def to_daily_grid(df: pd.DataFrame) -> pd.DataFrame:
    """Raw detections -> FRP (MW) and count per 0.25 degree cell per UTC day."""
    if df.empty:
        return pd.DataFrame(columns=GRID_COLS)
    df = df[df["confidence"].astype(str).str.lower() != "l"]
    if "type" in df.columns:               # 0 = vegetation fire; drop gas flares and steel plants
        df = df[df["type"].isna() | (df["type"] == 0)]
    g = pd.DataFrame({
        "date": pd.to_datetime(df["acq_date"]),
        "lat": (np.floor(df["latitude"] / CELL) * CELL + CELL / 2).astype("float32"),
        "lon": (np.floor(df["longitude"] / CELL) * CELL + CELL / 2).astype("float32"),
        "frp": df["frp"].astype("float32"),
    })
    return g.groupby(["date", "lat", "lon"], as_index=False).agg(frp=("frp", "sum"), n=("frp", "size"))


def fetch_area(source: str, start: date, days: int, timeout: int = 60, retries: int = 3) -> pd.DataFrame:
    key = os.getenv("NASA_FIRMS_MAP_KEY")
    if not key:
        raise FirmsError("NASA_FIRMS_MAP_KEY is not set")
    last = ""
    for attempt in range(retries):
        try:
            r = requests.get(f"{API}/area/csv/{key}/{source}/{BBOX}/{days}/{start.isoformat()}", timeout=timeout)
            if r.status_code == 200 and r.text.startswith("latitude"):
                return pd.read_csv(io.StringIO(r.text))
            last = f"HTTP {r.status_code}"
        except requests.RequestException as exc:
            last = type(exc).__name__      # str(exc) would contain the key
        if attempt < retries - 1:
            time.sleep(3 * (attempt + 1))
    raise FirmsError(f"FIRMS {source} {start}: {last}")


def build_history(api_start: date) -> pd.DataFrame:
    """Archive CSVs, then the API from ``api_start`` to yesterday. Resumable."""
    grid = pd.read_parquet(GRID_PATH) if os.path.exists(GRID_PATH) else None
    if grid is None:
        parts = []
        for path in sorted(glob.glob(ARCHIVE_GLOB)):
            parts.append(to_daily_grid(pd.read_csv(
                path, usecols=["latitude", "longitude", "acq_date", "confidence", "frp", "type"])))
        grid = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=GRID_COLS)
    cur = api_start
    if len(grid) and grid["date"].max().date() >= api_start:
        cur = grid["date"].max().date() + timedelta(days=1)
    yesterday = datetime.utcnow().date() - timedelta(days=1)

    key = os.getenv("NASA_FIRMS_MAP_KEY")
    avail = pd.read_csv(f"{API}/data_availability/csv/{key}/VIIRS_NOAA20_SP")
    sp_end = date.fromisoformat(avail["max_date"].iloc[0])
    while cur <= yesterday:
        source, limit = ("VIIRS_NOAA20_SP", sp_end) if cur <= sp_end else ("VIIRS_NOAA20_NRT", yesterday)
        days = min(5, (limit - cur).days + 1)
        grid = pd.concat([grid, to_daily_grid(fetch_area(source, cur, days))], ignore_index=True)
        cur += timedelta(days=days)
        tmp = GRID_PATH + ".tmp"
        grid.to_parquet(tmp)
        os.replace(tmp, GRID_PATH)
    return grid


def _nearby(grid: pd.DataFrame, lat: float, lon: float) -> pd.DataFrame:
    box = RADIUS_KM / 95.0
    g = grid[grid["lat"].between(lat - box, lat + box) & grid["lon"].between(lon - box, lon + box)]
    la1, la2 = np.radians(lat), np.radians(g["lat"].to_numpy(float))
    dlon = np.radians(g["lon"].to_numpy(float) - lon)
    a = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin(dlon / 2) ** 2
    dist = 12742.0 * np.arcsin(np.sqrt(a))
    bearing = np.arctan2(np.sin(dlon) * np.cos(la2),
                         np.cos(la1) * np.sin(la2) - np.sin(la1) * np.cos(la2) * np.cos(dlon))
    return g.assign(dist=dist, bearing=bearing)[dist <= RADIUS_KM]


def daily_components(grid: pd.DataFrame, lat: float, lon: float, days: pd.DatetimeIndex) -> pd.DataFrame:
    """
    Wind-independent daily components around a station. Projecting the east and
    north components on the wind gives the upwind index without revisiting fires.
    """
    g = _nearby(grid, lat, lon)
    w = g["frp"] * np.exp(-g["dist"] / DECAY_KM)
    d = pd.DataFrame({"date": g["date"], "total": w, "east": w * np.sin(g["bearing"]),
                      "north": w * np.cos(g["bearing"]), "count": g["n"]}).groupby("date").sum()
    d = d.reindex(pd.date_range(days.min() - pd.Timedelta(days=2), days.max()), fill_value=0.0)
    two = (d.shift(1) + d.shift(2)).reindex(days)          # previous two complete days
    covered = grid["date"].max() if len(grid) else pd.Timestamp.min
    two[two.index - pd.Timedelta(days=1) > covered] = np.nan    # unknown is not "no fires"
    return two.astype("float32")


def upwind_index(comp: pd.DataFrame, wind_u_from: pd.Series, wind_v_from: pd.Series) -> pd.Series:
    """
    Fire load weighted to the side the wind blows FROM. ``wind_u_from`` and
    ``wind_v_from`` form the unit vector pointing towards the wind's origin.
    """
    along = comp["east"] * wind_u_from + comp["north"] * wind_v_from
    return (0.5 * (comp["total"] + along)).clip(lower=0)


# -- live -------------------------------------------------------------------------

_live: Optional[pd.DataFrame] = None
_live_at = 0.0
_live_lock = threading.Lock()


def live_grid(max_age_s: int = 3 * 3600) -> Optional[pd.DataFrame]:
    """Detections for the last three days, cached. None if FIRMS is unreachable."""
    global _live, _live_at
    with _live_lock:
        if time.time() - _live_at < (max_age_s if _live is not None else 600):
            return _live
        _live_at = time.time()
        try:
            start = datetime.utcnow().date() - timedelta(days=3)
            _live = to_daily_grid(fetch_area("VIIRS_NOAA20_NRT", start, 4, timeout=20, retries=1))
        except (FirmsError, ValueError, KeyError) as exc:
            logger.warning("Live fire data unavailable: %s", exc)
        return _live
