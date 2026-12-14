import pytest

from backend.app.services.aqi import (
    NO2_BREAKPOINTS, PM25_BREAKPOINTS, aqi_category, concentration_from_sub_index, no2_aqi, overall_aqi, pm25_aqi,
)
from backend.app.services.forecasting.inference import category_confidence
from backend.app.services.ingestion import bulletin


@pytest.mark.parametrize("conc,aqi", [(0, 0), (30, 50), (60, 100), (90, 200), (120, 300), (250, 400), (1000, 500)])
def test_pm25_breakpoints(conc, aqi):
    assert pm25_aqi(conc) == pytest.approx(aqi)


def test_categories_and_missing_values():
    assert [aqi_category(x) for x in (50, 51, 200, 201, 400, 401)] == [
        "Good", "Satisfactory", "Moderate", "Poor", "Very Poor", "Severe"]
    assert overall_aqi(None, 50) is None and aqi_category(None) == "Unavailable"
    assert pm25_aqi(float("nan")) is None
    assert overall_aqi(10, 200) == no2_aqi(200)


@pytest.mark.parametrize("table", [PM25_BREAKPOINTS, NO2_BREAKPOINTS])
def test_sub_index_round_trip(table):
    from backend.app.services.aqi import sub_index
    for index in range(0, 501, 7):
        assert sub_index(concentration_from_sub_index(index, table), table) == pytest.approx(index)


def test_bulletin_values_are_sub_indices_not_concentrations():
    rec = {"station": "Punjabi Bagh, Delhi - DPCC", "last_update": "15-12-2025 10:00:00"}
    out = bulletin.parse([{**rec, "pollutant_id": "PM2.5", "avg_value": "225"}, {**rec, "pollutant_id": "NO2", "avg_value": "NA"}])
    row = bulletin.lookup(out, "50", "Punjabi Bagh, Delhi - DPCC")
    assert row["pm25"] == pytest.approx(97.5) and row["no2"] is None
    assert row["time"].hour == 4                                   # 10:00 IST is 04:30 UTC
    assert bulletin.lookup(out, "1", "Some other station, Delhi - DPCC") is None


def test_category_confidence_reflects_the_interval():
    sharp, vague = category_confidence(70, 75, 80, "pm25"), category_confidence(30, 75, 180, "pm25")
    assert sharp > 0.95 > vague > 0.2
    assert 0.35 < category_confidence(50, 60.2, 72, "pm25") < 0.65     # median on a boundary
