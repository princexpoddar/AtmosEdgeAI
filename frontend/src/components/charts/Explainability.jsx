import { useEffect, useState } from "react";
import { getFeatureImportance, getStationExplainability } from "@/services/api";
import Skeleton from "@/components/ui/Skeleton";

function BarList({ items, colorOf }) {
  const max = Math.max(...items.map((i) => Math.abs(i.value)), 0.001);
  return (
    <div className="fi-list">
      {items.map((i) => (
        <div key={i.label} className="fi-row">
          <span className="fi-name">{i.label}</span>
          <div className="fi-bar-track">
            <div
              className="fi-bar-fill"
              style={{ width: `${(Math.abs(i.value) / max) * 100}%`, ...(colorOf && { background: colorOf(i.value) }) }}
            />
          </div>
          <span className="fi-pct">{i.text}</span>
        </div>
      ))}
    </div>
  );
}

export default function Explainability({ stationId }) {
  const [drivers, setDrivers] = useState(null);
  const [importance, setImportance] = useState([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!stationId) return;
    let cancelled = false;
    setLoading(true);
    Promise.all([
      getStationExplainability(stationId).catch(() => null),
      getFeatureImportance().catch(() => []),
    ]).then(([d, fi]) => {
      if (cancelled) return;
      setDrivers(d);
      setImportance(fi);
      setLoading(false);
    });
    return () => { cancelled = true; };
  }, [stationId]);

  if (loading) {
    return (
      <div className="explainability-root">
        {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} height="24px" />)}
      </div>
    );
  }

  const list = drivers?.drivers ?? [];
  return (
    <div className="explainability-root">
      <div>
        <h4 className="explainability-section-title">What moves this station&apos;s next 24 hours (SHAP)</h4>
        {list.length === 0 ? (
          <p className="empty-state">No forecast to explain for this station right now.</p>
        ) : (
          <>
            <BarList
              items={list.map((d) => ({
                label: d.driver, value: d.effect_pct, text: `${d.effect_pct > 0 ? "+" : ""}${d.effect_pct.toFixed(1)}%`,
              }))}
              colorOf={(v) => (v > 0 ? "var(--red)" : "var(--green)")}
            />
            <p style={{ fontSize: 11, color: "var(--text-3)", marginTop: 8 }}>
              Red raises the PM2.5 forecast, green lowers it, relative to the station&apos;s recent average.
            </p>
          </>
        )}
      </div>
      <div style={{ marginTop: 18 }}>
        <h4 className="explainability-section-title">What the model relies on overall</h4>
        {importance.length === 0 ? (
          <p className="empty-state">Model details are unavailable.</p>
        ) : (
          <BarList items={importance.map((i) => ({
            label: i.feature, value: i.importance, text: `${(i.importance * 100).toFixed(1)}%`,
          }))} />
        )}
      </div>
    </div>
  );
}
