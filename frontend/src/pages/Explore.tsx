import { useEffect, useState } from "react";
import { Api, Issue } from "../api/client";
import { ErrorNote, IssueCard, useGeolocation } from "../components/common";
import { IssuesMap } from "../components/maps";
import { useApp } from "../state/AppContext";

export default function Explore() {
  const { t, lang, categories } = useApp();
  const geo = useGeolocation();
  const [status, setStatus] = useState<"all" | "open" | "resolved">("open");
  const [category, setCategory] = useState("");
  const [items, setItems] = useState<Issue[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState("");
  const [showWards, setShowWards] = useState(true);

  useEffect(() => {
    Api.issues({ status, category, limit: 500, sort: "reporters" })
      .then((p) => { setItems(p.items); setTotal(p.total); })
      .catch((e) => setError(e.message));
  }, [status, category]);

  return (
    <section>
      <div className="page-head">
        <h2>{t("navMap")}</h2>
        <span className="muted small">{total} {lang === "kn" ? "ಸಮಸ್ಯೆಗಳು" : "issues"}</span>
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
        <span className="muted">{lang === "kn" ? "ದೊಡ್ಡ ವೃತ್ತ = ಹೆಚ್ಚು ವರದಿಗಳು" : "Bigger circle = more reporters"}</span>
        <label className="toggle">
          <input type="checkbox" checked={showWards} onChange={(e) => setShowWards(e.target.checked)} /> {t("wards")}
        </label>
      </div>
      <IssuesMap issues={items} center={geo.pos} zoom={geo.pos ? 14 : 12} height="52vh" wards={showWards} />
      <h3 className="eyebrow">{lang === "kn" ? "ಹೆಚ್ಚು ವರದಿಯಾದವು" : "Most reported"}</h3>
      <div className="list">
        {items.slice(0, 20).map((i) => <IssueCard key={i.id} issue={i} />)}
      </div>
    </section>
  );
}
