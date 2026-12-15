"""Everything the interpretation engines need about one station, in one place."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import pandas as pd

from backend.app.config.intelligence_rules import HISTORY_HOURS
from backend.app.services.enforcement.station_profiles import get_station_profile


@dataclass
class StationContext:
    station: Any
    now: datetime                                   # naive UTC hour
    current: Dict[str, Any]
    forecast: List[Dict[str, Any]]
    weather: Optional[Dict[str, Any]]
    fires: Optional[Dict[str, Any]]
    history: Optional[pd.DataFrame]                 # gap-free hourly pm25 / no2
    inputs: Optional[pd.Series]                     # model input row
    profile: Dict[str, str]
    drivers: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def peak_aqi(self) -> Optional[float]:
        """Worst of now and the next 72 h."""
        vals = [f["predicted_aqi"] for f in self.forecast]
        if self.current["aqi"] is not None:
            vals.append(self.current["aqi"])
        return max(vals) if vals else None

    @property
    def hour_ist(self) -> int:
        return (self.now + timedelta(hours=5, minutes=30)).hour

    @property
    def wind(self) -> Optional[float]:
        return (self.weather or {}).get("wind_speed")

    @property
    def completeness(self) -> float:
        """Share of the last 72 h with a PM2.5 value."""
        if self.history is None:
            return 0.0
        recent = self.history["pm25"][self.history.index > pd.Timestamp(self.now) - pd.Timedelta(hours=HISTORY_HOURS)]
        return min(1.0, float(recent.notna().sum()) / HISTORY_HOURS)

    def input(self, name: str) -> Optional[float]:
        if self.inputs is None or pd.isna(self.inputs.get(name)):
            return None
        return float(self.inputs[name])

    @property
    def day_change(self) -> Optional[float]:
        """Latest 24 h mean PM2.5 minus the 24 h before it."""
        a, b = self.input("pm25_m24"), self.input("pm25_m24_prev1")
        return None if a is None or b is None else a - b


def build_context(station, snap: Dict[str, Any]) -> StationContext:
    e = snap["stations"][station.id]
    rows = snap["rows"]
    return StationContext(
        station=station, now=pd.Timestamp(snap["issued"]).tz_localize(None).to_pydatetime(), current=e["current"],
        forecast=e["forecast"], weather=e["weather"], fires=e["fires"], history=e["history"],
        inputs=rows.loc[station.id] if rows is not None and station.id in rows.index else None,
        profile=get_station_profile(station.city or "", station.state or ""), drivers=e["drivers"])
