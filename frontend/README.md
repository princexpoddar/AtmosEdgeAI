# AtmosEdgeAI frontend

React 19 and Vite app for the dashboard, forecast page, municipal command center and citizen advisory.

```powershell
npm install
npm run dev
```

The app opens at http://localhost:5173 and expects the backend at http://127.0.0.1:8001. To use another address, set `VITE_API_URL` in `frontend/.env`; see `.env.example`.

| Command | What it does |
|---|---|
| `npm run dev` | Start the development server |
| `npm run build` | Build into `dist/` |
| `npm test` | Run the vitest tests |
| `npm run lint` | Run oxlint |

Setup of the whole project is in [docs/GETTING_STARTED.md](../docs/GETTING_STARTED.md).
