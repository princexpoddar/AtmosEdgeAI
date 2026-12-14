"""
dataset.py
==========
Turns the hourly caches in ``data/hourly`` into a supervised table.

One row = (station, issue time). Feature code lives in ``features.py`` and is
shared with live serving.
"""
import glob
import json
import logging
import os
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from backend.app.services.data_pipeline import fires as fires_mod
from backend.app.services.data_pipeline.openaq_hourly import hourly_path
from backend.app.services.data_pipeline.openmeteo_hourly import FORECAST_COLS, LEADS, WX_COLS, weather_path
from backend.app.services.ml import features as F
from backend.app.services.ml.config import BASE_DIR

logger = logging.getLogger(__name__)

REANALYSIS_DIR = os.path.join(BASE_DIR, "data", "raw", "weather")


def load_stations() -> pd.DataFrame:
    with open(os.path.join(BASE_DIR, "data", "selected_stations.json"), encoding="utf-8") as f:
        s = pd.DataFrame(json.load(f))
    s["id"] = s["id"].astype(str)
    return s.set_index("id")


def load_air_quality(station_id: str) -> pd.DataFrame:
    return F.clean_pollutants(pd.read_parquet(hourly_path(station_id)))


def _regular(df: pd.DataFrame) -> pd.DataFrame:
    df = df[~df.index.duplicated()].sort_index()
    return df.reindex(pd.date_range(df.index.min(), df.index.max(), freq="h", name="timestamp"))


def load_weather(station_id: str) -> List[pd.DataFrame]:
    """
    Weather segments. Before 2023 no archived forecasts exist, so reanalysis
    stands in for the forecast; from 2025 the real forecasts as issued are used.
    Validation and test data come only from the second kind.
    """
    out = []
    files = [p for p in sorted(glob.glob(os.path.join(REANALYSIS_DIR, station_id, "*.csv")))
             if 2018 <= int(os.path.basename(p)[:4]) <= 2022]
    if files:
        era = pd.concat([pd.read_csv(p, parse_dates=["timestamp"], usecols=["timestamp", *WX_COLS]) for p in files])
        era = _regular(era.set_index("timestamp")).astype("float32")
        for c in FORECAST_COLS:
            for n in LEADS:
                era[f"{c}_d{n}"] = era[c]
        out.append(era)
    if os.path.exists(weather_path(station_id)):
        out.append(_regular(pd.read_parquet(weather_path(station_id))))
    return out


def with_forecast_leads(live: pd.DataFrame) -> pd.DataFrame:
    """Live weather already holds the current forecast, so every lead reads from it."""
    live = _regular(live).copy()
    for c in FORECAST_COLS:
        for n in LEADS:
            live[f"{c}_d{n}"] = live[c]
    return live


def sample_ages(n: int, rng: np.random.Generator) -> np.ndarray:
    """Hours between the newest observation and now: usually 1-6, sometimes a long outage."""
    kind = rng.random(n)
    age = rng.integers(1, 7, n)
    age = np.where(kind > 0.85, rng.integers(7, 25, n), age)
    return np.where(kind > 0.95, rng.integers(25, 97, n), age)


def build_table(before: pd.Timestamp, stride: int = 3, seed: int = 42, fixed_age: Optional[int] = None,
                start: Optional[pd.Timestamp] = None, blind_fraction: float = 0.04) -> pd.DataFrame:
    """
    ``before``      climatology only uses observations earlier than this
    ``fixed_age``   observation age for every row (evaluation); random if None
    ``blind_fraction``  training rows whose own hourly history is hidden, so the
                    model learns to cope with a dead hourly feed. Half of them
                    keep the 24 h mean, as the CPCB bulletin provides live.
    """
    rng = np.random.default_rng(seed)
    st = load_stations()
    aq = {sid: load_air_quality(sid) for sid in st.index if os.path.exists(hourly_path(sid))}
    aq = {sid: a for sid, a in aq.items() if len(a)}
    clim = F.climatology_table(aq, before)
    blocks = {sid: F.aq_block(a) for sid, a in aq.items()}
    wide = {c: pd.DataFrame({sid: b[c] for sid, b in blocks.items()}).sort_index() for c in F.NEIGHBOUR_COLS}
    coords = {sid: (st.loc[sid, "latitude"], st.loc[sid, "longitude"]) for sid in blocks}
    grid = pd.read_parquet(fires_mod.GRID_PATH) if os.path.exists(fires_mod.GRID_PATH) else None

    parts = []
    for sid, block in blocks.items():
        segments = load_weather(sid)
        if not segments:
            logger.warning("%s: no weather, skipped", sid)
            continue
        lat, lon = coords[sid]
        wx_parts = []
        for seg in segments:
            comp = None
            if grid is not None:
                comp = fires_mod.daily_components(
                    grid, lat, lon, pd.date_range(seg.index.min().normalize(), seg.index.max().normalize()))
            wx_parts.append(F.weather_block(seg, comp))
        wx = pd.concat(wx_parts)
        wx = wx[~wx.index.duplicated(keep="last")]

        y = F.targets(aq[sid]).dropna(how="all")
        t = y.index.intersection(wx.index)
        if start is not None:
            t = t[t >= start]
        t = t[(t.hour + t.dayofyear) % stride == 0]
        if not len(t):
            continue
        nbr = F.neighbour_block(wide, F.neighbour_weights(coords, sid))

        age = np.full(len(t), fixed_age) if fixed_age is not None else sample_ages(len(t), rng)
        seen = t - pd.to_timedelta(age, unit="h")
        own = block.reindex(seen)
        own.index = t
        # Neighbours report independently, so their data is fresh even if ours is old.
        nbr_age = np.full(len(t), fixed_age) if fixed_age is not None else rng.integers(1, 7, len(t))
        near = nbr.reindex(t - pd.to_timedelta(nbr_age, unit="h"))
        near.index = t
        row = pd.concat([own, near, F.climatology(clim, sid, t), F.calendar_block(t), wx.loc[t], y.loc[t]], axis=1)
        row["obs_age"] = age.astype("float32")
        if fixed_age is None:
            u = rng.random(len(t))
            blind, bulletin = u < blind_fraction, u < blind_fraction / 2
            m24 = [f"{p}_m24" for p in F.POLLUTANTS]
            row.loc[blind, [c for c in block.columns if c not in m24] + ["obs_age"]] = np.nan
            row.loc[blind & ~bulletin, m24] = np.nan
        row["latitude"], row["longitude"] = np.float32(lat), np.float32(lon)
        row["station_id"] = sid
        parts.append(row)
    df = pd.concat(parts)
    df["station_id"] = df["station_id"].astype("category")
    df.index.name = "issued"
    return df


def climatology_all(before: pd.Timestamp) -> pd.DataFrame:
    st = load_stations()
    return F.climatology_table(
        {sid: load_air_quality(sid) for sid in st.index if os.path.exists(hourly_path(sid))}, before)
