"""Runs the interpretation engines over the shared snapshot."""
from typing import Any, Dict

from backend.app.services.intelligence import (
    confidence, decision_engine, reasoning_engine, report_generator, risk_assessment, source_attribution,
)
from backend.app.services.intelligence.context import StationContext, build_context


def analyse_station(ctx: StationContext) -> Dict[str, Any]:
    reasoning = reasoning_engine.analyze(ctx)
    source = source_attribution.analyze(ctx)
    risk = risk_assessment.analyze(ctx)
    decision = decision_engine.analyze(ctx, risk, source)
    return {
        "source_attribution": source, "risk_assessment": risk, "confidence": confidence.analyze(ctx),
        "reasoning": reasoning, "decision": decision,
        "report": report_generator.analyze(ctx, reasoning, source, risk, decision),
        "municipal_actions": [a["action"] for a in decision["actions"]], "citizen_actions": decision["citizen_actions"],
    }


__all__ = ["analyse_station", "build_context"]
