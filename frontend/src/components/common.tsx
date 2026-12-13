import { ChangeEvent, useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet } from "react-router-dom";
import { Api, Issue } from "../api/client";
import { useApp } from "../state/AppContext";
import { timeAgo } from "../i18n";
import { CategoryIcon, Icon, IconName } from "./icons";
import { AppStatus } from "../pwa";

export function Layout() {
  const { t, lang, setLang, user, languages } = useApp();
  return (
    <div className="shell">
      <header className="topbar">
        <Link to="/" className="brand" aria-label="Aasha home">
          <span className="brand-mark" aria-hidden>
            <Icon name="mic" size={18} />
          </span>
          <span>
            <strong>Aasha</strong> <span className="brand-kn">ಆಶಾ</span>
            <small>{t("appTagline")}</small>
          </span>
        </Link>
        <div className="topbar-right">
          <Link to="/support" className="support-chip" title={t("supportTitle")}>
            <Icon name="heart" size={16} /> <span>{t("support")}</span>
          </Link>
          <select className="lang-select" value={lang} onChange={(e) => setLang(e.target.value)} aria-label={t("language")}>
            {languages.map((l) => (
              <option key={l.code} value={l.code}>{l.native}{l.code !== "en" ? ` · ${l.name}` : ""}</option>
            ))}
          </select>
          {user && (
            <Link to="/me" className="rep-chip" title={t("reputation")}>
              {user.reputation} pts
            </Link>
          )}
        </div>
      </header>
      <AppStatus />
      <main className="content">
        <Outlet />
      </main>
      <nav className="tabbar" aria-label="Main">
        {([
          ["/", "mic", t("navSpeak")],
          ["/mine", "ledger", t("navMine")],
          ["/map", "map", t("navMap")],
          ["/dashboard", "chart", t("navDash")],
          ["/me", "person", t("navMe")],
        ] as [string, IconName, string][]).map(([to, icon, label]) => (
          <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => (isActive ? "active" : "")}>
            <Icon name={icon} size={22} />
            {label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}

export function MicGlyph({ size = 18 }: { size?: number }) {
  return <Icon name="mic" size={size} />;
}

export function StatusBadge({ status }: { status: Issue["status"] }) {
  const { t } = useApp();
  return (
    <span className={`status status-${status}`}>
      <i aria-hidden /> {t(status)}
    </span>
  );
}

export function ReporterCount({ n }: { n: number }) {
  const { t } = useApp();
  return <span><strong>{n}</strong> {n === 1 ? t("reporter") : t("reporters")}</span>;
}

/** "Ward 11 Dodda Bidarakallu, Bengaluru West City Corporation" when the ward is known, else the locality. */
export function placeLabel(issue: Pick<Issue, "ward" | "area" | "address">, lang: string, wardWord: string,
                           detail = false): string {
  const w = issue.ward;
  if (w) return `${wardWord} ${w.number} ${w.names?.[lang] || w.name}${detail ? `, ${w.body}` : ""}`;
  const a = issue.area;
  if (a) return `${a.names?.[lang] || a.name}, ${a.city}${detail ? `, ${a.state}` : ""}`;
  return issue.address || "—";
}

export function IssueCard({ issue, actions }: { issue: Issue; actions?: React.ReactNode }) {
  const { t, lang, catName, issueTitle } = useApp();
  const title = issueTitle(issue);
  const number = Number(issue.code.split("-").pop());
  return (
    <article className="issue-card">
      <Link to={`/issues/${issue.id}`} className="issue-card-main">
        {issue.photo_url
          ? <img src={issue.photo_url} alt="" className="thumb" loading="lazy" />
          : <span className="glyph" title={catName(issue.category_id)}><CategoryIcon id={issue.category_id} size={24} /></span>}
        <div className="issue-card-body">
          <div className="issue-card-top">
            <span className="issue-no">{t("complaintNo")} {number}</span>
            <StatusBadge status={issue.status} />
          </div>
          <h3>{title}</h3>
          {title !== issue.title && <p className="muted small en-title">{issue.title}</p>}
          <p className="muted small">
            {catName(issue.category_id)} · {placeLabel(issue, lang, t("ward"))}
          </p>
          <p className="issue-facts">
            <ReporterCount n={issue.reporters_count} />
            <span>{timeAgo(issue.last_reported_at, lang)}</span>
            {issue.severity === "high" && <span className="sev-high"><Icon name="alert" size={14} /> {t("highSeverity")}</span>}
          </p>
        </div>
      </Link>
      {actions && <div className="issue-card-actions">{actions}</div>}
    </article>
  );
}

export function useGeolocation() {
  const [pos, setPos] = useState<{ lat: number; lng: number } | null>(null);
  const [state, setState] = useState<"idle" | "locating" | "on" | "off">("idle");
  const request = () => {
    if (!navigator.geolocation) {
      setState("off");
      return;
    }
    setState("locating");
    navigator.geolocation.getCurrentPosition(
      (p) => {
        setPos({ lat: +p.coords.latitude.toFixed(6), lng: +p.coords.longitude.toFixed(6) });
        setState("on");
      },
      () => setState("off"),
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 },
    );
  };
  useEffect(() => {
    request();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return { pos, setPos, state, request };
}

// Downscale photos in the browser so uploads stay small on mobile data.
async function shrink(file: File, max = 1600): Promise<Blob> {
  try {
    const bmp = await createImageBitmap(file);
    const scale = Math.min(1, max / Math.max(bmp.width, bmp.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bmp.width * scale);
    canvas.height = Math.round(bmp.height * scale);
    canvas.getContext("2d")!.drawImage(bmp, 0, 0, canvas.width, canvas.height);
    return await new Promise((res) => canvas.toBlob((b) => res(b || file), "image/jpeg", 0.85));
  } catch {
    return file;
  }
}

/** Phones and tablets (touch-first): offer the camera directly as well as the gallery. */
const touchFirst = () => typeof window !== "undefined" && window.matchMedia?.("(pointer: coarse)").matches;

export function PhotoButton({ value, onChange }: { value: string | null; onChange: (url: string | null) => void }) {
  const { t, user } = useApp();
  const camera = useRef<HTMLInputElement>(null);
  const gallery = useRef<HTMLInputElement>(null);
  const [phone] = useState(touchFirst);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const pick = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setErr("");
    try {
      onChange((await Api.upload(await shrink(file))).url);
    } catch (ex) {
      setErr((ex as Error).message);
    } finally {
      setBusy(false);
      e.target.value = "";
    }
  };
  return (
    <div className="photo-btn">
      {/* capture opens the rear camera straight away; the plain input offers the gallery (and files on a laptop) */}
      <input ref={camera} type="file" accept="image/*" capture="environment" hidden onChange={pick} />
      <input ref={gallery} type="file" accept="image/*" hidden onChange={pick} />
      {value ? (
        <div className="photo-preview">
          <img src={value} alt={t("photoAdded")} />
          <button className="icon-btn" onClick={() => onChange(null)} aria-label={t("removePhoto")}><Icon name="close" size={14} /></button>
        </div>
      ) : (
        phone ? (
          <div className="photo-choices">
            <button className="btn ghost" onClick={() => camera.current?.click()} disabled={busy || !user}>
              <Icon name="camera" size={18} /> {busy ? "…" : t("takePhoto")}
            </button>
            <button className="btn ghost" onClick={() => gallery.current?.click()} disabled={busy || !user}
                    aria-label={t("fromGallery")} title={t("fromGallery")}>
              <Icon name="image" size={18} />
            </button>
          </div>
        ) : (
          <button className="btn ghost" onClick={() => gallery.current?.click()} disabled={busy || !user}>
            <Icon name="camera" size={18} /> {busy ? "…" : t("addPhoto")}
          </button>
        )
      )}
      {err && <p className="error small">{err}</p>}
    </div>
  );
}

export function Spinner() {
  const { t } = useApp();
  return <span className="spinner" aria-label={t("loading")} />;
}

export function ErrorNote({ error }: { error: string }) {
  // Offline, the app-wide banner already explains why requests fail (in the user's language).
  if (!error || (typeof navigator !== "undefined" && !navigator.onLine)) return null;
  return <p className="error" role="alert">{error}</p>;
}

/** Explains what works for the chosen language (full support vs AI-assisted). */
export function LanguageNote() {
  const { lang, languages, config, t } = useApp();
  const info = languages.find((l) => l.code === lang);
  if (!info || info.tier === "full") return null;
  const aiOn = !!config?.llm.available;
  return (
    <p className="hint small">
      {t(aiOn ? "langNoteAi" : "langNoteNoAi", { language: info.native })}
    </p>
  );
}
