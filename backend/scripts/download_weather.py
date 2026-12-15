"""
Cache, for every station, the weather forecasts as they were issued 1-3 days ahead.

    python -m backend.scripts.download_weather [--start 2025-02-01]

Resumable: re-run to continue or to top up.
"""
import argparse
import json
import logging
import os
from datetime import date

from backend.app.services.data_pipeline.openmeteo_hourly import update_station_weather
from backend.app.services.ml.config import BASE_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("download_weather")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", type=date.fromisoformat, default=date(2025, 2, 1))
    args = ap.parse_args()
    with open(os.path.join(BASE_DIR, "data", "selected_stations.json"), encoding="utf-8") as f:
        stations = json.load(f)
    for n, s in enumerate(stations, 1):
        df = update_station_weather(str(s["id"]), s["latitude"], s["longitude"], args.start)
        log.info("[%d/%d] %s: %d hours to %s, d3 coverage %.0f%%", n, len(stations), s["id"], len(df),
                 df.index.max(), 100 * df["pbl_height_d3"].notna().mean())


if __name__ == "__main__":
    main()
