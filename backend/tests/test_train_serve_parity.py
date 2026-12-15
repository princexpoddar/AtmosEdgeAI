"""The live service must build exactly the inputs the model was trained on."""
from types import SimpleNamespace

import numpy as np
import pandas as pd

from backend.app.services.data_pipeline import fires
from backend.app.services.data_pipeline.openmeteo_hourly import WX_COLS
from backend.app.services.forecasting import inference
from backend.app.services.ml import dataset
from backend.app.services.ml import features as F

AGE = 3
COORDS = {"a": (28.60, 77.20), "b": (28.70, 77.10), "c": (28.40, 77.00)}


def test_live_inputs_equal_training_inputs(monkeypatch, tmp_path):
    rng = np.random.default_rng(5)
    hours = pd.date_range("2025-09-25", "2025-12-05 23:00", freq="h")
    aq, wx = {}, {}
    for sid in COORDS:
        a = pd.DataFrame({"pm25": 90 + 60 * rng.random(len(hours)), "no2": 30 + 20 * rng.random(len(hours))}, index=hours)
        a[rng.random(len(hours)) < 0.1] = np.nan                                # ordinary dropouts
        a.iloc[-40:] = a.iloc[-40:].fillna(80.0) + rng.random((40, 2))          # newest hour present everywhere
        aq[sid] = F.clean_pollutants(a)
        wx[sid] = pd.DataFrame({c: 5 + 10 * rng.random(len(hours)) for c in WX_COLS}, index=hours).astype("float32")
    days = pd.date_range("2025-09-20", "2025-12-05")
    grid = pd.DataFrame({"date": days, "lat": np.float32(29.4), "lon": np.float32(76.1),
                         "frp": rng.random(len(days)) * 100, "n": 3})
    grid_file = tmp_path / "grid.parquet"
    grid.to_parquet(grid_file)

    monkeypatch.setattr(dataset, "load_stations",
                        lambda: pd.DataFrame(COORDS, index=["latitude", "longitude"]).T)
    monkeypatch.setattr(dataset, "hourly_path", lambda sid: str(grid_file))          # any existing file
    monkeypatch.setattr(dataset, "load_air_quality", lambda sid: aq[sid])
    monkeypatch.setattr(dataset, "load_weather", lambda sid: [dataset.with_forecast_leads(wx[sid])])
    monkeypatch.setattr(fires, "GRID_PATH", str(grid_file))

    t = hours[-100]
    seen = t - pd.Timedelta(hours=AGE)
    before = pd.Timestamp("2025-11-01")
    train = dataset.build_table(before=before, stride=1, fixed_age=AGE)
    train = train[train.index == t].set_index("station_id")

    known = {sid: a[(a.index <= seen) & (a.index > t - pd.Timedelta(days=inference.HISTORY_DAYS))] for sid, a in aq.items()}
    assert all(a.loc[seen].notna().all() for a in known.values())
    stations = [SimpleNamespace(id=s, latitude=la, longitude=lo) for s, (la, lo) in COORDS.items()]
    recent = grid[(grid["date"] >= t.normalize() - pd.Timedelta(days=3)) & (grid["date"] <= t.normalize())]
    live = inference.build_rows(stations, known, {}, wx, recent, F.climatology_table(aq, before), t)

    assert len(live) == 3
    for sid in COORDS:
        for col in live.columns:
            x, y = live.at[sid, col], train.at[sid, col]
            assert (np.isnan(x) and np.isnan(y)) or np.isclose(x, y, rtol=1e-3, atol=1e-3), (sid, col, x, y)
    assert live["fire_total"].notna().all() and (live["fire_total"] > 0).all()
