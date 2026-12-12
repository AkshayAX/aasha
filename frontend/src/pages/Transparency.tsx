import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Funds, inr, Ledger, PAYMENT_MODE_NOTE } from "../api/client";
import { ErrorNote, Spinner } from "../components/common";
import { Icon } from "../components/icons";

const CATEGORY: Record<string, string> = {
  hosting: "Hosting", ai: "AI services", sms: "SMS (login codes)", email: "Email", maps: "Maps", domain: "Domain",
  legal: "Legal", accounting: "Accounting", design: "Design", outreach: "Outreach", payment_fees: "Payment fees",
  other: "Other",
};

const monthLabel = (m: string) => new Date(`${m}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "numeric" });

/** The public ledger: every rupee received and spent. */
export default function Transparency() {
  const [ledger, setLedger] = useState<Ledger | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { Funds.ledger().then(setLedger).catch((e) => setError(e.message)); }, []);
  if (!ledger) return error ? <ErrorNote error={error} /> : <Spinner />;
  const { totals, org } = ledger;

  return (
    <section className="transparency">
      {ledger.mode !== "live" && (
        <p className="mode-banner" role="note"><Icon name="alert" size={16} /><span>{PAYMENT_MODE_NOTE[ledger.mode]}</span></p>
      )}
      <div className="page-head">
        <h2>Money in, money out</h2>
        <a className="btn ghost small" href="/api/funds/ledger.csv" download><Icon name="download" size={16} /> CSV</a>
      </div>
      <p className="muted small">
        Aasha runs only on public donations. Every donation and every expense is listed here, with the invoice for
        each expense. Entries are never deleted: a mistaken entry is marked void, with the reason.{" "}
        {org.name ? `Funds are held by ${org.name}${org.registration ? ` (${org.registration})` : ""}.`
          : "A registered non-profit to hold the funds is being set up."}
      </p>

      <div className="tiles">
        <div className="tile"><span className="tile-label">Received</span><span className="tile-value">{inr(totals.received)}</span>
          <span className="tile-sub">{totals.donations} donation{totals.donations === 1 ? "" : "s"}</span></div>
        <div className="tile"><span className="tile-label">Spent</span><span className="tile-value">{inr(totals.spent)}</span>
          <span className="tile-sub">{(() => { const n = ledger.spending.filter((s) => !s.voided).length;
            return `${n} expense${n === 1 ? "" : "s"}`; })()}</span></div>
        <div className="tile"><span className="tile-label">Balance</span><span className="tile-value">{inr(totals.balance)}</span>
          <span className="tile-sub">received − spent</span></div>
        <div className="tile"><span className="tile-label">Donors</span><span className="tile-value">{totals.donors}</span>
          <span className="tile-sub">{totals.donors === 1 ? "person" : "people"}</span></div>
      </div>

      <p><Link className="btn primary" to="/support"><Icon name="heart" size={16} /> Support Aasha</Link></p>

      {ledger.months.length > 0 && (
        <>
          <h3 className="eyebrow">By month</h3>
          <table className="board ledger">
            <thead><tr><th>Month</th><th className="num">Received</th><th className="num">Spent</th><th className="num">Donations</th></tr></thead>
            <tbody>
              {ledger.months.map((m) => (
                <tr key={m.month}><td>{monthLabel(m.month)}</td><td className="num">{inr(m.received)}</td>
                  <td className="num">{inr(m.spent)}</td><td className="num">{m.donations}</td></tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      <h3 className="eyebrow">Spending</h3>
      {ledger.spending.length === 0 ? <p className="muted">Nothing spent yet.</p> : (
        <table className="board ledger">
          <thead><tr><th>Date</th><th>What</th><th>Paid to</th><th className="num">Amount</th><th>Invoice</th></tr></thead>
          <tbody>
            {ledger.spending.map((s) => (
              <tr key={s.id} className={s.voided ? "voided" : ""}>
                <td>{new Date(s.date).toLocaleDateString("en-IN")}</td>
                <td>{CATEGORY[s.category] ?? s.category}: {s.description}
                  {s.voided && <div className="small">Void: {s.void_reason}</div>}</td>
                <td>{s.payee}</td>
                <td className="num">{inr(s.amount)}</td>
                <td>{s.proof_url ? <a href={s.proof_url} target="_blank" rel="noopener noreferrer">view</a> : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h3 className="eyebrow">Donations</h3>
      {ledger.donations.length === 0 ? <p className="muted">No donations yet. <Link to="/support">Be the first.</Link></p> : (
        <table className="board ledger">
          <thead><tr><th>Date</th><th>From</th><th className="num">Amount</th><th>Receipt</th></tr></thead>
          <tbody>
            {ledger.donations.map((d) => (
              <tr key={d.receipt_number}><td>{new Date(d.date).toLocaleDateString("en-IN")}</td>
                <td>{d.name ?? "Anonymous"}</td><td className="num">{inr(d.amount)}</td>
                <td className="small">{d.receipt_number}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="muted small">Updated {new Date(ledger.updated_at).toLocaleString()}. Donor emails are never published.</p>
    </section>
  );
}
