import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { AgentConfig, Api, Category, Issue, Lang, tokenStore, User } from "../api/client";
import { Catalog, format, Key, loadCatalog, RTL, Vars } from "../i18n";
import en from "../i18n/locales/en";
import { LANGUAGES, LanguageInfo } from "./languages";
import { resolveSttEngine } from "../voice/speech";

interface VoicePrefs {
  stt: string;
  tts: string;
  autoSpeak: boolean;
  bargeIn: boolean; // interrupt Aasha by starting to talk
}

interface AppState {
  user: User | null;
  setSession: (token: string | null, user: User | null) => void;
  refreshUser: () => Promise<void>;
  lang: Lang;
  setLang: (l: Lang) => void;
  t: (k: Key, vars?: Vars) => string;
  voice: VoicePrefs;
  /** The speech-input engine the user picked ("auto" = let the app choose for this device). */
  sttChoice: string;
  setVoice: (v: Partial<VoicePrefs>) => void;
  config: AgentConfig | null;
  categories: Category[];
  catName: (id: string) => string;
  /** issue title in the current language: stored translation, else "<category> - <area>", else English */
  issueTitle: (i: Issue) => string;
  languages: LanguageInfo[];
  ready: boolean;
}

const Ctx = createContext<AppState | null>(null);
const PREFS = "aasha.prefs";

export function AppProvider({ children }: { children: ReactNode }) {
  const saved = JSON.parse(localStorage.getItem(PREFS) || "{}");
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const [lang, setLangState] = useState<Lang>(saved.lang || "en");
  const [voice, setVoiceState] = useState<VoicePrefs>({ stt: saved.stt || "", tts: saved.tts || "", autoSpeak: saved.autoSpeak ?? true, bargeIn: saved.bargeIn ?? true });
  const [config, setConfig] = useState<AgentConfig | null>(null);
  const [categories, setCategories] = useState<Category[]>([]);
  const [catalog, setCatalog] = useState<{ lang: string; messages: Catalog }>({ lang: "en", messages: en as Catalog });

  useEffect(() => {
    localStorage.setItem(PREFS, JSON.stringify({ lang, ...voice }));
  }, [lang, voice]);

  useEffect(() => {
    let current = true;
    loadCatalog(lang).then((messages) => {
      if (!current) return;
      setCatalog({ lang, messages });
      document.documentElement.lang = lang;
      document.documentElement.dir = RTL.has(lang) ? "rtl" : "ltr";
    });
    return () => { current = false; };
  }, [lang]);

  useEffect(() => {
    (async () => {
      if (tokenStore.get()) {
        try {
          setUser(await Api.me());
        } catch {
          tokenStore.set(null);
        }
      }
      setReady(true);
    })();
    // Backend pieces are optional for first paint: retry quietly while services start.
    const load = async (attempt = 0) => {
      try {
        const [cfg, cats] = await Promise.all([Api.agentConfig(), Api.categories()]);
        setConfig(cfg);
        setCategories(cats);
      } catch {
        if (attempt < 20) setTimeout(() => load(attempt + 1), 3000);
      }
    };
    load();
  }, []);

  const setSession = useCallback((token: string | null, u: User | null) => {
    tokenStore.set(token);
    setUser(u);
    if (u?.preferred_language) setLangState(u.preferred_language);
  }, []);

  const value = useMemo<AppState>(() => {
    const effectiveVoice = {
      ...voice,
      stt: resolveSttEngine(voice.stt || config?.stt.default || "auto", config?.stt.options || ["browser"], config?.stt.server ?? null),
      tts: config?.tts.options.includes(voice.tts) ? voice.tts : config?.tts.default || "browser",
    };
    return {
      user,
      setSession,
      refreshUser: async () => setUser(await Api.me()),
      lang,
      setLang: (l) => {
        setLangState(l);
        if (user) Api.patchMe({ preferred_language: l }).catch(() => undefined);
      },
      t: (k, vars) => format(catalog.messages, catalog.lang, k, vars),
      voice: effectiveVoice,
      sttChoice: voice.stt && config?.stt.options.includes(voice.stt) ? voice.stt : "auto",
      setVoice: (v) => setVoiceState((prev) => ({ ...prev, ...v })),
      config,
      categories,
      catName: (id) => {
        const c = categories.find((x) => x.id === id);
        return c ? c.names?.[lang] || c.name_en : id;
      },
      issueTitle: (i) => {
        if (i.titles?.[lang]) return i.titles[lang];
        if (lang === "en") return i.title;
        // Same phrasing the voice uses: "ಕೆಂಗೇರಿ ಪ್ರದೇಶದಲ್ಲಿ ರಸ್ತೆ ಗುಂಡಿ" / "केंगेरी में सड़क का गड्ढा".
        const c = categories.find((x) => x.id === i.category_id);
        const spoken = c?.spoken?.[lang] || c?.names?.[lang];
        if (!spoken) return i.title;
        const area = i.area ? i.area.names?.[lang] || i.area.name : null;
        if (!area) return spoken;
        return format(catalog.messages, catalog.lang, "issueTitleInArea", { category: spoken, area });
      },
      languages: config?.languages?.length ? config.languages : LANGUAGES,
      ready,
    };
  }, [user, setSession, lang, voice, config, categories, ready, catalog]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useApp outside provider");
  return v;
}
