import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { submitPrediction } from "@/services/api";
import { formatValue, getAqiColor, getAqiLabel, getAqiSlug } from "@/constants/aqi";
import Navbar from "@/components/layout/Navbar";
import Spinner from "@/components/ui/Spinner";
import { useStations } from "@/hooks/useStations";

const HEALTH_TIPS = {
  good:         "Air quality is excellent. Great day for outdoor activities.",
  satisfactory: "Air quality is acceptable. Sensitive individuals should limit prolonged exertion.",
  moderate:     "Sensitive groups may experience health effects. Limit outdoor exertion.",
  poor:         "Health effects may be felt. Avoid prolonged outdoor exertion.",
  "very-poor":  "High risk of health effects. Stay indoors and keep windows closed.",
  severe:       "Stay indoors. Wear an N95 mask if you must go out.",
};

const POLLUTANT_LIMITS = {
  pm25: { safe: 60,   label: "PM2.5", unit: "µg/m³", who: 15 },
  no2:  { safe: 80,   label: "NO₂",   unit: "µg/m³", who: 25 },
};

function GaugeRing({ aqi, size = 160 }) {
  const color    = getAqiColor(aqi);
  const maxAqi   = 500;
  const pct      = Math.min(aqi / maxAqi, 1);
  const r        = (size / 2) - 14;
  const circ     = 2 * Math.PI * r;
  const stroke   = circ * pct * 0.75; // 270° arc
  const offset   = circ * 0.125;      // start at 225°

  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="gauge-svg">
      {/* Track */}
      <circle
        cx={size / 2} cy={size / 2} r={r}
        fill="none" stroke="var(--bg-4)" strokeWidth="12"
        strokeDasharray={`${circ * 0.75} ${circ}`}
        strokeDashoffset={-offset}
        strokeLinecap="round"
        transform={`rotate(135 ${size / 2} ${size / 2})`}
      />
      {/* Value arc */}
      <circle
        cx={size / 2} cy={size / 2} r={r}
        fill="none" stroke={color} strokeWidth="12"
        strokeDasharray={`${stroke} ${circ}`}
        strokeDashoffset={-offset}
        strokeLinecap="round"
        transform={`rotate(135 ${size / 2} ${size / 2})`}
        style={{ transition: "stroke-dasharray 0.8s cubic-bezier(.4,0,.2,1), stroke 0.4s" }}
      />
      {/* Center text */}
      <text x={size / 2} y={size / 2 - 8} textAnchor="middle" fill={color}
        fontSize="28" fontWeight="700" fontFamily="inherit">
        {Math.round(aqi)}
      </text>
      <text x={size / 2} y={size / 2 + 14} textAnchor="middle" fill="var(--text-3)"
        fontSize="10" fontWeight="600" letterSpacing="0.1em" fontFamily="inherit">
        AQI
      </text>
    </svg>
  );
}

function PollutantBar({ value, meta }) {
  const pct  = Math.min((value / (meta.safe * 2)) * 100, 100);
  const safe = Math.min((meta.safe / (meta.safe * 2)) * 100, 100);
  const who  = Math.min((meta.who  / (meta.safe * 2)) * 100, 100);
  const over = value > meta.safe;
  return (
    <div className="pred-pollutant-row">
      <div className="pred-poll-header">
        <span className="pred-poll-label">{meta.label}</span>
        <span className="pred-poll-value" style={{ color: over ? "var(--red)" : "var(--green)" }}>
          {value.toFixed(1)} <span className="pred-poll-unit">{meta.unit}</span>
        </span>
      </div>
      <div className="pred-poll-track">
        <div className="pred-poll-fill" style={{
          width: `${pct}%`,
          background: over
            ? "linear-gradient(90deg,var(--orange),var(--red))"
            : "linear-gradient(90deg,var(--green),var(--accent))",
          transition: "width 0.7s cubic-bezier(.4,0,.2,1)",
        }} />
        {/* WHO safe limit marker */}
        <div className="pred-poll-marker" style={{ left: `${who}%` }} title={`WHO limit: ${meta.who} ${meta.unit}`} />
        {/* CPCB safe limit marker */}
        <div className="pred-poll-marker pred-poll-marker-cpcb" style={{ left: `${safe}%` }} title={`CPCB limit: ${meta.safe} ${meta.unit}`} />
      </div>
      <div className="pred-poll-legend">
        <span>0</span>
        <span className="pred-poll-who-label">WHO {meta.who}</span>
        <span className="pred-poll-cpcb-label">CPCB {meta.safe}</span>
        <span>{meta.safe * 2}+</span>
      </div>
    </div>
  );
}

export default function Predictor({ stations: propStations }) {
  const { stations: hookStations, loading: stLoading, monitoring } = useStations();
  const stations  = propStations || hookStations || [];
  const navigate  = useNavigate();

  const [stationId, setStationId] = useState("");
  const [horizon,   setHorizon]   = useState(24);
  const [loading,   setLoading]   = useState(false);
  const [result,    setResult]    = useState(null);
  const [error,     setError]     = useState(null);

  const selectedId  = stationId || (stations[0]?.id ?? "");
  const selectedSt  = stations.find((s) => s.id === selectedId) || stations[0];

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const data = await submitPrediction(selectedId, horizon);
      setResult(data);
    } catch (err) {
      setError(err.message || "Failed to generate prediction");
    } finally {
      setLoading(false);
    }
  };

  const slug    = result ? getAqiSlug(result.aqi) : null;
  const color   = result ? getAqiColor(result.aqi) : "var(--accent)";
  const test    = monitoring?.test?.pm25_24h;
  const tip     = result ? HEALTH_TIPS[slug] : null;

  return (
    <div className="app-root">
      <Navbar />

      <div className="pred-page">

        {/* ── Header ──────────────────────────────────────────────────── */}
        <div className="pred-header">
          <div>
            <div className="pred-header-eyebrow">Station forecast</div>
            <h1 className="pred-header-title">Forecast a station</h1>
            <p className="pred-header-sub">
              Average PM2.5, NO₂ and AQI for one 24-hour window, from the same model as the dashboard.
            </p>
          </div>
          {/* Live station current reading pill */}
          {selectedSt && (
            <div className="pred-live-pill">
              <span className="pred-live-dot" />
              <div>
                <div className="pred-live-station">{selectedSt.name?.split(",")[0]}</div>
                <div className="pred-live-reading">
                  Current AQI: <strong style={{ color: getAqiColor(selectedSt.aqi) }}>
                    {formatValue(selectedSt.aqi)}
                  </strong>
                  {" · "}PM2.5: <strong>{formatValue(selectedSt.pm25)} µg/m³</strong>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* ── Main grid ───────────────────────────────────────────────── */}
        <div className="pred-grid">

          {/* Left: config + result ───────────────────────────────────── */}
          <div className="pred-left">

            {/* Config card */}
            <div className="pred-config-card">
              <div className="pred-config-header">
                <div>
                  <h3 className="pred-config-title">Choose a forecast</h3>
                  <p className="pred-config-sub">Select a station and a time window</p>
                </div>
              </div>

              {error && (
                <div className="pred-error-banner">
                  {error}
                </div>
              )}

              {stLoading ? (
                <div className="pred-stations-loading">
                  <Spinner size="sm" />
                  <span>Loading stations…</span>
                </div>
              ) : stations.length === 0 ? (
                <div className="pred-empty-state">
                  <p>No monitoring stations found.</p>
                  <button className="btn btn-secondary btn-sm" onClick={() => navigate("/dashboard")}>
                    Go to Dashboard
                  </button>
                </div>
              ) : (
                <form onSubmit={handleSubmit} className="pred-form">
                  <div className="pred-field">
                    <label className="pred-label">Monitoring Station</label>
                    <div className="pred-select-wrap">
                      <select
                        className="pred-select"
                        value={selectedId}
                        onChange={(e) => { setStationId(e.target.value); setResult(null); }}
                      >
                        {stations.map((st) => (
                          <option key={st.id} value={st.id}>
                            {st.name} ({st.city})
                          </option>
                        ))}
                      </select>
                      <span className="pred-select-arrow">▾</span>
                    </div>
                  </div>

                  <div className="pred-field">
                    <label className="pred-label">Forecast Horizon</label>
                    <div className="pred-horizon-group">
                      {[24, 48, 72].map((h) => (
                        <button
                          key={h}
                          type="button"
                          className={`pred-horizon-btn${horizon === h ? " active" : ""}`}
                          onClick={() => { setHorizon(h); setResult(null); }}
                        >
                          {h}h
                          <span className="pred-horizon-sub">
                            {h === 24 ? "next 24 hours" : `hours ${h - 24}–${h}`}
                          </span>
                        </button>
                      ))}
                    </div>
                  </div>

                  <button
                    className={`pred-submit${loading ? " loading" : ""}`}
                    type="submit"
                    disabled={loading}
                  >
                    {loading ? (
                      <>
                        <Spinner size="sm" />
                        <span>Forecasting…</span>
                      </>
                    ) : (
                      <>
                        <span>Show forecast</span>
                      </>
                    )}
                  </button>
                </form>
              )}
            </div>

            {/* Result card */}
            {result && (
              <div className="pred-result-card" style={{ "--result-color": color }}>
                <div className="pred-result-header">
                  <div>
                    <div className="pred-result-eyebrow">FORECAST · HOURS {horizon - 24}–{horizon}</div>
                    <div className="pred-result-station">{selectedSt?.name}</div>
                  </div>
                  <div className="pred-category-badge" style={{ background: color + "22", color, border: `1px solid ${color}44` }}>
                    {result.category}
                  </div>
                </div>

                {/* Gauge + pollutants */}
                <div className="pred-result-body">
                  <div className="pred-gauge-col">
                    <GaugeRing aqi={result.aqi} size={160} />
                    <div className="pred-gauge-label">Likely {result.aqi_lower}–{result.aqi_upper}</div>
                  </div>
                  <div className="pred-pollutants-col">
                    <PollutantBar value={result.pm25_24h} meta={POLLUTANT_LIMITS.pm25} />
                    <PollutantBar value={result.no2_24h}  meta={POLLUTANT_LIMITS.no2} />
                  </div>
                </div>

                {/* Health advisory */}
                <div className="pred-advisory" style={{ borderColor: color + "44", background: color + "0d" }}>
                  <p>{tip} There is a {Math.round(result.confidence * 100)}% chance that the air falls in this category.</p>
                </div>
              </div>
            )}
          </div>

          {/* Right: info panels ──────────────────────────────────────── */}
          <div className="pred-right">

            {/* Model info */}
            <div className="pred-info-card">
              <h4 className="pred-info-title">Model</h4>
              <div className="pred-info-rows">
                {[
                  { k: "Algorithm", v: monitoring?.model_type ?? "–" },
                  { k: "Training examples", v: monitoring?.train_rows?.toLocaleString() ?? "–" },
                  { k: "Tested error, PM2.5 24 h", v: test ? `${formatValue(test.mae, 1)} µg/m³` : "–" },
                  { k: "Repeating the last day", v: test ? `${formatValue(test.persistence_mae, 1)} µg/m³` : "–" },
                  { k: "Test period", v: monitoring?.test_period ?? "–" },
                ].map(({ k, v }) => (
                  <div key={k} className="pred-info-row">
                    <span className="pred-info-key">{k}</span>
                    <span className="pred-info-val">{v}</span>
                  </div>
                ))}
              </div>
            </div>

            {/* AQI scale legend */}
            <div className="pred-info-card">
              <h4 className="pred-info-title">CPCB AQI Scale Reference</h4>
              <div className="pred-aqi-scale">
                {[
                  { range: "0–50",   label: "Good",         color: "#10b981", bg: "rgba(16,185,129,0.1)" },
                  { range: "51–100", label: "Satisfactory", color: "#3b82f6", bg: "rgba(59,130,246,0.1)" },
                  { range: "101–200",label: "Moderate",     color: "#f59e0b", bg: "rgba(245,158,11,0.1)" },
                  { range: "201–300",label: "Poor",         color: "#ef4444", bg: "rgba(239,68,68,0.1)" },
                  { range: "301–400",label: "Very Poor",    color: "#8b5cf6", bg: "rgba(139,92,246,0.1)" },
                  { range: "401+",   label: "Severe",       color: "#7c2d12", bg: "rgba(124,45,18,0.15)" },
                ].map(({ range, label, color, bg }) => (
                  <div
                    key={range}
                    className={`pred-scale-row${slug === label.toLowerCase().replace(" ","-") ? " active" : ""}`}
                    style={{ "--sc": color, background: slug && getAqiLabel(result?.aqi) === label ? bg : "transparent" }}
                  >
                    <div className="pred-scale-dot" style={{ background: color }} />
                    <span className="pred-scale-label">{label}</span>
                    <span className="pred-scale-range">{range}</span>
                  </div>
                ))}
              </div>
            </div>

            {/* Data source pills */}
            <div className="pred-info-card">
              <h4 className="pred-info-title">Data sources</h4>
              <div className="pred-pipeline">
                {[
                  { label: "OpenAQ", sub: "Hourly PM2.5 and NO₂ from CPCB monitors" },
                  { label: "CPCB bulletin (data.gov.in)", sub: "Used when hourly readings are missing" },
                  { label: "Open-Meteo", sub: "Weather forecast" },
                  { label: "NASA FIRMS", sub: "Active fires" },
                ].map(({ label, sub }) => (
                  <div key={label} className="pred-pipeline-item">
                    <div>
                      <div className="pred-pipeline-label">{label}</div>
                      <div className="pred-pipeline-sub">{sub}</div>
                    </div>
                  </div>
                ))}
              </div>
            </div>

          </div>
        </div>
      </div>
    </div>
  );
}
