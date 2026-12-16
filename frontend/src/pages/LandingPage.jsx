import { useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { Globe, Flame, PieChart, CheckCircle2 } from "lucide-react";
import { formatValue, getAqiColor, getAqiLabel } from "@/constants/aqi";
import { useStations } from "@/hooks/useStations";
import Navbar from "@/components/layout/Navbar";

const FEATURES = [
  {
    Icon: Globe,
    title: "Station and neighbour history",
    desc: "Each forecast uses the station's own hourly readings, its usual level for the month and nearby stations.",
  },
  {
    Icon: Flame,
    title: "Weather forecast and fires",
    desc: "Wind, rain, humidity and mixing height are forecast for the same hours. NASA FIRMS fires upwind are included.",
  },
  {
    Icon: PieChart,
    title: "Explained forecasts",
    desc: "SHAP values show what raised or lowered each station's forecast, next to its likely range.",
  },
];

const CHECKLIST = [
  "Tested on a period the model never saw in training",
  "Compared with simply repeating the last 24 hours",
  "Tested with the weather forecasts available at the time",
  "Old and missing readings are labelled, never filled in",
];

export default function LandingPage() {
  const navigate = useNavigate();
  const { stations, monitoring } = useStations();

  const { reporting, avgAqi } = useMemo(() => {
    const known = stations.filter((st) => st.aqi != null);
    const avg = known.length ? known.reduce((sum, st) => sum + st.aqi, 0) / known.length : null;
    return { reporting: known.length, avgAqi: avg };
  }, [stations]);
  const test = monitoring?.test?.pm25_24h;

  const avgColor = getAqiColor(avgAqi);
  const avgLabel = getAqiLabel(avgAqi);

  return (
    <div className="app-root">
      <Navbar />
      <div className="landing-root">
        {/* Hero */}
        <section className="landing-hero">
          <div className="landing-hero-content">
            <span className="landing-eyebrow">Air quality forecasts for India</span>
            <h1 className="landing-headline">
              Know the air 72 hours ahead
            </h1>
            <p className="landing-subtext">
              AtmosEdgeAI forecasts PM2.5, NO₂ and the resulting Indian CPCB AQI for the next three days
              at {stations.length || "selected"} monitoring stations, each with its likely range.
            </p>
            <div className="landing-cta-row">
              <button className="btn btn-primary landing-cta-btn" onClick={() => navigate("/dashboard")}>
                Open the dashboard
              </button>
              <button className="btn btn-secondary landing-cta-btn" onClick={() => navigate("/predictor")}>
                Forecast a station
              </button>
            </div>
          </div>

          <div className="landing-hero-card">
            <div className="aqi-hero-card">
              <div className="aqi-hero-card-header">
                <span className="aqi-hero-card-label">Average AQI, all stations</span>
                <span className="aqi-live-badge">Last 24 hours</span>
              </div>
              <div className="aqi-big-value">
                <span className="aqi-big-number" style={{ color: avgColor }}>{formatValue(avgAqi)}</span>
                <span className="aqi-big-unit">AQI</span>
                <span className="aqi-big-category" style={{ color: avgColor }}>{avgLabel}</span>
              </div>
              <div className="aqi-hero-card-stats">
                <div>Stations reporting: <strong style={{ color: "var(--text-1)" }}>{stations.length ? `${reporting} of ${stations.length}` : "–"}</strong></div>
                <div>With a forecast: <strong style={{ color: "var(--text-1)" }}>{monitoring?.stations_with_forecast ?? "–"}</strong></div>
              </div>
            </div>
          </div>
        </section>

        {/* Feature cards */}
        <section className="landing-features-section">
          <h3 className="landing-features-title">What each forecast uses</h3>
          <div className="landing-feature-grid">
            {FEATURES.map(({ Icon, title, desc }) => (
              <div key={title} className="feature-card">
                <div className="feature-icon-wrap">
                  <Icon size={16} />
                </div>
                <h4 className="feature-title">{title}</h4>
                <p className="feature-desc">{desc}</p>
              </div>
            ))}
          </div>
        </section>

        {/* Benchmarks */}
        <section className="landing-benchmarks">
          <div className="landing-benchmarks-left">
            <h3 className="landing-benchmarks-title">How accurate it is</h3>
            <p className="landing-benchmarks-desc">
              {test
                ? `Mean error of the next-24-hour PM2.5 forecast on unseen data (${monitoring.test_period}), against repeating the last 24-hour mean. The AQI category was right ${Math.round(test.category_accuracy * 100)}% of the time.`
                : "Accuracy figures are unavailable right now."}
            </p>
            <div className="landing-metric-grid">
              <div>
                <span className="landing-metric-label">Our error (µg/m³)</span>
                <strong className="landing-metric-val-green">{formatValue(test?.mae, 1)}</strong>
              </div>
              <div>
                <span className="landing-metric-label">Repeating yesterday</span>
                <strong className="landing-metric-val-blue">{formatValue(test?.persistence_mae, 1)}</strong>
              </div>
            </div>
          </div>
          <div className="landing-checklist">
            {CHECKLIST.map((item) => (
              <div key={item} className="landing-check-row">
                <CheckCircle2 size={14} color="var(--text-3)" />
                <span>{item}</span>
              </div>
            ))}
          </div>
        </section>

        {/* Footer */}
        <footer className="landing-footer">
          <span>&copy; {new Date().getFullYear()} AtmosEdgeAI. Data: CPCB via OpenAQ and data.gov.in, Open-Meteo, NASA FIRMS.</span>
        </footer>
      </div>
    </div>
  );
}
