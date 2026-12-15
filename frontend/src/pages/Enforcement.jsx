import { useState, useEffect } from "react";
import { useEnforcement } from "@/hooks/useEnforcement";
import { getComparativeAnalytics, getEnforcementDashboard } from "@/services/api";
import Spinner from "@/components/ui/Spinner";
import Navbar from "@/components/layout/Navbar";
import { formatValue } from "@/constants/aqi";

const signed = (v, unit) => (v == null ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(1)}${unit}`);

export default function Enforcement() {
  const { data: globalData, loading, error, refetch } = useEnforcement();
  const [selectedStationId, setSelectedStationId] = useState("");
  const [stationData, setStationData] = useState(null);
  const [filterLoading, setFilterLoading] = useState(false);
  const [comparativeData, setComparativeData] = useState(null);
  const [activeTab, setActiveTab] = useState("dossier"); // "dossier" | "comparative"
  const [selectedNode, setSelectedNode] = useState(0);

  // Fetch comparative analytics on mount
  useEffect(() => {
    getComparativeAnalytics()
      .then(setComparativeData)
      .catch((err) => console.error("Comparative analytics error:", err));
  }, []);

  // Fetch station-specific enforcement if selected
  useEffect(() => {
    if (!selectedStationId) {
      setStationData(null);
      return;
    }
    setFilterLoading(true);
    getEnforcementDashboard(selectedStationId)
      .then((res) => {
        setStationData(res);
        setFilterLoading(false);
      })
      .catch((err) => {
        console.error("Filter enforcement error:", err);
        setFilterLoading(false);
      });
  }, [selectedStationId]);

  /* ── Loading state ─────────────────────────────────────────────────── */
  if (loading) {
    return (
      <div className="app-root">
        <Navbar />
        <div className="enforcement-page">
          <div className="enforcement-loading-shell">
            <Spinner size="lg" />
            <span className="enforcement-loading-text">
              Loading station priorities…
            </span>
          </div>
        </div>
      </div>
    );
  }

  /* ── Error state ───────────────────────────────────────────────────── */
  if (error) {
    return (
      <div className="app-root">
        <Navbar />
        <div className="enforcement-page">
          <div className="enforcement-error-card">
            <h3 className="enforcement-error-title">Unable to load Municipal Command Center</h3>
            <p className="enforcement-error-msg">{error}</p>
            {refetch && (
              <button className="btn btn-secondary" onClick={refetch} style={{ marginTop: 12 }}>
                Try again
              </button>
            )}
          </div>
        </div>
      </div>
    );
  }

  const activeData = stationData || globalData;
  if (!activeData) return null;

  const {
    metadata = {},
    executive_summary: es = {},
    priority_rankings = [],
    hotspots = { deteriorating: [], highest_priority: [], improving: [], stable: [] },
    resource_allocation = [],
    inspection_recommendations = [],
  } = activeData;

  const isCritical = (es.critical_count ?? 0) > 0;
  const noData = es.total_evaluated > 0 && es.unknown_count === es.total_evaluated;
  const profile = priority_rankings.find((s) => s.station_id === selectedStationId) || priority_rankings[0];
  const timeline = profile
    ? [
        { label: "Now", aqi: profile.current_aqi, note: "Measured 24-hour AQI." },
        ...(profile.forecast || []).map((f) => ({
          label: `${f.horizon}h`,
          aqi: f.aqi,
          note: `Forecast ${f.category}, likely AQI ${f.aqi_lower}–${f.aqi_upper}.`,
        })),
      ]
    : [];
  const node = timeline[selectedNode] ?? timeline[0];

  return (
    <div className="app-root">
      <Navbar />
      <div className="enforcement-page">

        {/* Top Command Bar & Station Filter */}
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 16, flexWrap: "wrap", gap: 12 }}>
          <div>
            <h2 style={{ fontSize: 20, fontWeight: 700, margin: 0, color: "var(--text-1)" }}>
              Municipal Enforcement Command Center
            </h2>
            <p style={{ fontSize: 13, color: "var(--text-2)", margin: "2px 0 0 0" }}>
              Station priorities from the 72-hour AQI forecast, suggested checks and city comparison
            </p>
          </div>

          {/* Controls: Station Filter & View Switcher */}
          <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
            <select
              value={selectedStationId}
              onChange={(e) => setSelectedStationId(e.target.value)}
              style={{
                background: "var(--bg-3)",
                border: "1px solid var(--border)",
                color: "var(--text-1)",
                padding: "8px 14px",
                borderRadius: "var(--radius-md)",
                fontSize: 13,
                outline: "none",
                cursor: "pointer",
                fontWeight: 500
              }}
            >
              <option value="">All stations</option>
              {globalData?.priority_rankings?.map((st) => (
                <option key={st.station_id} value={st.station_id}>
                  {st.station_name} ({st.city}), {st.priority}
                </option>
              ))}
            </select>

            <div style={{ display: "flex", background: "var(--bg-3)", border: "1px solid var(--border)", padding: 3, borderRadius: "var(--radius-md)" }}>
              <button
                onClick={() => setActiveTab("dossier")}
                className={`btn btn-xs ${activeTab === "dossier" ? "btn-primary" : "btn-ghost"}`}
                style={{ fontSize: 12, padding: "6px 12px", borderRadius: "var(--radius-sm)" }}
              >
                Stations
              </button>
              <button
                onClick={() => setActiveTab("comparative")}
                className={`btn btn-xs ${activeTab === "comparative" ? "btn-primary" : "btn-ghost"}`}
                style={{ fontSize: 12, padding: "6px 12px", borderRadius: "var(--radius-sm)" }}
              >
                City comparison
              </button>
            </div>
          </div>
        </div>

        {filterLoading && (
          <div style={{ padding: 12, background: "var(--accent-dim)", border: "1px solid var(--border)", borderRadius: "var(--radius-md)", color: "var(--accent)", fontSize: 13, marginBottom: 16 }}>
            Loading the selected station…
          </div>
        )}

        {/* Tab 1: Station Directives & Command Dossiers */}
        {activeTab === "dossier" && (
          <>
            {/* Executive Summary Banner */}
            <div className={`enforcement-summary-banner ${isCritical ? "critical" : "normal"}`}>
              <div className="enforcement-summary-row">
                <h3 className={`enforcement-headline ${isCritical ? "critical" : "normal"}`}>
                  {es.headline ?? "Municipal Command Center"}
                </h3>
                <span className={`enforcement-status-badge ${isCritical ? "critical" : "normal"}`}>
                  {isCritical ? "ACTION REQUIRED" : noData ? "NO DATA" : es.high_count > 0 ? "WATCH" : "NORMAL OPERATIONS"}
                </span>
              </div>
              <p className="enforcement-summary-text">
                {es.total_evaluated ?? 0} stations checked: {es.critical_count ?? 0} critical, {es.high_count ?? 0} high priority{es.unknown_count > 0 ? `, ${es.unknown_count} without a forecast` : ""}.
                <br />
                <strong>Suggested first step:</strong> {es.direct_orders ?? "None."}
              </p>
              {metadata.note && (
                <p style={{ fontSize: 11, color: "var(--text-3)", margin: "8px 0 0 0" }}>{metadata.note}</p>
              )}
            </div>

            {profile && (
              <div className="card" style={{ padding: "16px", marginBottom: "16px" }}>
                <h3 style={{ fontSize: 17, fontWeight: 700, margin: "0 0 4px 0", color: "var(--text-1)" }}>
                  {profile.station_name} ({profile.city})
                </h3>
                <div style={{ display: "flex", gap: 8, marginTop: 8, flexWrap: "wrap" }}>
                  <span className="badge badge-outline" style={{ borderColor: "var(--purple)", color: "var(--purple)" }}>
                    {profile.spcb_authority}
                  </span>
                  <span className="badge badge-outline" style={{ borderColor: "var(--yellow)", color: "var(--yellow)" }}>
                    Priority: {profile.priority} ({formatValue(profile.score)} / 100)
                  </span>
                </div>
                <p style={{ fontSize: 13, color: "var(--text-2)", margin: "10px 0 0 0" }}>{profile.reasoning}</p>
                <p style={{ fontSize: 12, color: "var(--text-2)", margin: "8px 0 0 0" }}>
                  <strong>Likely source (to confirm on site):</strong> {profile.likely_source}.{" "}
                  {(profile.source_evidence || []).join(" ")}
                </p>
              </div>
            )}

            <div className="enforcement-body-grid">
              {/* Left Column */}
              <div className="enforcement-left-col">
                {/* Priority Wards Queue */}
                <div className="card" style={{ padding: "16px" }}>
                  <h4 className="card-title">Stations by priority</h4>
                  {priority_rankings.length === 0 ? (
                    <p style={{ color: "var(--text-2)", fontSize: 13 }}>No stations to show.</p>
                  ) : (
                    <div className="priority-ward-list">
                      {priority_rankings.map((st) => {
                        const pClass =
                          st.priority === "Critical" ? "critical" :
                          st.priority === "High" ? "high" : "medium";
                        const isSel = selectedStationId === st.station_id;
                        return (
                          <div
                            key={st.station_id}
                            className="priority-ward-row"
                            onClick={() => setSelectedStationId(st.station_id)}
                            style={{
                              cursor: "pointer",
                              borderLeft: isSel ? "3px solid var(--accent)" : "1px solid var(--border)",
                              background: isSel ? "var(--bg-4)" : "var(--bg-3)",
                              borderColor: isSel ? "var(--accent)" : "var(--border)",
                              padding: "10px 12px",
                              borderRadius: 6,
                              transition: "all 0.15s ease"
                            }}
                          >
                            <div>
                              <span className="priority-ward-name">{st.station_name}</span>
                              <span className="priority-ward-delta">
                                {st.city} | PM2.5 vs previous day: {signed(st.trend_delta, " µg/m³")}
                              </span>
                            </div>
                            <div style={{ textAlign: "right" }}>
                              <span className={`priority-badge ${pClass}`}>{st.priority}</span>
                              <span className="priority-score">Score: {formatValue(st.score)}</span>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>

                {/* Movers */}
                <div className="card" style={{ padding: "16px" }}>
                  <h4 className="card-title">Change since the previous day</h4>
                  <div className="hotspot-list">
                    <div className="hotspot-row">
                      <span>Worsening most</span>
                      <strong>{hotspots.deteriorating?.[0]?.station_name ?? "None"}</strong>
                    </div>
                    <div className="hotspot-row">
                      <span>Highest priority</span>
                      <strong>{hotspots.highest_priority?.[0]?.station_name ?? "None"}</strong>
                    </div>
                    <div className="hotspot-row">
                      <span>Improving most</span>
                      <strong>{hotspots.improving?.[0]?.station_name ?? "None"}</strong>
                    </div>
                    <div className="hotspot-row">
                      <span>Steadiest</span>
                      <strong>{hotspots.stable?.[0]?.station_name ?? "None"}</strong>
                    </div>
                  </div>
                </div>

                {/* Forecast timeline */}
                <div className="card" style={{ padding: "16px" }}>
                  <h4 className="timeline-section-title" style={{ margin: "0 0 12px 0" }}>AQI outlook: {profile?.station_name}</h4>
                  <div className="timeline-bar">
                    {timeline.map((t, i) => (
                      <button
                        key={t.label}
                        type="button"
                        className={`timeline-node${node === t ? " active" : ""}`}
                        style={{ font: "inherit" }}
                        onClick={() => setSelectedNode(i)}
                      >
                        <div className="timeline-node-label">{t.label}</div>
                        <div className="timeline-node-value">{formatValue(t.aqi)} AQI</div>
                      </button>
                    ))}
                  </div>
                  {node && <div className="timeline-insight" style={{ marginTop: 12 }}><strong>{node.label}:</strong> {node.note}</div>}
                </div>
              </div>

              {/* Right Column */}
              <div className="enforcement-right-col">
                {/* Inspection Queue */}
                <div className="card" style={{ padding: "16px" }}>
                  <h4 className="card-title">Suggested inspections</h4>
                  {inspection_recommendations.length === 0 ? (
                    <p style={{ color: "var(--text-2)", fontSize: 13 }}>No inspections suggested.</p>
                  ) : (
                    <div className="inspection-list">
                      {inspection_recommendations.map((insp, i) => (
                        <div key={i} className="inspection-row" style={{ flexDirection: "column", alignItems: "stretch", gap: 6 }}>
                          <div style={{ display: "flex", justifyContent: "space-between", width: "100%" }}>
                            <span className="inspection-type">{insp.inspection_type}</span>
                            <span className="urgency-badge">{insp.urgency}</span>
                          </div>
                          <p style={{ fontSize: 12, color: "var(--text-2)", margin: 0, lineHeight: 1.4 }}>
                            {insp.reason}
                          </p>
                          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, color: "var(--text-3)", marginTop: 2 }}>
                            <span>{insp.target_station}</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Resource Allocations */}
                <div className="card" style={{ padding: "16px" }}>
                  <h4 className="card-title">Suggested teams</h4>
                  {resource_allocation.length === 0 ? (
                    <p style={{ color: "var(--text-2)", fontSize: 13 }}>No teams suggested.</p>
                  ) : (
                    <div className="resource-grid">
                      {resource_allocation.map((res, i) => (
                        <div key={i} className="resource-card">
                          <strong className="resource-name">
                            {res.quantity}x {res.resource}
                          </strong>
                          <span className="resource-target" style={{ fontSize: 11 }}>
                            Target: {res.target_station}
                          </span>
                          {res.reason && (
                            <p style={{ fontSize: 11, color: "var(--text-3)", marginTop: 4, lineHeight: 1.3 }}>
                              {res.reason}
                            </p>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          </>
        )}

        {/* Tab 2: City comparison */}
        {activeTab === "comparative" && !comparativeData && (
          <p style={{ color: "var(--text-2)", fontSize: 13 }}>The city comparison is unavailable right now.</p>
        )}
        {activeTab === "comparative" && comparativeData && (
          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 16 }}>
              {[
                ["Cleanest city", comparativeData.best_performing_city, "Lowest", "var(--green)"],
                ["Most polluted city", comparativeData.highest_risk_city, "Highest", "var(--red)"],
              ].map(([title, city, word, color]) => (
                <div key={title} className="card" style={{ padding: 16, borderLeft: `3px solid ${color}` }}>
                  <span style={{ fontSize: 12, color, fontWeight: 700 }}>{title}</span>
                  <h3 style={{ fontSize: 22, fontWeight: 700, color: "var(--text-1)", margin: "4px 0" }}>{city ?? "–"}</h3>
                  <p style={{ fontSize: 12, color: "var(--text-2)", margin: 0 }}>
                    {word} mean PM2.5 over the last {comparativeData.window_days} days among the cities monitored here.
                  </p>
                </div>
              ))}
            </div>

            <div className="card" style={{ padding: 16 }}>
              <h4 className="card-title" style={{ marginBottom: 12 }}>City air quality</h4>
              <div style={{ overflowX: "auto" }}>
                <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13, color: "var(--text-2)" }}>
                  <thead>
                    <tr style={{ borderBottom: "1px solid var(--border)", textAlign: "left" }}>
                      {["City", "Stations", "AQI now", "AQI next 24 h", `PM2.5, ${comparativeData.window_days}-day mean (µg/m³)`,
                        `Days within ${comparativeData.daily_standard} µg/m³`, "PM2.5 vs 2018–19"].map((h) => (
                        <th key={h} style={{ padding: 10 }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {comparativeData.city_rankings?.map((c) => (
                      <tr key={c.city} style={{ borderBottom: "1px solid var(--border-soft)" }}>
                        <td style={{ padding: 10, fontWeight: 600, color: "var(--text-1)" }}>{c.city} ({c.state})</td>
                        <td style={{ padding: 10 }}>{c.station_count}</td>
                        <td style={{ padding: 10 }}>{formatValue(c.avg_aqi)}</td>
                        <td style={{ padding: 10 }}>{formatValue(c.forecast_aqi_24h)}</td>
                        <td style={{ padding: 10 }}>{formatValue(c.avg_pm25_30d, 1)}</td>
                        <td style={{ padding: 10 }}>{c.days_within_standard_pct == null ? "–" : `${c.days_within_standard_pct}%`}</td>
                        <td style={{ padding: 10, color: c.change_vs_2018_19_pct == null ? undefined : c.change_vs_2018_19_pct < 0 ? "var(--green)" : "var(--red)" }}>
                          {signed(c.change_vs_2018_19_pct, "%")}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p style={{ fontSize: 11, color: "var(--text-3)", margin: "10px 0 0 0" }}>
                The change compares the last 12 months with the same months of 2018–19. It is not adjusted for weather and does not show a cause.
                A dash means there is not enough data.
              </p>
            </div>
          </div>
        )}

      </div>
    </div>
  );
}
