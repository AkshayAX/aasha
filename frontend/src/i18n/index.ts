/**
 * UI translations: one catalogue per language in ./locales. English is the source and is bundled; the other
 * languages are loaded on demand. Messages may contain {placeholders} and plural forms ({one, other, ...}).
 */
import en from "./locales/en";
import type { Catalog, Key, Message } from "./types";

export type { Catalog, Key } from "./types";
export type Vars = Record<string, string | number>;

const loaders = import.meta.glob<{ default: Catalog }>(["./locales/*.ts", "!./locales/en.ts"]);
const cache: Record<string, Catalog> = { en: en as Catalog };

export async function loadCatalog(lang: string): Promise<Catalog> {
  if (cache[lang]) return cache[lang];
  const load = loaders[`./locales/${lang}.ts`];
  if (!load) return cache.en;
  cache[lang] = (await load()).default;
  return cache[lang];
}

export const RTL = new Set(["ur"]);

export function format(catalog: Catalog, lang: string, key: Key, vars?: Vars): string {
  let msg: Message = catalog[key] ?? (en as Catalog)[key];
  if (typeof msg !== "string") {
    const n = Number(vars?.count ?? 0);
    const form = new Intl.PluralRules(`${lang}-IN`).select(n) as keyof typeof msg;
    msg = msg[form] ?? msg.other;
  }
  return vars ? msg.replace(/\{(\w+)\}/g, (m, name: string) => (name in vars ? String(vars[name]) : m)) : msg;
}

export function timeAgo(iso: string, lang: string): string {
  const s = Math.max(1, (Date.now() - new Date(iso).getTime()) / 1000);
  // Intl handles every Indian locale the browser knows ("3 दिन पहले", "3 ದಿನಗಳ ಹಿಂದೆ"...).
  const rtf = new Intl.RelativeTimeFormat(`${lang}-IN`, { numeric: "auto" });
  const units: [number, Intl.RelativeTimeFormatUnit][] = [[86400 * 30, "month"], [86400, "day"], [3600, "hour"], [60, "minute"]];
  for (const [sec, unit] of units) if (s >= sec) return rtf.format(-Math.floor(s / sec), unit);
  return rtf.format(0, "second");
}
