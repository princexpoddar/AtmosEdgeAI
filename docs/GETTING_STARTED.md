# 🚀 AtmosEdgeAI — New User Getting Started & Running Guide

Welcome to **AtmosEdgeAI**! This guide walks you through setting up and running the complete AtmosEdgeAI system on your local machine from scratch.

---

## 📋 System Prerequisites

Ensure you have the following installed before starting:

| Tool | Minimum Version | Recommended Version | Verification Command |
| :--- | :--- | :--- | :--- |
| **Python** | 3.11+ | 3.12 / 3.13 | `python --version` |
| **Node.js** | 20.19+ | 22.x LTS | `node --version` |
| **npm** | 9.0+ | 10.x | `npm --version` |
| **Git** | 2.30+ | Latest | `git --version` |

> [!NOTE]
> No external database server (PostgreSQL/MySQL) or Redis cache is required for local evaluation. The system uses an embedded SQLite database that fills itself from the live data sources.

---

## ⚡ 1-Minute Quick Launch (Windows)

If you are on Windows, you can start the backend instantly:

1. Clone and enter the repository:
   ```powershell
   git clone https://github.com/princexpoddar/AtmosEdgeAI.git
   cd AtmosEdgeAI
   ```
2. Set up your environment file:
   ```powershell
   Copy-Item .env.example .env
   ```
3. Run the backend batch script (after Step 3 below has created `venv`; it starts the API on port 8001):
   ```cmd
   .\run_backend.bat
   ```
4. In a second terminal, start the frontend:
   ```powershell
   cd frontend
   npm install
   npm run dev
   ```
5. Open your browser to **`http://localhost:5173`**!

---

## 🛠️ Step-by-Step Manual Setup (Cross-Platform)

Follow these steps for **Windows (PowerShell)**, **macOS**, or **Linux**.

### Step 1: Clone the Repository

```bash
git clone https://github.com/princexpoddar/AtmosEdgeAI.git
cd AtmosEdgeAI
```

---

### Step 2: Configure Environment Variables

The project includes pre-configured environment templates. Copy `.env.example` to `.env`:

#### On Windows (PowerShell):
```powershell
Copy-Item .env.example .env
```

#### On Linux / macOS:
```bash
cp .env.example .env
```

Open `.env` in any editor to customize your API keys:

```dotenv
# .env Configuration File
OPENAQ_API_KEY=your_openaq_api_key_here
NASA_FIRMS_MAP_KEY=your_nasa_firms_map_key_here
DATA_GOV_IN_API_KEY=your_data_gov_in_api_key_here
GEMMA_API_KEY=your_google_ai_studio_api_key_here
GEMINI_API_KEY=your_google_ai_studio_api_key_here
```

#### API Keys Reference:
| Key | Purpose | Required? | Fallback Behavior if Omitted |
| :--- | :--- | :--- | :--- |
| `OPENAQ_API_KEY` | Hourly PM2.5 and NO₂ from CPCB monitors | **Yes, for live data** | Only the CPCB bulletin is used; charts stay empty |
| `DATA_GOV_IN_API_KEY` | CPCB national bulletin, the backup for stations whose hourly feed is down | Recommended | Those stations show "No recent data" |
| `NASA_FIRMS_MAP_KEY` | Active fires upwind of each station | Recommended | Forecasts run without fire data |
| `GEMMA_API_KEY` or `GEMINI_API_KEY` | Health chat | Optional | Built-in advice is used instead |

Weather (Open-Meteo) needs no key. Without keys the app starts but shows missing data. It does not invent readings.

---

### Step 3: Backend Setup (FastAPI & Machine Learning)

#### 3.1 Create and Activate a Python Virtual Environment

**Windows (PowerShell):**
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```
*(If you encounter an execution policy error on PowerShell, run `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope Process` first).*

**Windows (Command Prompt):**
```cmd
python -m venv venv
.\venv\Scripts\activate.bat
```

**Linux / macOS:**
```bash
python3 -m venv venv
source venv/bin/activate
```

#### 3.2 Install Dependencies

Install the backend Python dependencies:
```bash
pip install -r backend/requirements.txt
```

> [!NOTE]
> The trained model is part of the repository, so no training is needed to run the app.

#### 3.3 Start the FastAPI Backend Server

Run Uvicorn from the **root directory** so package paths resolve correctly:

```bash
uvicorn backend.app.main:app --host 127.0.0.1 --port 8001
```

On the first start the server creates `backend/geobreathe.db`, registers the 40 stations and downloads 30 days of readings in the background. This takes a few minutes; stations fill in as it finishes. After that it updates every hour. Set `AUTO_SYNC=0` to turn the hourly update off.

---

### Step 4: Frontend Setup (React 19 + Vite)

Open a **new terminal window** (keep the backend server running in the first terminal).

#### 4.1 Navigate to the Frontend Directory
```bash
cd frontend
```

#### 4.2 Verify Frontend Environment File
Check that `frontend/.env` exists. If not, copy `frontend/.env.example`:

**Windows (PowerShell):**
```powershell
Copy-Item .env.example .env
```
**Linux / macOS:**
```bash
cp .env.example .env
```

The file contains:
```dotenv
VITE_API_URL=http://127.0.0.1:8001
```

#### 4.3 Install Dependencies
```bash
npm install
```

#### 4.4 Start the Vite Development Server
```bash
npm run dev
```

You will see:
```text
  VITE v8.x.x  ready in 240 ms

  ➜  Local:   http://localhost:5173/
  ➜  Network: use --host to expose
  ➜  press h + enter to show help
```

Now open **`http://localhost:5173`** in your browser!

---

## 🌐 Port & Network Layout

| Service | Protocol | Local URL | Description |
| :--- | :--- | :--- | :--- |
| **Frontend UI** | HTTP | `http://localhost:5173` | React 19 Single-Page App with Dark/Light theme, Leaflet maps, and AQI dials |
| **Backend API** | HTTP | `http://127.0.0.1:8001` | FastAPI REST API Gateway |
| **Interactive Docs** | Swagger | `http://127.0.0.1:8001/docs` | OpenAPI documentation with interactive "Try It Out" test sandbox |
| **ReDoc Specs** | ReDoc | `http://127.0.0.1:8001/redoc` | Alternative clean REST endpoint documentation |
| **Health Check** | JSON | `http://127.0.0.1:8001/api/health` | System health probe (`{"status":"ok","version":"3.0.0"}`) |
| **Data sources** | JSON | `http://127.0.0.1:8001/api/v1/diagnostics/providers` | Whether each data provider answered |

---

## 🧪 Verifying the Installation & Running Tests

### 1. Test Backend Endpoints via Curl

In a terminal, run:

```bash
# 1. Health Probe
curl http://127.0.0.1:8001/api/health

# 2. Check 40 Stations
curl http://127.0.0.1:8001/api/stations

# 3. Forecast for the next three 24-hour windows for Punjabi Bagh (ID: 6357)
curl http://127.0.0.1:8001/api/stations/6357/forecast

# 4. Check Municipal Enforcement Ward Rankings
curl http://127.0.0.1:8001/api/v1/enforcement
```

### 2. Run the tests

```bash
python -m pytest backend/tests        # from the project root, with venv active
cd frontend
npm test
npm run build
```

---

## 🧭 Application Walkthrough & Key Features

Once `http://localhost:5173` is loaded:

1. **Dashboard (`/dashboard`)**: map and list of the 40 stations, current readings with their age, the three forecast windows with likely ranges, recent trends and what moved the forecast.
2. **Forecast (`/predictor`)**: one station and one time window in detail.
3. **Municipal Command Center (`/enforcement`)**: stations ranked by the forecast, suggested checks, and a city comparison.
4. **Citizen AI Advisory (`/advisory`)**: health questions in six languages.

---

## ❓ Troubleshooting & Frequently Asked Questions

### 1. `ModuleNotFoundError: No module named 'backend'`
- **Cause:** You ran `uvicorn` from inside the `backend/` folder instead of the project root.
- **Fix:** `cd` back to the repository root and run:
  ```bash
  uvicorn backend.app.main:app --host 127.0.0.1 --port 8001
  ```

### 2. Port `8001` or `5173` is already in use
- **Windows:** Check what process is listening:
  ```powershell
  netstat -ano | findstr :8001
  taskkill /F /PID <PID>
  ```
- **macOS / Linux:**
  ```bash
  lsof -i :8001
  kill -9 <PID>
  ```
- Alternatively, you can change the port for uvicorn with `--port 8002` and update `frontend/.env` to `VITE_API_URL=http://127.0.0.1:8002`.

### 3. PowerShell says `running scripts is disabled on this system`
- **Cause:** Windows default execution policy restricts PowerShell scripts.
- **Fix:** Run this command once in your current PowerShell session:
  ```powershell
  Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope Process
  ```
  Then re-run `.\venv\Scripts\Activate.ps1`.

### 4. How do I reset the database?
Stop the backend and delete `backend/geobreathe.db`. The next start creates it again and downloads 30 days of readings. Older stored history is lost.

### 5. A station shows "No recent data"
Its monitor, or the feed that carries it, is not reporting. The forecast can still run from nearby stations and the weather, with a wider range.

---

## 👥 Support & Contribution

If you experience any issues or have questions regarding problem statement PS 5 evaluation, open an issue on GitHub:
👉 **[princexpoddar/AtmosEdgeAI](https://github.com/princexpoddar/AtmosEdgeAI/issues)**
