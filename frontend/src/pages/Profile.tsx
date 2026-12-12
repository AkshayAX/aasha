import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Api } from "../api/client";
import { LanguageNote } from "../components/common";
import { Icon } from "../components/icons";
import { useApp } from "../state/AppContext";
import { browserHasVoice, browserSttSupported, chosenBrowserVoice, onVoicesChanged, pickVoice, setBrowserVoice, speak, voiceGender, voicesFor } from "../voice/speech";

const ENGINE_LABEL: Record<string, string> = {
  browser: "Browser (free, built-in)",
  gemini: "Google Gemini",
  sarvam: "Sarvam AI (Indic)",
  openai: "OpenAI-compatible",
};

export default function Profile() {
  const { t, user, setSession, lang, setLang, voice, setVoice, config, languages } = useApp();
  const [board, setBoard] = useState<{ nickname: string; reputation: number }[]>([]);
  const [, voicesLoaded] = useState(0);
  useEffect(() => onVoicesChanged(() => voicesLoaded((n) => n + 1)), []);

  useEffect(() => {
    Api.leaderboard().then(setBoard).catch(() => undefined);
  }, [user]);

  return (
    <section className="stack">
      {user ? (
        <div className="card profile">
          <div className="avatar" aria-hidden>{user.nickname.slice(0, 1).toUpperCase()}</div>
          <div>
            <h2>@{user.nickname}</h2>
            <p className="muted small">{user.real_name} · {user.phone} ({lang === "kn" ? "ಖಾಸಗಿ" : "private"})</p>
            <p><strong className="figure">{user.reputation}</strong> {t("reputation")}</p>
            <p className="muted small">+10 new issue · +5 confirming one · +2 verifying its status</p>
          </div>
          {user.role === "admin" && <Link className="btn small" to="/admin"><Icon name="lock" size={16} /> Admin</Link>}
          <button className="btn ghost small" onClick={() => setSession(null, null)}>{t("logout")}</button>
        </div>
      ) : (
        <div className="card center">
          <Link className="btn primary" to="/login">{t("login")} / {t("register")}</Link>
        </div>
      )}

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
          {t("speechInput")}
          <select value={voice.stt} onChange={(e) => setVoice({ stt: e.target.value })}>
            {(config?.stt.options || ["browser"]).map((o) => <option key={o} value={o}>{ENGINE_LABEL[o] || o}</option>)}
          </select>
        </label>
        {voice.stt === "browser" && !browserSttSupported() && (
          <p className="error small">This browser lacks built-in speech recognition — use Chrome/Edge, or a server engine.</p>
        )}
        <label>
          {t("speechOutput")}
          <select value={voice.tts} onChange={(e) => setVoice({ tts: e.target.value })}>
            {(config?.tts.options || ["browser"]).map((o) => <option key={o} value={o}>{ENGINE_LABEL[o] || o}</option>)}
          </select>
        </label>
        {voice.tts === "browser" && browserHasVoice(lang) && <BrowserVoicePicker lang={lang} />}
        {voice.tts === "browser" && !browserHasVoice(lang) && (
          <p className="muted small">No voice for this language is installed in this browser; replies may sound off. A server voice engine fixes this.</p>
        )}
        <label className="toggle">
          <input type="checkbox" checked={voice.autoSpeak} onChange={(e) => setVoice({ autoSpeak: e.target.checked })} /> {t("autoSpeak")}
        </label>
        <label className="toggle">
          <input type="checkbox" checked={voice.bargeIn} onChange={(e) => setVoice({ bargeIn: e.target.checked })} /> {t("bargeIn")}
        </label>
        <p className="muted small">Works best with headphones; on loud speakers Aasha may hear herself. The Stop button and Esc always work.</p>
        <button className="btn ghost small" onClick={() => speak(t("greet"), lang, voice.tts)}><Icon name="speaker" size={16} /> Test voice</button>
        {config && (
          <p className="muted small">
            Understanding: {config.llm.available ? `${config.llm.provider} (${config.llm.model}) with rule-based fallback` : "built-in English/Kannada rules (no AI key set)"}.
            {config.llm.last_error && <> Last AI error: {config.llm.last_error.slice(0, 120)}</>}
          </p>
        )}
      </div>

      {board.length > 0 && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>{t("leaderboard")}</h3>
          <table className="board">
            <tbody>
              {board.map((b, i) => (
                <tr key={b.nickname} className={b.nickname === user?.nickname ? "me" : ""}>
                  <td>{i + 1}</td>
                  <td>@{b.nickname}</td>
                  <td>{b.reputation}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function BrowserVoicePicker({ lang }: { lang: string }) {
  const [choice, setChoice] = useState(() => chosenBrowserVoice(lang));
  useEffect(() => setChoice(chosenBrowserVoice(lang)), [lang]);
  const voices = voicesFor(lang);
  const auto = pickVoice(lang);
  const label = (v: SpeechSynthesisVoice) => {
    const g = voiceGender(v);
    return `${v.name} (${v.lang})${g === "unknown" ? "" : g === "female" ? " · female" : " · male"}`;
  };
  return (
    <label>
      Voice
      <select value={choice} onChange={(e) => { setBrowserVoice(lang, e.target.value); setChoice(e.target.value); }}>
        <option value="">Automatic{auto && !choice ? ` (${auto.name})` : ""}</option>
        {voices.map((v) => <option key={v.voiceURI} value={v.voiceURI}>{label(v)}</option>)}
      </select>
    </label>
  );
}
