import type en from "./locales/en";

/** A message that depends on a count, chosen with the language's plural rules (Intl.PluralRules). */
export interface Plural {
  zero?: string;
  one?: string;
  two?: string;
  few?: string;
  many?: string;
  other: string;
}

export type Message = string | Plural;
export type Key = keyof typeof en;
/** Every language translates every key: a missing or extra key is a type error (the build fails). */
export type Catalog = Record<Key, Message>;
