import { useState, useMemo } from "react";
import { formatValue, getHeatClass } from "@/constants/aqi";
import Skeleton from "@/components/ui/Skeleton";

const HOURS = Array.from({ length: 24 }, (_, i) => i);
const LABELS = { pm25: "PM2.5", no2: "NO₂" };
const W = 500, H = 150, P = 10;

const isNum = (v) => typeof v === "number" && Number.isFinite(v);

/** Line segments with real gaps: a missing hour breaks the line instead of dropping to zero. */
function buildPath(points) {
  let path = "", open = false;
  for (const p of points) {
    if (p.y === null) { open = false; continue; }
    path += `${open ? "L" : "M"} ${p.x.toFixed(1)} ${p.y.toFixed(1)} `;
    open = true;
  }
  return path;
}

export default function Analytics({ history, loading }) {
  const [metric, setMetric] = useState("pm25");

  const days = useMemo(() => {
    const byDay = new Map();
    (history || []).forEach((r) => {
      const d = new Date(r.timestamp);
      const key = d.toLocaleDateString([], { weekday: "short", day: "numeric" });
      if (!byDay.has(key)) byDay.set(key, {});
      byDay.get(key)[d.getHours()] = r[metric];
    });
    return [...byDay];
  }, [history, metric]);

  if (loading) {
    return (
      <div className="analytics-root">
        <Skeleton height="26px" width="200px" />
        <Skeleton height="150px" />
        <Skeleton height="120px" />
      </div>
    );
  }

  const values = (history || []).map((r) => r[metric]).filter(isNum);
  if (values.length === 0) {
    return <p className="empty-state">No recent {LABELS[metric]} readings for this station.</p>;
  }

  const max = Math.max(...values, 1);
  const points = history.map((r, i) => ({
    x: P + (i / Math.max(history.length - 1, 1)) * (W - 2 * P),
    y: isNum(r[metric]) ? H - P - (r[metric] / max) * (H - 2 * P - 10) : null,
    value: r[metric],
    label: new Date(r.timestamp).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
  }));
  const step = Math.max(1, Math.floor(points.length / 8));

  return (
    <div className="analytics-root">
      <div className="analytics-tab-row">
        {Object.keys(LABELS).map((m) => (
          <button
            key={m}
            onClick={() => setMetric(m)}
            className={`analytics-tab-btn${metric === m ? " active" : " inactive"}`}
          >
            {LABELS[m]} trend
          </button>
        ))}
      </div>

      <div className="analytics-chart-box">
        <h4 className="analytics-chart-title">Hourly {LABELS[metric]}, last 72 hours of readings (µg/m³)</h4>
        <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height: "auto", overflow: "visible" }}
          role="img" aria-label={`Hourly ${LABELS[metric]} from ${formatValue(Math.min(...values))} to ${formatValue(max)} µg/m³`}>
          {[10, 75, 140].map((y) => (
            <line key={y} x1="10" y1={y} x2="490" y2={y} stroke="var(--border-soft)" strokeDasharray="3" />
          ))}
          <path d={buildPath(points)} fill="none" style={{ stroke: "var(--accent)" }} strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
          {points.map((p, i) => i % step === 0 && (
            <g key={i}>
              {p.y !== null && (
                <>
                  <circle cx={p.x} cy={p.y} r="3.5" style={{ fill: "var(--bg-2)", stroke: "var(--accent)" }} strokeWidth="2" />
                  <text x={p.x} y={p.y - 8} textAnchor="middle" fill="var(--text-2)" fontSize="7.5" fontWeight="bold">
                    {formatValue(p.value)}
                  </text>
                </>
              )}
              <text x={p.x} y="148" textAnchor="middle" fill="var(--text-3)" fontSize="7">{p.label}</text>
            </g>
          ))}
        </svg>
      </div>

      <div className="analytics-heatmap-section">
        <h4 className="analytics-heatmap-title">{LABELS[metric]} by day and hour (CPCB concentration bands)</h4>
        <div className="heatmap-grid">
          <div className="heatmap-hour-header">
            {HOURS.filter((h) => h % 3 === 0).map((h) => (
              <span key={h} className="heatmap-hour-label">{h}h</span>
            ))}
          </div>
          {days.map(([day, hours]) => (
            <div key={day} className="heatmap-day-row">
              <span className="heatmap-day-label">{day}</span>
              <div className="heatmap-cells-row">
                {HOURS.map((h) => (
                  <div
                    key={h}
                    className={`heatmap-cell ${getHeatClass(hours[h], metric)}`}
                    title={`${day}, ${h}:00: ${isNum(hours[h]) ? `${hours[h].toFixed(1)} µg/m³` : "no reading"}`}
                  />
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
