"""Thresholds used by the rule-based interpretation layer."""

STAGNANT_WIND_SPEED_KMH = 8.0      # below this, pollution is not carried away
HIGH_HUMIDITY_THRESHOLD = 80.0     # %, particles take up water
ELEVATED_NO2 = 40.0                # ug/m3 24 h mean: top of CPCB "Good" band
RUSH_HOURS_IST = (8, 9, 10, 11, 17, 18, 19, 20)
PM25_DAILY_STANDARD = 60.0         # ug/m3, Indian NAAQS 24 h
HISTORY_HOURS = 72                 # window used to judge data completeness

# AQI -> risk level. Edges are the CPCB category edges.
RISK_LEVELS = ("Low", "Medium", "High", "Critical")


def risk_from_aqi(aqi) -> str:
    if aqi is None:
        return "Unknown"
    return "Critical" if aqi > 300 else "High" if aqi > 200 else "Medium" if aqi > 100 else "Low"
