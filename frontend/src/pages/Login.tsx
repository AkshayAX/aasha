import { FormEvent, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Api } from "../api/client";
import { ErrorNote } from "../components/common";
import { Icon } from "../components/icons";
import { useApp } from "../state/AppContext";

export default function Login() {
  const { t, lang, setLang, setSession, languages, tx } = useApp();
  const [language, setLanguage] = useState(lang);
  const nav = useNavigate();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [phone, setPhone] = useState("");
  const [realName, setRealName] = useState("");
  const [nickname, setNickname] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  const [demoCode, setDemoCode] = useState<string | null>(null);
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

  const requestOtp = (e: FormEvent) => {
    e.preventDefault();
    run(async () => {
      const res = mode === "login"
        ? await Api.login(phone)
        : await Api.register({ phone, real_name: realName, nickname, preferred_language: language });
      setDemoCode(res.demo_code);
      setOtpSent(true);
    });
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
                {tx({
                  en: "Your phone and name stay private. Only your nickname is shown publicly. You can change your language any time.",
                  kn: "ನಿಮ್ಮ ಫೋನ್ ಮತ್ತು ಹೆಸರು ಖಾಸಗಿ. ಸಾರ್ವಜನಿಕವಾಗಿ ಅಡ್ಡಹೆಸರು ಮಾತ್ರ ಕಾಣುತ್ತದೆ. ಭಾಷೆಯನ್ನು ಯಾವಾಗ ಬೇಕಾದರೂ ಬದಲಾಯಿಸಬಹುದು.",
                  hi: "आपका फ़ोन और नाम निजी रहेगा। सार्वजनिक रूप से केवल उपनाम दिखेगा। भाषा कभी भी बदल सकते हैं।",
                })}
              </p>
            </>
          )}
          <button className="btn primary" disabled={busy || phone.length !== 10}>{t("sendOtp")}</button>
          {mode === "login" && (
            <p className="muted small">Demo accounts: 9000000001 – 9000000004 (OTP 123456)</p>
          )}
        </form>
      ) : (
        <form onSubmit={verify} className="stack">
          <label>
            {t("otp")} (+91 {phone})
            <input inputMode="numeric" autoComplete="one-time-code" required value={code} onChange={(e) => setCode(e.target.value)} autoFocus />
          </label>
          {demoCode && <p className="hint">Demo mode — your OTP is <strong className="mono">{demoCode}</strong></p>}
          <button className="btn primary" disabled={busy || code.length < 4}>{t("verify")}</button>
          <button type="button" className="btn ghost" onClick={() => setOtpSent(false)}><Icon name="back" size={18} /> {t("changeNumber")}</button>
        </form>
      )}
      <ErrorNote error={error} />
    </section>
  );
}
