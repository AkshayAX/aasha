import { FormEvent, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Api, Page, RegionChild, RegionChildKind, RegionPage, RegionRef } from "../api/client";
import { ErrorNote, Spinner } from "../components/common";
import { Icon } from "../components/icons";
import { ScorecardButton } from "../components/Scorecard";
import { MiniBar, Tile } from "../components/stats";
import { Key } from "../i18n";
import { useApp } from "../state/AppContext";

const SERIES = { open: "var(--series-1)", resolved: "var(--series-2)" };
const TOOLTIP = { background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, color: "var(--text-primary)" };
const LEVEL: Record<string, Key> = {
  country: "lvlCountry", state: "lvlState", district: "lvlDistrict", authority: "lvlAuthority", city: "lvlCity", ward: "lvlWard",
};
const CHILDREN: [RegionChildKind, Key][] = [
  ["states", "childrenStates"], ["districts", "childrenDistricts"], ["cities", "childrenCities"], ["wards", "childrenWards"],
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
    if (page) document.title = t("regionDocTitle", { place: page.name });
    return () => { document.title = "Aasha"; };
  }, [page, t]);

  const share = async () => {
    const url = window.location.href;
    const text = page ? t("regionShareText", { place: page.name, count: page.totals.open }) : "Aasha";
    try {
      if (navigator.share) await navigator.share({ title: text, text, url });
      else {
        await navigator.clipboard.writeText(url);
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
      }
    } catch { /* share sheet dismissed */ }
  };

  if (error) return <section className="stack"><ErrorNote error={error} /><Link to="/regions">{t("allStates")}</Link></section>;
  if (!page) return <Spinner />;
  const days = (d: number | null) => (d == null ? "–" : d < 1 ? t("underOneDay") : t("daysShort", { n: d }));
  const tot = page.totals;
  const month = (m: string) => new Date(`${m}-01`).toLocaleDateString(`${lang}-IN`, { month: "short" });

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
          <p className="eyebrow">{t(LEVEL[page.level])}</p>
          <h2 style={{ margin: 0 }}>{page.name}</h2>
          {page.office && (
            <p className="muted small">
              {t("complaintsGoTo", { office: page.office.name })}
              {page.office.helpline && <> · {t("helpline")} {page.office.helpline}</>}
              {page.office.website && <> · <a href={page.office.website} target="_blank" rel="noreferrer">{t("website")}</a></>}
            </p>
          )}
        </div>
        <div className="row-actions">
          <ScorecardButton page={page} />
          <button className="btn ghost small" onClick={share}><Icon name="share" size={16} /> {copied ? t("linkCopied") : t("share")}</button>
        </div>
      </div>

      <div className="tiles">
        <Tile label={t("open")} value={tot.open} sub={t("pendingOver30", { count: tot.open_over_30_days })} />
        <Tile label={t("resolved")} value={tot.resolved}
              sub={tot.resolution_rate == null ? t("noComplaintsYet") : t("shareOfComplaints", { rate: tot.resolution_rate, count: tot.issues })} />
        <Tile label={t("medianTimeToFix")} value={days(tot.median_days_to_resolve)}
              sub={t("reopenedAfterFalseFix", { count: tot.reopened })} />
        <Tile label={t("highSeverityPending")} value={tot.open_high_severity} sub={t("citizenReportsCount", { count: tot.reports })} />
      </div>

      {page.oldest_open.length > 0 && (
        <div className="chart-card">
          <h3>{t("longestPending")}</h3>
          <ul className="pending-list">
            {page.oldest_open.map((i) => (
              <li key={i.id}>
                <div>
                  <Link to={`/issues/${i.id}`}><strong>{i.title}</strong></Link>
                  <div className="muted small">{i.code}{i.address ? ` · ${i.address}` : ""} · {i.reporters_count} {i.reporters_count === 1 ? t("reporter") : t("reporters")}</div>
                </div>
                <span className={`days ${i.days_open > 30 ? "late" : ""}`}>{t("daysCount", { count: i.days_open })}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {tot.issues > 0 && (
        <div className="chart-card">
          <h3>{t("reportedVsFixed12m")}</h3>
          <ResponsiveContainer width="100%" height={200}>
            <BarChart data={page.months} margin={{ top: 8, right: 8, left: -20, bottom: 0 }} barGap={2} barCategoryGap="20%">
              <CartesianGrid stroke="var(--grid)" vertical={false} />
              <XAxis dataKey="month" tickFormatter={month} tick={{ fill: "var(--text-secondary)", fontSize: 11 }} axisLine={false} tickLine={false} />
              <YAxis allowDecimals={false} tick={{ fill: "var(--text-secondary)", fontSize: 11 }} axisLine={false} tickLine={false} />
              <Tooltip labelFormatter={(m) => month(String(m))} cursor={{ fill: "var(--hover)" }} contentStyle={TOOLTIP} />
              <Legend wrapperStyle={{ fontSize: 12, color: "var(--text-secondary)" }} />
              <Bar isAnimationActive={false} dataKey="reported" name={t("reportedSeries")} fill={SERIES.open} radius={[4, 4, 0, 0]} />
              <Bar isAnimationActive={false} dataKey="resolved" name={t("resolved")} fill={SERIES.resolved} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}

      {page.by_category.length > 0 && (
        <div className="chart-card">
          <h3>{t("byCategory")}</h3>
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
        const first = page.children[key];
        return first && first.items.length > 0
          ? <ChildTable key={`${page.code}:${key}`} code={page.code} kind={key} title={t(title)} first={first} days={days} />
          : null;
      })}

      {tot.issues === 0 && <p className="muted">{t("noComplaintsHere")} <Link to="/">{t("reportOne")}</Link></p>}
      <p className="muted small">
        {t("regionPublicNote")}
      </p>
    </section>
  );
}

function ChildTable({ code, kind, title, first, days }: {
  code: string; kind: RegionChildKind; title: string; first: Page<RegionChild>; days: (d: number | null) => string;
}) {
  const { t } = useApp();
  const [rows, setRows] = useState(first.items);
  const [cursor, setCursor] = useState(first.next_cursor);
  const [busy, setBusy] = useState(false);
  const more = async () => {
    if (!cursor || busy) return;
    setBusy(true);
    try {
      const next = await Api.regionChildren(code, kind, cursor);
      setRows((r) => [...r, ...next.items]);
      setCursor(next.next_cursor);
    } finally {
      setBusy(false);
    }
  };
  const max = Math.max(...rows.map((r) => r.open), 1);
  return (
    <div className="chart-card">
      <h3>{title}</h3>
      <table className="table">
        <thead><tr><th>{t("place")}</th><th>{t("open")}</th><th>{t("resolved")}</th><th>{t("medianFix")}</th><th>{t("oldestPending")}</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.code}>
              <td><Link to={`/regions/${r.code}`}>{r.name}</Link></td>
              <td><MiniBar value={r.open} max={max} /></td>
              <td>{r.resolved}</td>
              <td>{days(r.median_days_to_resolve)}</td>
              <td>{r.oldest_open_days == null ? "–" : t("daysShort", { n: r.oldest_open_days })}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {cursor && (
        <button className="btn ghost small load-more" onClick={more} disabled={busy}>
          {busy ? t("loading") : `${t("loadMore")}${first.total ? ` (${rows.length} / ${first.total})` : ""}`}
        </button>
      )}
    </div>
  );
}

function RegionSearch() {
  const { t } = useApp();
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
      <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("findPlace")}
             aria-label={t("findPlaceLabel")} />
      {found.length > 0 && (
        <ul className="region-results">
          {found.map((f) => (
            <li key={f.code}>
              <Link to={`/regions/${f.code}`}>{f.name}</Link>
              <span className="muted small"> · {t(LEVEL[f.level])}{f.state && f.level !== "state" ? `, ${f.state}` : ""}
                {f.issues ? ` · ${t("complaintsCount", { count: f.issues })}` : ""}</span>
            </li>
          ))}
        </ul>
      )}
    </form>
  );
}
