import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Funds, inr, Ledger, PAYMENT_MODE_NOTE } from "../api/client";
import { ErrorNote, Spinner } from "../components/common";
import { Icon } from "../components/icons";
import { Key } from "../i18n";
import { useApp } from "../state/AppContext";

const SPEND_CATEGORIES = ["hosting", "ai", "sms", "email", "maps", "domain", "legal", "accounting", "design", "outreach",
  "payment_fees", "other"];
const spendKey = (c: string) => `spend${c.split("_").map((w) => w[0].toUpperCase() + w.slice(1)).join("")}` as Key;

/** The public ledger: every rupee received and spent. */
export default function Transparency() {
  const { t, lang } = useApp();
  const locale = `${lang}-IN`;
  const monthLabel = (m: string) => new Date(`${m}-01T00:00:00`).toLocaleDateString(locale, { month: "short", year: "numeric" });
  const [ledger, setLedger] = useState<Ledger | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { Funds.ledger().then(setLedger).catch((e) => setError(e.message)); }, []);
  const [busy, setBusy] = useState<"" | "donations" | "spending">("");

  // The ledger embeds the newest entries; older ones come a page at a time.
  const more = async (kind: "donations" | "spending") => {
    if (!ledger || busy) return;
    setBusy(kind);
    try {
      if (kind === "donations" && ledger.donations_next_cursor) {
        const p = await Funds.ledgerDonations(ledger.donations_next_cursor);
        setLedger((l) => l && { ...l, donations: [...l.donations, ...p.items], donations_next_cursor: p.next_cursor });
      } else if (kind === "spending" && ledger.spending_next_cursor) {
        const p = await Funds.ledgerSpending(ledger.spending_next_cursor);
        setLedger((l) => l && { ...l, spending: [...l.spending, ...p.items], spending_next_cursor: p.next_cursor });
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  };
  if (!ledger) return error ? <ErrorNote error={error} /> : <Spinner />;
  const { totals, org } = ledger;

  return (
    <section className="transparency">
      {ledger.mode !== "live" && (
        <p className="mode-banner" role="note"><Icon name="alert" size={16} /><span>{t(PAYMENT_MODE_NOTE[ledger.mode])}</span></p>
      )}
      <div className="page-head">
        <h2>{t("moneyInOut")}</h2>
        <a className="btn ghost small" href="/api/funds/ledger.csv" download><Icon name="download" size={16} /> CSV</a>
      </div>
      <p className="muted small">
        {t("ledgerIntro")}{" "}
        {org.name ? t("fundsHeldBy", { org: `${org.name}${org.registration ? ` (${org.registration})` : ""}` })
          : t("fundsHolderPending")}
      </p>

      <div className="tiles">
        <div className="tile"><span className="tile-label">{t("received")}</span><span className="tile-value">{inr(totals.received)}</span>
          <span className="tile-sub">{t("donationsCount", { count: totals.donations })}</span></div>
        <div className="tile"><span className="tile-label">{t("spent")}</span><span className="tile-value">{inr(totals.spent)}</span>
          <span className="tile-sub">{t("expensesCount", { count: totals.expenses })}</span></div>
        <div className="tile"><span className="tile-label">{t("balance")}</span><span className="tile-value">{inr(totals.balance)}</span>
          <span className="tile-sub">{t("receivedMinusSpent")}</span></div>
        <div className="tile"><span className="tile-label">{t("donors")}</span><span className="tile-value">{totals.donors}</span>
          <span className="tile-sub">{t("peopleCount", { count: totals.donors })}</span></div>
      </div>

      <p><Link className="btn primary" to="/support"><Icon name="heart" size={16} /> {t("supportAasha")}</Link></p>

      {ledger.months.length > 0 && (
        <>
          <h3 className="eyebrow">{t("byMonth")}</h3>
          <table className="board ledger">
            <thead><tr><th>{t("month")}</th><th className="num">{t("received")}</th><th className="num">{t("spent")}</th><th className="num">{t("donations")}</th></tr></thead>
            <tbody>
              {ledger.months.map((m) => (
                <tr key={m.month}><td>{monthLabel(m.month)}</td><td className="num">{inr(m.received)}</td>
                  <td className="num">{inr(m.spent)}</td><td className="num">{m.donations}</td></tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      <h3 className="eyebrow">{t("spending")}</h3>
      {ledger.spending.length === 0 ? <p className="muted">{t("nothingSpent")}</p> : (
        <table className="board ledger">
          <thead><tr><th>{t("date")}</th><th>{t("what")}</th><th>{t("paidTo")}</th><th className="num">{t("amount")}</th><th>{t("invoice")}</th></tr></thead>
          <tbody>
            {ledger.spending.map((s) => (
              <tr key={s.id} className={s.voided ? "voided" : ""}>
                <td>{new Date(s.date).toLocaleDateString(locale)}</td>
                <td>{SPEND_CATEGORIES.includes(s.category) ? t(spendKey(s.category)) : s.category}: {s.description}
                  {s.voided && <div className="small">{t("voidReason", { reason: s.void_reason ?? "" })}</div>}</td>
                <td>{s.payee}</td>
                <td className="num">{inr(s.amount)}</td>
                <td>{s.proof_url ? <a href={s.proof_url} target="_blank" rel="noopener noreferrer">{t("view")}</a> : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {ledger.spending_next_cursor && (
        <button className="btn ghost small load-more" onClick={() => more("spending")} disabled={busy !== ""}>
          {busy === "spending" ? t("loading") : t("loadMore")}
        </button>
      )}

      <h3 className="eyebrow">{t("donations")}</h3>
      {ledger.donations.length === 0 ? <p className="muted">{t("noDonationsYet")} <Link to="/support">{t("beFirst")}</Link></p> : (
        <table className="board ledger">
          <thead><tr><th>{t("date")}</th><th>{t("from")}</th><th className="num">{t("amount")}</th><th>{t("receipt")}</th></tr></thead>
          <tbody>
            {ledger.donations.map((d) => (
              <tr key={d.receipt_number}><td>{new Date(d.date).toLocaleDateString(locale)}</td>
                <td>{d.name ?? t("anonymous")}</td><td className="num">{inr(d.amount)}</td>
                <td className="small">{d.receipt_number}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      {ledger.donations_next_cursor && (
        <button className="btn ghost small load-more" onClick={() => more("donations")} disabled={busy !== ""}>
          {busy === "donations" ? t("loading") : t("loadMore")}
        </button>
      )}
      <p className="muted small">{t("ledgerUpdated", { when: new Date(ledger.updated_at).toLocaleString(locale) })}</p>
    </section>
  );
}
