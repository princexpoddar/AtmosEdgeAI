"""
features.py
===========
The single feature definition, used by BOTH training and live serving.

Everything is computed on a gap-free hourly index and joined by timestamp, so
"24 hours ago" always means 24 hours, whatever is missing. Missing inputs stay
NaN (the model handles them natively) and are never replaced by invented values.

A forecast has an *issue time* t. Two blocks are combined:

* air-quality block: what the station had reported by t - age, where ``age`` is
  how many hours old the newest observation is (live feeds lag by ~3 h)
* weather block: the past 24 h, plus the forecast for each target window

Targets are 24 h means over hours (t, t+24], (t+24, t+48] and (t+48, t+72],
because the CPCB AQI is defined on 24 h means.
"""
from datetime import date
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

POLLUTANTS = ("pm25", "no2")
HORIZONS = (24, 48, 72)
MIN_HOURS = 16                  # CPCB: a 24 h mean needs at least 16 valid hours

# Lakshmi Puja dates (IST); fireworks cause a sharp, predictable PM2.5 spike.
DIWALI = pd.to_datetime([
    "2017-10-19", "2018-11-07", "2019-10-27", "2020-11-14", "2021-11-04", "2022-10-24",
    "2023-11-12", "2024-10-31", "2025-10-20", "2026-11-08", "2027-10-29", "2028-10-17",
])

# Physical ceilings. The raw feed uses 985/999/1000 as error codes.
_MAX = {"pm25": 900.0, "no2": 400.0}


def clean_pollutants(df: pd.DataFrame) -> pd.DataFrame:
    """
    Hourly quality control, causal so it is identical offline and live. Returns a
    gap-free hourly frame. Extremes are kept (severe episodes matter most); only
    error codes, non-positive values and stuck sensors are removed.
    """
    df = df[~df.index.duplicated(keep="last")].sort_index()
    if df.empty:
        return df.reindex(columns=list(POLLUTANTS)).astype("float32")
    df = df.reindex(pd.date_range(df.index.min(), df.index.max(), freq="h", name="timestamp"),
                    columns=list(POLLUTANTS)).astype("float32")
    for p in POLLUTANTS:
        s = df[p]
        s = s.where((s > 0) & (s < _MAX[p]))
        # A real analyser does not report the same decimal four hours running.
        stuck = (s == s.shift(1)) & (s == s.shift(2)) & (s == s.shift(3))
        df[p] = s.mask(stuck)
    return df


def _mean(s: pd.Series, hours: int, need: int) -> pd.Series:
    return s.rolling(hours, min_periods=need).mean()


def aq_block(aq: pd.DataFrame) -> pd.DataFrame:
    """Air-quality state at every hour, from a frame made by ``clean_pollutants``."""
    out: Dict[str, pd.Series] = {}
    for p in POLLUTANTS:
        s = aq[p]
        m24 = _mean(s, 24, 8)
        out[f"{p}_last"] = _mean(s, 2, 1)
        out[f"{p}_m6"] = _mean(s, 6, 2)
        out[f"{p}_m12"] = _mean(s, 12, 4)
        out[f"{p}_m24"] = m24
        out[f"{p}_m24_prev1"] = m24.shift(24)
        out[f"{p}_m24_prev2"] = m24.shift(48)
        out[f"{p}_m72"] = _mean(s, 72, 24)
        out[f"{p}_m168"] = _mean(s, 168, 48)
        out[f"{p}_max24"] = s.rolling(24, min_periods=8).max()
        out[f"{p}_min24"] = s.rolling(24, min_periods=8).min()
        out[f"{p}_n24"] = s.notna().rolling(24, min_periods=1).sum()
    return pd.DataFrame(out).astype("float32")


def targets(aq: pd.DataFrame) -> pd.DataFrame:
    """24 h mean over each window, at issue-time index. NaN if under-observed."""
    return pd.DataFrame({
        f"{p}_{h}h": _mean(aq[p], 24, MIN_HOURS).shift(-h) for p in POLLUTANTS for h in HORIZONS
    }).astype("float32")


def _vec(wx: pd.DataFrame, suffix: str = ""):
    """East/north components pointing to where the wind comes FROM (km/h)."""
    rad = np.radians(wx["wind_deg" + suffix])
    return wx["wind_speed" + suffix] * np.sin(rad), wx["wind_speed" + suffix] * np.cos(rad)


def weather_block(wx: pd.DataFrame, fires: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """
    ``wx`` is gap-free hourly with the analysis columns and, for lead N days,
    ``<col>_dN`` (what was forecast N days earlier). ``fires`` is the output of
    ``fires.daily_components``.
    """
    from backend.app.services.data_pipeline.fires import upwind_index

    out: Dict[str, pd.Series] = {}
    u, v = _vec(wx)

    def roll(s: pd.Series, how: str = "mean") -> pd.Series:
        return getattr(s.rolling(24, min_periods=18), how)()

    out["wind_p"] = roll(wx["wind_speed"])
    out["wind_e_p"], out["wind_n_p"] = roll(u), roll(v)
    out["temp_p"], out["rh_p"] = roll(wx["temp"]), roll(wx["humidity"])
    out["trange_p"] = roll(wx["temp"], "max") - roll(wx["temp"], "min")
    out["press_p"] = roll(wx["surface_pressure"])
    out["rain_p"] = roll(wx["precipitation"], "sum")
    out["sun_p"] = roll(wx["solar_radiation"])
    out["pbl_p"], out["pblmax_p"] = roll(wx["pbl_height"]), roll(wx["pbl_height"], "max")

    fire_cols = None
    if fires is not None:
        fire_cols = fires.reindex(wx.index.normalize())
        fire_cols.index = wx.index
        out["fire_total"] = np.log1p(fire_cols["total"])

    for n, h in enumerate(HORIZONS, 1):
        s = f"_d{n}"
        uf, vf = _vec(wx, s)

        def ahead(x: pd.Series, how: str = "mean") -> pd.Series:
            return getattr(x.rolling(24, min_periods=18), how)().shift(-h)

        out[f"wind_f{h}"] = ahead(wx["wind_speed" + s])
        out[f"windmin_f{h}"] = ahead(wx["wind_speed" + s], "min")
        out[f"wind_e_f{h}"], out[f"wind_n_f{h}"] = ahead(uf), ahead(vf)
        out[f"temp_f{h}"], out[f"rh_f{h}"] = ahead(wx["temp" + s]), ahead(wx["humidity" + s])
        out[f"trange_f{h}"] = ahead(wx["temp" + s], "max") - ahead(wx["temp" + s], "min")
        out[f"press_f{h}"] = ahead(wx["surface_pressure" + s])
        out[f"rain_f{h}"] = ahead(wx["precipitation" + s], "sum")
        out[f"sun_f{h}"] = ahead(wx["solar_radiation" + s])
        for c in ("wind", "temp", "rh", "press"):
            out[f"{c}_chg{h}"] = out[f"{c}_f{h}"] - out[f"{c}_p"]
        if fire_cols is not None:
            speed = np.hypot(out[f"wind_e_f{h}"], out[f"wind_n_f{h}"]).clip(lower=0.1)
            out[f"fire_up{h}"] = np.log1p(upwind_index(
                fire_cols, out[f"wind_e_f{h}"] / speed, out[f"wind_n_f{h}"] / speed))
    return pd.DataFrame(out).astype("float32")


def calendar_block(index: pd.DatetimeIndex) -> pd.DataFrame:
    ist = index + pd.Timedelta(hours=5, minutes=30)
    doy = 2 * np.pi * ist.dayofyear.to_numpy() / 365.25
    hour = 2 * np.pi * ist.hour.to_numpy() / 24
    out = {"doy_sin": np.sin(doy), "doy_cos": np.cos(doy), "hour_sin": np.sin(hour), "hour_cos": np.cos(hour)}
    for h in HORIZONS:
        mid = (ist + pd.Timedelta(hours=h - 12)).normalize()
        out[f"dow{h}"] = mid.dayofweek.to_numpy()
        gap = (mid.to_numpy()[:, None] - DIWALI.to_numpy()[None, :]) / np.timedelta64(1, "D")
        nearest = gap[np.arange(len(gap)), np.abs(gap).argmin(1)]
        out[f"diwali{h}"] = np.clip(nearest, -6, 8)
    return pd.DataFrame(out, index=index).astype("float32")


def neighbour_weights(coords: Dict[str, tuple], station_id: str, scale_km: float = 60.0,
                      max_km: float = 350.0) -> pd.Series:
    """exp(-distance) weights of the other stations, by great-circle distance."""
    lat0, lon0 = coords[station_id]
    w = {}
    for sid, (lat, lon) in coords.items():
        if sid == station_id:
            continue
        a = (np.sin(np.radians(lat - lat0) / 2) ** 2
             + np.cos(np.radians(lat0)) * np.cos(np.radians(lat)) * np.sin(np.radians(lon - lon0) / 2) ** 2)
        km = 12742 * np.arcsin(np.sqrt(a))
        if km <= max_km:
            w[sid] = float(np.exp(-km / scale_km))
    return pd.Series(w, dtype=float)


def neighbour_block(wide: Dict[str, pd.DataFrame], weights: pd.Series) -> pd.DataFrame:
    """``wide[col]`` is time x station; NaN-aware weighted mean over neighbours."""
    out = {}
    for col, frame in wide.items():
        ids = [i for i in weights.index if i in frame.columns]
        if not ids:
            out[f"nbr_{col}"] = pd.Series(np.nan, index=frame.index)
            continue
        x = frame[ids]
        w = weights[ids].to_numpy()
        den = x.notna().to_numpy() @ w
        num = np.nansum(x.to_numpy() * w, axis=1)
        out[f"nbr_{col}"] = pd.Series(np.where(den > 0, num / np.where(den > 0, den, 1), np.nan), index=frame.index)
    return pd.DataFrame(out).astype("float32")


NEIGHBOUR_COLS = ("pm25_last", "pm25_m24", "pm25_m24_prev1", "no2_m24")


# -- climatology ------------------------------------------------------------------

def climatology_table(aq_by_station: Dict[str, pd.DataFrame], before: pd.Timestamp) -> pd.DataFrame:
    """Sum and count of log1p(concentration) per station, pollutant, year, month."""
    rows = []
    for sid, aq in aq_by_station.items():
        a = aq[aq.index < before]
        for p in POLLUTANTS:
            s = np.log1p(a[p].dropna())
            if len(s):
                g = s.groupby([s.index.year, s.index.month]).agg(["sum", "count"])
                rows += [(sid, p, int(y), int(m), float(r["sum"]), int(r["count"])) for (y, m), r in g.iterrows()]
    return pd.DataFrame(rows, columns=["station_id", "pollutant", "year", "month", "sum", "count"])


def climatology(table: pd.DataFrame, station_id: str, index: pd.DatetimeIndex, min_count: int = 240) -> pd.DataFrame:
    """
    Typical (geometric mean) level for the calendar month, from OTHER years only.
    Leaving the same year out keeps a row from seeing its own target, and is
    applied the same way live.
    """
    t = table[table["station_id"] == station_id]
    key = pd.DataFrame({"year": index.year, "month": index.month}, index=index)
    out = {}
    for p in POLLUTANTS:
        tp = t[t["pollutant"] == p]
        tot = tp.groupby("month")[["sum", "count"]].sum().reindex(range(1, 13), fill_value=0)
        own = tp.set_index(["year", "month"])[["sum", "count"]]
        uniq = key.drop_duplicates()
        vals = {}
        for y, m in uniq.itertuples(index=False):
            s, n = tot.loc[m, "sum"], tot.loc[m, "count"]
            if (y, m) in own.index:
                s, n = s - own.loc[(y, m), "sum"], n - own.loc[(y, m), "count"]
            vals[(y, m)] = np.expm1(s / n) if n >= min_count else np.nan
        out[f"{p}_clim"] = [vals[k] for k in zip(key["year"], key["month"])]
    return pd.DataFrame(out, index=index).astype("float32")


# -- model matrix -----------------------------------------------------------------

_AQ = ("last", "m6", "m12", "m24", "m24_prev1", "m24_prev2", "m72", "m168", "max24", "min24", "n24")
_PAST_WX = ("wind_p", "wind_e_p", "wind_n_p", "temp_p", "rh_p", "trange_p", "press_p", "rain_p", "sun_p",
            "pbl_p", "pblmax_p", "fire_total")
_FUT_WX = ("wind_f", "windmin_f", "wind_e_f", "wind_n_f", "temp_f", "rh_f", "trange_f", "press_f", "rain_f",
           "sun_f", "wind_chg", "temp_chg", "rh_chg", "press_chg", "fire_up")
STATIC = ("latitude", "longitude")


def feature_names(pollutant: str, horizon: int) -> List[str]:
    names = [f"{p}_{c}" for p in POLLUTANTS for c in _AQ]
    names += [f"nbr_{c}" for c in NEIGHBOUR_COLS]
    names += ["pm25_clim", "no2_clim", "obs_age", *STATIC]
    names += ["doy_sin", "doy_cos", "hour_sin", "hour_cos", f"dow{horizon}", f"diwali{horizon}"]
    names += list(_PAST_WX)
    for h in HORIZONS:                         # weather on the way to the window matters too
        if h <= horizon:
            names += [f"{c}{h}" for c in (_FUT_WX if h == horizon else ("wind_f", "rain_f"))]
    return names


def baseline_level(df: pd.DataFrame, pollutant: str) -> pd.Series:
    """
    Reference level the model predicts a ratio against. First available of: own
    24 h mean, own 72 h mean, neighbours, climatology, national typical value.
    """
    s = df[f"{pollutant}_m24"].copy()
    for c in (f"{pollutant}_m72", f"nbr_{pollutant}_m24", f"{pollutant}_clim"):
        s = s.fillna(df[c])
    return s.fillna(45.0 if pollutant == "pm25" else 22.0)
