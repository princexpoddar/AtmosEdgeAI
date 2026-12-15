"""
Build the daily fire grid: local FIRMS archive CSVs, then the FIRMS API.

    python -m backend.scripts.download_fires [--api-start 2025-01-01]
"""
import argparse
import os
from datetime import date

from dotenv import load_dotenv

from backend.app.services.ml.config import BASE_DIR

load_dotenv(os.path.join(BASE_DIR, "..", ".env"))

from backend.app.services.data_pipeline.fires import build_history  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--api-start", type=date.fromisoformat, default=date(2025, 1, 1))
    g = build_history(ap.parse_args().api_start)
    print(f"{len(g):,} grid cells, {g['date'].min():%Y-%m-%d} -> {g['date'].max():%Y-%m-%d}")
    print(g.groupby(g["date"].dt.year)["date"].nunique().to_string())
