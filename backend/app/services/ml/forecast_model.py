"""
forecast_model.py
=================
The production forecaster: one gradient-boosted quantile model (P10/P50/P90) per
pollutant and horizon.

It predicts log(target / reference level), where the reference is the station's
own recent mean. That makes one model valid for clean and very polluted cities
and lets it extrapolate beyond levels seen in training. The median is unaffected
by the log transform, so P50 is directly the point forecast.

Stored as XGBoost's native format plus one JSON file: no pickles, so loading does
not depend on library versions and cannot execute code.
"""
import json
import os
from typing import Dict, List, Optional

import numpy as np
import pandas as pd
import xgboost as xgb

from backend.app.services.ml.config import MODELS_DIR
from backend.app.services.ml.features import HORIZONS, POLLUTANTS, baseline_level, feature_names

MODEL_DIR = os.path.join(MODELS_DIR, "forecaster")
QUANTILES = (0.1, 0.5, 0.9)
OFFSET = 5.0                     # ug/m3, steadies the ratio at very low levels

PARAMS = {
    "objective": "reg:quantileerror",
    "quantile_alpha": list(QUANTILES),
    "tree_method": "hist",
    "max_depth": 7,
    "eta": 0.04,
    "min_child_weight": 60,
    "subsample": 0.7,
    "colsample_bytree": 0.5,
    "reg_lambda": 5.0,
    "max_bin": 256,
    "seed": 42,
}


def target_key(pollutant: str, horizon: int) -> str:
    return f"{pollutant}_{horizon}h"


def to_ratio(y: pd.Series, ref: pd.Series) -> np.ndarray:
    return (np.log(y + OFFSET) - np.log(ref + OFFSET)).to_numpy("float32")


def from_ratio(r: np.ndarray, ref: np.ndarray) -> np.ndarray:
    ref = np.asarray(ref, dtype=float)
    return np.maximum(0.0, np.exp(r) * (ref[:, None] + OFFSET) - OFFSET)


class ForecastModel:
    def __init__(self, boosters: Dict[str, xgb.Booster], meta: dict):
        self.boosters = boosters
        self.meta = meta

    @staticmethod
    def matrix(df: pd.DataFrame, pollutant: str, horizon: int) -> np.ndarray:
        return df[feature_names(pollutant, horizon)].to_numpy("float32")

    def predict(self, df: pd.DataFrame, pollutant: str, horizon: int) -> np.ndarray:
        """(n, 3) array of P10, P50, P90 in ug/m3, with the interval calibrated."""
        key = target_key(pollutant, horizon)
        d = xgb.DMatrix(self.matrix(df, pollutant, horizon), feature_names=feature_names(pollutant, horizon))
        r = np.asarray(self.boosters[key].predict(d)).reshape(len(df), len(QUANTILES))
        mid = r[:, 1]
        widen = self.meta.get("interval_widening", {}).get(key, 0.0)
        lo = np.minimum(r[:, 0] - widen, mid)
        hi = np.maximum(r[:, 2] + widen, mid)
        return from_ratio(np.stack([lo, mid, hi], 1), baseline_level(df, pollutant).to_numpy())

    def contributions(self, df: pd.DataFrame, pollutant: str, horizon: int) -> pd.Series:
        """Exact SHAP values (log-ratio units) of the median forecast, for one row."""
        names = feature_names(pollutant, horizon)
        d = xgb.DMatrix(self.matrix(df.iloc[[0]], pollutant, horizon), feature_names=names)
        c = np.asarray(self.boosters[target_key(pollutant, horizon)].predict(d, pred_contribs=True))
        return pd.Series(c.reshape(len(QUANTILES), -1)[1][:-1], index=names)

    def importance(self, pollutant: str = "pm25", horizon: int = 24) -> pd.Series:
        g = pd.Series(self.boosters[target_key(pollutant, horizon)].get_score(importance_type="total_gain"))
        return (g / g.sum()).sort_values(ascending=False)

    # -- persistence -----------------------------------------------------------

    def save(self, path: str = MODEL_DIR) -> None:
        os.makedirs(path, exist_ok=True)
        for key, b in self.boosters.items():
            b.save_model(os.path.join(path, f"{key}.ubj"))
        with open(os.path.join(path, "meta.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(self.meta, f, indent=1)

    @classmethod
    def load(cls, path: str = MODEL_DIR) -> "ForecastModel":
        with open(os.path.join(path, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
        boosters = {}
        for p in POLLUTANTS:
            for h in HORIZONS:
                key = target_key(p, h)
                if meta["features"][key] != feature_names(p, h):
                    raise RuntimeError(f"{key}: model was trained with different features; retrain it")
                b = xgb.Booster()
                b.load_model(os.path.join(path, f"{key}.ubj"))
                boosters[key] = b
        return cls(boosters, meta)


def fit_booster(train: pd.DataFrame, pollutant: str, horizon: int, rounds: int,
                valid: Optional[pd.DataFrame] = None, params: Optional[dict] = None,
                names: Optional[List[str]] = None, threads: int = 10):
    key = target_key(pollutant, horizon)
    names = names or feature_names(pollutant, horizon)

    def quantile_matrix(df, ref=None):
        df = df[df[key].notna()]
        return xgb.QuantileDMatrix(df[names].to_numpy("float32"), to_ratio(df[key], baseline_level(df, pollutant)),
                                   feature_names=names, ref=ref, max_bin=256)

    dtrain = quantile_matrix(train)
    evals, kw = [], {}
    if valid is not None:
        evals = [(quantile_matrix(valid, dtrain), "valid")]
        kw = {"early_stopping_rounds": 60}
    b = xgb.train({**PARAMS, "nthread": threads, **(params or {})}, dtrain, rounds, evals=evals,
                  verbose_eval=False, **kw)
    return b


def meta_features() -> Dict[str, list]:
    return {target_key(p, h): feature_names(p, h) for p in POLLUTANTS for h in HORIZONS}
