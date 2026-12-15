from backend.app.config.intelligence_rules import RISK_LEVELS, STAGNANT_WIND_SPEED_KMH, risk_from_aqi
from backend.app.services.intelligence.context import StationContext


def analyze(ctx: StationContext) -> dict:
    """Health risk follows the worst CPCB category expected in the next 72 h."""
    peak = ctx.peak_aqi
    health = risk_from_aqi(peak)

    ahead = ctx.input("wind_f24")
    wind = ahead if ahead is not None else ctx.wind
    if wind is None:
        env, env_reason = "Unknown", "No weather data."
    elif wind < STAGNANT_WIND_SPEED_KMH:
        env, env_reason = ("High" if wind < 5 else "Medium"), f"Light wind ({wind:.0f} km/h) will disperse pollution slowly."
    else:
        env, env_reason = "Low", f"Wind of {wind:.0f} km/h gives normal dispersion."

    if health == "Unknown":
        overall, op, action = "Unknown", "Unknown", "No reading and no forecast. Check the station."
    else:
        k = RISK_LEVELS.index(health)
        overall = RISK_LEVELS[min(3, k + (1 if k and env == "High" else 0))]
        op = overall
        action = {"Low": "Normal operations.", "Medium": "Routine dust and burning controls; watch the next forecast.",
                  "High": "Step up inspections and dust suppression before the peak.",
                  "Critical": "Start emergency measures now and warn the public."}[overall]
    return {"environmental_risk": env, "environmental_reason": env_reason, "health_risk": health,
            "operational_risk": op,
            "operational_action": action, "overall_risk": overall, "peak_aqi": peak}
