"""
Download the full hourly PM2.5 / NO2 history for every selected station.

    python -m backend.scripts.download_history [--start-year 2018]

Resumable: re-run any time to top the files up to the current hour.
"""
import argparse
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed

from dotenv import load_dotenv

from backend.app.services.ml.config import BASE_DIR

load_dotenv(os.path.join(BASE_DIR, "..", ".env"))

from backend.app.services.data_pipeline.openaq_hourly import update_station_history  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("download_history")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start-year", type=int, default=2018)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    with open(os.path.join(BASE_DIR, "data", "selected_stations.json"), encoding="utf-8") as f:
        ids = [str(s["id"]) for s in json.load(f)]

    failed = []
    with ThreadPoolExecutor(args.workers) as ex:
        jobs = {ex.submit(update_station_history, i, args.start_year): i for i in ids}
        for n, job in enumerate(as_completed(jobs), 1):
            sid = jobs[job]
            try:
                df = job.result()
                log.info("[%d/%d] %s: %d hours, pm25=%d no2=%d, %s -> %s", n, len(ids), sid, len(df),
                         df.pm25.notna().sum(), df.no2.notna().sum(), df.index.min(), df.index.max())
            except Exception as exc:
                failed.append(sid)
                log.error("[%d/%d] %s FAILED: %s", n, len(ids), sid, exc)
    if failed:
        raise SystemExit(f"{len(failed)} station(s) incomplete, re-run to resume: {failed}")


if __name__ == "__main__":
    main()
