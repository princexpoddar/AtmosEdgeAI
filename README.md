# AtmosEdgeAI

Air quality readings, 72-hour forecasts and plain-language guidance for 40 CPCB monitoring stations in India.

Team Coke, Smart Cities Problem Statement 5. [Setup guide](docs/GETTING_STARTED.md) · [Submission document](docs/submission/PROJECT_SUBMISSION_DOCUMENT.pdf)

## What it does

- **Forecast**: mean PM2.5, NO₂ and CPCB AQI for hours 0–24, 24–48 and 48–72, each with a likely range (P10–P90).
- **Explain**: what raised or lowered each forecast (SHAP values of the deployed model).
- **Prioritise**: ranks stations by the forecast and suggests checks for field teams.
- **Advise**: health guidance and chat in English, Hindi, Kannada, Tamil, Marathi and Bengali.

A value that is not known is shown as missing. Old readings are labelled with their age. Nothing is simulated.

## Forecast accuracy

Measured on 2025-12-15 to 2026-12-12, a period not used for training or tuning, at 37 stations. Inputs are limited to what the live service
has: weather forecasts as they were issued and readings three hours old.

| Forecast | Our error (MAE) | Repeat last 24 h | Improvement | R² | Category right | In range |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| PM2.5, 0–24 h | 11.7 µg/m³ | 13.7 µg/m³ | 15% | 0.77 | 70% | 80% |
| PM2.5, 24–48 h | 13.7 µg/m³ | 16.9 µg/m³ | 19% | 0.70 | 64% | 79% |
| PM2.5, 48–72 h | 14.4 µg/m³ | 18.5 µg/m³ | 22% | 0.67 | 62% | 80% |
| NO₂, 0–24 h | 3.9 µg/m³ | 4.2 µg/m³ | 6% | 0.87 | 92% | 71% |
| NO₂, 24–48 h | 5.0 µg/m³ | 5.4 µg/m³ | 8% | 0.80 | 90% | 73% |
| NO₂, 48–72 h | 5.6 µg/m³ | 6.1 µg/m³ | 7% | 0.75 | 89% | 76% |

"Repeat last 24 h" predicts that the next windows equal the last 24-hour mean. It is a strong baseline, and any claim of accuracy
should be read against it. "Category right" is the share of forecasts in the correct CPCB category for that pollutant.
"In range" is how often the measured value fell inside the P10–P90 range (goal: 80%).

Full results are in [`metrics.json`](backend/models/forecaster/metrics.json). `/api/monitoring` also scores the forecasts the running server issued.

### Method

Gradient-boosted trees (XGBoost, quantile loss), one model per pollutant and time window, trained on 415,656 examples from 2018–2026.
Each predicts the ratio between the coming 24-hour mean and the station's recent level.

Inputs: the station's hourly PM2.5 and NO₂, nearby stations, the usual level for the month, the weather forecast, VIIRS fires upwind,
weekday, season and Diwali.

### Known limits

- OpenAQ has almost no hourly data for these stations in 2023–24, so the model learned from 2018–22 and 2025 onwards.
- For 2018–22 no archived weather forecasts exist; reanalysis stands in for them during training (never in the test).
- Sharp peaks are underestimated: when the measured 24-hour PM2.5 was above 120 µg/m³, the next-day forecast was 23 µg/m³ too low on average.
- NO₂ ranges are too narrow: they held the measured value 72–76% of the time, not 80%.
- The gain varies by place. In Patna (Samanpura) and Amritsar the next-day forecast is no better than repeating the last day.
- Likely sources come from simple rules on weather, fires and gas ratios. They are hints to check, not measured shares.
- Forecasts exist only for the 40 stations, not for places between them.

## Architecture

```
OpenAQ (hourly CPCB data) ─┐
CPCB bulletin (data.gov.in)├─ ingestion/sync.py ── SQLite ─┐
Open-Meteo, NASA FIRMS ────┘   (every hour)                ├─ forecasting/inference.py ── API ── React app
                         ml/features.py + forecaster model ┘   (one snapshot per hour)
```

`ml/features.py` is used by both training and live serving, so the model sees the same inputs in both.

| Path | Purpose |
| :--- | :--- |
| `backend/app/services/ingestion` | Hourly sync, CPCB bulletin, provider health |
| `backend/app/services/ml` | Features, training table, model |
| `backend/app/services/forecasting` | Live forecast, drift and live accuracy |
| `backend/app/services/intelligence`, `enforcement` | Rules for likely sources, risk and priorities |
| `backend/scripts` | Data download and training |
| `frontend/src` | React app |

## Run it

Python 3.11+, Node.js 20.19+ and, for live data, free API keys (see the [setup guide](docs/GETTING_STARTED.md)).

```bash
cp .env.example .env                     # then add your keys
python -m venv venv
venv/Scripts/python -m pip install -r backend/requirements.txt     # macOS, Linux: venv/bin/python
venv/Scripts/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8001
```

```bash
cd frontend
cp .env.example .env
npm install
npm run dev                              # http://localhost:5173
```

The first start fetches 30 days of readings, which takes a few minutes. API documentation: <http://127.0.0.1:8001/docs>.

## Test

```bash
venv/Scripts/python -m pytest backend/tests
cd frontend && npm test && npm run lint && npm run build
```

## Retrain

```bash
python -m backend.scripts.download_history      # OpenAQ; about an hour because of its rate limit
python -m backend.scripts.download_weather
python -m backend.scripts.download_fires
python -m backend.scripts.train_forecaster --evaluate --final
```

Downloads resume where they stopped. Retrain every few months, or when `/api/monitoring` reports that the live error has grown.

## Other documents

Reports in `docs/` other than the setup guide, and the submission document, describe earlier versions. Their accuracy figures do not apply to the current model.

MIT License. Data: CPCB via OpenAQ and data.gov.in, Open-Meteo (CC BY 4.0), NASA FIRMS.
