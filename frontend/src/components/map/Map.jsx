import { useEffect, useRef, useState } from "react";
import { MapContainer, useMap } from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Search } from "lucide-react";
import { formatValue, getAqiColor, getAqiInk } from "@/constants/aqi";
import Skeleton from "@/components/ui/Skeleton";

// Fix default leaflet icon paths broken by bundlers
delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png",
  iconUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png",
  shadowUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png",
});

// Each layer: the number on the pill and its colour.
const LAYERS = {
  aqi: { text: (s) => formatValue(s.aqi), color: (s) => getAqiColor(s.aqi), ink: (s) => getAqiInk(s.aqi) },
  weather: {
    text: (s) => (s.temp == null ? "–" : `${Math.round(s.temp)}°`),
    color: ({ temp: t }) => (t == null ? "#64748b" : t < 10 ? "#3b82f6" : t < 20 ? "#06b6d4" : t < 30 ? "#10b981" : t < 38 ? "#f59e0b" : "#ef4444"),
  },
  wind: {
    text: (s) => formatValue(s.wind_speed),
    // Light wind is the unhealthy case: it lets pollution build up.
    color: ({ wind_speed: w }) => (w == null ? "#64748b" : w < 8 ? "#ef4444" : w < 15 ? "#f59e0b" : "#10b981"),
  },
};

function buildIcon(station, isSelected, layer) {
  const { text, color, ink } = LAYERS[layer] ?? LAYERS.aqi;
  const c = color(station);
  const fg = ink ? ink(station) : "#fff";
  return L.divIcon({
    className: "custom-map-marker-container",
    html: `
      <div class="custom-marker-pulsing${isSelected ? " active" : ""}" style="background-color:${c}"></div>
      <div class="custom-marker-pill${isSelected ? " selected" : ""}" style="background-color:${c};border-color:${c};color:${fg}">
        <span>${text(station)}</span>
      </div>
    `,
    iconSize: [34, 34],
    iconAnchor: [17, 17],
  });
}

function buildTooltip(st) {
  const el = document.createElement("div");
  el.className = "leaflet-tooltip-card";
  const name = document.createElement("strong");
  name.textContent = st.name;
  const lines = [
    `AQI: ${formatValue(st.aqi)} (${st.category})`,
    `Temp: ${formatValue(st.temp, 1)}°C | Humidity: ${formatValue(st.humidity)}% | Wind: ${formatValue(st.wind_speed)} km/h`,
  ];
  el.append(name, ...lines.flatMap((t) => [document.createElement("br"), t]));
  return el;
}

// Inner component that has access to the map instance
function MarkerLayer({ stations, selectedStationId, onSelectStation, activeLayer }) {
  const map = useMap();
  const markersRef = useRef({});
  const hasPannedRef = useRef(false);
  const prevStationIdsRef = useRef(new Set());

  useEffect(() => {
    const currentIds = new Set(stations.map((s) => s.id));

    // Remove markers for stations no longer in the list
    prevStationIdsRef.current.forEach((id) => {
      if (!currentIds.has(id) && markersRef.current[id]) {
        markersRef.current[id].remove();
        delete markersRef.current[id];
      }
    });
    prevStationIdsRef.current = currentIds;

    stations.forEach((st) => {
      const isSelected = st.id === selectedStationId;
      const icon = buildIcon(st, isSelected, activeLayer);

      if (markersRef.current[st.id]) {
        markersRef.current[st.id].setIcon(icon);
        markersRef.current[st.id].setTooltipContent(buildTooltip(st));
      } else {
        const marker = L.marker([st.latitude, st.longitude], { icon })
          .addTo(map)
          .on("click", () => onSelectStation(st.id));
        marker.bindTooltip(buildTooltip(st), { direction: "top", offset: [0, -10] });
        markersRef.current[st.id] = marker;
      }
    });
  }, [stations, selectedStationId, activeLayer, map, onSelectStation]);

  // Leaflet measures its box once; tell it when the layout changes.
  useEffect(() => {
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => map.invalidateSize());
    observer.observe(map.getContainer());
    return () => observer.disconnect();
  }, [map]);

  // Pan to selected station
  useEffect(() => {
    if (selectedStationId && markersRef.current[selectedStationId]) {
      const latlng = markersRef.current[selectedStationId].getLatLng();
      map.setView(latlng, Math.max(map.getZoom(), 8), { animate: hasPannedRef.current, duration: 1.2 });
      hasPannedRef.current = true;
    }
  }, [selectedStationId, map]);

  return null;
}

function TileTheme({ theme }) {
  const map = useMap();
  useEffect(() => {
    const isDark = theme === "dark";
    const cartoKey = import.meta.env.VITE_CARTO_API_KEY;

    map.eachLayer((layer) => {
      if (layer instanceof L.TileLayer) map.removeLayer(layer);
    });

    if (cartoKey) {
      const url = isDark
        ? `https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png?api_key=${cartoKey}`
        : `https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png?api_key=${cartoKey}`;
      L.tileLayer(url, {
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>',
        subdomains: "abcd",
        maxZoom: 19,
      }).addTo(map);
    } else if (isDark) {
      // High-performance dark canvas basemap with reference labels (no API key required)
      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        {
          attribution: "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ",
          maxNativeZoom: 16,
          maxZoom: 19,
        }
      ).addTo(map);

      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
        {
          attribution: "",
          maxNativeZoom: 16,
          maxZoom: 19,
        }
      ).addTo(map);
    } else {
      L.tileLayer(
        "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
        {
          attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
          maxZoom: 19,
        }
      ).addTo(map);
    }
  }, [theme, map]);
  return null;
}

export default function Map({ stations, selectedStationId, onSelectStation, theme = "dark", activeLayer = "aqi" }) {
  const [searchQuery, setSearchQuery] = useState("");

  if (!stations) {
    return <Skeleton className="map-skeleton" />;
  }

  const handleSearch = (e) => {
    e.preventDefault();
    if (!searchQuery.trim()) return;
    const matched = stations.find(
      (s) =>
        s.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
        s.city.toLowerCase().includes(searchQuery.toLowerCase())
    );
    if (matched) {
      onSelectStation(matched.id);
      setSearchQuery("");
    }
  };

  return (
    <div className="map-root">
      <form onSubmit={handleSearch} className="map-search-form">
        <div className="map-search-wrap">
          <span className="map-search-icon">
            <Search size={13} />
          </span>
          <input
            type="text"
            placeholder="Search stations or cities…"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="map-search-input"
          />
        </div>
        <button type="submit" className="btn btn-primary map-search-btn">Go</button>
      </form>

      <MapContainer
        center={[21.0, 78.9]}
        zoom={5}
        zoomControl={false}
        className="map-container"
        style={{ width: "100%", height: "100%", background: "var(--bg-3)" }}
      >
        <TileTheme theme={theme} />
        <MarkerLayer
          stations={stations}
          selectedStationId={selectedStationId}
          onSelectStation={onSelectStation}
          activeLayer={activeLayer}
        />
      </MapContainer>
    </div>
  );
}
