import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AgentSession, Api, Draft, Issue, Lang } from "../api/client";
import { ErrorNote, IssueCard, LanguageNote, PhotoButton, Spinner, useGeolocation } from "../components/common";
import { Icon } from "../components/icons";
import { LocationPicker } from "../components/maps";
import { useApp } from "../state/AppContext";
import { createRecognizer, onSpeakingChange, Recognizer, speak, stopSpeaking, watchForBargeIn } from "../voice/speech";

interface Msg {
  role: "user" | "aasha";
  text: string;
  issues?: Issue[];
  created?: Issue;
  engine?: string;
}

const EXAMPLES: Record<Lang, string[]> = {
  en: ["There's a big pothole near the bus stop, it's dangerous", "Show my complaints", "My garbage complaint is resolved"],
  kn: ["ಬಸ್ ನಿಲ್ದಾಣದ ಹತ್ತಿರ ದೊಡ್ಡ ಗುಂಡಿ ಇದೆ", "ನನ್ನ ದೂರುಗಳನ್ನು ತೋರಿಸಿ", "ನನ್ನ ಕಸದ ದೂರು ಪರಿಹಾರವಾಗಿದೆ"],
  hi: ["बस स्टॉप के पास बड़ा गड्ढा है, बहुत खतरनाक है", "मेरी शिकायतें दिखाओ", "मेरी कचरे की शिकायत हल हो गई"],
};

export default function Assistant() {
  const { t, lang, voice, user, tx } = useApp();
  const geo = useGeolocation();
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [session, setSession] = useState<AgentSession>({ stage: "idle" });
  const [photo, setPhoto] = useState<string | null>(null);
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  useEffect(() => onSpeakingChange(setSpeaking), []);
  const [partial, setPartial] = useState("");
  const [busy, setBusy] = useState(false);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState("");
  const rec = useRef<Recognizer | null>(null);
  const logEnd = useRef<HTMLDivElement>(null);
  const sessionRef = useRef(session);
  sessionRef.current = session;

  useEffect(() => {
    setMsgs([{ role: "aasha", text: t("greet") }]);
  }, [lang]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    logEnd.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [msgs, partial, session.stage]);
  useEffect(() => () => {
    rec.current?.abort();
    stopSpeaking();
  }, []);

  const send = useCallback(
    async (text: string) => {
      const clean = text.trim();
      if (!clean || busy) return;
      setError("");
      setMsgs((m) => [...m, { role: "user", text: clean }]);
      setBusy(true);
      try {
        const cur = sessionRef.current;
        const draftLoc = cur.draft?.lat != null ? { lat: cur.draft.lat, lng: cur.draft.lng as number } : null;
        const res = await Api.turn({ text: clean, language: lang, session: cur, location: draftLoc || geo.pos, photo_url: photo });
        setSession(res.session);
        setMsgs((m) => [...m, { role: "aasha", text: res.reply, issues: res.ui.issues?.slice(0, 5), created: res.ui.created?.issue, engine: res.engine }]);
        if (res.ui.created) setPhoto(null);
        if (voice.autoSpeak) speak(res.reply, res.language, voice.tts);
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setBusy(false);
      }
    },
    [busy, lang, geo.pos, photo, voice.autoSpeak, voice.tts],
  );

  const cancelRecording = () => {
    rec.current?.abort();
    setListening(false);
    setPartial("");
  };

  useEffect(() => {
    if (!listening && !speaking) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (listening) cancelRecording();
      else stopSpeaking();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [listening, speaking]);

  const toggleMic = async () => {
    if (listening) return rec.current?.stop();
    stopSpeaking();
    setError("");
    const r = createRecognizer(voice.stt, lang, {
      onPartial: setPartial,
      onFinal: (text) => send(text),
      onError: setError,
      onEnd: () => {
        setListening(false);
        setPartial("");
      },
    });
    try {
      await r.start();
      rec.current = r;
      setListening(true);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  // Barge-in: while Aasha speaks, starting to talk stops her and opens the mic.
  const toggleMicRef = useRef(toggleMic);
  toggleMicRef.current = toggleMic;
  useEffect(() => {
    if (!speaking || !voice.bargeIn || listening) return;
    let stop: (() => void) | null = null;
    let cancelled = false;
    watchForBargeIn(() => {
      stopSpeaking();
      toggleMicRef.current();
    }).then((fn) => (cancelled ? fn() : (stop = fn)));
    return () => {
      cancelled = true;
      stop?.();
    };
  }, [speaking, voice.bargeIn, listening]);

  const updateDraft = (patch: Partial<Draft>) =>
    setSession((s) => (s.draft ? { ...s, draft: { ...s.draft, ...patch } } : s));

  const onType = (e: FormEvent) => {
    e.preventDefault();
    send(typed);
    setTyped("");
  };

  const yesWord = tx({ en: "Yes, confirm", kn: "ಹೌದು", hi: "हाँ, पुष्टि करें" });
  const noWord = tx({ en: "No, cancel", kn: "ಬೇಡ", hi: "नहीं, रद्द करें" });

  return (
    <section className="assistant">
      {!user && (
        <div className="banner">
          <Icon name="lock" size={18} />
          <span>
            {tx({ en: "Log in to post complaints under your nickname.", kn: "ದೂರು ಪೋಸ್ಟ್ ಮಾಡಲು ಲಾಗಿನ್ ಆಗಿ.", hi: "अपने उपनाम से शिकायत दर्ज करने के लिए लॉग इन करें।" })}{" "}
            <Link to="/login" className="with-icon">{t("login")} <Icon name="forward" size={14} /></Link>
          </span>
        </div>
      )}

      <LanguageNote />

      <div className="status-row">
        <button className={`chip loc-${geo.state}`} onClick={geo.request}>
          <Icon name="pin" size={16} /> {geo.state === "on" ? t("locationOn") : geo.state === "locating" ? t("locating") : t("locationOff")}
        </button>
        <PhotoButton value={photo} onChange={(url) => { setPhoto(url); if (url) updateDraft({ photo_url: url }); }} />
      </div>

      <div className="chat" aria-live="polite">
        {msgs.map((m, i) => (
          <div key={i} className={`bubble ${m.role}`}>
            <p>{m.text}</p>
            {m.role === "aasha" && m.text && i > 0 && (
              <button className="speak-again" onClick={() => speak(m.text, lang, voice.tts)} aria-label="Read aloud"><Icon name="speaker" size={16} /></button>
            )}
            {m.created && (
              <div className="created">
                <IssueCard issue={m.created} />
              </div>
            )}
            {m.issues && m.issues.length > 0 && (
              <div className="bubble-issues">
                {m.issues.map((iss) => <IssueCard key={iss.id} issue={iss} />)}
              </div>
            )}
          </div>
        ))}
        {partial && <div className="bubble user partial"><p>{partial}</p></div>}
        {busy && <div className="bubble aasha"><Spinner /> <span className="muted">{t("thinking")}</span></div>}

        {session.stage === "confirm_report" && session.draft && (
          <DraftCard draft={session.draft} onChange={updateDraft} onConfirm={() => send(yesWord)}
                     onCancel={() => send(noWord)} geoPos={geo.pos} busy={busy} />
        )}
        {(session.stage === "confirm_vote" || session.stage === "confirm_action" || session.stage === "confirm_own") && (
          <div className="quick-actions">
            <button className="btn primary" onClick={() => send(yesWord)}><Icon name="check" size={18} /> {yesWord}</button>
            <button className="btn ghost" onClick={() => send(noWord)}>{noWord}</button>
          </div>
        )}
        {session.stage === "choose_issue" && (
          <div className="quick-actions wrap">
            {session.candidates?.map((c, i) => (
              <button key={c.id} className="btn ghost" onClick={() => send(String(i + 1))}>
                {i + 1}. {c.title}
              </button>
            ))}
          </div>
        )}
        <div ref={logEnd} />
      </div>

      <ErrorNote error={error} />

      {session.stage === "idle" && msgs.length < 3 && (
        <div className="examples">
          <span className="muted small">{t("tryHint")}:</span>
          {(EXAMPLES[lang] || EXAMPLES.en).map((ex) => (
            <button key={ex} className="chip" onClick={() => send(ex)}>“{ex}”</button>
          ))}
        </div>
      )}

      <div className="composer">
        <div className="mic-row">
          <button className={`mic ${listening ? "live" : speaking ? "talking" : ""}`} onClick={toggleMic} disabled={busy}
                  aria-label={listening ? t("listening") : t("tapToSpeak")}>
            <Icon name="mic" size={32} strokeWidth={1.8} />
          </button>
          {listening && (
            <button className="mic-cancel" onClick={cancelRecording} aria-label={t("cancel")}>
              <Icon name="close" size={18} /><span>{t("cancel")}</span>
            </button>
          )}
          {speaking && !listening && (
            <button className="mic-cancel" onClick={stopSpeaking} aria-label={t("stopSpeaking")}>
              <Icon name="stop" size={18} /><span>{t("stopSpeaking")}</span>
            </button>
          )}
        </div>
        <p className="mic-label">
          {listening ? t("listening") : busy ? t("thinking") : speaking ? t("speakingNow") : t("tapToSpeak")}
        </p>
        <form onSubmit={onType} className="type-row">
          <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={t("typeInstead")} lang={lang} />
          <button className="btn primary" disabled={!typed.trim() || busy}>{t("send")}</button>
        </form>
      </div>
    </section>
  );
}

function DraftCard({ draft, onChange, onConfirm, onCancel, geoPos, busy }: {
  draft: Draft;
  onChange: (p: Partial<Draft>) => void;
  onConfirm: () => void;
  onCancel: () => void;
  geoPos: { lat: number; lng: number } | null;
  busy: boolean;
}) {
  const { t, lang, categories, tx } = useApp();
  const loc = draft.lat != null && draft.lng != null ? { lat: draft.lat, lng: draft.lng } : geoPos;
  useEffect(() => {
    if (draft.lat == null && geoPos) onChange({ lat: geoPos.lat, lng: geoPos.lng });
  }, [geoPos]); // eslint-disable-line react-hooks/exhaustive-deps
  // The pin moved: look up which ward (and locality) it is in now, so the card shows who is responsible.
  useEffect(() => {
    if (draft.lat == null || draft.lng == null || draft.ward || draft.place) return;
    let live = true;
    Api.geocode(draft.lat, draft.lng)
      .then((g) => { if (live) onChange({ ward: g.ward, place: g.area?.name ?? null }); })
      .catch(() => {});
    return () => { live = false; };
  }, [draft.lat, draft.lng]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="draft-card">
      <h3><Icon name="edit" size={18} /> {t("draftTitle")}</h3>
      {lang !== "en" && (
        <label>
          {t("title")}
          <input value={draft.title_local || ""} onChange={(e) => onChange({ title_local: e.target.value })} maxLength={160} lang={lang} />
        </label>
      )}
      <label>
        {lang === "en" ? t("title") : tx({ en: "English title (for officials)", kn: "ಇಂಗ್ಲಿಷ್ ಶೀರ್ಷಿಕೆ (ಅಧಿಕಾರಿಗಳಿಗೆ)", hi: "अंग्रेज़ी शीर्षक (अधिकारियों के लिए)" })}
        <input value={draft.title} onChange={(e) => onChange({ title: e.target.value })} maxLength={160} />
      </label>
      <label>
        {t("description")}
        <textarea rows={3} value={draft.description} onChange={(e) => onChange({ description: e.target.value })} />
      </label>
      <div className="grid2">
        <label>
          {t("category")}
          <select value={draft.category_id} onChange={(e) => onChange({ category_id: e.target.value })}>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>{c.names?.[lang] || c.name_en}</option>
            ))}
          </select>
        </label>
        <label>
          {t("severity")}
          <select value={draft.severity} onChange={(e) => onChange({ severity: e.target.value as Draft["severity"] })}>
            <option value="low">Low</option>
            <option value="medium">Medium</option>
            <option value="high">High</option>
          </select>
        </label>
      </div>
      <div className="label">
        {t("location")}
        {draft.ward ? ` · ${t("ward")} ${draft.ward.number} ${draft.ward.names?.[lang] || draft.ward.name}` : draft.place ? ` · ${draft.place}` : ""}
      </div>
      <LocationPicker value={loc} onChange={(p) => onChange({ lat: p.lat, lng: p.lng, place: null, ward: null })} />
      {draft.photo_url && <img className="draft-photo" src={draft.photo_url} alt="" />}
      <div className="quick-actions">
        <button className="btn primary" onClick={onConfirm} disabled={busy || !loc}><Icon name="check" size={18} /> {t("confirmPost")}</button>
        <button className="btn ghost" onClick={onCancel} disabled={busy}>{t("cancel")}</button>
      </div>
      <p className="muted small">
        {tx({ en: "Or just say “yes, post it” — or say what to change.", kn: "ಅಥವಾ 'ಹೌದು' ಎಂದು ಹೇಳಿ, ಅಥವಾ ಬದಲಾವಣೆಯನ್ನು ಹೇಳಿ.", hi: "या बस “हाँ, पोस्ट करो” कहें — या बताएं क्या बदलना है।" })}
      </p>
    </div>
  );
}
