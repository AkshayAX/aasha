// Pluggable speech I/O. "browser" uses the Web Speech API (free, no key);
// any other provider name records audio here and transcribes/synthesises on agent-service.
import { Api, Lang } from "../api/client";
import { bcp47 } from "../state/languages";

export interface Recognizer {
  start(): Promise<void>;
  stop(): void; // finish and deliver the final transcript
  abort(): void;
}

/** Why speech input failed; the screen shows each in the user's language. */
export type SpeechErrorCode = "micDenied" | "noSpeech" | "unsupported" | "network" | "busy" | "failed";

export class SpeechError extends Error {
  constructor(public code: SpeechErrorCode, detail?: string) {
    super(detail || code);
  }
}

export interface RecognizerEvents {
  onPartial: (text: string) => void;
  onFinal: (text: string) => void;
  onError: (code: SpeechErrorCode) => void;
  onEnd: () => void;
  /** Server engine only: recording finished and the audio is being transcribed. */
  onTranscribing?: () => void;
}

type SpeechRecognitionCtor = new () => {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  onresult: ((e: { resultIndex: number; results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
};

function getSpeechRecognition(): SpeechRecognitionCtor | null {
  const w = window as unknown as { SpeechRecognition?: SpeechRecognitionCtor; webkitSpeechRecognition?: SpeechRecognitionCtor };
  return w.SpeechRecognition || w.webkitSpeechRecognition || null;
}

/** Safari on macOS and every browser on iPhone/iPad (they all run Apple's WebKit). */
export function isAppleWebKit(): boolean {
  const iPadOS = navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1;
  return navigator.vendor === "Apple Computer, Inc." || /iPad|iPhone|iPod/.test(navigator.userAgent) || iPadOS;
}

export const browserSttSupported = () => getSpeechRecognition() !== null;

/**
 * The browser's own recognition is free and streams words as you speak, but it is only dependable in
 * Chromium browsers. On Apple WebKit it is missing, tied to Siri settings, or absent in installed apps,
 * and Firefox has none, so "automatic" uses the server engine there.
 */
export const browserSttReliable = () => browserSttSupported() && !isAppleWebKit();

/** Resolve the user's choice ("auto" or empty = automatic) to a concrete engine. */
export function resolveSttEngine(choice: string, options: string[], server: string | null): string {
  if (choice && choice !== "auto" && options.includes(choice)) return choice;
  if (browserSttReliable() || !server) return "browser";
  return server;
}

class BrowserRecognizer implements Recognizer {
  private rec: InstanceType<SpeechRecognitionCtor> | null = null;
  private finalText = "";
  constructor(private lang: Lang, private ev: RecognizerEvents) {}

  async start() {
    const Ctor = getSpeechRecognition();
    if (!Ctor) throw new SpeechError("unsupported");
    const rec = new Ctor();
    rec.lang = bcp47(this.lang);
    rec.interimResults = true;
    rec.continuous = true;
    rec.maxAlternatives = 1;
    this.finalText = "";
    rec.onresult = (e) => {
      let interim = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) this.finalText += r[0].transcript + " ";
        else interim += r[0].transcript;
      }
      this.ev.onPartial((this.finalText + interim).trim());
    };
    rec.onerror = (e) => {
      if (e.error === "no-speech" || e.error === "aborted") return;
      const codes: Record<string, SpeechErrorCode> = {
        "not-allowed": "micDenied",
        "service-not-allowed": "micDenied",
        network: "network",
        "language-not-supported": "unsupported",
        "audio-capture": "unsupported",
      };
      this.ev.onError(codes[e.error] || "failed");
    };
    rec.onend = () => {
      const t = this.finalText.trim();
      if (t) this.ev.onFinal(t);
      this.ev.onEnd();
    };
    this.rec = rec;
    rec.start();
  }
  stop() {
    this.rec?.stop();
  }
  abort() {
    this.finalText = "";
    this.rec?.abort();
  }
}

// Recording limits for the server engine. The server enforces the same duration cap.
const MAX_RECORDING_MS = 60_000;
const NO_SPEECH_TIMEOUT_MS = 8_000;
const END_OF_SPEECH_SILENCE_MS = 1_500;
const UPLOAD_TIMEOUT_MS = 30_000;

function pickRecorderMime(): string | undefined {
  const preferred = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus", "audio/webm"];
  return preferred.find((m) => typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported?.(m));
}

/**
 * Records with MediaRecorder (Opus on Chromium/Firefox, AAC on Safari), stops by itself after a pause,
 * converts to 16 kHz mono WAV (accepted by every STT vendor, ~32 KB/s) and uploads it.
 */
class ServerRecognizer implements Recognizer {
  private recorder: MediaRecorder | null = null;
  private chunks: Blob[] = [];
  private aborted = false;
  private heardSpeech = false;
  private cleanup: (() => void) | null = null;
  constructor(private lang: Lang, private provider: string, private ev: RecognizerEvents) {}

  async start() {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") throw new SpeechError("unsupported");
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    } catch (err) {
      const name = (err as DOMException).name;
      throw new SpeechError(name === "NotAllowedError" || name === "SecurityError" ? "micDenied" : "unsupported");
    }
    this.chunks = [];
    this.aborted = false;
    this.heardSpeech = false;
    const mimeType = pickRecorderMime();
    const rec = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
    rec.ondataavailable = (e) => e.data.size && this.chunks.push(e.data);
    const stopVad = this.watchLevel(stream);
    const hardCap = window.setTimeout(() => this.stop(), MAX_RECORDING_MS);
    this.cleanup = () => {
      window.clearTimeout(hardCap);
      stopVad();
      stream.getTracks().forEach((t) => t.stop());
    };
    rec.onstop = () => void this.finish(rec.mimeType);
    this.recorder = rec;
    rec.start(250);
    this.ev.onPartial("…");
  }

  /** Simple voice-activity detection: calibrate to the room, then stop after a pause in speech. */
  private watchLevel(stream: MediaStream): () => void {
    const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    const ctx = new Ctx();
    void ctx.resume();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    ctx.createMediaStreamSource(stream).connect(analyser);
    const buf = new Float32Array(analyser.fftSize);
    const started = performance.now();
    let floor = 0;
    let loud = 0;
    let lastVoice = 0;
    const timer = window.setInterval(() => {
      analyser.getFloatTimeDomainData(buf);
      let sum = 0;
      for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
      const rms = Math.sqrt(sum / buf.length);
      const now = performance.now();
      if (now - started < 300) {
        floor = Math.max(floor, rms);
        return;
      }
      const threshold = Math.max(floor * 3, 0.02);
      if (rms > threshold) {
        loud += 1;
        lastVoice = now;
        if (loud >= 3) this.heardSpeech = true;
      } else {
        loud = 0;
      }
      if (this.heardSpeech && now - lastVoice > END_OF_SPEECH_SILENCE_MS) this.stop();
      else if (!this.heardSpeech && now - started > NO_SPEECH_TIMEOUT_MS) this.stop();
    }, 50);
    return () => {
      window.clearInterval(timer);
      ctx.close().catch(() => undefined);
    };
  }

  private async finish(mime: string) {
    this.cleanup?.();
    this.cleanup = null;
    if (this.aborted) return this.ev.onEnd();
    if (!this.heardSpeech) {
      this.ev.onError("noSpeech");
      return this.ev.onEnd();
    }
    try {
      this.ev.onTranscribing?.();
      const wav = await toWav16k(new Blob(this.chunks, { type: mime }));
      const { text } = await Api.stt(wav, this.lang, this.provider, UPLOAD_TIMEOUT_MS);
      if (text) this.ev.onFinal(text);
      else this.ev.onError("noSpeech");
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (status === 429) this.ev.onError("busy");
      else if (status === 422) this.ev.onError("noSpeech");
      else if (!status || (err as Error).name === "AbortError") this.ev.onError("network");
      else this.ev.onError("failed");
    } finally {
      this.ev.onEnd();
    }
  }

  stop() {
    if (this.recorder?.state === "recording") this.recorder.stop();
  }
  abort() {
    this.aborted = true;
    this.stop();
  }
}

export function createRecognizer(provider: string, lang: Lang, ev: RecognizerEvents): Recognizer {
  return provider === "browser" ? new BrowserRecognizer(lang, ev) : new ServerRecognizer(lang, provider, ev);
}

async function toWav16k(blob: Blob): Promise<Blob> {
  const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
  const ctx = new Ctx();
  const decoded = await ctx.decodeAudioData(await blob.arrayBuffer());
  await ctx.close();
  const rate = 16000;
  const offline = new OfflineAudioContext(1, Math.ceil(decoded.duration * rate), rate);
  const src = offline.createBufferSource();
  src.buffer = decoded;
  src.connect(offline.destination);
  src.start();
  const samples = (await offline.startRendering()).getChannelData(0);
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const w = (o: number, s: string) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  w(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); w(8, "WAVE"); w(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  w(36, "data"); v.setUint32(40, samples.length * 2, true);
  samples.forEach((s, i) => v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, s)) * 0x7fff, true));
  return new Blob([buf], { type: "audio/wav" });
}

// ---------------------------------------------------------------- TTS
// Every speak()/stopSpeaking() bumps `generation`, so anything still in flight from an older
// reply (a server TTS download, queued sentences) knows it has been interrupted and stays silent.
let currentAudio: HTMLAudioElement | null = null;

// iPhone/iPad (and Safari) only let a page play sound that a tap started. Replies are spoken after a
// network round-trip, outside any tap, so the first tap anywhere "unlocks" one shared <audio> element
// and the speech synthesiser; every later reply reuses them.
const SILENT_WAV = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=";
let player: HTMLAudioElement | null = null;
let unlocked = false;

function sharedPlayer(): HTMLAudioElement {
  if (!player) {
    player = new Audio();
    player.preload = "auto";
  }
  return player;
}

function unlockAudio() {
  if (unlocked) return;
  unlocked = true;
  const p = sharedPlayer();
  p.src = SILENT_WAV;
  p.play().catch(() => { unlocked = false; });
  const synth = window.speechSynthesis;
  if (synth) {
    const u = new SpeechSynthesisUtterance(" ");
    u.volume = 0;
    synth.speak(u);
  }
}

if (typeof window !== "undefined") {
  const onFirstTap = () => {
    unlockAudio();
    if (unlocked) {
      window.removeEventListener("pointerdown", onFirstTap, true);
      window.removeEventListener("keydown", onFirstTap, true);
    }
  };
  window.addEventListener("pointerdown", onFirstTap, true);
  window.addEventListener("keydown", onFirstTap, true);
}
let generation = 0;
let speaking = false;
const listeners = new Set<(speaking: boolean) => void>();

function setSpeaking(v: boolean) {
  if (speaking === v) return;
  speaking = v;
  listeners.forEach((l) => l(v));
}

/** Subscribe to speaking start/stop; returns an unsubscribe function. */
export function onSpeakingChange(cb: (speaking: boolean) => void): () => void {
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
}

export const isSpeaking = () => speaking;

export function stopSpeaking() {
  generation++;
  window.speechSynthesis?.cancel();
  if (currentAudio) {
    currentAudio.pause();
    currentAudio.removeAttribute("src");
  }
  currentAudio = null;
  setSpeaking(false);
}

export function browserHasVoice(lang: Lang): boolean {
  return voicesFor(lang).length > 0;
}

// ---------------------------------------------------------------- browser voice choice
// Aasha is a woman's name, so the browser voice defaults to a female one. Browsers don't expose a voice's
// gender, so we recognise the common female / male voices on macOS, iOS, Windows, Edge, Android and Chrome.
const FEMALE = /female|woman|flo\b|sandy|shelley|kathy|grandma|geeta|piya|vani\b|samantha|victoria|karen|moira|tessa|fiona|serena|allison|ava|susan|zoe|kate|veena|lekha|soumya|kanya|zira|hazel|heera|kalpana|neerja|swara|sapna|pallavi|shruti|sobhana|aarohi|tanishaa|dhwani|vaani|shreya|aditi|raveena|kajal|google uk english female|google us english|google हिन्दी|google ಕನ್ನಡ|google தமிழ்|google తెలుగు|google മലയാളം|google मराठी|google বাংলা|google ગુજરાતી|google ਪੰਜਾਬੀ/i;
const MALE = /\bmale\b|daniel|alex\b|fred|aaron|arthur|albert|bruce|ralph|rishi|ravi|hemant|prabhat|madhur|gagan|valluvar|mohan|midhun|manohar|bashkar|niranjan|aarav|kunal|google uk english male|tom\b|oliver|thomas|reed|rocko|grandpa|junior/i;
// macOS novelty voices (never offered) and the robotic "Eloquence" family (offered, ranked low).
const NOVELTY = /^(bad news|bahh|bells|boing|bubbles|cellos|good news|jester|organ|superstar|trinoids|whisper|wobble|zarvox|deranged|hysterical|pipe organ)\b/i;
const ROBOTIC = /^(eddy|flo|grandma|grandpa|reed|rocko|sandy|shelley)\b/i;
const PREF_KEY = "aasha.browserVoices";

let cachedVoices: SpeechSynthesisVoice[] = [];
if (typeof window !== "undefined" && window.speechSynthesis) {
  const load = () => { cachedVoices = window.speechSynthesis.getVoices(); };
  load();
  window.speechSynthesis.addEventListener?.("voiceschanged", load);
}

/** Re-render when the browser finishes loading its voice list (Chrome loads it asynchronously). */
export function onVoicesChanged(cb: () => void): () => void {
  const synth = window.speechSynthesis;
  if (!synth?.addEventListener) return () => undefined;
  const handler = () => { cachedVoices = synth.getVoices(); cb(); };
  synth.addEventListener("voiceschanged", handler);
  return () => synth.removeEventListener("voiceschanged", handler);
}

function allVoices(): SpeechSynthesisVoice[] {
  if (!cachedVoices.length && window.speechSynthesis) cachedVoices = window.speechSynthesis.getVoices();
  return cachedVoices;
}

export function voicesFor(lang: Lang): SpeechSynthesisVoice[] {
  return allVoices().filter((v) => v.lang.toLowerCase().replace("_", "-").startsWith(lang) && !NOVELTY.test(v.name));
}

export function voiceGender(v: SpeechSynthesisVoice): "female" | "male" | "unknown" {
  if (MALE.test(v.name) && !/female/i.test(v.name)) return "male";
  return FEMALE.test(v.name) ? "female" : "unknown";
}

function savedVoices(): Record<string, string> {
  try { return JSON.parse(localStorage.getItem(PREF_KEY) || "{}"); } catch { return {}; }
}

/** Remember the user's choice of browser voice for a language ("" = automatic). */
export function setBrowserVoice(lang: Lang, voiceURI: string): void {
  const all = savedVoices();
  if (voiceURI) all[lang] = voiceURI; else delete all[lang];
  localStorage.setItem(PREF_KEY, JSON.stringify(all));
}

export function chosenBrowserVoice(lang: Lang): string {
  return savedVoices()[lang] || "";
}

/** The user's chosen voice, else the best-sounding female voice for the language (any region). */
export function pickVoice(lang: Lang): SpeechSynthesisVoice | undefined {
  const candidates = voicesFor(lang);
  const chosen = chosenBrowserVoice(lang);
  const explicit = chosen && candidates.find((v) => v.voiceURI === chosen);
  if (explicit) return explicit;
  const score = (v: SpeechSynthesisVoice) => {
    const g = voiceGender(v);
    let s = g === "female" ? 100 : g === "male" ? -100 : 0;
    if (/natural|neural|online|enhanced|premium/i.test(v.name)) s += 10;
    if (/google/i.test(v.name)) s += 5;
    if (ROBOTIC.test(v.name)) s -= 30;
    return s;
  };
  return [...candidates].sort((a, b) => score(b) - score(a))[0];
}

/** Split into sentences: interruption lands at most one short sentence late, and Chrome's
 *  ~15 s cut-off on long utterances never triggers. Handles . ? ! and the Devanagari danda. */
function sentences(text: string): string[] {
  return (text.match(/[^.!?।]+[.!?।]*\s*/g) || [text]).map((x) => x.trim()).filter(Boolean);
}

// How words should SOUND, applied only to speech (the screen keeps the real spelling). Voices spell out
// unfamiliar letter runs, e.g. "Aasha" became "A-A-S-H-A".
const PRONOUNCE: [RegExp, string][] = [
  [/\bAasha\b/gi, "Asha"],
  [/\bAAS-0*(\d+)\b/g, "$1"],
];

export function forSpeech(text: string): string {
  return PRONOUNCE.reduce((t, [re, to]) => t.replace(re, to), text);
}

export async function speak(text: string, lang: Lang, provider: string): Promise<void> {
  text = forSpeech(text);
  stopSpeaking();
  const gen = generation;
  setSpeaking(true);
  if (provider !== "browser") {
    try {
      const blob = await Api.tts(text, lang, provider);
      if (gen !== generation) return; // interrupted while downloading
      const audio = sharedPlayer();
      if (audio.src.startsWith("blob:")) URL.revokeObjectURL(audio.src);
      audio.src = URL.createObjectURL(blob);
      currentAudio = audio;
      audio.onended = audio.onerror = () => gen === generation && setSpeaking(false);
      await audio.play();
      return;
    } catch {
      if (gen !== generation) return;
      /* fall back to the browser voice */
    }
  }
  const synth = window.speechSynthesis;
  if (!synth) return setSpeaking(false);
  const voice = pickVoice(lang);
  const parts = sentences(text);
  parts.forEach((part, idx) => {
    const u = new SpeechSynthesisUtterance(part);
    u.lang = bcp47(lang);
    if (voice) u.voice = voice;
    u.rate = lang === "en" ? 1 : 0.95;
    if (idx === parts.length - 1) u.onend = () => gen === generation && setSpeaking(false);
    u.onerror = () => gen === generation && setSpeaking(false);
    synth.speak(u);
  });
}

// ---------------------------------------------------------------- barge-in
/**
 * "Talk over Aasha": while she speaks, watch the mic level. The first ~400 ms calibrate to the
 * room + her own echo; a sustained rise well above that (≈250 ms) counts as the user speaking.
 * Uses the browser's echo cancellation; headphones make it near-perfect.
 * Returns a stop function.
 */
export async function watchForBargeIn(onInterrupt: () => void): Promise<() => void> {
  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: false },
    });
  } catch {
    return () => undefined; // no mic permission: the Stop button still works
  }
  const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
  const ctx = new Ctx();
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 1024;
  ctx.createMediaStreamSource(stream).connect(analyser);
  const buf = new Float32Array(analyser.fftSize);
  const started = performance.now();
  let baseline = 0;
  let hot = 0;
  let stopped = false;

  const stop = () => {
    if (stopped) return;
    stopped = true;
    clearInterval(timer);
    stream.getTracks().forEach((t) => t.stop());
    ctx.close().catch(() => undefined);
  };
  const timer = window.setInterval(() => {
    analyser.getFloatTimeDomainData(buf);
    let sum = 0;
    for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
    const rms = Math.sqrt(sum / buf.length);
    if (performance.now() - started < 400) {
      baseline = Math.max(baseline, rms);
      return;
    }
    const threshold = Math.max(baseline * 2.5, 0.03);
    hot = rms > threshold ? hot + 1 : Math.max(0, hot - 1);
    if (hot >= 5) {
      stop();
      onInterrupt();
    }
  }, 50);
  return stop;
}
