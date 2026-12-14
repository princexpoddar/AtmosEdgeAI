import { useState, useEffect } from "react";
import {
  getStationHistory,
  getStationForecast,
} from "@/services/api";

export function useStationDetail(stationId) {
  const [history,      setHistory]      = useState([]);
  const [forecasts,    setForecasts]    = useState([]);
  const [alerts,       setAlerts]       = useState([]);
  const [loading,      setLoading]      = useState(false);
  const [error,        setError]        = useState(null);

  useEffect(() => {
    if (!stationId) return;

    let cancelled = false;
    setLoading(true);
    setError(null);

    Promise.all([
      getStationHistory(stationId, 3),
      getStationForecast(stationId),
    ])
      .then(([hist, fc]) => {
        if (cancelled) return;
        setHistory(hist);
        setForecasts(fc);

        // Derive alerts from forecast
        const newAlerts = [];
        if (fc.length === 0) {
          newAlerts.push({
            title: "No forecast",
            desc: "A forecast cannot be made for this station right now.",
            type: "warning",
          });
        } else {
          const peak = fc.reduce((m, x) => (x.predicted_aqi > m.predicted_aqi ? x : m));
          const day = `${peak.horizon - 24}–${peak.horizon} h from now`;
          if (peak.predicted_aqi > 200) {
            newAlerts.push({
              title: `${peak.category} air expected`,
              desc: `AQI may reach ${peak.predicted_aqi} (${day}). Limit time outdoors.`,
              type: "danger",
            });
          } else if (peak.predicted_aqi > 100) {
            newAlerts.push({
              title: "Moderate air expected",
              desc: `AQI may reach ${peak.predicted_aqi} (${day}). Sensitive people should take care.`,
              type: "warning",
            });
          } else {
            newAlerts.push({
              title: "Clean air expected",
              desc: `AQI stays at or below ${peak.predicted_aqi} for the next 72 hours.`,
              type: "success",
            });
          }
        }
        setAlerts(newAlerts);
      })
      .catch((err) => {
        if (cancelled) return;
        console.error("[useStationDetail] fetch failed:", err);
        setError("Failed to load station details.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => { cancelled = true; };
  }, [stationId]);

  return { history, forecasts, alerts, loading, error };
}
