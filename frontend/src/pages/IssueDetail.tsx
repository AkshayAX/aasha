import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Api, IssueDetail as Detail, Responsible } from "../api/client";
import { ErrorNote, PhotoButton, Spinner, StatusBadge, placeLabel } from "../components/common";
import { CategoryIcon, Icon, IconName } from "../components/icons";
import { IssuesMap } from "../components/maps";
import { useApp } from "../state/AppContext";
import { timeAgo } from "../state/i18n";

// [icon, English, Kannada, key event?]
const EVENTS: Record<string, [IconName, string, string, boolean]> = {
  reported: ["megaphone", "Reported", "ವರದಿಯಾಗಿದೆ", true],
  merged: ["people", "Another citizen reported the same problem", "ಇನ್ನೊಬ್ಬ ನಾಗರಿಕರು ಇದೇ ಸಮಸ್ಯೆ ವರದಿ ಮಾಡಿದ್ದಾರೆ", false],
  voted_resolved: ["check", "Voted fixed", "ಸರಿಯಾಗಿದೆ ಎಂದು ಮತ", false],
  voted_unresolved: ["cross", "Voted not fixed", "ಸರಿಯಾಗಿಲ್ಲ ಎಂದು ಮತ", false],
  status_resolved: ["flag", "Marked resolved by majority", "ಬಹುಮತದಿಂದ ಪರಿಹಾರವೆಂದು ಗುರುತಿಸಲಾಗಿದೆ", true],
  status_reopened: ["reopen", "Reopened by majority", "ಬಹುಮತದಿಂದ ಮತ್ತೆ ತೆರೆಯಲಾಗಿದೆ", true],
  report_withdrawn: ["withdraw", "Report withdrawn", "ವರದಿ ಹಿಂಪಡೆಯಲಾಗಿದೆ", false],
  edited: ["edit", "Details edited", "ವಿವರ ಬದಲಾಯಿಸಲಾಗಿದೆ", false],
};
const TIMELINE_PREVIEW = 6;

export default function IssueDetail() {
  const { id = "" } = useParams();
  const { t, lang, user, catName, refreshUser, issueTitle } = useApp();
  const nav = useNavigate();
  const [issue, setIssue] = useState<Detail | null>(null);
  const [resp, setResp] = useState<Responsible | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [photo, setPhoto] = useState<string | null>(null);
  const [allEvents, setAllEvents] = useState(false);

  const load = useCallback(async () => {
    try {
      const d = await Api.issue(id);
      setIssue(d);
      setResp(await Api.responsible(d.id).catch(() => null));
    } catch (e) {
      setError((e as Error).message);
    }
  }, [id]);
  useEffect(() => {
    load();
  }, [load]);

  const act = async (fn: () => Promise<unknown>, msg?: string) => {
    setError("");
    setNotice("");
    try {
      await fn();
      if (msg) setNotice(msg);
      await load();
      if (user) refreshUser().catch(() => undefined);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  if (!issue) return error ? <ErrorNote error={error} /> : <Spinner />;

  const reportSame = () =>
    act(() => Api.createReport({
      category_id: issue.category_id, title: issue.title, description: issue.description, severity: issue.severity,
      lat: issue.lat, lng: issue.lng, photo_url: photo, language: lang, source: "form",
    }), lang === "kn" ? "ನಿಮ್ಮ ವರದಿಯನ್ನು ಸೇರಿಸಲಾಗಿದೆ" : "Your report was added to this issue");


  return (
    <article className="detail">
      <button className="link-btn small" onClick={() => nav(-1)}><Icon name="back" size={16} /> {lang === "kn" ? "ಹಿಂದೆ" : "Back"}</button>
      <div className="detail-head">
        <span className="issue-no">{t("complaintNo")} {Number(issue.code.split("-").pop())}</span>
        <StatusBadge status={issue.status} />
        {issue.reopened_count > 0 && (
          <span className="muted small with-icon"><Icon name="reopen" size={14} /> {lang === "kn" ? "ಮತ್ತೆ ತೆರೆದದ್ದು" : "Reopened"} ×{issue.reopened_count}</span>
        )}
      </div>
      <div className="detail-title">
        <span className="glyph"><CategoryIcon id={issue.category_id} size={24} /></span>
        <div>
          <h2>{issueTitle(issue)}</h2>
          {issueTitle(issue) !== issue.title && <p className="muted small">{issue.title}</p>}
        </div>
      </div>
      <p className="muted">{catName(issue.category_id)} · {placeLabel(issue, lang, t("ward"), true)}</p>
      {issue.regions.length > 0 && (
        <nav className="crumbs small" aria-label="Region pages">
          {issue.regions.map((r, i) => (
            <span key={r.code}>{i > 0 && " › "}<Link to={`/regions/${r.code}`}>{r.name}</Link></span>
          ))}
        </nav>
      )}
      {issue.photo_url && <img className="detail-photo" src={issue.photo_url} alt={issue.title} />}
      <p>{issue.description}</p>
      {issue.severity === "high" && <p className="sev-high small"><Icon name="alert" size={14} /> {t("highSeverity")}</p>}

      <div className="ledger-strip">
        <div><strong>{issue.reporters_count}</strong><span>{issue.reporters_count === 1 ? t("reporter") : t("reporters")}</span></div>
        <div><strong>{issue.resolved_votes}</strong><span>{lang === "kn" ? "ಸರಿಯಾಗಿದೆ ಮತಗಳು" : "votes: fixed"}</span></div>
        <div><strong>{issue.unresolved_votes}</strong><span>{lang === "kn" ? "ಸರಿಯಾಗಿಲ್ಲ ಮತಗಳು" : "votes: not fixed"}</span></div>
      </div>

      <ErrorNote error={error} />
      {notice && <p className="hint">{notice}</p>}

      {user && issue.me ? (
        <div className="card">
          <p className="small">
            {lang === "kn" ? "ನಿಮ್ಮ ಮತ" : "Your vote"}: <strong>{issue.me.my_vote ? t(issue.me.my_vote === "resolved" ? "markResolved" : "markUnresolved") : "—"}</strong>
            {issue.me.my_vote_at && <span className="muted"> · {timeAgo(issue.me.my_vote_at, lang)}</span>}
          </p>
          <div className="quick-actions">
            <button className="btn good" onClick={() => act(() => Api.vote(issue.id, "resolved"))}><Icon name="check" size={18} /> {t("markResolved")}</button>
            <button className="btn ghost" onClick={() => act(() => Api.vote(issue.id, "unresolved"))}><Icon name="cross" size={18} /> {t("markUnresolved")}</button>
            {issue.me.can_withdraw && (
              <button className="btn danger-ghost" onClick={() => act(() => Api.withdraw(issue.me!.report_id), "Withdrawn")}>
                <Icon name="withdraw" size={18} /> {t("withdraw")}
              </button>
            )}
          </div>
          {issue.me.can_withdraw && (
            <p className="muted small">Withdrawal allowed until {new Date(issue.me.can_withdraw_until).toLocaleString()}. After that, reports are permanent.</p>
          )}
        </div>
      ) : user && issue.status !== "withdrawn" ? (
        <div className="card">
          <p className="small muted">{t("onlyReporters")}</p>
          <div className="quick-actions">
            <PhotoButton value={photo} onChange={setPhoto} />
            <button className="btn primary" onClick={reportSame}><Icon name="plus" size={18} /> {t("sameIssue")}</button>
          </div>
        </div>
      ) : !user ? (
        <p className="muted small"><Link to="/login">{t("login")}</Link> — {t("onlyReporters")}</p>
      ) : null}

      <IssuesMap issues={[issue]} center={{ lat: issue.lat, lng: issue.lng }} zoom={16} height={220} />

      <h3 className="eyebrow">{t("timeline")}</h3>
      <ol className="timeline">
        {(allEvents ? issue.timeline : issue.timeline.slice(-TIMELINE_PREVIEW)).map((e, i) => {
          const [icon, en, kn, key] = EVENTS[e.type] || (["sparkle", e.type, e.type, false] as const);
          return (
            <li key={i} className={key ? "ev-key" : ""}>
              <span className="ev-icon"><Icon name={icon} size={18} /></span>
              <span>
                {lang === "kn" ? kn : en}
                {e.user_nick && <span className="muted small"> · @{e.user_nick}</span>}
              </span>
              <time dateTime={e.created_at} title={new Date(e.created_at).toLocaleString()}>{timeAgo(e.created_at, lang)}</time>
            </li>
          );
        })}
      </ol>
      {!allEvents && issue.timeline.length > TIMELINE_PREVIEW && (
        <button className="link-btn small" onClick={() => setAllEvents(true)}>
          {lang === "kn" ? `ಎಲ್ಲಾ ${issue.timeline.length} ಘಟನೆಗಳನ್ನು ತೋರಿಸಿ` : `Show all ${issue.timeline.length} events`}
        </button>
      )}

      {resp && <ResponsibleSection r={resp} />}
    </article>
  );
}


/** Who is responsible: the ward -> zone -> corporation posts for this category, and which one gets the mail.
 * Contact details are never shown; posts without a verified contact are marked so. */
function ResponsibleSection({ r }: { r: Responsible }) {
  const { t, tx } = useApp();
  const badge = (s: Responsible["chain"][number]["contact_status"]) =>
    s === "verified" ? tx({ en: "verified", kn: "ಪರಿಶೀಲಿಸಲಾಗಿದೆ", hi: "सत्यापित" })
      : s === "demo" ? tx({ en: "demo", kn: "ಡೆಮೊ", hi: "डेमो" })
        : tx({ en: "contact not verified", kn: "ಸಂಪರ್ಕ ಪರಿಶೀಲಿಸಿಲ್ಲ", hi: "संपर्क सत्यापित नहीं" });
  return (
    <>
      <h3 className="eyebrow">{t("responsible")}</h3>
      {r.status === "no_ward" || r.status === "no_directory" ? (
        <p className="muted small">{tx({
          en: "We don't have the responsible office for this place yet.",
          kn: "ಈ ಸ್ಥಳದ ಜವಾಬ್ದಾರಿ ಕಚೇರಿಯ ಮಾಹಿತಿ ಇನ್ನೂ ಇಲ್ಲ.",
          hi: "इस जगह के ज़िम्मेदार कार्यालय की जानकारी अभी नहीं है।",
        })}</p>
      ) : (
        <>
          <p className="muted small">
            {r.agency}{r.agency_helpline ? ` · ${tx({ en: "helpline", kn: "ಸಹಾಯವಾಣಿ", hi: "हेल्पलाइन" })} ${r.agency_helpline}` : ""}
          </p>
          <ol className="officers">
            {r.chain.map((s, i) => (
              <li key={i} className={s.recipient ? "recipient" : ""}>
                <strong>{s.title}</strong>
                {s.holder_name ? `, ${s.holder_name}` : ""}
                <span className="muted small"> · {s.office}</span>
                <span className={`contact-badge ${s.contact_status}`}>{badge(s.contact_status)}</span>
                {s.recipient && <span className="contact-badge to">{tx({ en: "gets the digest", kn: "ವರದಿ ಇವರಿಗೆ", hi: "रिपोर्ट इन्हें" })}</span>}
              </li>
            ))}
          </ol>
          {r.status === "needs_contact" && (
            <p className="muted small">{tx({
              en: "No verified contact yet for these posts, so this complaint is held for review instead of being mailed to a guessed address.",
              kn: "ಈ ಹುದ್ದೆಗಳಿಗೆ ಪರಿಶೀಲಿತ ಸಂಪರ್ಕ ಇನ್ನೂ ಇಲ್ಲ; ಊಹಿಸಿದ ವಿಳಾಸಕ್ಕೆ ಕಳುಹಿಸುವ ಬದಲು ಈ ದೂರನ್ನು ಪರಿಶೀಲನೆಗೆ ಇಡಲಾಗಿದೆ.",
              hi: "इन पदों का सत्यापित संपर्क अभी नहीं है, इसलिए शिकायत अनुमानित पते पर भेजने के बजाय समीक्षा के लिए रोकी गई है।",
            })}</p>
          )}
        </>
      )}
    </>
  );
}
