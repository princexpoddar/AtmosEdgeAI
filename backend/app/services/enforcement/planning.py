"""
Priority, inspections and resources for one station.

Priority is the CPCB category the station is expected to reach within 72 h. The
score only orders stations inside and across categories. Team sizes are planning
defaults by priority, not optimised or measured quantities.
"""
from typing import Any, Dict, List

from backend.app.services.intelligence.context import StationContext

TEAMS = {"Medium": 1, "High": 2, "Critical": 3}

INSPECTIONS = {
    "Industrial Emissions": ("Industrial stack and fuel audit",
                             "Check stack emissions, boiler fuel and continuous emission monitors."),
    "Construction Dust": ("Construction dust audit", "Check covers, wind barriers and water spraying at active sites."),
    "Vehicular Emissions": ("Traffic corridor check",
                            "Check diesel truck diversion, idling and pollution certificates."),
    "Crop Burning": ("Open-fire patrol", "Patrol for open burning; regional smoke needs coordination with the state board."),
    "Biomass Burning": ("Open-fire patrol", "Patrol for burning of wood, leaves and waste."),
    "Mixed Sources": ("Road dust sweep", "Mechanical sweeping and water spraying on main roads."),
}
RESOURCES = {
    "Industrial Emissions": "Stack inspection team", "Construction Dust": "Anti-smog gun truck",
    "Vehicular Emissions": "Traffic enforcement squad", "Crop Burning": "Open-fire patrol team",
    "Biomass Burning": "Open-fire patrol team", "Mixed Sources": "Water sprinkler truck",
}


def prioritise(ctx: StationContext, risk: Dict[str, Any]) -> Dict[str, Any]:
    peak = risk["peak_aqi"]
    if peak is None:
        return {"priority": "Unknown", "score": 0.0, "reasoning": "No reading and no forecast for this station."}
    reasons = [f"AQI is expected to reach {peak:.0f} within 72 hours."]
    score = min(85.0, peak / 400 * 85)
    score += {"High": 10, "Medium": 5}.get(risk["environmental_risk"], 0)
    if risk["environmental_risk"] in ("High", "Medium"):
        reasons.append(risk["environmental_reason"])
    change = ctx.day_change
    if change is not None and change > 10:
        score += 5
        reasons.append(f"The 24-hour PM2.5 average rose by {change:.0f} µg/m³ since yesterday.")
    return {"priority": risk["health_risk"], "score": round(score, 1), "reasoning": " ".join(reasons)}


def plan(ctx: StationContext, source: Dict[str, Any], priority: str) -> Dict[str, List[Dict[str, Any]]]:
    """Empty below Medium priority: clean stations do not need patrols."""
    if priority not in TEAMS:
        return {"inspections": [], "resources": []}
    candidates = [s for s in (source["primary"], source["secondary"]) if s and s["source"] in INSPECTIONS]
    common = {"target_station": ctx.station.name, "spcb_authority": ctx.profile["spcb_authority"],
              "location_coords": {"lat": ctx.station.latitude, "lon": ctx.station.longitude}}
    inspections = []
    for s in candidates[:2 if priority in ("High", "Critical") else 1]:
        kind, what = INSPECTIONS[s["source"]]
        inspections.append({**common, "inspection_type": kind, "urgency": priority,
                            "reason": f"{what} Evidence: {' '.join(s['evidence'])}", "evidence_strength": s["confidence"],
                            "spcb_mandate": ctx.profile["spcb_framework"]})
    main = candidates[0]["source"]
    resources = [{**common, "resource": RESOURCES[main], "quantity": TEAMS[priority], "priority": priority,
                  "reason": f"Suggested for {priority.lower()} priority at {ctx.station.name.split(',')[0].strip()}."}]
    return {"inspections": inspections, "resources": resources}
