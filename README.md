# AtmosEdgeAI

Air quality readings, 72-hour forecasts and plain-language health advice for 40 CPCB monitoring stations in 25 Indian cities.

Built by Team Coke for Smart Cities Problem Statement 5.

[Setup guide](docs/GETTING_STARTED.md) · [All documents](docs/README.md) · [Submission document](docs/submission/PROJECT_SUBMISSION_DOCUMENT.pdf)

![Dashboard with the station map, current readings and the 72-hour forecast](docs/images/app-dashboard.png)

*Taken on 25 December 2026, when OpenAQ had too few recent readings to work out the current AQI. The app shows a dash instead of guessing, and still makes the forecast.*

## What it does

| Page | What you get |
| :--- | :--- |
| Dashboard, `/dashboard` | Map and list of the stations, current readings, the 72-hour forecast, recent trends and what moved the forecast |
| Forecast, `/predictor` | One station and one 24-hour window in detail |
| Municipal Command Center, `/enforcement` | Stations ranked by forecast, suggested checks for field teams, and a city comparison |
| Citizen AI Advisory, `/advisory` | Health advice and chat in English, Hindi, Kannada, Tamil, Marathi and Bengali |

Every forecast covers PM2.5, NO₂ and the CPCB AQI for hours 0–24, 24–48 and 48–72, and comes with a likely range.

Unknown values are shown as missing, old readings are labelled with their age, and no reading is simulated.

![Command center with stations ranked by their forecast](docs/images/app-command-center.png)

## Quick start

You need Python 3.11+, Node.js 20.19+ and about 1 GB of disk space. The trained model is included, so there is nothing to train.

**1. Get the code and create the settings file**

```bash
git clone https://github.com/princexpoddar/AtmosEdgeAI.git
cd AtmosEdgeAI
cp .env.example .env
```

Add your keys to `.env` (see [Settings](#settings)).

**2. Start the backend**

```bash
python -m venv venv
venv/Scripts/python -m pip install -r backend/requirements.txt
venv/Scripts/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8001
```

On macOS and Linux, use `venv/bin/python`. On Windows, `run_backend.bat` replaces the last command.

**3. Start the frontend in a second terminal**

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>. The first start downloads 30 days of readings, so stations fill in after about 5 minutes. After that, data updates every hour while the backend runs.

The [setup guide](docs/GETTING_STARTED.md) has more detail and fixes for common problems.

## Settings

All keys are free. The app starts without them, but shows missing data for the source concerned.

| Variable in `.env` | Used for | Without it |
| :--- | :--- | :--- |
| [`OPENAQ_API_KEY`](https://explore.openaq.org/register) | Hourly PM2.5 and NO₂ | Only the CPCB bulletin is used, and charts stay empty |
| [`DATA_GOV_IN_API_KEY`](https://www.data.gov.in/) | CPCB bulletin, the backup source | Stations with no hourly feed show no recent data |
| [`NASA_FIRMS_MAP_KEY`](https://firms.modaps.eosdis.nasa.gov/api/map_key/) | Fires upwind | Forecasts run without fire data |
| [`GEMMA_API_KEY`, `GEMINI_API_KEY`](https://aistudio.google.com/apikey) | Health chat (either one is enough) | Built-in advice is used |

Weather comes from Open-Meteo and needs no key.

Optional: `AUTO_SYNC=0` turns off the hourly update, `DATABASE_URL` points to another SQLite file, `CORS_ORIGINS` lists the allowed frontend addresses and `LOG_LEVEL` sets the logging detail. If the backend runs at another address, set `VITE_API_URL` in `frontend/.env`.

## Forecast accuracy

Tested on 2025-12-15 to 2026-12-12 at 37 stations. This period was not used for training or tuning. The test used only what the live app would have had: weather forecasts as issued, and readings three hours old.

| Forecast | Our error (MAE) | Repeat last 24 h | Improvement | R² | Category right | In range |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| PM2.5, 0–24 h | 11.7 µg/m³ | 13.7 µg/m³ | 15% | 0.77 | 70% | 80% |
| PM2.5, 24–48 h | 13.7 µg/m³ | 16.9 µg/m³ | 19% | 0.70 | 64% | 79% |
| PM2.5, 48–72 h | 14.4 µg/m³ | 18.5 µg/m³ | 22% | 0.67 | 62% | 80% |
| NO₂, 0–24 h | 3.9 µg/m³ | 4.2 µg/m³ | 6% | 0.87 | 92% | 71% |
| NO₂, 24–48 h | 5.0 µg/m³ | 5.4 µg/m³ | 8% | 0.80 | 90% | 73% |
| NO₂, 48–72 h | 5.6 µg/m³ | 6.1 µg/m³ | 7% | 0.75 | 89% | 76% |

- **Repeat last 24 h** assumes the next days equal the last 24-hour mean. It is hard to beat, so compare against it.
- **Category right** is how often the forecast landed in the correct CPCB category for that pollutant.
- **In range** is how often the measured value fell inside the likely range. The goal is 80%.

Full results are in [`metrics.json`](backend/models/forecaster/metrics.json). While the app runs, `/api/monitoring` also scores its own past forecasts.

### How it works

There is one XGBoost model per pollutant and time window, trained on 415,656 examples from 2018 to 2026. Each predicts how the coming 24-hour mean compares with the station's recent level, as a low, middle and high value (P10, P50, P90).

Inputs are the station's hourly PM2.5 and NO₂, nearby stations, the usual level for the month, the weather forecast, satellite-detected fires upwind, weekday, season and Diwali.

### Known limits

- Sharp peaks are underestimated. When measured PM2.5 was above 120 µg/m³, the next-day forecast was 23 µg/m³ too low on average.
- NO₂ ranges are too narrow. They held the measured value 71–76% of the time, not 80%.
- The gain varies by place. In Patna (Samanpura) and Amritsar, the next-day forecast is no better than repeating the last day.
- OpenAQ has almost no hourly data for these stations in 2023–24, so the model learned from 2018–22 and 2025 onwards.
- For 2018–22, measured weather stands in for the weather forecast during training. It is never used in the test.
- Likely pollution sources come from simple rules. Treat them as hints to check on site.
- Forecasts exist only for the 40 stations, not for places between them.

## Architecture

```
OpenAQ (hourly readings) ──┐
CPCB bulletin (data.gov.in)├─► ingestion/sync.py ─► SQLite ─┐
Open-Meteo, NASA FIRMS ────┘   every hour                   ├─► forecasting/inference.py ─► FastAPI ─► React app
                       ml/features.py + trained models ─────┘
```

Training and the live app both use `ml/features.py`, so the model sees the same inputs in both.

| Path | Contents |
| :--- | :--- |
| `backend/app/api` | API endpoints |
| `backend/app/services/ingestion` | Hourly sync, CPCB bulletin, data source health |
| `backend/app/services/data_pipeline` | OpenAQ, Open-Meteo and FIRMS clients |
| `backend/app/services/ml` | Features, training table, model |
| `backend/app/services/forecasting` | Live forecast and accuracy monitoring |
| `backend/app/services/intelligence`, `enforcement` | Rules for likely sources, risk and priorities |
| `backend/models/forecaster` | Trained models and test results |
| `backend/scripts` | Data download and training |
| `backend/tests` | Backend tests |
| `frontend/src` | React app |
| `docs` | Setup guide, submission and earlier reports |

## API

Interactive documentation is at <http://127.0.0.1:8001/docs> while the backend runs. The main endpoints:

| Endpoint | Returns |
| :--- | :--- |
| `GET /api/stations` | All stations with their current air quality |
| `GET /api/stations/{id}/forecast` | The three forecast windows with likely ranges |
| `GET /api/stations/{id}/history?days=7` | Hourly readings |
| `GET /api/stations/{id}/explainability` | What moved the forecast (SHAP) |
| `GET /api/v1/intelligence/{id}` | Likely sources, risk and briefings |
| `GET /api/v1/enforcement` | Station priorities and suggested checks |
| `GET /api/v1/comparative` | City comparison |
| `GET /api/v1/advisories?station_id={id}&lang=hi` | Health advice in a chosen language |
| `POST /api/v1/advisories/chat` | Answer to a health question |
| `GET /api/monitoring` | Tested and live accuracy, data freshness and alerts |
| `POST /api/aqi/sync` | Starts a data update |

## Development

```bash
venv/Scripts/python -m pytest backend/tests
```

```bash
cd frontend
npm test
npm run lint
npm run build
```

### Retraining

```bash
venv/Scripts/python -m backend.scripts.download_history      # about an hour, because of OpenAQ's rate limit
venv/Scripts/python -m backend.scripts.download_weather
venv/Scripts/python -m backend.scripts.download_fires
venv/Scripts/python -m backend.scripts.train_forecaster --evaluate --final
```

Interrupted downloads continue where they stopped.

**These commands alone do not reproduce the included model.** Two older datasets are too large for the repository and have no download script:

- `backend/data/raw/weather/{station id}/{year}.csv`: hourly weather for 2018–22. Without it, training skips those years and the forecasts get clearly worse.
- `backend/data/firms/viirs-jpss1_{year}_India.csv`: yearly fire files from the [NASA FIRMS archive](https://firms.modaps.eosdis.nasa.gov/country/). Without them, fire data starts in 2025.

Compare the new `metrics.json` with the table above before replacing the model.

## License and data

[MIT License](LICENSE). Data: CPCB via OpenAQ and data.gov.in, weather from Open-Meteo (CC BY 4.0), fires from NASA FIRMS.

The submission document and the reports in `docs/archive` describe earlier versions. Their accuracy figures do not apply to the current model.
