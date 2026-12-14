/**
 * AQI Constants — single source of truth for AQI thresholds, slugs, labels, and colors.
 * All components and hooks that derive AQI category, color, or label must import from here.
 */

export const AQI_THRESHOLDS = [
  { max: 50,       slug: "good",         label: "Good",         color: "#10b981" },
  { max: 100,      slug: "satisfactory", label: "Satisfactory", color: "#3b82f6" },
  { max: 200,      slug: "moderate",     label: "Moderate",     color: "#f59e0b" },
  { max: 300,      slug: "poor",         label: "Poor",         color: "#ef4444" },
  { max: 400,      slug: "very-poor",    label: "Very Poor",    color: "#8b5cf6" },
  { max: Infinity, slug: "severe",       label: "Severe",       color: "#7c2d12" },
];

const NO_DATA = { slug: "unavailable", label: "No data", color: "#64748b" };

function band(aqi) {
  if (typeof aqi !== "number" || !Number.isFinite(aqi)) return NO_DATA;
  return AQI_THRESHOLDS.find((t) => Math.round(aqi) <= t.max);
}

/** CPCB category slug, or "unavailable" when the value is missing. */
export const getAqiSlug = (aqi) => band(aqi).slug;

/** Hex colour of the category. */
export const getAqiColor = (aqi) => band(aqi).color;

/** Human-readable category. */
export const getAqiLabel = (aqi) => band(aqi).label;

/** Number with fixed decimals, or a dash when the value is missing. Never shows a missing value as 0. */
export function formatValue(value, decimals = 0) {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(decimals) : "–";
}

// CPCB concentration limits (µg/m³) of the same six categories, per pollutant.
const CONCENTRATION_LIMITS = {
  pm25: [30, 60, 90, 120, 250],
  no2: [40, 80, 180, 280, 400],
};

/** Heat-map class for a concentration of "pm25" or "no2". */
export function getHeatClass(value, pollutant) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "heat-empty";
  const i = CONCENTRATION_LIMITS[pollutant].findIndex((limit) => value <= limit);
  return `heat-${AQI_THRESHOLDS[i === -1 ? 5 : i].slug}`;
}
