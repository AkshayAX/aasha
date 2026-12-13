import { FormEvent, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Api, OtpSent } from "../api/client";
import { ErrorNote } from "../components/common";
import { Icon } from "../components/icons";
import { useApp } from "../state/AppContext";

export default function Login() {
  const { t, lang, setLang, setSession, languages } = useApp();
  const [language, setLanguage] = useState(lang);
  const nav = useNavigate();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [phone, setPhone] = useState("");
  const [realName, setRealName] = useState("");
  const [nickname, setNickname] = useState("");
  const [sent, setSent] = useState<OtpSent | null>(null);
  const otpSent = sent !== null;
  const setOtpSent = (on: boolean) => { if (!on) { setSent(null); setCode(""); } };
  const [demo, setDemo] = useState<{ numbers: string[]; code: string | null }>({ numbers: [], code: null });
  useEffect(() => {
    Api.authOptions().then((o) => setDemo({ numbers: o.demo_numbers, code: o.demo_code })).catch(() => undefined);
  }, []);
  const [wait, setWait] = useState(0);   // seconds until "resend" is allowed
  useEffect(() => {
    if (wait <= 0) return;
    const id = setTimeout(() => setWait((w) => w - 1), 1000);
    return () => clearTimeout(id);
  }, [wait]);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const sendCode = () => run(async () => {
    const res = mode === "login"
      ? await Api.login(phone)
      : await Api.register({ phone, real_name: realName, nickname, preferred_language: language });
    setSent(res);
    setWait(res.resend_after);
  });

  const requestOtp = (e: FormEvent) => {
    e.preventDefault();
    sendCode();
  };

  const verify = (e: FormEvent) => {
    e.preventDefault();
    run(async () => {
      const res = await Api.verify(phone, code);
      setSession(res.access_token, res.user);
      nav("/");
    });
  };

  return (
    <section className="auth card">
      <h2>{mode === "login" ? t("login") : t("register")}</h2>
      <div className="seg" role="tablist">
        {(["login", "register"] as const).map((m) => (
          <button key={m} role="tab" aria-selected={mode === m} className={mode === m ? "on" : ""}
                  onClick={() => { setMode(m); setOtpSent(false); setError(""); }}>
            {t(m)}
          </button>
        ))}
      </div>

      {!otpSent ? (
        <form onSubmit={requestOtp} className="stack">
          <label>
            {t("phone")}
            <div className="phone-input">
              <span>+91</span>
              <input inputMode="numeric" autoComplete="tel-national" required value={phone}
                     onChange={(e) => setPhone(e.target.value.replace(/[^\d]/g, "").slice(0, 10))} placeholder="98xxxxxxxx" />
            </div>
          </label>
          {mode === "register" && (
            <>
              <label>
                {t("realName")}
                <input required minLength={2} value={realName} onChange={(e) => setRealName(e.target.value)} autoComplete="name" />
              </label>
              <label>
                {t("nickname")}
                <input required pattern="[A-Za-z0-9_.]{3,24}" value={nickname} onChange={(e) => setNickname(e.target.value)}
                       placeholder="kengeri_kavya" />
              </label>
              <label>
                {t("language")}
                <select value={language} onChange={(e) => { setLanguage(e.target.value); setLang(e.target.value); }}>
                  {languages.map((l) => <option key={l.code} value={l.code}>{l.native} — {l.name}</option>)}
                </select>
              </label>
              <p className="muted small">
                {t("privacyNote")}
              </p>
            </>
          )}
          <button className="btn primary" disabled={busy || phone.length !== 10}>{t("sendOtp")}</button>
          {mode === "login" && demo.numbers.length > 0 && (
            <p className="muted small">{t("demoAccounts", { first: demo.numbers[0], last: demo.numbers[demo.numbers.length - 1], code: demo.code ?? "" })}</p>
          )}
        </form>
      ) : (
        <form onSubmit={verify} className="stack">
          <p className="muted small">
            {sent!.provider === "sns"
              ? t("smsSent", { phone: sent!.masked_phone, minutes: Math.round(sent!.expires_in / 60) })
              : t("codeReadyNoSms", { phone: sent!.masked_phone })}
          </p>
          <label>
            {t("otp")}
            <input inputMode="numeric" autoComplete="one-time-code" required maxLength={6} pattern="\d{6}" value={code}
                   onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} autoFocus />
          </label>
          {sent!.demo_code && <p className="hint">{t("demoCode", { code: sent!.demo_code })}</p>}
          <button className="btn primary" disabled={busy || code.length !== 6}>{t("verify")}</button>
          <button type="button" className="btn ghost small" disabled={busy || wait > 0} onClick={sendCode}>
            {wait > 0 ? t("resendIn", { seconds: wait }) : t("resend")}
          </button>
          <button type="button" className="btn ghost" onClick={() => setOtpSent(false)}><Icon name="back" size={18} /> {t("changeNumber")}</button>
        </form>
      )}
      <ErrorNote error={error} />
    </section>
  );
}
