import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useMemo } from "react";
import { CircleMarker, MapContainer, Marker, Popup, TileLayer, useMap, useMapEvents } from "react-leaflet";
import { Link } from "react-router-dom";
import { Issue } from "../api/client";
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

export function IssuesMap({ issues, height = 420, center, zoom = 11 }: {
  issues: Issue[];
  height?: number | string;
  center?: { lat: number; lng: number } | null;
  zoom?: number;
}) {
  const { t, issueTitle } = useApp();
  const c = center || BENGALURU;
  return (
    <div className="map-wrap" style={{ height }}>
      <MapContainer center={[c.lat, c.lng]} zoom={zoom} style={{ height: "100%" }}>
        <TileLayer url={TILE} attribution={ATTR} />
        {center && <Recenter lat={center.lat} lng={center.lng} zoom={zoom} />}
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
