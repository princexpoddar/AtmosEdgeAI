"""
openaq_hourly.py
================
Correct, compact OpenAQ v3 history client. Shared by training and live serving.

Why this replaced the old collector: OpenAQ v3 takes ``datetime_from`` /
``datetime_to``. The old code sent ``date_from`` / ``date_to``, which the API
silently ignores, so every monthly request returned the same oldest ~1000 rows
and the "multi-year" dataset was really a few weeks per station, repeated.
``fetch_hours`` therefore also *verifies* that what came back is in range.

Timestamps are naive UTC and mark the START of the averaging hour.
"""
import logging
import os
import threading
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import pandas as pd
import requests

from backend.app.services.ml.config import BASE_DIR, config

logger = logging.getLogger(__name__)

API = "https://api.openaq.org/v3"
HOURLY_DIR = os.path.join(BASE_DIR, "data", "hourly")
POLLUTANTS = ("pm25", "no2")


class _RateLimiter:
    """Spaces calls so we stay under OpenAQ's 60/min, across threads."""

    def __init__(self, min_interval: float):
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = max(0.0, self._next - now)
            self._next = max(now, self._next) + self.min_interval
        if delay:
            time.sleep(delay)


_limiter = _RateLimiter(1.05)


class OpenAQError(RuntimeError):
    pass


class OpenAQTimeout(OpenAQError):
    """The server gave up on the query (HTTP 408/504); a shorter window usually works."""


def _get(path: str, params: Optional[dict] = None, retries: int = 6, timeout: int = 30) -> dict:
    key = os.getenv("OPENAQ_API_KEY")
    if not key:
        raise OpenAQError("OPENAQ_API_KEY is not set")
    backoff = 2.0
    last, timeouts = "no attempt made", 0
    for _ in range(retries):
        _limiter.wait()
        try:
            r = requests.get(f"{API}{path}", headers={"X-API-Key": key}, params=params, timeout=timeout)
        except requests.RequestException as exc:
            last = type(exc).__name__
        else:
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code}"
            if r.status_code == 429:
                time.sleep(float(r.headers.get("X-Ratelimit-Reset", backoff)) + 1)
                continue
            if r.status_code in (408, 504):
                timeouts += 1
                if timeouts == 2:
                    raise OpenAQTimeout(f"GET {path} failed: {last}")
            elif r.status_code < 500:
                break
        time.sleep(backoff)
        backoff = min(60.0, backoff * 2)
    raise OpenAQError(f"GET {path} failed: {last}")


def location_ids(station_id: str) -> List[int]:
    """OpenAQ location ids holding this station's data (some were re-registered)."""
    override = config.openaq_locations.get(str(station_id))
    if override:
        return list(override)
    return [int(station_id)] if str(station_id).isdigit() else []


def get_sensors(location_id: int) -> Dict[str, List[int]]:
    """{'pm25': [sensor ids], 'no2': [...]}, restricted to ug/m3 sensors."""
    out: Dict[str, List[int]] = {}
    for s in _get(f"/locations/{location_id}/sensors").get("results", []):
        p = s.get("parameter", {})
        if p.get("name") in POLLUTANTS and "g/m" in (p.get("units") or ""):
            out.setdefault(p["name"], []).append(int(s["id"]))
    return out


def fetch_hours(sensor_id: int, start: datetime, end: datetime, **kw) -> pd.Series:
    """Hourly means for one sensor over [start, end). Splits windows the server times out on."""
    try:
        return _fetch_hours(sensor_id, start, end, **kw)
    except OpenAQTimeout:
        if end - start < timedelta(days=20):
            raise
        mid = (start + (end - start) / 2).replace(minute=0, second=0, microsecond=0)
        return fetch_hours(sensor_id, start, mid, **kw).combine_first(fetch_hours(sensor_id, mid, end, **kw))


def _fetch_hours(sensor_id: int, start: datetime, end: datetime, **kw) -> pd.Series:
    rows, page = [], 1
    while True:
        res = _get(
            f"/sensors/{sensor_id}/hours",
            {
                "datetime_from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "datetime_to": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "limit": 1000,
                "page": page,
            },
            **kw,
        ).get("results", [])
        rows += [(x["period"]["datetimeFrom"]["utc"], x.get("value")) for x in res]
        if len(res) < 1000:
            break
        page += 1
    if not rows:
        return pd.Series(dtype="float64", index=pd.DatetimeIndex([], name="timestamp"))

    s = pd.DataFrame(rows, columns=["timestamp", "v"])
    s["timestamp"] = pd.to_datetime(s["timestamp"], utc=True).dt.tz_localize(None).dt.floor("h")
    s = s.dropna().groupby("timestamp")["v"].mean().astype(float)

    outside = (s.index < start - timedelta(hours=2)) | (s.index > end + timedelta(hours=2))
    if outside.mean() > 0.01:
        raise OpenAQError(
            f"sensor {sensor_id}: {outside.mean():.0%} of rows fall outside the requested "
            "window; the API ignored the date filter"
        )
    return s


def fetch_station(station_id: str, start: datetime, end: datetime, **kw) -> pd.DataFrame:
    """Hourly pm25 / no2 for a station. Earlier-listed locations win on overlap."""
    cols: Dict[str, pd.Series] = {}
    for loc in location_ids(station_id):
        for pollutant, sensors in get_sensors(loc).items():
            for sid in sensors:
                s = fetch_hours(sid, start, end, **kw)
                cols[pollutant] = cols[pollutant].combine_first(s) if pollutant in cols else s
    df = pd.DataFrame(cols).reindex(columns=list(POLLUTANTS))
    df.index.name = "timestamp"
    return df.sort_index()


def hourly_path(station_id: str) -> str:
    return os.path.join(HOURLY_DIR, f"aq_{station_id}.parquet")


def update_station_history(station_id: str, start_year: int = 2018) -> pd.DataFrame:
    """
    Incrementally downloads a station's history, checkpointing each year, so an
    interrupted run resumes instead of starting again.
    """
    os.makedirs(HOURLY_DIR, exist_ok=True)
    path = hourly_path(station_id)
    now = datetime.utcnow().replace(minute=0, second=0, microsecond=0)
    have = pd.read_parquet(path) if os.path.exists(path) else None
    done_through = datetime(start_year, 1, 1)
    if have is not None and have.attrs.get("done_through"):
        done_through = datetime.fromisoformat(have.attrs["done_through"])

    sensors = [(p, sid) for loc in location_ids(station_id) for p, ids in get_sensors(loc).items() for sid in ids]
    while done_through < now:
        end = min(now, datetime(done_through.year + 1, 1, 1))
        cols: Dict[str, pd.Series] = {}
        for pollutant, sid in sensors:
            s = fetch_hours(sid, done_through, end)
            cols[pollutant] = cols[pollutant].combine_first(s) if pollutant in cols else s
        chunk = pd.DataFrame(cols).reindex(columns=list(POLLUTANTS))
        chunk.index.name = "timestamp"
        have = chunk if have is None or have.empty else pd.concat([have, chunk[~chunk.index.isin(have.index)]]).sort_index()
        have = have.astype("float32")
        have.attrs["done_through"] = end.isoformat()
        tmp = path + ".tmp"
        have.to_parquet(tmp)
        os.replace(tmp, path)
        done_through = end
    return have
