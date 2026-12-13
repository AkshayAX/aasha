import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AgentSession, Api, Draft, Issue } from "../api/client";
import { ErrorNote, IssueCard, LanguageNote, PhotoButton, Spinner, useGeolocation } from "../components/common";
import { Icon } from "../components/icons";
import { LocationPicker } from "../components/maps";
import { useApp } from "../state/AppContext";
import {
  createRecognizer, onSpeakingChange, Recognizer, speak, SpeechError, SpeechErrorCode, stopSpeaking, watchForBargeIn,
} from "../voice/speech";
import type { Key } from "../i18n";

const SPEECH_ERROR: Record<SpeechErrorCode, Key> = {
  micDenied: "sttMicDenied",
  noSpeech: "sttNoSpeech",
  unsupported: "sttUnsupported",
  network: "sttNetwork",
  busy: "sttBusy",
  failed: "sttFailed",
};

interface Msg {
  role: "user" | "aasha";
  text: string;
  issues?: Issue[];
  created?: Issue;
  engine?: string;
  greeting?: boolean; // rendered from the current language, so it follows a late-loading catalogue
}

const EXAMPLES = ["example1", "example2", "example3"] as const;

export default function Assistant() {
  const { t, lang, voice, user, config, languages } = useApp();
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
  const chatRef = useRef<HTMLDivElement>(null);
  const sessionRef = useRef(session);
  sessionRef.current = session;

  useEffect(() => {
    setMsgs([{ role: "aasha", text: "", greeting: true }]);
  }, [lang]); // eslint-disable-line react-hooks/exhaustive-deps

  // Stick to the bottom like a chat app. The newest message must end above the pinned mic bar, so the
  // page scrolls to its very end (not just the last message to the window edge, which the bar covers).
  // Replies keep growing after they render (complaint cards, the draft's map, photos), so a resize
  // observer keeps following them - unless the user has scrolled up to read, then they're left alone.
  const pinned = useRef(true);
  const programmaticUntil = useRef(0);
  const scrollToEnd = useCallback(() => {
    const el = document.scrollingElement;
    if (!el) return;
    programmaticUntil.current = performance.now() + 300;
    window.scrollTo({ top: el.scrollHeight, behavior: "auto" });
  }, []);

  useEffect(() => {
    const onScroll = () => {
      if (performance.now() < programmaticUntil.current) return; // our own scroll, not the user's
      const el = document.scrollingElement!;
      pinned.current = el.scrollHeight - el.clientHeight - el.scrollTop < 120;
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    const chat = chatRef.current;
    if (!chat || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => pinned.current && scrollToEnd());
    ro.observe(chat);
    return () => ro.disconnect();
  }, [scrollToEnd]);

  // A new message or step is the user's own action: always bring it into view.
  useEffect(() => {
    pinned.current = true;
    scrollToEnd();
  }, [msgs.length, session.stage, busy, scrollToEnd]);

  useEffect(() => {
    if (partial && pinned.current) scrollToEnd();
  }, [partial, scrollToEnd]);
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
      onError: (code) => setError(t(SPEECH_ERROR[code])),
      onTranscribing: () => setPartial(t("sttTranscribing")),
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
      setError(e instanceof SpeechError ? t(SPEECH_ERROR[e.code]) : t("sttFailed"));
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

  // The buttons send a reply to the assistant: in the user's language when it can understand it (built-in
  // languages, or any language with AI on), else in English so confirming still works offline.
  const understood = !!config?.llm.available || languages.find((l) => l.code === lang)?.tier === "full";
  const yesWord = understood ? t("yesConfirm") : "Yes, confirm";
  const noWord = understood ? t("noCancel") : "No, cancel";

  return (
    <section className="assistant">
      {!user && (
        <div className="banner">
          <Icon name="lock" size={18} />
          <span>
            {t("loginToPost")}{" "}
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

      <div className="chat" aria-live="polite" ref={chatRef}>
        {msgs.map((m, i) => (
          <div key={i} className={`bubble ${m.role}`}>
            <p>{m.greeting ? t("greet") : m.text}</p>
            {m.role === "aasha" && m.text && i > 0 && (
              <button className="speak-again" onClick={() => speak(m.text, lang, voice.tts)} aria-label={t("readAloud")}><Icon name="speaker" size={16} /></button>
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
            <button className="btn primary" onClick={() => send(yesWord)}><Icon name="check" size={18} /> {t("yesConfirm")}</button>
            <button className="btn ghost" onClick={() => send(noWord)}>{t("noCancel")}</button>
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
      </div>

      <ErrorNote error={error} />

      {session.stage === "idle" && msgs.length < 3 && (
        <div className="examples">
          <span className="muted small">{t("tryHint")}:</span>
          {EXAMPLES.map((k) => t(k)).map((ex) => (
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
  const { t, lang, categories } = useApp();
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
        {lang === "en" ? t("title") : t("englishTitleForOfficials")}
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
            <option value="low">{t("sevLow")}</option>
            <option value="medium">{t("sevMedium")}</option>
            <option value="high">{t("sevHigh")}</option>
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
        {t("sayYesOrChange")}
      </p>
    </div>
  );
}
