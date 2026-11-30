import { useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, Api, Summary } from "../api/client";
import { ErrorNote, Spinner } from "../components/common";
import { Icon } from "../components/icons";
import { useApp } from "../state/AppContext";

// Categorical slots 1 & 2 of the validated palette; "resolved" is always slot 2 across charts.
const SERIES = { open: "var(--series-1)", resolved: "var(--series-2)" };

type Filters = Awaited<ReturnType<typeof Api.filters>>;

export default function Dashboard() {
  const { t, lang, user, tx } = useApp();
  const [opts, setOpts] = useState<Filters | null>(null);
  const [state, setState] = useState("");
  const [district, setDistrict] = useState("");
  const [category, setCategory] = useState("");
  const [days, setDays] = useState("");
  const [mine, setMine] = useState(false);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [series, setSeries] = useState<{ day: string; reported: number; resolved: number }[]>([]);
  const [error, setError] = useState("");
  const [showTable, setShowTable] = useState(false);

  useEffect(() => {
    Api.filters().then(setOpts).catch((e) => setError(e.message));
  }, []);

  const query = useMemo(() => {
    const q = new URLSearchParams();
    if (state) q.set("state", state);
    if (district) q.set("district", district);
    if (category) q.set("category", category);
    if (days) q.set("days", days);
    if (mine) q.set("mine", "true");
    return q.toString();
  }, [state, district, category, days, mine]);

  useEffect(() => {
    setError("");
    Promise.all([Api.summary(query), Api.timeseries(`${query}&window=${days && +days < 60 ? Math.max(+days, 7) : 60}`)])
      .then(([s, ts]) => { setSummary(s); setSeries(ts); })
      .catch((e) => setError(e.message));
  }, [query, days]);

  const download = async () => {
    try {
      const blob = await api<Blob>(`/api/analytics/export.csv?${query}`);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `aasha-issues${state ? "-" + state.replace(/\s/g, "") : ""}.csv`;
      a.click();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const districts = opts?.states.find((s) => s.state === state)?.districts || [];
  const tot = summary?.totals;
  const avgH = tot?.avg_resolution_hours != null ? Number(tot.avg_resolution_hours) : null;
  const catLabel = (c: Summary["by_category"][number]) => c.names?.[lang] || c.name_en;
  const catData = (summary?.by_category || []).map((c) => ({ name: catLabel(c), open: c.open, resolved: c.resolved }));
  const shortDay = (d: string) => new Date(d).toLocaleDateString(lang === "kn" ? "kn-IN" : "en-IN", { day: "numeric", month: "short" });

  return (
    <section className="dashboard viz-root">
      <div className="page-head">
        <h2>{lang === "kn" ? "ಸಾರ್ವಜನಿಕ ದೂರುಗಳ ವರದಿ" : "Public complaints report"}</h2>
        <button className="btn ghost small" onClick={download}><Icon name="download" size={16} /> {t("download")}</button>
      </div>

      <div className="filters">
        <select value={state} onChange={(e) => { setState(e.target.value); setDistrict(""); }} aria-label="State">
          <option value="">{t("allStates")}</option>
          {opts?.states.map((s) => <option key={s.state}>{s.state}</option>)}
        </select>
        <select value={district} onChange={(e) => setDistrict(e.target.value)} disabled={!state} aria-label="District">
          <option value="">{t("allDistricts")}</option>
          {districts.map((d) => <option key={d.district}>{d.district}</option>)}
        </select>
        <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label={t("category")}>
          <option value="">{t("allCategories")}</option>
          {opts?.categories.map((c) => <option key={c.id} value={c.id}>{c.names?.[lang] || c.name_en}</option>)}
        </select>
        <select value={days} onChange={(e) => setDays(e.target.value)} aria-label="Period">
          <option value="">{lang === "kn" ? "ಎಲ್ಲಾ ಸಮಯ" : "All time"}</option>
          <option value="7">7 days</option>
          <option value="30">30 days</option>
          <option value="90">90 days</option>
        </select>
        {user && (
          <label className="toggle">
            <input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} /> {t("reportedByMe")}
          </label>
        )}
      </div>
      <ErrorNote error={error} />

      {!tot ? <Spinner /> : (
        <>
          <div className="tiles">
            <Tile label={lang === "kn" ? "ಸಮಸ್ಯೆಗಳು" : "Issues"} value={tot.issues} sub={`${tot.reports} ${lang === "kn" ? "ವರದಿಗಳು" : "citizen reports"}`} />
            <Tile label={t("open")} value={tot.open} sub={`${tot.open_high_severity} ${lang === "kn" ? "ಹೆಚ್ಚು ತೀವ್ರ" : "high severity"}`} />
            <Tile label={t("resolved")} value={tot.resolved} sub={`${tot.resolution_rate}% ${lang === "kn" ? "ಪರಿಹಾರ ದರ" : "resolution rate"}`} />
            <Tile label={lang === "kn" ? "ಸರಾಸರಿ ಪರಿಹಾರ ಸಮಯ" : "Avg. time to resolve"}
                  value={avgH == null ? "—" : avgH >= 48 ? `${(avgH / 24).toFixed(1)} d` : `${avgH.toFixed(0)} h`}
                  sub={`${tot.reopened} ${lang === "kn" ? "ಮತ್ತೆ ತೆರೆದವು" : "reopened"}`} />
            <Tile label={lang === "kn" ? "ಭಾಗವಹಿಸಿದ ನಾಗರಿಕರು" : "Citizens participating"} value={tot.citizens} />
          </div>

          <div className="chart-card">
            <h3>{lang === "kn" ? "ದಿನದ ವರದಿ ಮತ್ತು ಪರಿಹಾರ" : "Issues reported vs resolved per day"}</h3>
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={series} margin={{ top: 8, right: 8, left: -20, bottom: 0 }} barGap={2} barCategoryGap="20%">
                <CartesianGrid stroke="var(--grid)" vertical={false} />
                <XAxis dataKey="day" tickFormatter={shortDay} tick={{ fill: "var(--text-secondary)", fontSize: 11 }} minTickGap={28} axisLine={false} tickLine={false} />
                <YAxis allowDecimals={false} tick={{ fill: "var(--text-secondary)", fontSize: 11 }} axisLine={false} tickLine={false} />
                <Tooltip labelFormatter={shortDay} cursor={{ fill: "var(--hover)" }}
                         contentStyle={{ background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, color: "var(--text-primary)" }} />
                <Legend wrapperStyle={{ fontSize: 12, color: "var(--text-secondary)" }} />
                <Bar isAnimationActive={false} dataKey="reported" name={tx({ en: "Reported", kn: "ವರದಿಯಾದವು", hi: "दर्ज" })} fill={SERIES.open} radius={[4, 4, 0, 0]} />
                <Bar isAnimationActive={false} dataKey="resolved" name={t("resolved")} fill={SERIES.resolved} radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div className="chart-card">
            <h3>{lang === "kn" ? "ವರ್ಗದ ಪ್ರಕಾರ" : "By category"}</h3>
            <ResponsiveContainer width="100%" height={Math.max(160, catData.length * 34)}>
              <BarChart data={catData} layout="vertical" margin={{ top: 0, right: 16, left: 8, bottom: 0 }} barCategoryGap={6}>
                <CartesianGrid stroke="var(--grid)" horizontal={false} />
                <XAxis type="number" allowDecimals={false} tick={{ fill: "var(--text-secondary)", fontSize: 11 }} axisLine={false} tickLine={false} />
                <YAxis type="category" dataKey="name" width={150} tick={{ fill: "var(--text-primary)", fontSize: 12 }} axisLine={false} tickLine={false} />
                <Tooltip cursor={{ fill: "var(--hover)" }} contentStyle={{ background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, color: "var(--text-primary)" }} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar isAnimationActive={false} dataKey="open" name={t("open")} stackId="s" fill={SERIES.open} stroke="var(--surface-1)" strokeWidth={2} />
                <Bar isAnimationActive={false} dataKey="resolved" name={t("resolved")} stackId="s" fill={SERIES.resolved} stroke="var(--surface-1)" strokeWidth={2} radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
            <button className="link-btn small" onClick={() => setShowTable((s) => !s)}>{showTable ? "Hide table" : "Show as table"}</button>
            {showTable && (
              <table className="table">
                <thead><tr><th>{t("category")}</th><th>{t("open")}</th><th>{t("resolved")}</th><th>{lang === "kn" ? "ವರದಿಗಳು" : "Reports"}</th></tr></thead>
                <tbody>{summary!.by_category.map((c) => <tr key={c.id}><td>{catLabel(c)}</td><td>{c.open}</td><td>{c.resolved}</td><td>{c.reports}</td></tr>)}</tbody>
              </table>
            )}
          </div>

          <div className="chart-card">
            <h3>{lang === "kn" ? "ಹೆಚ್ಚು ತೆರೆದ ಸಮಸ್ಯೆಗಳಿರುವ ಪ್ರದೇಶಗಳು" : "Areas with the most open issues"}</h3>
            <table className="table">
              <thead><tr><th>{lang === "kn" ? "ಪ್ರದೇಶ" : "Area"}</th><th>{t("open")}</th><th>{t("resolved")}</th><th>{lang === "kn" ? "ವರದಿಗಳು" : "Reports"}</th></tr></thead>
              <tbody>
                {summary!.by_region.map((r) => (
                  <tr key={`${r.area}-${r.city}`}>
                    <td>{r.area}<span className="muted small"> · {r.city}, {r.state}</span></td>
                    <td><MiniBar value={r.open} max={Math.max(...summary!.by_region.map((x) => x.open), 1)} /></td>
                    <td>{r.resolved}</td>
                    <td>{r.reports}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <p className="muted small">
            {lang === "kn"
              ? "ಡೇಟಾ ಸಾರ್ವಜನಿಕ: ಪತ್ರಕರ್ತರು ಮತ್ತು ಕಂಟೆಂಟ್ ಕ್ರಿಯೇಟರ್‌ಗಳು CSV ಡೌನ್‌ಲೋಡ್ ಮಾಡಿ ವರದಿ ಮಾಡಬಹುದು. ಫೋನ್/ಹೆಸರು ಎಂದಿಗೂ ಹಂಚಲಾಗುವುದಿಲ್ಲ."
              : "Open data: journalists and creators can download the CSV for any area. Only nicknames are included — never phone numbers or names."}
          </p>
        </>
      )}
    </section>
  );
}

function Tile({ label, value, sub }: { label: string; value: number | string; sub?: string }) {
  return (
    <div className="tile">
      <span className="tile-label">{label}</span>
      <strong className="tile-value">{value}</strong>
      {sub && <span className="tile-sub">{sub}</span>}
    </div>
  );
}

function MiniBar({ value, max }: { value: number; max: number }) {
  return (
    <span className="minibar" title={String(value)}>
      <span style={{ width: `${(value / max) * 100}%` }} />
      <em>{value}</em>
    </span>
  );
}
