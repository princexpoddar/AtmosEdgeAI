"""Paths and the station-to-sensor overrides. Model settings live in ``forecast_model.PARAMS``."""
import json
import os
from typing import Dict, List

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
CONFIG_PATH = os.path.join(BASE_DIR, "app", "core", "ml_config.json")
MODELS_DIR = os.path.join(BASE_DIR, "models")


class MLConfig:
    def __init__(self, path: str = CONFIG_PATH):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        # station id -> OpenAQ location ids, where they are not simply [station_id]
        self.openaq_locations: Dict[str, List[int]] = data.get("openaq_locations", {})


config = MLConfig()
