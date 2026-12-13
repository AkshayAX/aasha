import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Api, ApiError, IssueDetail as Detail, Responsible } from "../api/client";
import { ErrorNote, PhotoButton, Spinner, StatusBadge, placeLabel } from "../components/common";
import { CategoryIcon, Icon, IconName } from "../components/icons";
import { IssuesMap } from "../components/maps";
import { useApp } from "../state/AppContext";
import { Key, timeAgo } from "../i18n";

// [icon, label, key event?]
const EVENTS: Record<string, [IconName, Key, boolean]> = {
  reported: ["megaphone", "evReported", true],
  merged: ["people", "evMerged", false],
  voted_resolved: ["check", "evVotedResolved", false],
  voted_unresolved: ["cross", "evVotedUnresolved", false],
  status_resolved: ["flag", "evStatusResolved", true],
  status_reopened: ["reopen", "evStatusReopened", true],
  report_withdrawn: ["withdraw", "evReportWithdrawn", false],
  edited: ["edit", "evEdited", false],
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
  const [olderBusy, setOlderBusy] = useState(false);

  // The detail embeds the newest events; earlier ones come a page at a time, newest first.
  const loadOlder = async () => {
    if (!issue?.timeline_next_cursor || olderBusy) return;
    setOlderBusy(true);
    try {
      const page = await Api.issueEvents(issue.id, issue.timeline_next_cursor);
      setIssue((d) => d && { ...d, timeline: [...[...page.items].reverse(), ...d.timeline], timeline_next_cursor: page.next_cursor });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setOlderBusy(false);
    }
  };
  const [notFound, setNotFound] = useState(false);

  const load = useCallback(async () => {
    try {
      const d = await Api.issue(id);
      setIssue(d);
      setResp(await Api.responsible(d.id).catch(() => null));
    } catch (e) {
      // A malformed or unknown complaint id is a broken link, not a server error.
      const missing = e instanceof ApiError && (e.status === 404 || e.status === 422);
      setError(missing ? "" : (e as Error).message);
      if (missing) setNotFound(true);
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

  if (notFound) return <p className="muted">{t("pageNotFound")}</p>;
  if (!issue) return error ? <ErrorNote error={error} /> : <Spinner />;

  const reportSame = () =>
    act(() => Api.createReport({
      category_id: issue.category_id, title: issue.title, description: issue.description, severity: issue.severity,
      lat: issue.lat, lng: issue.lng, photo_url: photo, language: lang, source: "form",
    }), t("reportAdded"));


  return (
    <article className="detail">
      <button className="link-btn small" onClick={() => nav(-1)}><Icon name="back" size={16} /> {t("back")}</button>
      <div className="detail-head">
        <span className="issue-no">{t("complaintNo")} {Number(issue.code.split("-").pop())}</span>
        <StatusBadge status={issue.status} />
        {issue.reopened_count > 0 && (
          <span className="muted small with-icon"><Icon name="reopen" size={14} /> {t("reopened")} ×{issue.reopened_count}</span>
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
        <nav className="crumbs small" aria-label={t("regionPagesLabel")}>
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
        <div><strong>{issue.resolved_votes}</strong><span>{t("votesFixed")}</span></div>
        <div><strong>{issue.unresolved_votes}</strong><span>{t("votesNotFixed")}</span></div>
      </div>

      <ErrorNote error={error} />
      {notice && <p className="hint">{notice}</p>}

      {user && issue.me ? (
        <div className="card">
          <p className="small">
            {t("yourVote")}: <strong>{issue.me.my_vote ? t(issue.me.my_vote === "resolved" ? "markResolved" : "markUnresolved") : "—"}</strong>
            {issue.me.my_vote_at && <span className="muted"> · {timeAgo(issue.me.my_vote_at, lang)}</span>}
          </p>
          <div className="quick-actions">
            <button className="btn good" onClick={() => act(() => Api.vote(issue.id, "resolved"))}><Icon name="check" size={18} /> {t("markResolved")}</button>
            <button className="btn ghost" onClick={() => act(() => Api.vote(issue.id, "unresolved"))}><Icon name="cross" size={18} /> {t("markUnresolved")}</button>
            {issue.me.can_withdraw && (
              <button className="btn danger-ghost" onClick={() => act(() => Api.withdraw(issue.me!.report_id), t("withdrawnNotice"))}>
                <Icon name="withdraw" size={18} /> {t("withdraw")}
              </button>
            )}
          </div>
          {issue.me.can_withdraw && (
            <p className="muted small">{t("withdrawUntil", { when: new Date(issue.me.can_withdraw_until).toLocaleString(`${lang}-IN`) })}</p>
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
      {allEvents && issue.timeline_next_cursor && (
        <button className="link-btn small" onClick={loadOlder} disabled={olderBusy}>
          {olderBusy ? t("loading") : t("showOlderEvents")}
        </button>
      )}
      <ol className="timeline">
        {(allEvents ? issue.timeline : issue.timeline.slice(-TIMELINE_PREVIEW)).map((e, i) => {
          const [icon, label, key] = EVENTS[e.type] || (["sparkle", null, false] as const);
          return (
            <li key={i} className={key ? "ev-key" : ""}>
              <span className="ev-icon"><Icon name={icon} size={18} /></span>
              <span>
                {label ? t(label) : e.type}
                {e.user_nick && <span className="muted small"> · @{e.user_nick}</span>}
              </span>
              <time dateTime={e.created_at} title={new Date(e.created_at).toLocaleString()}>{timeAgo(e.created_at, lang)}</time>
            </li>
          );
        })}
      </ol>
      {!allEvents && issue.timeline_total > TIMELINE_PREVIEW && (
        <button className="link-btn small" onClick={() => setAllEvents(true)}>
          {t("showAllEvents", { count: issue.timeline_total })}
        </button>
      )}

      {resp && <ResponsibleSection r={resp} />}
    </article>
  );
}


/** Who is responsible: the ward -> zone -> corporation posts for this category, and which one gets the mail.
 * Contact details are never shown; posts without a verified contact are marked so. */
function ResponsibleSection({ r }: { r: Responsible }) {
  const { t } = useApp();
  const badge = (s: Responsible["chain"][number]["contact_status"]) =>
    t(s === "verified" ? "contactVerified" : s === "demo" ? "contactDemo" : "contactNotVerified");
  return (
    <>
      <h3 className="eyebrow">{t("responsible")}</h3>
      {r.status === "no_ward" || r.status === "no_directory" ? (
        <p className="muted small">{t("noOfficeYet")}</p>
      ) : (
        <>
          <p className="muted small">
            {r.agency}{r.agency_helpline ? ` · ${t("helpline")} ${r.agency_helpline}` : ""}
          </p>
          <ol className="officers">
            {r.chain.map((s, i) => (
              <li key={i} className={s.recipient ? "recipient" : ""}>
                <strong>{s.title}</strong>
                {s.holder_name ? `, ${s.holder_name}` : ""}
                <span className="muted small"> · {s.office}</span>
                <span className={`contact-badge ${s.contact_status}`}>{badge(s.contact_status)}</span>
                {s.recipient && <span className="contact-badge to">{t("getsDigest")}</span>}
              </li>
            ))}
          </ol>
          {r.status === "needs_contact" && (
            <p className="muted small">{t("heldForReview")}</p>
          )}
        </>
      )}
    </>
  );
}
