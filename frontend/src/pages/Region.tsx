import { FormEvent, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Api, RegionChild, RegionPage, RegionRef } from "../api/client";
import { ErrorNote, Spinner } from "../components/common";
import { Icon } from "../components/icons";
import { MiniBar, Tile } from "../components/stats";
import { useApp } from "../state/AppContext";

const SERIES = { open: "var(--series-1)", resolved: "var(--series-2)" };
const TOOLTIP = { background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, color: "var(--text-primary)" };
const LEVEL: Record<string, string> = {
  country: "Country", state: "State", district: "District", authority: "City authority", city: "City / town", ward: "Ward",
};
const CHILDREN: [keyof RegionPage["children"], string][] = [
  ["states", "States and union territories"], ["districts", "Districts"], ["cities", "Cities and towns"], ["wards", "Wards"],
];

/** Public accountability page for a place: India, a state, district, city / town or ward. */
export default function Region() {
  const { code = "IN" } = useParams();
  const { t, lang } = useApp();
  const [page, setPage] = useState<RegionPage | null>(null);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setPage(null);
    setError("");
    Api.region(code, lang).then(setPage).catch((e) => setError(e.message));
  }, [code, lang]);

  useEffect(() => {
    if (page) document.title = `${page.name}: public complaints · Aasha`;
    return () => { document.title = "Aasha"; };
  }, [page]);

  const share = async () => {
    const url = window.location.href;
    const text = page ? `${page.name}: ${page.totals.open} complaints pending on Aasha` : "Aasha";
    try {
      if (navigator.share) await navigator.share({ title: text, text, url });
      else {
        await navigator.clipboard.writeText(url);
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
      }
    } catch { /* share sheet dismissed */ }
  };

  if (error) return <section className="stack"><ErrorNote error={error} /><Link to="/regions">All of India</Link></section>;
  if (!page) return <Spinner />;
  const tot = page.totals;
  const month = (m: string) => new Date(`${m}-01`).toLocaleDateString(lang === "kn" ? "kn-IN" : "en-IN", { month: "short" });

  return (
    <section className="dashboard viz-root region">
      {code === "IN" && <RegionSearch />}
      {page.breadcrumbs.length > 0 && (
        <nav className="crumbs small" aria-label="Breadcrumb">
          {page.breadcrumbs.map((c, i) => (
            <span key={c.code}>{i > 0 && " › "}<Link to={`/regions/${c.code}`}>{c.name}</Link></span>
          ))}
        </nav>
      )}
      <div className="page-head">
        <div>
          <p className="eyebrow">{LEVEL[page.level]}</p>
          <h2 style={{ margin: 0 }}>{page.name}</h2>
          {page.office && (
            <p className="muted small">
              Complaints here go to {page.office.name}
              {page.office.helpline && <> · helpline {page.office.helpline}</>}
              {page.office.website && <> · <a href={page.office.website} target="_blank" rel="noreferrer">website</a></>}
            </p>
          )}
        </div>
        <button className="btn ghost small" onClick={share}><Icon name="share" size={16} /> {copied ? "Link copied" : "Share"}</button>
      </div>

      <div className="tiles">
        <Tile label={t("open")} value={tot.open} sub={`${tot.open_over_30_days} pending over 30 days`} />
        <Tile label={t("resolved")} value={tot.resolved}
              sub={tot.resolution_rate == null ? "no complaints yet" : `${tot.resolution_rate}% of ${tot.issues} complaints`} />
        <Tile label="Median time to fix" value={days(tot.median_days_to_resolve)}
              sub={`${tot.reopened} reopened after a false fix`} />
        <Tile label="High severity pending" value={tot.open_high_severity} sub={`${tot.reports} citizen reports`} />
      </div>

      {page.oldest_open.length > 0 && (
        <div className="chart-card">
          <h3>Longest pending</h3>
          <ul className="pending-list">
            {page.oldest_open.map((i) => (
              <li key={i.id}>
                <div>
                  <Link to={`/issues/${i.id}`}><strong>{i.title}</strong></Link>
                  <div className="muted small">{i.code}{i.address ? ` · ${i.address}` : ""} · {i.reporters_count} {i.reporters_count === 1 ? t("reporter") : t("reporters")}</div>
                </div>
                <span className={`days ${i.days_open > 30 ? "late" : ""}`}>{i.days_open} {i.days_open === 1 ? "day" : "days"}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {tot.issues > 0 && (
        <div className="chart-card">
          <h3>Reported vs fixed, last 12 months</h3>
          <ResponsiveContainer width="100%" height={200}>
            <BarChart data={page.months} margin={{ top: 8, right: 8, left: -20, bottom: 0 }} barGap={2} barCategoryGap="20%">
              <CartesianGrid stroke="var(--grid)" vertical={false} />
              <XAxis dataKey="month" tickFormatter={month} tick={{ fill: "var(--text-secondary)", fontSize: 11 }} axisLine={false} tickLine={false} />
              <YAxis allowDecimals={false} tick={{ fill: "var(--text-secondary)", fontSize: 11 }} axisLine={false} tickLine={false} />
              <Tooltip labelFormatter={(m) => month(String(m))} cursor={{ fill: "var(--hover)" }} contentStyle={TOOLTIP} />
              <Legend wrapperStyle={{ fontSize: 12, color: "var(--text-secondary)" }} />
              <Bar isAnimationActive={false} dataKey="reported" name="Reported" fill={SERIES.open} radius={[4, 4, 0, 0]} />
              <Bar isAnimationActive={false} dataKey="resolved" name={t("resolved")} fill={SERIES.resolved} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}

      {page.by_category.length > 0 && (
        <div className="chart-card">
          <h3>By category</h3>
          <ResponsiveContainer width="100%" height={Math.max(140, page.by_category.length * 34)}>
            <BarChart data={page.by_category} layout="vertical" margin={{ top: 0, right: 16, left: 8, bottom: 0 }} barCategoryGap={6}>
              <CartesianGrid stroke="var(--grid)" horizontal={false} />
              <XAxis type="number" allowDecimals={false} tick={{ fill: "var(--text-secondary)", fontSize: 11 }} axisLine={false} tickLine={false} />
              <YAxis type="category" dataKey="name" width={150} tick={{ fill: "var(--text-primary)", fontSize: 12 }} axisLine={false} tickLine={false} />
              <Tooltip cursor={{ fill: "var(--hover)" }} contentStyle={TOOLTIP} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Bar isAnimationActive={false} dataKey="open" name={t("open")} stackId="s" fill={SERIES.open} stroke="var(--surface-1)" strokeWidth={2} />
              <Bar isAnimationActive={false} dataKey="resolved" name={t("resolved")} stackId="s" fill={SERIES.resolved} stroke="var(--surface-1)" strokeWidth={2} radius={[0, 4, 4, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}

      {CHILDREN.map(([key, title]) => {
        const rows = page.children[key];
        return rows && rows.length > 0 ? <ChildTable key={key} title={title} rows={rows} /> : null;
      })}

      {tot.issues === 0 && <p className="muted">No complaints here yet. <Link to="/">Report one</Link>.</p>}
      <p className="muted small">
        Public data: anyone can share this page. Counts include every complaint filed here; a complaint is fixed only
        when the citizens who reported it confirm it. Names and phone numbers are never shown.
      </p>
    </section>
  );
}

function days(d: number | null) {
  if (d == null) return "–";
  return d < 1 ? "< 1 d" : `${d} d`;
}

function ChildTable({ title, rows }: { title: string; rows: RegionChild[] }) {
  const { t } = useApp();
  const max = Math.max(...rows.map((r) => r.open), 1);
  return (
    <div className="chart-card">
      <h3>{title}</h3>
      <table className="table">
        <thead><tr><th>Place</th><th>{t("open")}</th><th>{t("resolved")}</th><th>Median fix</th><th>Oldest pending</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.code}>
              <td><Link to={`/regions/${r.code}`}>{r.name}</Link></td>
              <td><MiniBar value={r.open} max={max} /></td>
              <td>{r.resolved}</td>
              <td>{days(r.median_days_to_resolve)}</td>
              <td>{r.oldest_open_days == null ? "–" : `${r.oldest_open_days} d`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RegionSearch() {
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const [found, setFound] = useState<(RegionRef & { state: string; issues?: number })[]>([]);
  useEffect(() => {
    if (q.trim().length < 2) { setFound([]); return; }
    const id = setTimeout(() => Api.regionSearch(q).then(setFound).catch(() => setFound([])), 250);
    return () => clearTimeout(id);
  }, [q]);
  const submit = (e: FormEvent) => { e.preventDefault(); if (found[0]) nav(`/regions/${found[0].code}`); };
  return (
    <form className="region-search" onSubmit={submit} role="search">
      <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find your state, district, city or town"
             aria-label="Find a place" />
      {found.length > 0 && (
        <ul className="region-results">
          {found.map((f) => (
            <li key={f.code}>
              <Link to={`/regions/${f.code}`}>{f.name}</Link>
              <span className="muted small"> · {LEVEL[f.level]}{f.state && f.level !== "state" ? `, ${f.state}` : ""}
                {f.issues ? ` · ${f.issues} complaints` : ""}</span>
            </li>
          ))}
        </ul>
      )}
    </form>
  );
}
