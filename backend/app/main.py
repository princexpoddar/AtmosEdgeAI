"""
AtmosEdgeAI: FastAPI application entry point.

Run with:  uvicorn backend.app.main:app --host 127.0.0.1 --port 8001
"""
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

# Before any import that reads environment variables. Real variables win over .env.
load_dotenv(dotenv_path=Path(__file__).resolve().parents[2] / ".env")

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from backend.app.api.endpoints import router, run_sync_and_log  # noqa: E402
from backend.app.core.database import SessionLocal, Station, init_db  # noqa: E402
from backend.app.services.ingestion import sync  # noqa: E402

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

VERSION = "3.0.0"
STATIONS_FILE = Path(__file__).resolve().parents[1] / "data" / "selected_stations.json"


def register_stations() -> int:
    """Creates or updates the station registry. Readings only ever come from a real sync."""
    with open(STATIONS_FILE, encoding="utf-8") as f:
        stations = json.load(f)
    db = SessionLocal()
    try:
        for s in stations:
            db.merge(Station(
                id=str(s["id"]), name=s["name"].strip(), city=s["city"], state=s["state"], latitude=float(s["latitude"]),
                longitude=float(s["longitude"]), elevation=s.get("elevation"),
                station_type=s.get("station_type", "Continuous")))
        db.commit()
        return len(stations)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    logger.info("%d stations registered", register_stations())
    for key in ("OPENAQ_API_KEY", "DATA_GOV_IN_API_KEY", "NASA_FIRMS_MAP_KEY"):
        if not os.getenv(key):
            logger.warning("%s is not set; that data source will be unavailable", key)
    sync.start_scheduler(run_sync_and_log)
    yield
    sync.stop_scheduler()


app = FastAPI(title="AtmosEdgeAI API", version=VERSION, lifespan=lifespan,
              description="Air quality readings, forecasts and interpretation for 40 Indian monitoring stations.")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv(
        "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173").split(",")],
    allow_methods=["GET", "POST"], allow_headers=["Content-Type"])
app.include_router(router, prefix="/api")


@app.get("/", tags=["Health"])
def read_root():
    return {"message": f"AtmosEdgeAI API {VERSION}. See /docs."}


@app.get("/api/health", tags=["Health"])
def health_check():
    return {"status": "ok", "version": VERSION}
