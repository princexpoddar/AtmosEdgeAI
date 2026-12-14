"""How far to trust the 24 h forecast: its own stated probability and the data behind it."""
from backend.app.services.intelligence.context import StationContext


def analyze(ctx: StationContext) -> dict:
    if not ctx.forecast:
        return {"score": 0.0, "level": "Low", "reason": "No forecast is available.", "reasons_list": ["No forecast is available."]}
    f = ctx.forecast[0]
    reasons = [f"The model gives a {f['confidence']:.0%} chance that the next 24 hours fall in the '{f['category']}' category "
               f"(likely PM2.5 range {f['pm25_lower']:.0f} to {f['pm25_upper']:.0f} µg/m³)."]
    score = f["confidence"]
    c = ctx.completeness
    reasons.append(f"{c:.0%} of hourly readings from the last 72 hours were received.")
    if c < 0.5:
        score *= 0.8
    age = ctx.current["age_h"]
    if age is None:
        score *= 0.8
        reasons.append("There is no recent reading, so the forecast leans on neighbours, weather and season.")
    elif age > 12:
        score *= 0.9
        reasons.append(f"The latest reading is {age:.0f} hours old.")
    return {"score": round(score, 2), "level": "High" if score >= 0.75 else "Medium" if score >= 0.5 else "Low",
            "reason": " ".join(reasons), "reasons_list": reasons}
