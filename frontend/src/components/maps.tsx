import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useCallback, useEffect, useMemo, useState } from "react";
import { CircleMarker, GeoJSON, MapContainer, Marker, Popup, TileLayer, Tooltip, useMap, useMapEvents } from "react-leaflet";
import { Link, useNavigate } from "react-router-dom";
import { Api, Issue, MapCluster, MapView } from "../api/client";
import { useApp } from "../state/AppContext";

const TILE = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';
export const BENGALURU = { lat: 12.9716, lng: 77.5946 };
// Status colours (never used for series): open = serious, resolved = good.
const STATUS_COLOR: Record<string, string> = { open: "#b3352d", resolved: "#2e8540", withdrawn: "#8a857b" };

const pinIcon = L.divIcon({ className: "pin-icon", html: "<span></span>", iconSize: [28, 28], iconAnchor: [14, 28] });

function Recenter({ lat, lng, zoom }: { lat: number; lng: number; zoom?: number }) {
  const map = useMap();
  useEffect(() => {
    map.setView([lat, lng], zoom ?? map.getZoom());
  }, [lat, lng, zoom, map]);
  return null;
}

function ClickToMove({ onMove }: { onMove: (p: { lat: number; lng: number }) => void }) {
  useMapEvents({ click: (e) => onMove({ lat: +e.latlng.lat.toFixed(6), lng: +e.latlng.lng.toFixed(6) }) });
  return null;
}

export function LocationPicker({ value, onChange, height = 200 }: {
  value: { lat: number; lng: number } | null;
  onChange: (p: { lat: number; lng: number }) => void;
  height?: number;
}) {
  const center = value || BENGALURU;
  const handlers = useMemo(
    () => ({
      dragend(e: L.LeafletEvent) {
        const ll = (e.target as L.Marker).getLatLng();
        onChange({ lat: +ll.lat.toFixed(6), lng: +ll.lng.toFixed(6) });
      },
    }),
    [onChange],
  );
  return (
    <div className="map-wrap" style={{ height }}>
      <MapContainer center={[center.lat, center.lng]} zoom={value ? 17 : 12} scrollWheelZoom={false} style={{ height: "100%" }}>
        <TileLayer url={TILE} attribution={ATTR} />
        <ClickToMove onMove={onChange} />
        {value && <Marker position={[value.lat, value.lng]} draggable icon={pinIcon} eventHandlers={handlers} />}
        {value && <Recenter lat={value.lat} lng={value.lng} />}
      </MapContainer>
    </div>
  );
}

/** Ward outlines for the visible map area, refetched as the map moves; darker fill = more open complaints. */
function WardLayer() {
  const nav = useNavigate();
  const map = useMap();
  const { t, lang } = useApp();
  const [data, setData] = useState<GeoJSON.FeatureCollection | null>(null);
  const [credit, setCredit] = useState("");
  useEffect(() => {
    Api.boundarySources()
      .then((ds) => setCredit("Wards: " + ds.map((d) => `${d.attribution} (${d.licence})`).join("; ")))
      .catch(() => {});
  }, []);
  const load = useCallback(() => {
    const b = map.getBounds();
    Api.wardsInView({ south: b.getSouth(), west: b.getWest(), north: b.getNorth(), east: b.getEast() }, map.getZoom())
      .then(setData)
      .catch(() => setData(null));
  }, [map]);
  useEffect(load, [load]);
  useMapEvents({ moveend: load });
  if (!Array.isArray(data?.features) || !data.features.length) return null;
  return (
    <GeoJSON
      key={data.features.map((f) => f.id).join(",") + credit}
      attribution={credit}
      data={data}
      style={(f) => {
        const open = (f?.properties?.open_issues as number) || 0;
        return { color: "#233d6b", weight: 1, opacity: 0.55, fillColor: "#b3352d", fillOpacity: Math.min(open * 0.06, 0.3) };
      }}
      onEachFeature={(f, layer) => {
        const p = f.properties as { number: string; name: string; names?: Record<string, string>; body: string; open_issues: number };
        layer.on("click", () => nav(`/regions/W-${f.id}`));
        layer.bindTooltip(
          `<strong>${t("ward")} ${p.number} · ${p.names?.[lang] || p.name}</strong><br>${p.body}<br>${p.open_issues} ${t("openInWard")}`,
          { sticky: true },
        );
      }}
    />
  );
}

/** Reports the visible area after every pan/zoom (and once on mount), for viewport-driven data. */
function ViewportWatcher({ onView }: { onView: (v: MapView) => void }) {
  const map = useMap();
  const report = useCallback(() => {
    const b = map.getBounds();
    onView({ south: b.getSouth(), west: b.getWest(), north: b.getNorth(), east: b.getEast(), zoom: map.getZoom() });
  }, [map, onView]);
  useEffect(report, [report]);
  useMapEvents({ moveend: report });
  return null;
}

/** A grid cell's complaint count when zoomed out; tapping it zooms in on that spot. */
function ClusterMarker({ c }: { c: MapCluster }) {
  const map = useMap();
  const { t } = useApp();
  return (
    <CircleMarker
      center={[c.lat, c.lng]}
      radius={Math.min(12 + Math.log2(c.issues) * 4, 34)}
      pathOptions={{ color: "#ffffff", weight: 2, fillColor: c.open ? STATUS_COLOR.open : STATUS_COLOR.resolved, fillOpacity: 0.8 }}
      eventHandlers={{ click: () => map.setView([c.lat, c.lng], Math.min(map.getZoom() + 2, 18)) }}
    >
      <Tooltip direction="center" permanent className="cluster-count">{c.issues}</Tooltip>
      <Popup>{t("issuesCount", { count: c.issues })} · {c.open} {t("open")}</Popup>
    </CircleMarker>
  );
}

export function IssuesMap({ issues, clusters = [], onView, height = 420, center, zoom = 11, wards = false }: {
  issues: Issue[];
  clusters?: MapCluster[];
  onView?: (v: MapView) => void;
  height?: number | string;
  center?: { lat: number; lng: number } | null;
  zoom?: number;
  wards?: boolean;
}) {
  const { t, issueTitle } = useApp();
  const c = center || BENGALURU;
  return (
    <div className="map-wrap" style={{ height }}>
      <MapContainer center={[c.lat, c.lng]} zoom={zoom} style={{ height: "100%" }}>
        <TileLayer url={TILE} attribution={ATTR} />
        {center && <Recenter lat={center.lat} lng={center.lng} zoom={zoom} />}
        {wards && <WardLayer />}
        {onView && <ViewportWatcher onView={onView} />}
        {clusters.map((c) => <ClusterMarker key={`${c.lat},${c.lng}`} c={c} />)}
        {issues.map((i) => (
          <CircleMarker
            key={i.id}
            center={[i.lat, i.lng]}
            radius={Math.min(8 + i.reporters_count * 2, 20)}
            pathOptions={{ color: "#ffffff", weight: 2, fillColor: STATUS_COLOR[i.status], fillOpacity: 0.85 }}
          >
            <Popup>
              <strong>{issueTitle(i)}</strong>
              <br />
              {t(i.status)} · {i.reporters_count} {i.reporters_count === 1 ? t("reporter") : t("reporters")}
              <br />
              <Link to={`/issues/${i.id}`}>{t("complaintNo")} {Number(i.code.split("-").pop())}</Link>
            </Popup>
          </CircleMarker>
        ))}
      </MapContainer>
    </div>
  );
}
