import { FormEvent, useCallback, useEffect, useState } from "react";
import { Funds, inr, Ledger } from "../api/client";
import { usePaged } from "../state/usePaged";
import { ErrorNote } from "./common";

/** Admin: record spending (with the invoice link), void mistakes with a reason, see donations with donor details. */
export default function FundsAdmin() {
  const [ledger, setLedger] = useState<Ledger | null>(null);
  const donationList = usePaged((cursor) => Funds.adminDonations(cursor), []);
  // Expenses: first page from the ledger, older ones via the paged spending endpoint.
  const [moreSpending, setMoreSpending] = useState(false);
  const loadMoreSpending = async () => {
    if (!ledger?.spending_next_cursor || moreSpending) return;
    setMoreSpending(true);
    try {
      const p = await Funds.ledgerSpending(ledger.spending_next_cursor);
      setLedger((l) => l && { ...l, spending: [...l.spending, ...p.items], spending_next_cursor: p.next_cursor });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setMoreSpending(false);
    }
  };
  const donations = donationList.items ?? [];
  const [categories, setCategories] = useState<string[]>([]);
  const [provider, setProvider] = useState("");
  const [mode, setMode] = useState("");
  const [webhooks, setWebhooks] = useState(false);
  const [form, setForm] = useState({ spent_on: new Date().toISOString().slice(0, 10), category: "hosting",
    description: "", payee: "", amount_rupees: "", proof_url: "" });
  const [error, setError] = useState("");
  const [note, setNote] = useState("");

  const refresh = useCallback(() => {
    Funds.ledger().then(setLedger).catch((e) => setError(e.message));
    void donationList.reload();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    refresh();
    Funds.adminSummary().then((s) => {
      setCategories(s.categories); setProvider(s.provider); setMode(s.mode); setWebhooks(s.webhooks);
    }).catch(() => {});
  }, [refresh]);

  const add = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      await Funds.addSpending({ ...form, amount_rupees: Number(form.amount_rupees), proof_url: form.proof_url || null });
      setNote("Expense recorded. It is public in the ledger now.");
      setForm({ ...form, description: "", payee: "", amount_rupees: "", proof_url: "" });
      refresh();
    } catch (err) {
      setError((err as Error).message);
    }
  };
  const voidEntry = async (id: number) => {
    const reason = window.prompt("Why is this entry void? (shown publicly)");
    if (!reason) return;
    try { await Funds.voidSpending(id, reason); refresh(); } catch (err) { setError((err as Error).message); }
  };
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  return (
    <div className="admin-card">
      <p className="muted small">
        Payments: <strong>{provider}</strong>, <strong>{mode}</strong> mode
        {mode === "demo" && " (simulated, development only)"}
        {mode === "test" && ` (no money moves; webhooks ${webhooks ? "on" : "off, payments confirmed by lookup"})`}.
        {" "}Each mode has its own ledger.{" "}
        {ledger && <>Received {inr(ledger.totals.received)} · spent {inr(ledger.totals.spent)} · balance{" "}
          {inr(ledger.totals.balance)}.</>} Entries can't be edited or deleted, only voided with a public reason.
      </p>
      <form className="spend-form" onSubmit={add}>
        <input type="date" required value={form.spent_on} onChange={set("spent_on")} aria-label="Date spent" />
        <select value={form.category} onChange={set("category")} aria-label="Category">
          {categories.map((c) => <option key={c} value={c}>{c.replace("_", " ")}</option>)}
        </select>
        <input required minLength={3} placeholder="What for (e.g. Cloud server, December)" value={form.description}
          onChange={set("description")} />
        <input required minLength={2} placeholder="Paid to" value={form.payee} onChange={set("payee")} />
        <input required type="number" min="0.01" step="0.01" placeholder="Amount ₹" value={form.amount_rupees}
          onChange={set("amount_rupees")} />
        <input type="url" pattern="https://.*" placeholder="Invoice link (https://…)" value={form.proof_url}
          onChange={set("proof_url")} />
        <button className="btn small primary">Add expense</button>
      </form>
      {note && <p className="notice small">{note}</p>}
      <ErrorNote error={error} />

      {ledger && ledger.spending.length > 0 && (
        <table className="board">
          <thead><tr><th>Expense</th><th className="num">Amount</th><th /></tr></thead>
          <tbody>
            {ledger.spending.map((s) => (
              <tr key={s.id} className={s.voided ? "voided" : ""}>
                <td className="small">{s.date} · {s.description} · {s.payee}{s.voided && ` (void: ${s.void_reason})`}</td>
                <td className="num">{inr(s.amount)}</td>
                <td>{!s.voided && <button className="link-btn small" onClick={() => voidEntry(s.id)}>void</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {ledger?.spending_next_cursor && (
        <button className="btn ghost small load-more" onClick={loadMoreSpending} disabled={moreSpending}>
          {moreSpending ? "Loading…" : "Load more"}
        </button>
      )}

      {donations.length > 0 && (
        <>
          <h3 className="eyebrow">Donations (private details)</h3>
          <table className="board">
            <thead><tr><th>Receipt</th><th>Donor</th><th className="num">Amount</th><th>Status</th></tr></thead>
            <tbody>
              {donations.map((d) => (
                <tr key={d.id}>
                  <td className="small">{d.receipt_number}<div className="muted">{new Date(d.created_at).toLocaleString()}</div></td>
                  <td className="small">{d.name}<div className="muted">{d.email}</div></td>
                  <td className="num">{inr(d.amount)}</td>
                  <td className="small">{d.status}{d.failure_reason && <div className="muted">{d.failure_reason}</div>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {donationList.hasMore && (
            <button className="btn ghost small load-more" onClick={donationList.loadMore} disabled={donationList.loading}>
              {donationList.loading ? "Loading…" : "Load more"}
            </button>
          )}
        </>
      )}
    </div>
  );
}
