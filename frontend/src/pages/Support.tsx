import { FormEvent, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { DonationOrder, DonationReceipt, Funds, FundsConfig, inr, PAYMENT_MODE_NOTE } from "../api/client";
import { ErrorNote, Spinner } from "../components/common";
import { Icon } from "../components/icons";
import { useApp } from "../state/AppContext";

declare global {
  interface Window {
    Razorpay?: new (options: Record<string, unknown>) => { open: () => void; on: (e: string, f: (r: unknown) => void) => void };
  }
}

function loadRazorpay(): Promise<void> {
  if (window.Razorpay) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.onload = () => resolve();
    s.onerror = () => reject(new Error("Could not load the payment window. Check your connection."));
    document.body.appendChild(s);
  });
}

/** Donate: amount and details here; payment details are entered only in the payment provider's own window. */
export default function Support() {
  const { user } = useApp();
  const [params, setParams] = useSearchParams();
  const [cfg, setCfg] = useState<FundsConfig | null>(null);
  const [amount, setAmount] = useState(500);
  const [custom, setCustom] = useState("");
  const [name, setName] = useState(user?.real_name ?? "");
  const [email, setEmail] = useState("");
  const [showName, setShowName] = useState(false);
  const [indian, setIndian] = useState(false);
  const [order, setOrder] = useState<DonationOrder | null>(null);
  const [receipt, setReceipt] = useState<DonationReceipt | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    Funds.config().then(setCfg).catch((e) => setError(e.message));
    const id = params.get("receipt");
    if (id) Funds.receipt(id).then(setReceipt).catch(() => {});
  }, [params]);

  const value = custom ? Number(custom) : amount;
  const done = (r: DonationReceipt) => {
    setReceipt(r);
    setOrder(null);
    setParams({ receipt: r.id }, { replace: true });
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const o = await Funds.donate({ amount_rupees: value, name, email, show_name: showName, indian_declaration: indian });
      if (o.provider === "demo") {
        setOrder(o);
        return;
      }
      await loadRazorpay();
      const rzp = new window.Razorpay!({
        key: o.key_id, order_id: o.order_id, amount: o.amount_paise, currency: "INR",
        name: cfg?.org.name || "Aasha", description: `Donation ${o.receipt_number}`,
        prefill: o.prefill, theme: { color: "#233d6b" },
        handler: async (r: { razorpay_payment_id: string; razorpay_order_id: string; razorpay_signature: string }) => {
          try {
            done(await Funds.checkout(o.donation_id, {
              payment_id: r.razorpay_payment_id, order_id: r.razorpay_order_id, signature: r.razorpay_signature }));
          } catch (err) {
            setError(`${(err as Error).message} Your receipt: ${o.receipt_number}.`);
          }
        },
        modal: { ondismiss: () => setBusy(false) },
      });
      rzp.on("payment.failed", () => setError("The payment did not go through. You were not charged; try again."));
      rzp.open();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  if (!cfg) return error ? <ErrorNote error={error} /> : <Spinner />;
  const org = cfg.org;
  const banner = cfg.mode !== "live" && (
    <p className="mode-banner" role="note">
      <Icon name="alert" size={16} />
      <span>{PAYMENT_MODE_NOTE[cfg.mode]}
        {cfg.mode === "test" && <> To pay: choose <strong>Netbanking</strong>, any bank, then <strong>Success</strong>{" "}
          (or Failure) on Razorpay's demo bank page. A Razorpay test card, or the UPI ID <code>success@razorpay</code>{" "}
          where UPI is offered, also work.</>}</span>
    </p>
  );

  if (receipt) {
    return (
      <section className="support">
        {banner}
        <div className="page-head"><h2>{receipt.status === "paid" ? "Thank you" : "Donation"}</h2></div>
        {receipt.status === "paid" ? (
          <p className="notice"><Icon name="check" size={18} /> {inr(receipt.amount)} received. It now appears in the{" "}
            <Link to="/transparency">public ledger</Link>, along with how it is spent.</p>
        ) : (
          <p className="error-note">{receipt.failure_reason || `Status: ${receipt.status}`}</p>
        )}
        <dl className="receipt">
          <dt>Receipt</dt><dd>{receipt.receipt_number}</dd>
          <dt>Amount</dt><dd>{inr(receipt.amount)}</dd>
          <dt>Name</dt><dd>{receipt.name}</dd>
          {receipt.paid_at && <><dt>Date</dt><dd>{new Date(receipt.paid_at).toLocaleString()}</dd></>}
          {receipt.method && <><dt>Paid by</dt><dd>{receipt.method.toUpperCase()}</dd></>}
          <dt>Received by</dt><dd>{org.name || "Aasha (registration in progress)"}</dd>
          <dt>Tax</dt><dd>{org.tax_deductible ? `Eligible under section 80G (${org.registration_80g})`
            : "Not tax-deductible: no 80G registration yet"}</dd>
        </dl>
        <p className="muted small">Keep this page's address to see your receipt again.</p>
        <button className="btn ghost" onClick={() => { setReceipt(null); setParams({}); }}>Donate again</button>
      </section>
    );
  }

  return (
    <section className="support">
      {banner}
      <div className="page-head"><h2><Icon name="heart" size={22} /> Support Aasha</h2></div>
      <p>
        Aasha is run on public donations: no ads, no selling data, no government or party funding. Every rupee
        received and every rupee spent is listed in the <Link to="/transparency">public ledger</Link>.
      </p>
      {!org.tax_deductible && (
        <p className="muted small">
          {org.name ? `${org.name}` : "Aasha is being registered as a non-profit"}; donations are not
          tax-deductible yet (no 80G registration).
        </p>
      )}

      {order ? (
        <div className="admin-card demo-checkout">
          <h3>Demo checkout</h3>
          <p className="muted small">This is the development payment simulator: no money moves. In production this
            step is the payment provider's own window (UPI, card or netbanking).</p>
          <p>Pay <strong>{inr(order.amount_paise / 100)}</strong> · {order.receipt_number}</p>
          <div className="row-actions">
            <button className="btn primary" disabled={busy} onClick={async () => {
              setBusy(true);
              try { done(await Funds.demoPay(order.donation_id)); } catch (err) { setError((err as Error).message); }
              finally { setBusy(false); }
            }}>Simulate successful payment</button>
            <button className="btn ghost" onClick={() => setOrder(null)}>Cancel</button>
          </div>
        </div>
      ) : (
        <form className="donate-form" onSubmit={submit}>
          <fieldset>
            <legend>Amount</legend>
            <div className="presets">
              {cfg.presets.map((p) => (
                <button type="button" key={p} className={`btn ${!custom && amount === p ? "primary" : "ghost"}`}
                  onClick={() => { setAmount(p); setCustom(""); }}>{inr(p)}</button>
              ))}
              <input type="number" inputMode="numeric" min={cfg.min_rupees} max={cfg.max_rupees} placeholder="Other ₹"
                value={custom} onChange={(e) => setCustom(e.target.value)} aria-label="Other amount in rupees" />
            </div>
          </fieldset>
          <label>Your name
            <input required minLength={2} maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label>Email (for your receipt; never shown publicly)
            <input required type="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label className="check">
            <input type="checkbox" checked={showName} onChange={(e) => setShowName(e.target.checked)} />
            Show my name in the public ledger (otherwise “Anonymous”)
          </label>
          <label className="check">
            <input type="checkbox" required checked={indian} onChange={(e) => setIndian(e.target.checked)} />
            I am an Indian citizen and this money is from an Indian source. (By law, Aasha can't accept foreign
            contributions; foreign payments are refunded.)
          </label>
          <ErrorNote error={error} />
          <button className="btn primary" disabled={busy || !(value >= cfg.min_rupees && value <= cfg.max_rupees)}>
            Donate {value ? inr(value) : ""}
          </button>
          <p className="muted small">
            Payment by UPI, card or netbanking in {cfg.provider === "razorpay" ? "Razorpay's" : "the provider's"} secure
            window; Aasha never sees your payment details. ₹{cfg.min_rupees} to ₹{cfg.max_rupees.toLocaleString("en-IN")}.
          </p>
        </form>
      )}
    </section>
  );
}
