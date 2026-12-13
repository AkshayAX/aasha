/** Light / dark appearance. "system" follows the device; a choice is saved on this device only. */
import { useSyncExternalStore } from "react";

export type Theme = "system" | "light" | "dark";
const KEY = "aasha.theme";
// Browser chrome colour (address bar, installed-app title bar) per resolved theme.
const CHROME = { light: "#233d6b", dark: "#141311" };
const listeners = new Set<() => void>();

export function getTheme(): Theme {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "dark" ? v : "system";
  } catch {
    return "system";
  }
}

const darkQuery = () => window.matchMedia?.("(prefers-color-scheme: dark)");

export function applyTheme(theme: Theme = getTheme()) {
  const root = document.documentElement;
  if (theme === "system") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", theme);
  const dark = theme === "dark" || (theme === "system" && !!darkQuery()?.matches);
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", dark ? CHROME.dark : CHROME.light);
}

export function setTheme(theme: Theme) {
  try {
    if (theme === "system") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, theme);
  } catch {
    /* private mode: still applies for this visit */
  }
  applyTheme(theme);
  listeners.forEach((l) => l());
}

// Keep the browser chrome colour right when the device switches while "system" is chosen.
darkQuery()?.addEventListener?.("change", () => getTheme() === "system" && applyTheme("system"));

export function useTheme(): [Theme, (t: Theme) => void] {
  const theme = useSyncExternalStore((cb) => { listeners.add(cb); return () => listeners.delete(cb); }, getTheme);
  return [theme, setTheme];
}
