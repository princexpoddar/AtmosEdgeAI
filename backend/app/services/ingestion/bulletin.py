"""
bulletin.py
===========
CPCB national bulletin (data.gov.in "Real time Air Quality Index").

``avg_value`` in this feed is the pollutant's **AQI sub-index over the last 24 h**,
not a concentration. It is converted back to ug/m3 here, once, so nothing
downstream can mistake one for the other. Used only as a fallback for stations
whose hourly feed is down, and only on an exact station match: another station in
the same city is not a substitute.
"""
import logging
import os
import re
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import requests

from backend.app.services.aqi import NO2_BREAKPOINTS, PM25_BREAKPOINTS, concentration_from_sub_index
from backend.app.services.ingestion import health

logger = logging.getLogger(__name__)

URL = "https://api.data.gov.in/resource/3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69"
# The gateway rejects the default python-requests user agent.
HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
IST = timedelta(hours=5, minutes=30)

# Stations renamed, or handed to another agency, since the registry was made.
ALIASES = {
    "5570": "aya nagar delhi iitm",
    "site_107": "pusa delhi iitm",
    "2596": "railway lines solapur mpcb formerly know as solapur solapur mpcb",
}


def normalise(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower().replace("new delhi", "delhi")).strip()


def parse(records: List[dict]) -> Dict[str, dict]:
    """Normalised station name -> {'time' (naive UTC), 'pm25', 'no2'} in ug/m3, 24 h means."""
    tables = {"PM2.5": ("pm25", PM25_BREAKPOINTS), "NO2": ("no2", NO2_BREAKPOINTS)}
    out: Dict[str, dict] = {}
    for r in records:
        if r.get("pollutant_id") not in tables:
            continue
        col, table = tables[r["pollutant_id"]]
        try:
            value = concentration_from_sub_index(float(r.get("avg_value")), table)
            when = datetime.strptime(r["last_update"], "%d-%m-%Y %H:%M:%S") - IST
        except (TypeError, ValueError, KeyError):
            continue                                   # "NA" values
        row = out.setdefault(normalise(r.get("station", "")), {"time": when, "pm25": None, "no2": None})
        row[col], row["time"] = value, max(row["time"], when)
    return out


def fetch(timeout: int = 40) -> Dict[str, dict]:
    """Whole-country bulletin. Empty dict on failure; never raises."""
    key = os.getenv("DATA_GOV_IN_API_KEY")
    if not key:
        logger.warning("DATA_GOV_IN_API_KEY is not set; bulletin skipped")
        return {}
    t0 = time.time()
    try:
        r = requests.get(URL, params={"api-key": key, "format": "json", "limit": 5000}, headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        records = r.json().get("records", [])
    except (requests.RequestException, ValueError) as exc:
        health.record("DATA_GOV_IN", False, time.time() - t0)
        logger.warning("CPCB bulletin unavailable: %s", type(exc).__name__)   # str(exc) holds the key
        return {}
    health.record("DATA_GOV_IN", bool(records), time.time() - t0)
    return parse(records)


def lookup(bulletin: Dict[str, dict], station_id: str, station_name: str) -> Optional[dict]:
    return bulletin.get(ALIASES.get(str(station_id), normalise(station_name)))
