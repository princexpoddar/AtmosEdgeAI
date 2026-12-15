"""Plain-language statements about what is happening, each tied to a number."""
from backend.app.config.intelligence_rules import HIGH_HUMIDITY_THRESHOLD, STAGNANT_WIND_SPEED_KMH
from backend.app.services.intelligence.context import StationContext


def analyze(ctx: StationContext) -> dict:
    out = []
    change = ctx.day_change
    if change is not None and abs(change) >= 5:
        out.append(f"Average PM2.5 over the last 24 hours is {abs(change):.0f} µg/m³ "
                   f"{'higher' if change > 0 else 'lower'} than the day before.")
    ahead, past = ctx.input("wind_f24"), ctx.input("wind_p")
    if ahead is not None:
        if ahead < STAGNANT_WIND_SPEED_KMH:
            out.append(f"Light wind is forecast for the next 24 hours ({ahead:.0f} km/h on average), so pollution will disperse slowly.")
        elif past is not None and ahead - past >= 3:
            out.append(f"Wind is forecast to strengthen from {past:.0f} to {ahead:.0f} km/h, which helps clear the air.")
    rain = ctx.input("rain_f24")
    if rain is not None and rain >= 2:
        out.append(f"About {rain:.0f} mm of rain is forecast, which washes particles out of the air.")
    rh = (ctx.weather or {}).get("humidity")
    if rh is not None and rh > HIGH_HUMIDITY_THRESHOLD:
        out.append(f"Humidity is high ({rh:.0f}%), which makes particles swell and haze thicker.")
    for d in ctx.drivers[:2]:
        if abs(d["effect_pct"]) >= 3:
            out.append(f"{d['driver']}: {'raises' if d['effect_pct'] > 0 else 'lowers'} tomorrow's PM2.5 forecast "
                       f"by about {abs(d['effect_pct']):.0f}%.")
    return {"text": " ".join(out) or "No unusual weather or pollution signal at this station.", "reasons_list": out}
