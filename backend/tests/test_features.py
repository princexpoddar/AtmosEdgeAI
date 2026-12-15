"""The properties that make a forecast score trustworthy: no future data, exact hours, same code live."""
import numpy as np
import pandas as pd
import pytest

from backend.app.services.data_pipeline import fires
from backend.app.services.ml import features as F
from backend.app.services.ml.dataset import with_forecast_leads

HOURS = pd.date_range("2025-01-01", periods=24 * 20, freq="h")


@pytest.fixture
def aq():
    rng = np.random.default_rng(0)
    return pd.DataFrame({"pm25": 60 + 30 * rng.random(len(HOURS)), "no2": 20 + 10 * rng.random(len(HOURS))}, index=HOURS)


@pytest.fixture
def wx():
    rng = np.random.default_rng(1)
    cols = ("temp", "humidity", "wind_speed", "wind_deg", "surface_pressure", "precipitation", "solar_radiation", "pbl_height")
    return pd.DataFrame({c: 10 + 5 * rng.random(len(HOURS)) for c in cols}, index=HOURS)


def test_air_quality_features_never_see_the_future(aq):
    t = HOURS[300]
    changed = aq.copy()
    changed.loc[changed.index > t] = 500
    a, b = (F.aq_block(F.clean_pollutants(x)).loc[:t] for x in (aq, changed))
    pd.testing.assert_frame_equal(a, b)


def test_targets_are_exact_future_windows(aq):
    clean = F.clean_pollutants(aq)
    t = HOURS[200]
    y = F.targets(clean).loc[t]
    for h in F.HORIZONS:
        window = clean["pm25"][(clean.index > t + pd.Timedelta(hours=h - 24)) & (clean.index <= t + pd.Timedelta(hours=h))]
        assert len(window) == 24 and y[f"pm25_{h}h"] == pytest.approx(window.mean(), rel=1e-5)


def test_a_gap_does_not_shift_time(aq):
    """The old pipeline dropped missing rows, so '24 h ahead' silently became 30 h or more."""
    holed = F.clean_pollutants(aq.drop(HOURS[210:216]))
    full = F.clean_pollutants(aq)
    t = HOURS[260]
    assert F.aq_block(holed).loc[t, "pm25_m24"] == pytest.approx(F.aq_block(full).loc[t, "pm25_m24"])
    assert np.isnan(holed.loc[HOURS[212], "pm25"])


def test_target_needs_sixteen_valid_hours(aq):
    aq.iloc[201:210, 0] = np.nan                                  # nine of the 24 hours missing
    assert np.isnan(F.targets(F.clean_pollutants(aq)).loc[HOURS[200], "pm25_24h"])


def test_quality_control_keeps_episodes_and_drops_error_codes(aq):
    aq.iloc[10, 0], aq.iloc[11, 0], aq.iloc[12, 0] = 780.0, 985.0, -3.0
    aq.iloc[20:30, 0] = 42.42
    s = F.clean_pollutants(aq)["pm25"]
    assert s.iloc[10] == pytest.approx(780)
    assert s.iloc[11:13].isna().all()
    assert s.iloc[20:23].notna().all() and s.iloc[23:30].isna().all()


def test_future_weather_comes_only_from_forecast_columns(wx):
    led = with_forecast_leads(wx)
    t = HOURS[300]
    changed = led.copy()
    changed.loc[changed.index > t, list(wx.columns)] = -999       # what really happened later
    pd.testing.assert_series_equal(F.weather_block(led).loc[t], F.weather_block(changed).loc[t])


def test_fires_use_complete_past_days_and_unknown_is_not_zero():
    day = pd.Timestamp("2025-11-05")
    grid = pd.DataFrame({"date": [day], "lat": [29.0], "lon": [76.0], "frp": [100.0], "n": [5]})
    c = fires.daily_components(grid, 28.6, 77.2, pd.date_range(day, day + pd.Timedelta(days=4)))
    assert c.loc[day, "total"] == 0                               # same-day fires are not yet known
    assert c.loc[day + pd.Timedelta(days=1), "total"] > 0
    assert np.isnan(c.loc[day + pd.Timedelta(days=3), "total"])
    west, east = fires.upwind_index(c, -1.0, 0.0), fires.upwind_index(c, 1.0, 0.0)
    assert west[day + pd.Timedelta(days=1)] > east[day + pd.Timedelta(days=1)]    # the fire lies to the west


def test_climatology_excludes_the_same_year():
    idx = pd.date_range("2024-01-01", "2024-01-31 23:00", freq="h")
    a = pd.DataFrame({"pm25": 50.0, "no2": 20.0}, index=idx)
    b = a.copy()
    b.index, b["pm25"] = idx + pd.DateOffset(years=1), 500.0
    table = F.climatology_table({"x": pd.concat([a, b])}, pd.Timestamp("2026-01-01"))
    c = F.climatology(table, "x", pd.DatetimeIndex(["2025-01-10", "2026-01-10"]))
    assert c["pm25_clim"].iloc[0] == pytest.approx(50, rel=1e-3)
    assert 50 < c["pm25_clim"].iloc[1] < 500


def test_neighbours_ignore_missing_stations():
    w = F.neighbour_weights({"a": (28.6, 77.2), "b": (28.7, 77.2), "c": (28.5, 77.1), "far": (13.0, 77.6)}, "a")
    assert set(w.index) == {"b", "c"}
    out = F.neighbour_block({"pm25_last": pd.DataFrame({"b": [np.nan, np.nan], "c": [80.0, np.nan]})}, w)
    assert out["nbr_pm25_last"].iloc[0] == pytest.approx(80) and np.isnan(out["nbr_pm25_last"].iloc[1])
