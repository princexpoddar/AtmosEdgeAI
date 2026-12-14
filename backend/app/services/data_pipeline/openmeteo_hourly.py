"""
openmeteo_hourly.py
===================
Hourly weather for training and serving, from one place and in one schema.

Two products are used:

* ``fetch_live``           - recent analysis + the current forecast (serving)
* ``fetch_previous_runs``  - what the forecast *actually said* 1, 2 and 3 days
                             ahead (training / honest evaluation)

Training on reanalysis for the target window would let the model see the weather
that really happened, which nobody knows at forecast time; scores would look
better than the product can deliver.

Timestamps are naive UTC. Wind speed is km/h.
"""
import logging
import os
import time
from datetime import date, datetime, timedelta
from typing import Dict, List

import pandas as pd
import requests

from backend.app.services.data_pipeline.openaq_hourly import HOURLY_DIR

logger = logging.getLogger(__name__)

LIVE_URL = "https://api.open-meteo.com/v1/forecast"
PREVIOUS_RUNS_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"

# API name -> our column
VARS: Dict[str, str] = {
    "temperature_2m": "temp",
    "relative_humidity_2m": "humidity",
    "surface_pressure": "surface_pressure",
    "wind_speed_10m": "wind_speed",
    "wind_direction_10m": "wind_deg",
    "precipitation": "precipitation",
    "boundary_layer_height": "pbl_height",
    "shortwave_radiation": "solar_radiation",
}
WX_COLS: List[str] = list(VARS.values())
LEADS = (1, 2, 3)
# Open-Meteo archives no past *forecasts* of boundary-layer height, so a future PBL
# feature could not be validated honestly. PBL is used for past hours only.
FORECAST_COLS: List[str] = [c for c in WX_COLS if c != "pbl_height"]


class WeatherError(RuntimeError):
    pass


def _get(url: str, params: dict, retries: int, timeout: int) -> dict:
    backoff, last = 2.0, ""
    for _ in range(retries):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code} {r.text[:150]}"
            if r.status_code == 429:
                backoff = max(backoff, 61.0 if "inute" in r.text else 600.0)
            elif r.status_code < 500:
                break
        except requests.RequestException as exc:
            last = type(exc).__name__
        if _ < retries - 1:
            time.sleep(backoff)
        backoff *= 2
    raise WeatherError(f"Open-Meteo request failed: {last}")


def _frame(payload: dict, rename: Dict[str, str]) -> pd.DataFrame:
    h = payload["hourly"]
    df = pd.DataFrame({new: h.get(old) for old, new in rename.items()}, index=pd.to_datetime(h["time"]))
    df.index.name = "timestamp"
    return df.astype("float32")


def fetch_live(lat: float, lon: float, past_days: int = 4, forecast_days: int = 5,
               retries: int = 2, timeout: int = 12) -> pd.DataFrame:
    """Recent hours plus the current forecast, continuous hourly."""
    return _frame(
        _get(LIVE_URL, {"latitude": lat, "longitude": lon, "hourly": ",".join(VARS),
                        "past_days": past_days, "forecast_days": forecast_days}, retries, timeout),
        VARS,
    )


def fetch_previous_runs(lat: float, lon: float, start: date, end: date) -> pd.DataFrame:
    """Analysis columns plus ``<col>_d1..d3``: the same hour as forecast N days earlier."""
    rename = dict(VARS)
    for lead in LEADS:
        rename.update({f"{api}_previous_day{lead}": f"{col}_d{lead}" for api, col in VARS.items() if col in FORECAST_COLS})
    return _frame(
        _get(PREVIOUS_RUNS_URL, {"latitude": lat, "longitude": lon, "hourly": ",".join(rename),
                                 "start_date": start.isoformat(), "end_date": end.isoformat()}, 8, 90),
        rename,
    )


def weather_path(station_id: str) -> str:
    return os.path.join(HOURLY_DIR, f"wx_{station_id}.parquet")


def update_station_weather(station_id: str, lat: float, lon: float, start: date) -> pd.DataFrame:
    """Incremental cache of ``fetch_previous_runs`` in ~120 day chunks."""
    os.makedirs(HOURLY_DIR, exist_ok=True)
    path = weather_path(station_id)
    have = pd.read_parquet(path) if os.path.exists(path) else pd.DataFrame()
    cur = start if have.empty else have.index.max().date()
    today = datetime.utcnow().date()
    while cur < today:
        end = min(today, cur + timedelta(days=120))
        chunk = fetch_previous_runs(lat, lon, cur, end)
        have = pd.concat([have, chunk]) if not have.empty else chunk
        have = have[~have.index.duplicated(keep="last")].sort_index()
        tmp = path + ".tmp"
        have.to_parquet(tmp)
        os.replace(tmp, path)
        cur = end
    return have
