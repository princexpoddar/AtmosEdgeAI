"""The API on a small database and a small model. No network."""
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.core.database import SessionLocal, Station, StationReading
from backend.app.services.data_pipeline import fires
from backend.app.services.forecasting import inference
from backend.app.services.ingestion import sync
from backend.app.services.ml import features as F
from backend.app.services.ml.forecast_model import ForecastModel, fit_booster, meta_features, target_key

FRESH, SILENT, OLD = "6357", "5570", "301"


@pytest.fixture(scope="module")
def model():
    rng = np.random.default_rng(0)
    names = sorted({c for v in meta_features().values() for c in v})
    df = pd.DataFrame(rng.random((600, len(names))) * 50 + 20, columns=names).astype("float32")
    for p in F.POLLUTANTS:
        for h in F.HORIZONS:
            df[target_key(p, h)] = df[f"{p}_m24"] * rng.uniform(0.7, 1.3, len(df))
    b = {target_key(p, h): fit_booster(df, p, h, 5, threads=2, params={"min_child_weight": 5})
         for p in F.POLLUTANTS for h in F.HORIZONS}
    return ForecastModel(b, {"name": "test", "version": "0", "features": meta_features(), "interval_widening": {}})


@pytest.fixture(scope="module")
def client(model, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setattr(sync, "LIVE_DIR", str(tmp_path_factory.mktemp("live")))
    mp.setattr(fires, "live_grid", lambda: None)
    mp.setattr(inference, "get_model", lambda: model)
    mp.setattr(inference, "_clim", pd.DataFrame(columns=["station_id", "pollutant", "year", "month", "sum", "count"]))
    with TestClient(main.app) as c:
        now = pd.Timestamp(sync.utc_hour())
        rng = np.random.default_rng(3)
        db = SessionLocal()
        for sid, age in ((FRESH, 2), (OLD, 24 * 200)):
            t = pd.date_range(end=now - pd.Timedelta(hours=age), periods=24 * 10, freq="h")
            sync.upsert_readings(db, sid, pd.DataFrame(
                {"pm25": 100 + 5 * rng.random(len(t)), "no2": 30 + 5 * rng.random(len(t))}, index=t))
        db.close()
        idx = pd.date_range(now - pd.Timedelta(days=4), now + pd.Timedelta(days=4), freq="h")
        cols = ("temp", "humidity", "wind_speed", "wind_deg", "surface_pressure", "precipitation", "solar_radiation", "pbl_height")
        for sid in (FRESH, SILENT):
            pd.DataFrame({k: 10 + 5 * rng.random(len(idx)) for k in cols}, index=idx).to_parquet(sync.weather_file(sid))
        inference.clear_cache()
        yield c
    mp.undo()


def test_station_list_is_honest_about_missing_data(client):
    rows = {r["id"]: r for r in client.get("/api/stations").json()}
    assert len(rows) == 40
    fresh = rows[FRESH]
    assert fresh["quality_status"] == "LIVE" and fresh["category"] == "Poor" and 115 <= fresh["data_age_minutes"] <= 125
    assert fresh["last_updated"].endswith("Z")
    for sid in (SILENT, OLD):
        assert rows[sid]["aqi"] is None and rows[sid]["quality_status"] == "UNAVAILABLE"


def test_forecast_needs_weather_but_not_a_live_sensor(client):
    f = client.get(f"/api/stations/{FRESH}/forecast").json()
    assert [x["horizon"] for x in f] == [24, 48, 72]
    for x in f:
        assert x["pm25_lower"] <= x["predicted_pm25"] <= x["pm25_upper"] and 0 <= x["confidence"] <= 1
    assert len(client.get(f"/api/stations/{SILENT}/forecast").json()) == 3
    assert client.get(f"/api/stations/{OLD}/forecast").json() == []
    r = client.post("/api/predict", json={"station_id": OLD, "forecast_horizon": 24})
    assert r.status_code == 503 and "weather" in r.json()["detail"]["message"]


def test_predict_agrees_with_the_forecast_endpoint(client):
    r = client.post("/api/predict", json={"station_id": FRESH, "forecast_horizon": 48}).json()
    assert r["aqi"] == client.get(f"/api/stations/{FRESH}/forecast").json()[1]["predicted_aqi"]
    assert client.post("/api/predict", json={"station_id": FRESH, "forecast_horizon": 36}).status_code == 422


def test_drivers_add_up_to_the_forecast(client, model):
    d = client.get(f"/api/stations/{FRESH}/explainability").json()
    assert len(d["drivers"]) >= 8 and all(abs(x["effect_pct"]) < 100 for x in d["drivers"])
    assert sum(x["importance"] for x in client.get("/api/feature-importance").json()) == pytest.approx(1, abs=0.01)


def test_history_keeps_gaps(client):
    db = SessionLocal()
    t = pd.Timestamp(sync.utc_hour()) - pd.Timedelta(hours=20)
    db.query(StationReading).filter_by(station_id=FRESH, timestamp=t.to_pydatetime()).delete()
    db.commit()
    db.close()
    h = client.get(f"/api/stations/{FRESH}/history?days=3").json()
    assert len(h) == 72 and [x["pm25"] for x in h].count(None) == 1


@pytest.mark.parametrize("path", ["/api/monitoring", "/api/v1/enforcement", "/api/v1/comparative", "/api/aqi/sync/status",
                                  f"/api/v1/intelligence/{FRESH}", f"/api/v1/enforcement?station_id={FRESH}",
                                  f"/api/v1/advisories?station_id={FRESH}&lang=hi", f"/api/v1/advisories?station_id={OLD}",
                                  "/api/v1/diagnostics/providers", "/api/health"])
def test_endpoints_answer(client, path):
    assert client.get(path).status_code == 200


def test_unknown_station_and_no_data(client):
    assert client.get("/api/stations/nope/forecast").status_code == 404
    assert client.get(f"/api/v1/intelligence/{OLD}").status_code == 422


def test_enforcement_never_ranks_a_silent_station_as_urgent(client):
    rank = {r["station_id"]: r for r in client.get("/api/v1/enforcement").json()["priority_rankings"]}
    assert rank[FRESH]["priority"] in ("High", "Critical")
    quiet = client.get(f"/api/v1/enforcement?station_id={OLD}").json()["executive_summary"]
    assert quiet["unknown_count"] == 1 and "cannot be ranked" in quiet["headline"]     # no data is not an all-clear
    assert rank[OLD]["priority"] not in ("High", "Critical") and rank[OLD]["current_aqi"] is None


@pytest.mark.parametrize("lang", ["en", "hi", "kn", "ta", "mr", "bn"])
def test_chat_works_without_a_language_model(client, lang):
    for sid in (FRESH, OLD):
        for q in ("Can I run outside?", "Do I need a mask?", "Are children safe?", "How is the air?"):
            r = client.post("/api/v1/advisories/chat", json={"station_id": sid, "query": q, "lang": lang}).json()
            assert r["reply"] and "{" not in r["reply"] and "None" not in r["reply"]


def test_upsert_updates_without_erasing():
    db = SessionLocal()
    t = pd.DatetimeIndex(["2025-03-01 05:00"])
    db.merge(Station(id="u", name="u", city="u", latitude=0, longitude=0))
    db.commit()
    sync.upsert_readings(db, "u", pd.DataFrame({"pm25": [10.0], "no2": [5.0]}, index=t))
    sync.upsert_readings(db, "u", pd.DataFrame({"pm25": [12.0], "no2": [np.nan]}, index=t))
    row = db.query(StationReading).filter_by(station_id="u").one()
    assert (row.pm25, row.no2) == (12.0, 5.0)
    db.query(StationReading).filter_by(station_id="u").delete()
    db.query(Station).filter_by(id="u").delete()
    db.commit()
    db.close()
