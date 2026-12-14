"""
aqi.py
======
The one implementation of the Indian (CPCB) AQI in this project.

CPCB defines the PM2.5 and NO2 sub-indices on **24-hour mean** concentrations.
Feed these functions 24h means; a single hour's reading overstates rush-hour and
understates mid-afternoon air quality.
"""
import math
from typing import Optional

# (concentration low, high, index low, high) in ug/m3. The last PM2.5 and NO2 bands
# are open ended; the upper edge is the one used in CPCB's own AQI calculator.
PM25_BREAKPOINTS = [
    (0, 30, 0, 50), (30, 60, 50, 100), (60, 90, 100, 200),
    (90, 120, 200, 300), (120, 250, 300, 400), (250, 380, 400, 500),
]
NO2_BREAKPOINTS = [
    (0, 40, 0, 50), (40, 80, 50, 100), (80, 180, 100, 200),
    (180, 280, 200, 300), (280, 400, 300, 400), (400, 520, 400, 500),
]


def _valid(x: Optional[float]) -> bool:
    return x is not None and not math.isnan(x)


def sub_index(conc: Optional[float], table) -> Optional[float]:
    if not _valid(conc):
        return None
    conc = max(0.0, float(conc))
    for lo, hi, ilo, ihi in table:
        if conc <= hi:
            return ilo + (conc - lo) * (ihi - ilo) / (hi - lo)
    return 500.0


def concentration_from_sub_index(index: Optional[float], table) -> Optional[float]:
    """Inverse of ``sub_index``."""
    if not _valid(index):
        return None
    index = min(500.0, max(0.0, float(index)))
    for lo, hi, ilo, ihi in table:
        if index <= ihi:
            return lo + (index - ilo) * (hi - lo) / (ihi - ilo)
    return float(table[-1][1])


def pm25_aqi(pm25: Optional[float]) -> Optional[float]:
    return sub_index(pm25, PM25_BREAKPOINTS)


def no2_aqi(no2: Optional[float]) -> Optional[float]:
    return sub_index(no2, NO2_BREAKPOINTS)


def overall_aqi(pm25: Optional[float], no2: Optional[float] = None) -> Optional[float]:
    """Highest available sub-index. None when PM2.5 is unknown."""
    p = pm25_aqi(pm25)
    if p is None:
        return None
    return max(p, no2_aqi(no2) or 0.0)


def aqi_category(aqi: Optional[float]) -> str:
    if not _valid(aqi):
        return "Unavailable"
    for limit, label in ((50, "Good"), (100, "Satisfactory"), (200, "Moderate"),
                         (300, "Poor"), (400, "Very Poor")):
        if round(aqi) <= limit:
            return label
    return "Severe"
