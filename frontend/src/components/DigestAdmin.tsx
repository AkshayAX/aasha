import { useCallback, useEffect, useRef, useState } from "react";
import { Api, DigestPreview, MailBox } from "../api/client";
import { ErrorNote } from "./common";

type Kind = "daily" | "monthly";

/** Admin: preview who gets which digest, read the exact mail, queue a send, watch delivery. */
export default function DigestAdmin() {
  const [kind, setKind] = useState<Kind>("daily");
  const [preview, setPreview] = useState<DigestPreview | null>(null);
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [html, setHtml] = useState<string | null>(null);
  const [box, setBox] = useState<MailBox | null>(null);
  const [moreBusy, setMoreBusy] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  // Polling refreshes the first page of the outbox; once older pages are loaded it stops replacing them.
  const expanded = useRef(false);
  const refresh = useCallback(() => {
    if (expanded.current) return Promise.resolve();
    return Api.admin.outbox().then(setBox).catch((e) => setError(e.message));
  }, []);
  useEffect(() => {
    setPreview(null);
    setHtml(null);
    Api.admin.digestPreview(kind, query).then(setPreview).catch((e) => setError(e.message));
  }, [kind, query]);
  const morePreview = async () => {
    if (!preview?.next_cursor) return;
    try {
      const next = await Api.admin.digestPreview(kind, query, preview.next_cursor);
      setPreview((p) => p && { ...p, mails: [...p.mails, ...next.mails], next_cursor: next.next_cursor });
    } catch (e) {
      setError((e as Error).message);
    }
  };
  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 10000);
    return () => clearInterval(t);
  }, [refresh]);

  const run = async (again: boolean) => {
    setBusy(true);
    setError("");
    try {
      const r = await Api.admin.digestRun(kind, again);
      setNote(r.status === "queued" ? `Queued ${r.mails} mail(s). The mail worker sends them within a minute.`
        : "Already built for this period. Use “Send again” to build a fresh copy.");
      expanded.current = false; // after an action, show the newest mails again
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const sendNow = async (positionCode?: string) => {
    setBusy(true);
    setError("");
    setNote(positionCode ? "Sending…" : `Sending ${preview?.totals.mails ?? ""} mail(s), about one per second…`);
    try {
      const r = await Api.admin.digestSendNow(kind, positionCode);
      const failed = r.mails.filter((m) => m.status !== "sent");
      setNote(`Sent ${r.counts.sent} via ${r.transport}` +
        (failed.length ? `; ${failed.length} not sent: ${failed[0].error ?? failed[0].status}` : "."));
      expanded.current = false; // after an action, show the newest mails again
      refresh();
    } catch (e) {
      setNote("");
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const held = preview ? Object.entries(preview.held_for_review) : [];

  return (
    <div className="admin-card">
      <p className="muted small">
        Daily digest: each responsible post gets its open complaints. Monthly record: senior posts get last
        month's figures. Delivery: <strong>{box?.transport ?? "…"}</strong>
        {box?.transport === "outbox" && " (saved as .eml files, nothing is sent)"}.{" "}
        {box && (box.auto_send
          ? <>Automatic sending is <strong>on</strong>: daily at {box.daily_at} IST, monthly on day {box.monthly_day}.</>
          : <>Automatic sending is <strong>off</strong>: digests go out only when you send them here
            (<code>DIGEST_AUTO_SEND</code>).</>)}
      </p>
      <div className="row-actions">
        <select value={kind} onChange={(e) => setKind(e.target.value as Kind)} aria-label="Digest kind">
          <option value="daily">Daily digest (today)</option>
          <option value="monthly">Monthly record (last month)</option>
        </select>
        <button className="btn primary small" disabled={busy || !preview?.totals.mails} onClick={() => sendNow()}>
          Send all now
        </button>
        <button className="btn small" disabled={busy} onClick={() => run(false)}>Queue for worker</button>
        <button className="btn ghost small" disabled={busy} onClick={() => run(true)}>Queue again</button>
      </div>
      {note && <p className="notice small">{note}</p>}
      <ErrorNote error={error} />

      {preview && (
        <>
          <p className="small">
            <strong>{preview.totals.mails}</strong> mail(s), {preview.totals.issues} complaint(s) for {preview.period}
            {held.length > 0 && <> · held for review: {held.map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", ")}</>}
          </p>
          <form className="row-actions" onSubmit={(e) => { e.preventDefault(); setQuery(q.trim()); }}>
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a post, office or email"
                   aria-label="Find a recipient" />
            <button className="btn ghost small">Find</button>
            {query && <button type="button" className="link-btn small" onClick={() => { setQ(""); setQuery(""); }}>
              clear ({preview.matching ?? 0} found)</button>}
          </form>
          <table className="board">
            <thead><tr><th>Post</th><th>To</th><th>Complaints</th><th /></tr></thead>
            <tbody>
              {preview.mails.map((m) => (
                <tr key={m.position_code}>
                  <td><strong>{m.post}</strong><div className="muted small">{m.office}</div></td>
                  <td className="small">{m.to}{m.contact_status === "demo" && <span className="contact-badge demo">demo</span>}</td>
                  <td className="num">{m.issues}</td>
                  <td className="nowrap">
                    <button className="link-btn small" onClick={() =>
                      Api.admin.digestHtml(kind, m.position_code).then(setHtml).catch((e) => setError(e.message))}>
                      view
                    </button>{" · "}
                    <button className="link-btn small" disabled={busy} onClick={() => sendNow(m.position_code)}>
                      send now
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {preview.next_cursor && (
            <button className="btn ghost small load-more" onClick={morePreview}>
              Load more ({preview.mails.length} of {query ? preview.matching ?? "?" : preview.totals.mails})
            </button>
          )}
        </>
      )}
      {html && (
        <div className="mail-preview">
          <div className="row-actions"><strong className="small">Mail preview</strong>
            <button className="link-btn small" onClick={() => setHtml(null)}>close</button></div>
          <iframe title="Digest preview" sandbox="" srcDoc={html} />
        </div>
      )}

      {box && box.mails.length > 0 && (
        <>
          <h3 className="eyebrow">Outbox</h3>
          <table className="board">
            <thead><tr><th>Subject</th><th>Status</th><th /></tr></thead>
            <tbody>
              {box.mails.map((m) => (
                <tr key={m.id}>
                  <td className="small">{m.subject}<div className="muted">{m.to}</div></td>
                  <td className="small">
                    <span className={`contact-badge ${m.status === "sent" ? "verified" : m.status === "failed" ? "failed" : ""}`}>
                      {m.status}</span>
                    {m.last_error && <div className="muted" title={m.last_error}>{m.last_error.slice(0, 80)}</div>}
                  </td>
                  <td>{m.status === "failed" && (
                    <button className="link-btn small" onClick={() => Api.admin.retryMail(m.id).then(refresh)}>retry</button>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {box.mails_next_cursor && (
            <button className="btn ghost small load-more" disabled={moreBusy} onClick={async () => {
              setMoreBusy(true);
              try {
                expanded.current = true;
                const p = await Api.admin.outboxMails(box.mails_next_cursor!);
                setBox((b) => b && { ...b, mails: [...b.mails, ...p.items], mails_next_cursor: p.next_cursor });
              } catch (e) {
                setError((e as Error).message);
              } finally {
                setMoreBusy(false);
              }
            }}>{moreBusy ? "Loading…" : "Load more"}</button>
          )}
        </>
      )}
    </div>
  );
}
