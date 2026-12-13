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

function loadRazorpay(failure: string): Promise<void> {
  if (window.Razorpay) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.onload = () => resolve();
    s.onerror = () => reject(new Error(failure));
    document.body.appendChild(s);
  });
}

/** Donate: amount and details here; payment details are entered only in the payment provider's own window. */
export default function Support() {
  const { user, t, lang } = useApp();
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
      await loadRazorpay(t("payWindowFailed"));
      const rzp = new window.Razorpay!({
        key: o.key_id, order_id: o.order_id, amount: o.amount_paise, currency: "INR",
        name: cfg?.org.name || "Aasha", description: t("donationDesc", { receipt: o.receipt_number }),
        prefill: o.prefill, theme: { color: "#233d6b" },
        handler: async (r: { razorpay_payment_id: string; razorpay_order_id: string; razorpay_signature: string }) => {
          try {
            done(await Funds.checkout(o.donation_id, {
              payment_id: r.razorpay_payment_id, order_id: r.razorpay_order_id, signature: r.razorpay_signature }));
          } catch (err) {
            setError(t("yourReceipt", { error: (err as Error).message, receipt: o.receipt_number }));
          }
        },
        modal: { ondismiss: () => setBusy(false) },
      });
      rzp.on("payment.failed", () => setError(t("paymentFailed")));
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
      <span>{t(PAYMENT_MODE_NOTE[cfg.mode])}{cfg.mode === "test" && <> {t("testPayHint")}</>}</span>
    </p>
  );

  if (receipt) {
    return (
      <section className="support">
        {banner}
        <div className="page-head"><h2>{receipt.status === "paid" ? t("thankYou") : t("donation")}</h2></div>
        {receipt.status === "paid" ? (
          <p className="notice"><Icon name="check" size={18} /> {t("amountReceived", { amount: inr(receipt.amount) })}{" "}
            <Link to="/transparency">{t("viewLedger")}</Link></p>
        ) : (
          <p className="error-note">{receipt.failure_reason || `Status: ${receipt.status}`}</p>
        )}
        <dl className="receipt">
          <dt>{t("receipt")}</dt><dd>{receipt.receipt_number}</dd>
          <dt>{t("amount")}</dt><dd>{inr(receipt.amount)}</dd>
          <dt>{t("name")}</dt><dd>{receipt.name}</dd>
          {receipt.paid_at && <><dt>{t("date")}</dt><dd>{new Date(receipt.paid_at).toLocaleString(`${lang}-IN`)}</dd></>}
          {receipt.method && <><dt>{t("paidBy")}</dt><dd>{receipt.method.toUpperCase()}</dd></>}
          <dt>{t("receivedBy")}</dt><dd>{org.name || t("orgPending")}</dd>
          <dt>{t("tax")}</dt><dd>{org.tax_deductible ? t("taxEligible", { reg: org.registration_80g ?? "" })
            : t("taxNot")}</dd>
        </dl>
        <p className="muted small">{t("keepReceipt")}</p>
        <button className="btn ghost" onClick={() => { setReceipt(null); setParams({}); }}>{t("donateAgain")}</button>
      </section>
    );
  }

  return (
    <section className="support">
      {banner}
      <div className="page-head"><h2><Icon name="heart" size={22} /> {t("supportAasha")}</h2></div>
      <p>
        {t("supportIntro")} <Link to="/transparency">{t("viewLedger")}</Link>
      </p>
      {!org.tax_deductible && (
        <p className="muted small">
          {t("notDeductibleYet", { org: org.name || t("orgBeingRegistered") })}
        </p>
      )}

      {order ? (
        <div className="admin-card demo-checkout">
          <h3>{t("demoCheckout")}</h3>
          <p className="muted small">{t("demoCheckoutNote")}</p>
          <p>Pay <strong>{inr(order.amount_paise / 100)}</strong> · {order.receipt_number}</p>
          <div className="row-actions">
            <button className="btn primary" disabled={busy} onClick={async () => {
              setBusy(true);
              try { done(await Funds.demoPay(order.donation_id)); } catch (err) { setError((err as Error).message); }
              finally { setBusy(false); }
            }}>{t("simulatePayment")}</button>
            <button className="btn ghost" onClick={() => setOrder(null)}>{t("cancel")}</button>
          </div>
        </div>
      ) : (
        <form className="donate-form" onSubmit={submit}>
          <fieldset>
            <legend>{t("amount")}</legend>
            <div className="presets">
              {cfg.presets.map((p) => (
                <button type="button" key={p} className={`btn ${!custom && amount === p ? "primary" : "ghost"}`}
                  onClick={() => { setAmount(p); setCustom(""); }}>{inr(p)}</button>
              ))}
              <input type="number" inputMode="numeric" min={cfg.min_rupees} max={cfg.max_rupees} placeholder={t("otherAmount")}
                value={custom} onChange={(e) => setCustom(e.target.value)} aria-label={t("otherAmountLabel")} />
            </div>
          </fieldset>
          <label>{t("yourName")}
            <input required minLength={2} maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label>{t("emailForReceipt")}
            <input required type="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label className="check">
            <input type="checkbox" checked={showName} onChange={(e) => setShowName(e.target.checked)} />
            {t("showMyName")}
          </label>
          <label className="check">
            <input type="checkbox" required checked={indian} onChange={(e) => setIndian(e.target.checked)} />
            {t("indianSource")}
          </label>
          <ErrorNote error={error} />
          <button className="btn primary" disabled={busy || !(value >= cfg.min_rupees && value <= cfg.max_rupees)}>
            {t("donateAmount", { amount: value ? inr(value) : "" })}
          </button>
          <p className="muted small">
            {t("paymentNote", { min: inr(cfg.min_rupees), max: inr(cfg.max_rupees) })}
          </p>
        </form>
      )}
    </section>
  );
}
