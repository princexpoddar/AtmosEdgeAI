"""Maps the likely source and risk to municipal actions and citizen advice."""
from backend.app.config.action_catalog import MUNICIPAL_ACTIONS
from backend.app.services.intelligence.context import StationContext

CITIZEN_BY_RISK = {
    "Low": ["Air quality is fine for normal outdoor activity."],
    "Medium": ["People with asthma, heart disease, children and older adults should limit long outdoor exertion."],
    "High": ["Avoid long outdoor exertion; schools should move sport indoors.",
             "Wear a well-fitted N95 mask outdoors if you are sensitive."],
    "Critical": ["Stay indoors as much as possible and keep windows closed.",
                 "Wear a well-fitted N95 mask whenever you go out.", "Keep rescue inhalers at hand and seek help early."],
    "Unknown": ["No current reading at this station. Check a nearby station."],
}
CITIZEN_BY_SOURCE = {
    "Vehicular Emissions": "Avoid walking or cycling along busy roads at rush hour.",
    "Crop Burning": "Smoke may arrive in waves; check the hourly reading before going out.",
    "Construction Dust": "Keep windows facing building sites or bare ground closed.",
    "Biomass Burning": "Do not burn wood, leaves or waste; smoke collects near the ground on cold nights.",
}


def analyze(ctx: StationContext, risk: dict, source: dict) -> dict:
    overall, primary = risk["overall_risk"], source["primary"]["source"]
    actions = []
    if overall in ("Medium", "High", "Critical"):
        actions = [{"type": a["type"], "action": a["action"]}
                   for a in MUNICIPAL_ACTIONS.get(primary, MUNICIPAL_ACTIONS["Mixed Sources"])
                   if overall != "Medium" or a["difficulty"] != "High"]
    citizen = list(CITIZEN_BY_RISK[overall])
    if overall not in ("Low", "Unknown") and primary in CITIZEN_BY_SOURCE:
        citizen.append(CITIZEN_BY_SOURCE[primary])
    return {"priority": overall, "actions": actions, "citizen_actions": citizen}
