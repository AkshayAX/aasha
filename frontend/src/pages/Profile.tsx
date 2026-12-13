import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { LanguageNote } from "../components/common";
import { Leaderboard, MyRewards } from "../components/Rewards";
import { Icon } from "../components/icons";
import { InstallCard } from "../pwa";
import { useApp } from "../state/AppContext";
import { Theme, useTheme } from "../state/theme";
import { browserHasVoice, browserSttSupported, chosenBrowserVoice, onVoicesChanged, pickVoice, setBrowserVoice, speak, voiceGender, voicesFor } from "../voice/speech";

const ENGINE_LABEL: Record<string, string> = {
  browser: "",   // translated: engineBrowser
  gemini: "Google Gemini",
  sarvam: "Sarvam AI (Indic)",
  openai: "OpenAI-compatible",
};

export default function Profile() {
  const { t, user, setSession, lang, setLang, voice, sttChoice, setVoice, config, languages } = useApp();
  const [theme, setTheme] = useTheme();
  const [, voicesLoaded] = useState(0);
  useEffect(() => onVoicesChanged(() => voicesLoaded((n) => n + 1)), []);

  return (
    <section className="stack">
      {user ? (
        <div className="card profile">
          <div className="avatar" aria-hidden>{user.nickname.slice(0, 1).toUpperCase()}</div>
          <div className="profile-info">
            <h2>@{user.nickname}</h2>
            <p className="muted small">{user.real_name} · {user.phone} ({t("private")})</p>
            <p><strong className="figure">{user.reputation}</strong> {t("reputation")}</p>
          </div>
          <div className="profile-actions">
            {user.role === "admin" && <Link className="btn small" to="/admin"><Icon name="lock" size={16} /> Admin</Link>}
            <button className="btn ghost small" onClick={() => setSession(null, null)}>{t("logout")}</button>
          </div>
        </div>
      ) : (
        <div className="card center">
          <Link className="btn primary" to="/login">{t("login")} / {t("register")}</Link>
        </div>
      )}

      {user && <MyRewards />}

      <InstallCard />

      <div className="card stack">
        <h3 style={{ margin: 0 }}>{t("voiceSettings")}</h3>
        <label>
          {t("language")}
          <select value={lang} onChange={(e) => setLang(e.target.value)}>
            {languages.map((l) => <option key={l.code} value={l.code}>{l.native} — {l.name}</option>)}
          </select>
        </label>
        <LanguageNote />
        <label>
          {t("appearance")}
          <select value={theme} onChange={(e) => setTheme(e.target.value as Theme)}>
            <option value="system">{t("themeSystem")}</option>
            <option value="light">{t("themeLight")}</option>
            <option value="dark">{t("themeDark")}</option>
          </select>
        </label>
        <label>
          {t("speechInput")}
          <select value={sttChoice} onChange={(e) => setVoice({ stt: e.target.value === "auto" ? "" : e.target.value })}>
            <option value="auto">{t("engineAuto")}</option>
            {(config?.stt.options || ["browser"]).map((o) => <option key={o} value={o}>{(o === "browser" ? t("engineBrowser") : ENGINE_LABEL[o]) || o}</option>)}
          </select>
        </label>
        {sttChoice === "auto" && <p className="muted small">{t("engineAutoNote")}</p>}
        {voice.stt === "browser" && !browserSttSupported() && (
          <p className="error small">{t("noBrowserStt")}</p>
        )}
        <label>
          {t("speechOutput")}
          <select value={voice.tts} onChange={(e) => setVoice({ tts: e.target.value })}>
            {(config?.tts.options || ["browser"]).map((o) => <option key={o} value={o}>{(o === "browser" ? t("engineBrowser") : ENGINE_LABEL[o]) || o}</option>)}
          </select>
        </label>
        {voice.tts === "browser" && browserHasVoice(lang) && <BrowserVoicePicker lang={lang} />}
        {voice.tts === "browser" && !browserHasVoice(lang) && (
          <p className="muted small">{t("noBrowserVoice")}</p>
        )}
        <label className="toggle">
          <input type="checkbox" checked={voice.autoSpeak} onChange={(e) => setVoice({ autoSpeak: e.target.checked })} /> {t("autoSpeak")}
        </label>
        <label className="toggle">
          <input type="checkbox" checked={voice.bargeIn} onChange={(e) => setVoice({ bargeIn: e.target.checked })} /> {t("bargeIn")}
        </label>
        <p className="muted small">{t("headphonesTip")}</p>
        <button className="btn ghost small" onClick={() => speak(t("greet"), lang, voice.tts)}><Icon name="speaker" size={16} /> {t("testVoice")}</button>
        {config && (
          <p className="muted small">
            {config.llm.available ? t("understandingAi", { provider: config.llm.provider, model: config.llm.model }) : t("understandingRules")}
            {config.llm.last_error && <> {t("lastAiError", { error: config.llm.last_error.slice(0, 120) })}</>}
          </p>
        )}
      </div>

      <Leaderboard />
    </section>
  );
}

function BrowserVoicePicker({ lang }: { lang: string }) {
  const [choice, setChoice] = useState(() => chosenBrowserVoice(lang));
  useEffect(() => setChoice(chosenBrowserVoice(lang)), [lang]);
  const { t } = useApp();
  const voices = voicesFor(lang);
  const auto = pickVoice(lang);
  const label = (v: SpeechSynthesisVoice) => {
    const g = voiceGender(v);
    return `${v.name} (${v.lang})${g === "unknown" ? "" : ` · ${t(g)}`}`;
  };
  return (
    <label>
      {t("voice")}
      <select value={choice} onChange={(e) => { setBrowserVoice(lang, e.target.value); setChoice(e.target.value); }}>
        <option value="">{t("automatic")}{auto && !choice ? ` (${auto.name})` : ""}</option>
        {voices.map((v) => <option key={v.voiceURI} value={v.voiceURI}>{label(v)}</option>)}
      </select>
    </label>
  );
}
