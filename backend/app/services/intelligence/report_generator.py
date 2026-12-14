from backend.app.services.intelligence.context import StationContext


def _num(x, unit="", digits=0):
    return "not available" if x is None else f"{x:.{digits}f}{unit}"


def analyze(ctx: StationContext, reasoning: dict, source: dict, risk: dict, decision: dict) -> dict:
    """The same facts written for four audiences."""
    overall, cur = risk["overall_risk"], ctx.current
    f = ctx.forecast[0] if ctx.forecast else None
    primary = source["primary"]
    now_text = ("There is no recent reading." if cur["aqi"] is None else
                f"AQI is {cur['aqi']:.0f} ({cur['category']}), from a 24-hour PM2.5 average of {_num(cur['pm25_24h'], ' µg/m³')}.")
    next_text = ("No forecast is available." if f is None else
                 f"The next 24 hours are forecast at AQI {f['predicted_aqi']} ({f['category']}), "
                 f"likely between {f['aqi_lower']} and {f['aqi_upper']}.")
    if risk["peak_aqi"] is None:
        headline = "No data for this station"
    elif overall in ("High", "Critical"):
        headline = f"{overall} air pollution risk: AQI may reach {risk['peak_aqi']:.0f} within 72 hours"
    elif overall == "Medium":
        headline = f"Moderate air quality: AQI up to {risk['peak_aqi']:.0f} within 72 hours"
    else:
        headline = "Air quality is expected to stay within healthy limits"
    wx = ctx.weather or {}
    return {
        "headline": headline,
        "severity": "High" if overall == "Critical" else overall,
        "briefings": {
            "executive": {"summary": f"{now_text} {next_text}", "details": reasoning["text"]},
            "technical": {
                "summary": f"Wind {_num(wx.get('wind_speed'), ' km/h', 1)}, humidity {_num(wx.get('humidity'), '%')}, "
                           f"mixing height {_num(wx.get('pbl_height'), ' m')}. "
                           f"{ctx.completeness:.0%} of hourly readings received in 72 h.",
                "details": risk["environmental_reason"]},
            "municipal": {
                "summary": f"{risk['operational_action']} Most likely source from screening: {primary['source']} "
                           f"({' '.join(primary['evidence'])})",
                "details": "; ".join(a["action"] for a in decision["actions"]) or "No special action needed."},
            "citizen": {"summary": f"{now_text} {next_text}", "details": " ".join(decision["citizen_actions"])},
        },
    }
