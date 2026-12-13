import { useCallback, useEffect, useRef, useState } from "react";
import { Api, Issue, MapData, MapView } from "../api/client";
import { ErrorNote, IssueCard, useGeolocation } from "../components/common";
import { IssuesMap } from "../components/maps";
import { useApp } from "../state/AppContext";

export default function Explore() {
  const { t, lang, categories } = useApp();
  const geo = useGeolocation();
  const [status, setStatus] = useState<"all" | "open" | "resolved">("open");
  const [category, setCategory] = useState("");
  const [top, setTop] = useState<Issue[]>([]);
  const [view, setView] = useState<MapView | null>(null);
  const [mapData, setMapData] = useState<MapData | null>(null);
  const [error, setError] = useState("");
  const [showWards, setShowWards] = useState(true);
  const inflight = useRef<AbortController | null>(null);

  // The map asks only for what is on screen: complaints when zoomed in, per-area counts when zoomed out.
  useEffect(() => {
    if (!view) return;
    inflight.current?.abort();
    const ctrl = new AbortController();
    inflight.current = ctrl;
    Api.issuesMap(view, { status, category }, ctrl.signal)
      .then((d) => { setMapData(d); setError(""); })
      .catch((e) => !ctrl.signal.aborted && setError(e.message));
    return () => ctrl.abort();
  }, [view, status, category]);

  useEffect(() => {
    Api.issues({ status, category, limit: 20, sort: "reporters" })
      .then((p) => setTop(p.items))
      .catch((e) => setError(e.message));
  }, [status, category]);

  const onView = useCallback((v: MapView) => setView(v), []);
  const pins = mapData?.kind === "issues" ? mapData.items : [];
  const clusters = mapData?.kind === "clusters" ? mapData.items : [];

  return (
    <section>
      <div className="page-head">
        <h2>{t("navMap")}</h2>
        <span className="muted small">{mapData ? t("issuesCount", { count: mapData.in_view }) : ""}</span>
      </div>
      <div className="filters">
        <div className="seg small">
          {(["open", "resolved", "all"] as const).map((s) => (
            <button key={s} className={status === s ? "on" : ""} onClick={() => setStatus(s)}>{s === "all" ? t("allStatus") : t(s)}</button>
          ))}
        </div>
        <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label={t("category")}>
          <option value="">{t("allCategories")}</option>
          {categories.map((c) => <option key={c.id} value={c.id}>{c.names?.[lang] || c.name_en}</option>)}
        </select>
      </div>
      <ErrorNote error={error} />
      <div className="map-legend small">
        <span><i className="dot open" /> {t("open")}</span>
        <span><i className="dot resolved" /> {t("resolved")}</span>
        <span className="muted">{t("biggerCircle")}</span>
        <label className="toggle">
          <input type="checkbox" checked={showWards} onChange={(e) => setShowWards(e.target.checked)} /> {t("wards")}
        </label>
      </div>
      <IssuesMap issues={pins} clusters={clusters} onView={onView} center={geo.pos} zoom={geo.pos ? 14 : 12}
        height="52vh" wards={showWards} />
      <h3 className="eyebrow">{t("mostReported")}</h3>
      <div className="list">
        {top.map((i) => <IssueCard key={i.id} issue={i} />)}
      </div>
    </section>
  );
}
