"""
Train and honestly evaluate the production forecaster.

    python -m backend.scripts.train_forecaster --evaluate     # unseen-year test, writes metrics.json
    python -m backend.scripts.train_forecaster --final        # refit on everything, writes the model

Protocol
--------
fit          everything before 2025-07-01
validation   2025-07-01 .. 2025-12-11   number of trees, interval calibration
test         2025-12-15 .. today        never used for any choice

The test uses the weather forecasts as they were issued and observations 3 h old,
which is exactly what the live service has.
"""
import argparse
import json
import logging
import os
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from backend.app.services.aqi import aqi_category, no2_aqi, pm25_aqi
from backend.app.services.ml import features as F
from backend.app.services.ml.dataset import build_table
from backend.app.services.ml.forecast_model import (
    MODEL_DIR, ForecastModel, fit_booster, meta_features, target_key, to_ratio,
)

logger = logging.getLogger("train_forecaster")

VAL_START = pd.Timestamp("2025-07-01")
TEST_START = pd.Timestamp("2025-12-15")
PURGE = pd.Timedelta(hours=72)          # longest target window
LIVE_AGE = 3
MAX_ROUNDS = 1500
COVERAGE = 0.8


def widening(y_ratio: np.ndarray, r: np.ndarray) -> float:
    """Split-conformal correction making P10-P90 cover 80 % (Romano et al., CQR)."""
    score = np.maximum(r[:, 0] - y_ratio, y_ratio - r[:, 2])
    return float(np.quantile(score, min(1.0, COVERAGE * (1 + 1 / len(score)))))


def raw_ratio(booster, df, p, h) -> np.ndarray:
    import xgboost as xgb
    names = F.feature_names(p, h)
    return np.asarray(booster.predict(xgb.DMatrix(df[names].to_numpy("float32"), feature_names=names)))


def scores(y: np.ndarray, yhat: np.ndarray, pollutant: str) -> dict:
    err = yhat - y
    to_aqi = pm25_aqi if pollutant == "pm25" else no2_aqi
    a, b = np.array([to_aqi(v) for v in y]), np.array([to_aqi(v) for v in yhat])
    same = np.mean([aqi_category(i) == aqi_category(j) for i, j in zip(a, b)])
    return {"mae": float(np.abs(err).mean()), "rmse": float(np.sqrt((err ** 2).mean())),
            "r2": float(1 - (err ** 2).sum() / ((y - y.mean()) ** 2).sum()), "bias": float(err.mean()),
            "aqi_mae": float(np.abs(a - b).mean()), "category_accuracy": float(same), "n": int(len(y))}


def evaluate(threads: int) -> dict:
    hist = build_table(before=TEST_START)
    hist = hist[hist.index < TEST_START - PURGE]
    fit = hist[hist.index < VAL_START - PURGE]
    val = build_table(before=TEST_START, start=VAL_START, fixed_age=LIVE_AGE)
    val = val[val.index < TEST_START - PURGE]
    test = build_table(before=TEST_START, start=TEST_START, fixed_age=LIVE_AGE)
    logger.info("fit %d, validation %d, test %d rows", len(fit), len(val), len(test))

    boosters, meta = {}, {"features": meta_features(), "rounds": {}, "interval_widening": {}}
    for p in F.POLLUTANTS:
        for h in F.HORIZONS:
            t0, key = time.time(), target_key(p, h)
            b = fit_booster(fit, p, h, MAX_ROUNDS, valid=val, threads=threads)
            rounds = b.best_iteration + 1
            v = val[val[key].notna()]
            r = raw_ratio(b[:rounds], v, p, h)
            meta["interval_widening"][key] = widening(to_ratio(v[key], F.baseline_level(v, p)), r)
            meta["rounds"][key] = int(rounds)
            boosters[key] = fit_booster(hist, p, h, rounds, threads=threads)
            logger.info("%s: %d rounds, widening %+.3f, %.0fs", key, rounds,
                        meta["interval_widening"][key], time.time() - t0)
    model = ForecastModel(boosters, meta)

    report = {"protocol": {
        "fit": f"before {VAL_START.date()}", "validation": f"{VAL_START.date()} to {(TEST_START - PURGE).date()}",
        "test": f"{TEST_START.date()} to {test.index.max().date()}",
        "target": "mean over hours 0-24, 24-48, 48-72 after issue (ug/m3)",
        "weather": "forecasts as issued 1-3 days ahead", "observation_age_hours": LIVE_AGE,
        "stations": int(test["station_id"].nunique()), "train_rows": int(len(hist)), "test_rows": int(len(test)),
    }, "targets": {}, "stations": {}}
    keep = []
    for p in F.POLLUTANTS:
        for h in F.HORIZONS:
            key = target_key(p, h)
            d = test[test[key].notna() & test[f"{p}_m24"].notna()]
            y = d[key].to_numpy(float)
            q = model.predict(d, p, h)
            clim = d[f"{p}_clim"].fillna(d[f"{p}_m168"]).fillna(d[f"{p}_m24"])
            report["targets"][key] = {
                "model": {**scores(y, q[:, 1], p),
                          "interval_coverage": float(np.mean((y >= q[:, 0]) & (y <= q[:, 2]))),
                          "interval_width": float(np.mean(q[:, 2] - q[:, 0]))},
                "persistence": scores(y, d[f"{p}_m24"].to_numpy(float), p),
                "climatology": scores(y, clim.to_numpy(float), p),
            }
            keep.append(pd.DataFrame({"station_id": d["station_id"].astype(str), "key": key, "y": y, "p10": q[:, 0],
                                      "p50": q[:, 1], "p90": q[:, 2], "persistence": d[f"{p}_m24"]}, index=d.index))
    pred = pd.concat(keep)
    for sid, g in pred[pred["key"] == "pm25_24h"].groupby("station_id"):
        report["stations"][sid] = {"pm25_24h_mae": float((g["p50"] - g["y"]).abs().mean()),
                                   "persistence_mae": float((g["persistence"] - g["y"]).abs().mean()), "n": len(g)}
    os.makedirs(MODEL_DIR, exist_ok=True)
    pred.to_parquet(os.path.join(MODEL_DIR, "test_predictions.parquet"))
    report["rounds"], report["interval_widening"] = meta["rounds"], meta["interval_widening"]
    report["evaluated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with open(os.path.join(MODEL_DIR, "metrics.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, indent=1)
    return report


def final(threads: int) -> None:
    """Refit on all data with the tree counts and calibration chosen in ``evaluate``."""
    from backend.app.services.ml.dataset import climatology_all
    with open(os.path.join(MODEL_DIR, "metrics.json"), encoding="utf-8") as f:
        report = json.load(f)
    now = pd.Timestamp.now(tz="UTC").tz_localize(None)
    df = build_table(before=now)
    boosters = {}
    for p in F.POLLUTANTS:
        for h in F.HORIZONS:
            key = target_key(p, h)
            boosters[key] = fit_booster(df, p, h, report["rounds"][key], threads=threads)
            logger.info("%s refit on %d rows", key, int(df[key].notna().sum()))
    meta = {"name": "XGBoost quantile forecaster", "version": now.strftime("%Y.%m.%d"),
            "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "train_rows": int(len(df)), "train_start": str(df.index.min()), "train_end": str(df.index.max()),
            "quantiles": [0.1, 0.5, 0.9], "interval_widening": report["interval_widening"],
            "rounds": report["rounds"], "features": meta_features()}
    model = ForecastModel(boosters, meta)
    meta["importance"] = {k: {n: round(float(v), 5) for n, v in model.importance(*_split(k)).head(30).items()}
                          for k in boosters}
    # Typical input ranges, used live to monitor drift against training.
    num = df.select_dtypes("number")
    meta["reference"] = {c: [round(float(v), 4) for v in num[c].quantile([.05, .25, .5, .75, .95])]
                         for c in F.feature_names("pm25", 24)}
    model.save()
    climatology_all(now).to_csv(os.path.join(MODEL_DIR, "climatology.csv"), index=False)
    logger.info("saved to %s", MODEL_DIR)


def _split(key: str):
    p, h = key.split("_")
    return p, int(h[:-1])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--evaluate", action="store_true")
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--threads", type=int, default=8)
    a = ap.parse_args()
    if a.evaluate:
        rep = evaluate(a.threads)
        for k, v in rep["targets"].items():
            for name, s in v.items():
                print(f"{k:9s} {name:12s} MAE {s['mae']:6.2f} RMSE {s['rmse']:6.2f} R2 {s['r2']:5.2f} bias {s['bias']:+6.2f} "
                      f"AQI-MAE {s['aqi_mae']:5.1f} cat {s['category_accuracy']:.1%} "
                      + (f"cov {s['interval_coverage']:.1%}" if "interval_coverage" in s else ""))
    if a.final:
        final(a.threads)
