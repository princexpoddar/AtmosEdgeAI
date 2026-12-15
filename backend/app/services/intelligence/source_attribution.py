"""
Rule-based screening of likely sources.

This is not chemical source apportionment, which needs speciated samples. Each
hypothesis is listed with the measurements that support it, and ``confidence`` is
the strength of that evidence, not a share of the pollution.
"""
from backend.app.config.intelligence_rules import ELEVATED_NO2, RUSH_HOURS_IST, STAGNANT_WIND_SPEED_KMH
from backend.app.services.intelligence.context import StationContext

METHOD = "Rule-based screening of measurements; not chemical source apportionment."


def _fire_levels():
    """75th and 95th percentile of the upwind fire index in the training data."""
    from backend.app.services.forecasting.inference import get_model
    try:
        q = get_model().meta["reference"]["fire_up24"]
        return q[3], q[4]
    except Exception:                        # no model: use the long-run values
        return 5.2, 7.7


def analyze(ctx: StationContext) -> dict:
    found, rejected = {}, []
    wx = ctx.weather or {}
    no2, no2_24 = ctx.current["no2"], ctx.current["no2_24h"]
    temp, rh, wind = wx.get("temperature"), wx.get("humidity"), wx.get("wind_speed")

    def add(name, score, evidence):
        found[name] = {"source": name, "confidence": round(min(score, 0.9), 2), "evidence": evidence}

    # Crop / vegetation fires
    up = ctx.input("fire_up24")
    if up is None:
        rejected.append({"source": "Crop Burning", "reason": "Satellite fire data is not available right now."})
    else:
        elevated, high = _fire_levels()
        if up >= elevated:
            add("Crop Burning", 0.75 if up >= high else 0.5, [
                f"NASA FIRMS fire activity upwind over the last two days is {'very high' if up >= high else 'above normal'} "
                "for this network."])
        else:
            rejected.append({"source": "Crop Burning", "reason": "Upwind satellite fire activity is at or below its usual level."})

    # Traffic
    level = no2_24 if no2_24 is not None else no2
    if level is None:
        rejected.append({"source": "Vehicular Emissions", "reason": "No recent NO₂ reading to test this."})
    else:
        evidence, score = [], 0.0
        if level > ELEVATED_NO2:
            score += 0.45
            evidence.append(f"NO₂ is elevated at {level:.0f} µg/m³ (above {ELEVATED_NO2:.0f}).")
        if no2 is not None and no2_24 and ctx.hour_ist in RUSH_HOURS_IST and no2 > 1.25 * no2_24:
            score += 0.2
            evidence.append("NO₂ is well above its daily mean during rush hour.")
        if score:
            add("Vehicular Emissions", score, evidence)
        else:
            rejected.append({"source": "Vehicular Emissions", "reason": f"NO₂ is low ({level:.0f} µg/m³)."})

    # Industry: only the station's own name tells us about its surroundings
    if "industr" in ctx.station.name.lower():
        evidence, score = ["The station is sited in a named industrial area."], 0.35
        if level is not None and level > ELEVATED_NO2:
            score += 0.15
            evidence.append("Combustion gas (NO₂) is elevated.")
        add("Industrial Emissions", score, evidence)
    else:
        rejected.append({"source": "Industrial Emissions", "reason": "Not tested: no data on nearby industry is connected."})

    # Dust
    if None not in (temp, rh, wind) and rh < 40 and wind > 15:
        add("Construction Dust", 0.4, [f"Dry air ({rh:.0f}% humidity) and wind of {wind:.0f} km/h lift dust. "
                                       "PM10 is needed to confirm."])
    else:
        rejected.append({"source": "Construction Dust", "reason": "Weather is not dry and windy enough to lift much dust."})

    # Heating / open burning
    if temp is not None and temp < 15:
        add("Biomass Burning", 0.4 + (0.1 if wind is not None and wind < STAGNANT_WIND_SPEED_KMH else 0),
            [f"Cold conditions ({temp:.0f} °C) when wood and waste are burned for heat."])

    ranked = sorted(found.values(), key=lambda x: -x["confidence"])
    if not ranked:
        ranked = [{"source": "Mixed Sources", "confidence": 0.2,
                   "evidence": ["No single source stands out in the available measurements."]}]
    return {"primary": ranked[0], "secondary": ranked[1] if len(ranked) > 1 else None, "alternatives": ranked[2:],
            "rejected": rejected, "method": METHOD}
