"""Municipal dashboard: ranks stations and proposes checks, from the shared forecast snapshot."""
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.app.core.database import Station
from backend.app.services.enforcement import planning
from backend.app.services.forecasting.inference import snapshot
from backend.app.services.intelligence.pipeline import build_context
from backend.app.services.intelligence import risk_assessment, source_attribution

PLANNING_NOTE = ("Priorities follow the AQI forecast. Likely sources come from rule-based screening and team sizes are "
                 "planning defaults; both need confirmation on the ground.")


def run_enforcement_pipeline(db: Session, station_id: Optional[str] = None, city: Optional[str] = None) -> Dict[str, Any]:
    snap = snapshot(db)
    query = db.query(Station)
    if station_id:
        query = query.filter(Station.id == str(station_id))
    elif city:
        query = query.filter(Station.city == city)

    ranking: List[Dict[str, Any]] = []
    inspections: List[Dict[str, Any]] = []
    resources: List[Dict[str, Any]] = []
    for st in query.all():
        ctx = build_context(st, snap)
        risk, source = risk_assessment.analyze(ctx), source_attribution.analyze(ctx)
        p = planning.prioritise(ctx, risk)
        work = planning.plan(ctx, source, p["priority"])
        for item in work["inspections"] + work["resources"]:
            item["_score"] = p["score"]
        inspections += work["inspections"]
        resources += work["resources"]
        ranking.append({
            "station_id": st.id, "station_name": st.name, "city": st.city, "priority": p["priority"], "score": p["score"],
            "reasoning": p["reasoning"], "trend_delta": None if ctx.day_change is None else round(ctx.day_change, 1),
            "current_aqi": None if ctx.current["aqi"] is None else round(ctx.current["aqi"]),
            "peak_aqi": None if risk["peak_aqi"] is None else round(risk["peak_aqi"]),
            "forecast": [{"horizon": f["horizon"], "aqi": f["predicted_aqi"], "aqi_lower": f["aqi_lower"],
                          "aqi_upper": f["aqi_upper"], "category": f["category"]} for f in ctx.forecast],
            "likely_source": source["primary"]["source"], "source_evidence": source["primary"]["evidence"],
            "spcb_authority": ctx.profile["spcb_authority"],
        })

    order = {"Critical": 0, "High": 1}
    ranking.sort(key=lambda x: (order.get(x["priority"], 2), -x["score"]))
    for items in (inspections, resources):
        items.sort(key=lambda x: (order.get(x.get("priority") or x.get("urgency"), 2), -x["_score"]))
        for x in items:
            del x["_score"]
    moving = [r for r in ranking if r["trend_delta"] is not None]
    critical = [r for r in ranking if r["priority"] == "Critical"]
    high = [r for r in ranking if r["priority"] == "High"]
    unknown = [r for r in ranking if not r["forecast"]]
    if ranking and len(unknown) == len(ranking):
        headline = "No forecast is available, so stations cannot be ranked right now"
    elif critical:
        headline = f"{len(critical)} station{'s' if len(critical) > 1 else ''} expected to reach Very Poor or Severe air within 72 hours"
    elif high:
        headline = f"{len(high)} station{'s' if len(high) > 1 else ''} expected to reach Poor air within 72 hours"
    else:
        headline = "No station is expected to exceed the Moderate category in the next 72 hours"
        if unknown:
            headline = f"None of the {len(ranking) - len(unknown)} stations with a forecast is expected to exceed Moderate"
    top = ranking[0] if ranking else None
    return {
        "metadata": {"timestamp": snap["issued"], "total_stations_evaluated": len(ranking), "filter_station_id": station_id,
                     "filter_city": city, "note": PLANNING_NOTE, "error": snap["error"]},
        "priority_rankings": ranking,
        "hotspots": {
            "highest_priority": ranking[:5],
            "improving": sorted((r for r in moving if r["trend_delta"] < 0), key=lambda x: x["trend_delta"])[:5],
            "deteriorating": sorted((r for r in moving if r["trend_delta"] > 0), key=lambda x: -x["trend_delta"])[:5],
            "stable": sorted(moving, key=lambda x: abs(x["trend_delta"]))[:5]},
        "inspection_recommendations": inspections,
        "resource_allocation": resources,
        "executive_summary": {
            "headline": headline, "total_evaluated": len(ranking), "critical_count": len(critical), "high_count": len(high),
            "unknown_count": len(unknown),
            "direct_orders": (f"Start with {top['station_name']}: {top['reasoning']}" if top and top["priority"] in planning.TEAMS
                              else "Restore the data feed." if ranking and len(unknown) == len(ranking)
                              else "Routine operations.")},
    }
