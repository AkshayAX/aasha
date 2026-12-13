import { useEffect, useState } from "react";
import { RegionPage } from "../api/client";
import { Key } from "../i18n";
import { useApp } from "../state/AppContext";
import { Icon } from "./icons";

/*
 * Shareable scorecard image for a region page.
 *
 * Drawn on the viewer's device (canvas -> PNG) from the page data already loaded, so sharing costs the
 * server nothing however often it happens, and text is shaped by the browser in any of the 12 languages
 * (including right-to-left Urdu). Always light-themed: it's a picture that travels outside the app.
 * Portrait 1080 x 1350 fits WhatsApp, Instagram and X previews without cropping.
 */

const W = 1080;
const H = 1350;
const PAD = 80;
const C = {
  bg: "#f4f1ea", surface: "#fbfaf6", rule: "#e4dfd3", ink: "#1c1a16", muted: "#625d53",
  brand: "#233d6b", brandSoft: "#e1e6ee", figure: "#9a5d0b", late: "#b3261e",
};
const SANS = getComputedStyle(document.documentElement).getPropertyValue("--sans").trim() || "system-ui, sans-serif";
const MONO = getComputedStyle(document.documentElement).getPropertyValue("--mono").trim() || "monospace";

type T = ReturnType<typeof useApp>["t"];
const LEVEL: Record<string, Key> = {
  country: "lvlCountry", state: "lvlState", district: "lvlDistrict", authority: "lvlAuthority", city: "lvlCity", ward: "lvlWard",
};

export async function renderScorecard(page: RegionPage, t: T, lang: string, url: string): Promise<Blob> {
  await Promise.all([
    document.fonts.load(`600 72px ${SANS}`), document.fonts.load(`400 32px ${SANS}`), document.fonts.load(`500 64px ${MONO}`),
  ]).catch(() => undefined);

  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext("2d")!;
  const rtl = lang === "ur";
  ctx.direction = rtl ? "rtl" : "ltr";
  const x = (v: number) => (rtl ? W - v : v); // logical (start-relative) x -> canvas x
  const font = (weight: number, size: number, family = SANS) => { ctx.font = `${weight} ${size}px ${family}`; };
  const text = (s: string, at: number, y: number, align: CanvasTextAlign = "start") => {
    ctx.textAlign = align;
    ctx.fillText(s, x(at), y);
  };
  const fit = (s: string, max: number) => {
    if (ctx.measureText(s).width <= max) return s;
    let lo = 0, hi = s.length;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (ctx.measureText(s.slice(0, mid) + "…").width <= max) lo = mid; else hi = mid - 1;
    }
    return s.slice(0, lo).trimEnd() + "…";
  };
  const wrap = (s: string, max: number, lines: number) => {
    const words = s.split(/\s+/);
    const out: string[] = [];
    let cur = "";
    for (const w of words) {
      const next = cur ? `${cur} ${w}` : w;
      if (ctx.measureText(next).width <= max || !cur) cur = next;
      else { out.push(cur); cur = w; }
    }
    if (cur) out.push(cur);
    if (out.length > lines) out.splice(lines - 1, out.length, fit(out.slice(lines - 1).join(" "), max));
    return out;
  };
  const roundRect = (rx: number, ry: number, rw: number, rh: number, r: number, fill: string) => {
    ctx.beginPath();
    const left = rtl ? W - rx - rw : rx;
    if (typeof ctx.roundRect === "function") ctx.roundRect(left, ry, rw, rh, r);
    else ctx.rect(left, ry, rw, rh); // older browsers: square corners
    ctx.fillStyle = fill;
    ctx.fill();
  };
  const days = (d: number | null) => (d == null ? "–" : d < 1 ? t("underOneDay") : t("daysShort", { n: d }));
  const inner = W - PAD * 2;
  const num = (n: number) => n.toLocaleString("en-IN");
  const isNumber = (s: string) => /^[\d,.%\s]+$/.test(s);

  // background + brand band
  ctx.fillStyle = C.bg;
  ctx.fillRect(0, 0, W, H);
  ctx.fillStyle = C.brand;
  ctx.fillRect(0, 0, W, 150);
  ctx.fillStyle = "#ffffff";
  ctx.textBaseline = "middle";
  font(600, 48);
  text("Aasha", PAD, 75);
  font(500, 28);
  ctx.fillStyle = "rgba(255,255,255,0.85)";
  text(t("scorecardTitle"), W - PAD, 60, "end");
  font(400, 24);
  const asOf = new Date().toLocaleDateString(`${lang}-IN-u-nu-latn`, { day: "numeric", month: "long", year: "numeric" });
  text(t("scorecardAsOf", { date: asOf }), W - PAD, 96, "end");

  // place
  ctx.textBaseline = "alphabetic";
  let y = 225;
  ctx.fillStyle = C.muted;
  font(500, 28);
  const parents = page.breadcrumbs.filter((b) => b.code !== "IN").slice(-2).map((b) => b.name).reverse();
  text(fit([t(LEVEL[page.level] ?? "lvlCity"), ...parents].join(" · "), inner), PAD, y);
  y += 78;
  ctx.fillStyle = C.ink;
  font(600, 68);
  const nameLines = wrap(page.name, inner, 2);
  nameLines.forEach((line, i) => text(line, PAD, y + i * 80));
  y += (nameLines.length - 1) * 80 + 44;

  // hero number
  const tot = page.totals;
  const HERO = 190;
  roundRect(PAD, y, inner, HERO, 18, C.surface);
  ctx.fillStyle = tot.open > 0 ? C.figure : C.brand;
  font(500, 132, MONO);
  ctx.textBaseline = "middle";
  text(num(tot.open), PAD + 40, y + HERO / 2 + 6);
  const numW = ctx.measureText(num(tot.open)).width;
  ctx.fillStyle = C.ink;
  font(600, 40);
  const labelX = PAD + 40 + numW + 36;
  const labelMax = inner - (labelX - PAD) - 40;
  const label = wrap(t("scorecardPendingLabel"), labelMax, 2);
  label.forEach((l, i) => text(l, labelX, y + HERO / 2 + (i - (label.length - 1) / 2) * 48));
  y += HERO + 24;

  // 2 x 2 tiles
  const tiles: [string, string, string?][] = [
    [t("resolved"), num(tot.resolved),
      tot.resolution_rate == null ? undefined : t("shareOfComplaints", { rate: tot.resolution_rate, count: tot.issues })],
    [t("medianTimeToFix"), days(tot.median_days_to_resolve)],
    [t("scorecardOver30"), num(tot.open_over_30_days)],
    [t("scorecardReopened"), num(tot.reopened)],
  ];
  const gap = 20, tw = (inner - gap) / 2, th = 168;
  tiles.forEach(([lab, val, sub], i) => {
    const tx = PAD + (i % 2) * (tw + gap), ty = y + Math.floor(i / 2) * (th + gap);
    roundRect(tx, ty, tw, th, 14, C.surface);
    ctx.textBaseline = "alphabetic";
    ctx.fillStyle = C.muted;
    font(500, 24);
    const labLines = wrap(lab, tw - 56, 2); // long labels (Kannada, Urdu…) wrap instead of being cut
    labLines.forEach((l, j) => text(l, tx + 28, ty + 44 + j * 30));
    ctx.fillStyle = i === 2 && tot.open_over_30_days > 0 ? C.late : C.ink;
    if (isNumber(val)) font(500, 56, MONO); else font(600, 46);
    text(val, tx + 28, ty + (labLines.length > 1 ? 128 : 112));
    if (sub) {
      ctx.fillStyle = C.muted;
      font(400, 22);
      text(fit(sub, tw - 56), tx + 28, ty + th - 14);
    }
  });
  y += th * 2 + gap + 58;

  // longest pending (as many as fit above the footer)
  const footerTop = H - 140;
  const rows = page.oldest_open.slice(0, Math.max(0, Math.floor((footerTop - y - 60) / 62)));
  if (rows.length) {
    ctx.fillStyle = C.ink;
    font(600, 32);
    text(t("longestPending"), PAD, y);
    y += 22;
    for (const r of rows) {
      ctx.fillStyle = C.rule;
      ctx.fillRect(PAD, y, inner, 2);
      y += 44;
      font(500, 26);
      const d = t("daysCount", { count: r.days_open });
      const dw = ctx.measureText(d).width;
      ctx.fillStyle = r.days_open > 30 ? C.late : C.muted;
      text(d, W - PAD, y, "end");
      ctx.fillStyle = C.ink;
      font(400, 28);
      text(fit(r.title, inner - dw - 32), PAD, y);
      y += 18;
    }
  }

  // footer
  ctx.fillStyle = C.brandSoft;
  ctx.fillRect(0, footerTop, W, H - footerTop);
  ctx.textBaseline = "middle";
  ctx.fillStyle = C.brand;
  font(500, 26);
  wrap(t("scorecardFooter"), inner, 2).forEach((l, i) => text(l, PAD, footerTop + 38 + i * 32));
  font(500, 26, MONO);
  ctx.fillStyle = C.ink;
  text(fit(url.replace(/^https?:\/\//, ""), inner), PAD, H - 30);

  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("Could not create the image"))), "image/png"));
}

/** "Scorecard image" button: renders the card, previews it, then shares (phone share sheet) or downloads it. */
export function ScorecardButton({ page }: { page: RegionPage }) {
  const { t, lang } = useApp();
  const [image, setImage] = useState<{ blob: Blob; src: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const url = `${window.location.origin}/regions/${page.code}`;
  const filename = `aasha-${page.code.toLowerCase()}-scorecard.png`;

  useEffect(() => () => { if (image) URL.revokeObjectURL(image.src); }, [image]);
  useEffect(() => {
    if (!image) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setImage(null); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [image]);

  const open = async () => {
    setBusy(true);
    try {
      const blob = await renderScorecard(page, t, lang, url);
      setImage({ blob, src: URL.createObjectURL(blob) });
    } finally {
      setBusy(false);
    }
  };
  const file = image && new File([image.blob], filename, { type: "image/png" });
  const canShareFile = !!file && typeof navigator.canShare === "function" && navigator.canShare({ files: [file] });
  const share = async () => {
    if (!file) return;
    const text = `${t("regionShareText", { place: page.name, count: page.totals.open })}\n${url}`;
    try { await navigator.share({ files: [file], text }); } catch { /* share sheet dismissed */ }
  };
  const download = () => {
    if (!image) return;
    const a = Object.assign(document.createElement("a"), { href: image.src, download: filename });
    a.click();
  };

  return (
    <>
      <button className="btn ghost small" onClick={open} disabled={busy}>
        <Icon name="download" size={16} /> {t("scorecardImage")}
      </button>
      {image && (
        <div className="scorecard-overlay" role="dialog" aria-modal="true" aria-label={t("scorecardTitle")}
             onClick={(e) => { if (e.target === e.currentTarget) setImage(null); }}>
          <div className="scorecard-sheet">
            <img src={image.src} alt={t("regionShareText", { place: page.name, count: page.totals.open })} />
            <div className="scorecard-actions">
              {canShareFile && <button className="btn primary" onClick={share}><Icon name="share" size={16} /> {t("shareImage")}</button>}
              <button className={`btn ${canShareFile ? "ghost" : "primary"}`} onClick={download}>
                <Icon name="download" size={16} /> {t("downloadImage")}
              </button>
              <button className="btn ghost" onClick={() => setImage(null)} aria-label={t("cancel")}>✕</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
