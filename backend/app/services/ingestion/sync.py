"""
sync.py
=======
Keeps the local database current. One pass:

1. OpenAQ hourly PM2.5 / NO2 since each station's last stored hour
2. CPCB bulletin (24 h means), the fallback when a station's hourly feed is down
3. Open-Meteo: recent hours + forecast, cached on disk for the forecaster
4. NASA FIRMS detections

Observations are stored under the hour they were measured. A source that fails
leaves a gap; old values are never re-stamped as new and nothing is invented.
"""
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional

import pandas as pd
from sqlalchemy import func
from sqlalchemy.dialects.sqlite import insert

from backend.app.core.database import SessionLocal, Station, StationBulletin, StationReading
from backend.app.services.data_pipeline import fires, openaq_hourly, openmeteo_hourly
from backend.app.services.ingestion import bulletin, health
from backend.app.services.ml.config import BASE_DIR

logger = logging.getLogger(__name__)

LIVE_DIR = os.path.join(BASE_DIR, "data", "live")
BACKFILL_DAYS = 30          # history fetched for a station seen for the first time
OVERLAP_HOURS = 48          # re-read recent hours: OpenAQ fills outages late (same number of requests)
WEATHER_MAX_AGE_H = 12      # beyond this a cached weather forecast is not used

_lock = threading.Lock()
_sensor_cache: Dict[str, dict] = {}
_version = 0                # bumped on every pass, lets caches know data changed


def data_version() -> int:
    return _version


def utc_hour() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, minute=0, second=0, microsecond=0)


# -- weather --------------------------------------------------------------------

def weather_file(station_id: str) -> str:
    return os.path.join(LIVE_DIR, f"weather_{station_id}.parquet")


def refresh_weather(station_id: str, lat: float, lon: float) -> bool:
    t0 = time.time()
    try:
        df = openmeteo_hourly.fetch_live(lat, lon)
    except openmeteo_hourly.WeatherError as exc:
        health.record("OPEN_METEO", False, time.time() - t0)
        logger.warning("Weather for %s unavailable: %s", station_id, exc)
        return False
    health.record("OPEN_METEO", True, time.time() - t0)
    os.makedirs(LIVE_DIR, exist_ok=True)
    tmp = f"{weather_file(station_id)}.{threading.get_ident()}.tmp"
    df.to_parquet(tmp)
    os.replace(tmp, weather_file(station_id))
    return True


def load_weather(station_id: str) -> Optional[pd.DataFrame]:
    """Cached weather, or None if missing or too old to call a forecast."""
    path = weather_file(station_id)
    if not os.path.exists(path) or time.time() - os.path.getmtime(path) > WEATHER_MAX_AGE_H * 3600:
        return None
    return pd.read_parquet(path)


# -- air quality ------------------------------------------------------------------

def _fetch_air_quality(station_id: str, start: datetime, end: datetime) -> pd.DataFrame:
    if station_id not in _sensor_cache:            # sensor ids are stable; saves one call per location
        _sensor_cache[station_id] = [s for loc in openaq_hourly.location_ids(station_id)
                                     for s in openaq_hourly.get_sensors(loc).items()]
    cols: Dict[str, pd.Series] = {}
    for pollutant, sensors in _sensor_cache[station_id]:
        for sensor in sensors:
            s = openaq_hourly.fetch_hours(sensor, start, end, retries=3, timeout=20)
            cols[pollutant] = cols[pollutant].combine_first(s) if pollutant in cols else s
    return pd.DataFrame(cols).reindex(columns=list(openaq_hourly.POLLUTANTS))


def upsert_readings(db, station_id: str, df: pd.DataFrame) -> int:
    """Insert or update hourly rows. A missing value never erases a stored one."""
    cols = [c for c in df.columns if c in StationReading.__table__.columns]
    df = df.dropna(how="all", subset=cols)
    if df.empty:
        return 0
    rows = [{"station_id": station_id, "timestamp": t.to_pydatetime(),
             **{c: (None if pd.isna(v) else float(v)) for c, v in zip(cols, vals)}}
            for t, vals in zip(df.index, df[cols].itertuples(index=False, name=None))]
    for i in range(0, len(rows), 500):
        stmt = insert(StationReading).values(rows[i:i + 500])
        stmt = stmt.on_conflict_do_update(
            index_elements=["station_id", "timestamp"],
            set_={c: func.coalesce(stmt.excluded[c], getattr(StationReading, c)) for c in cols})
        db.execute(stmt)
    db.commit()
    return len(rows)


def _last_observation(db, station_id: str) -> Optional[datetime]:
    return db.query(func.max(StationReading.timestamp)).filter(
        StationReading.station_id == station_id, StationReading.pm25.isnot(None)).scalar()


def _sync_station(station: dict, start: datetime, end: datetime) -> dict:
    """Network work for one station; runs in a worker thread and never raises."""
    out: Dict[str, Any] = {"id": station["id"], "aq": None, "weather": False}
    t0 = time.time()
    try:
        out["aq"] = _fetch_air_quality(station["id"], start, end)
        health.record("OPENAQ", True, time.time() - t0)
    except openaq_hourly.OpenAQError as exc:
        health.record("OPENAQ", False, time.time() - t0)
        logger.warning("OpenAQ for %s unavailable: %s", station["id"], exc)
    out["weather"] = refresh_weather(station["id"], station["latitude"], station["longitude"])
    return out


def run_sync() -> Dict[str, Any]:
    """One full pass. Safe to call concurrently; a second caller returns at once."""
    global _version
    if not _lock.acquire(blocking=False):
        return {"status": "skipped", "message": "A sync is already running."}
    t0 = time.time()
    db = SessionLocal()
    try:
        now = utc_hour()
        stations = [{"id": s.id, "name": s.name, "latitude": s.latitude, "longitude": s.longitude}
                    for s in db.query(Station).all()]
        starts = {}
        for s in stations:
            last = _last_observation(db, s["id"])
            first = now - timedelta(days=BACKFILL_DAYS)
            starts[s["id"]] = max(first, last - timedelta(hours=OVERLAP_HOURS)) if last else first

        feed = bulletin.fetch()
        in_bulletin = 0
        for s in stations:
            row = bulletin.lookup(feed, s["id"], s["name"])
            if row:
                in_bulletin += 1
                db.merge(StationBulletin(station_id=s["id"], timestamp=row["time"], pm25=row["pm25"], no2=row["no2"]))
        db.commit()

        with_aq = with_wx = rows = 0
        with ThreadPoolExecutor(max_workers=6) as pool:
            for res in pool.map(lambda s: _sync_station(s, starts[s["id"]], now + timedelta(hours=1)), stations):
                with_wx += res["weather"]
                df = res["aq"]
                if df is not None and not df.empty:
                    with_aq += 1
                    rows += upsert_readings(db, res["id"], df)
                if res["weather"]:                 # past hours only; the rest is a forecast
                    wx = load_weather(res["id"])
                    if wx is not None:
                        upsert_readings(db, res["id"], wx[wx.index <= now])
        grid = fires.live_grid()
        health.record("NASA_FIRMS", grid is not None)
        _version += 1
        result = {"status": "success" if with_aq else "failed", "stations": len(stations), "synced": with_aq,
                  "failures": len(stations) - with_aq, "rows_written": rows, "weather": with_wx,
                  "bulletin": in_bulletin, "fires": grid is not None, "seconds": round(time.time() - t0, 1)}
        logger.info("Sync finished: %s", result)
        return result
    finally:
        db.close()
        _lock.release()


# -- background schedule ------------------------------------------------------------

_stop = threading.Event()


def start_scheduler(job: Callable[[], Any] = None, interval_s: int = 3600) -> None:
    """Runs ``job`` (default: ``run_sync``) now and then every hour, unless AUTO_SYNC=0."""
    job = job or run_sync
    if os.getenv("AUTO_SYNC", "1") == "0":
        logger.info("AUTO_SYNC=0: live data updates only on request")
        return
    _stop.clear()

    def loop():
        while not _stop.is_set():
            try:
                job()
            except Exception:
                logger.exception("Scheduled sync failed")
            _stop.wait(interval_s)

    threading.Thread(target=loop, name="live-sync", daemon=True).start()


def stop_scheduler() -> None:
    _stop.set()
