/**
 * Aasha's own icon set: one 24px grid, 1.6px stroke, round joins, drawn for this app (no emoji, no icon pack),
 * so categories, navigation and events read as one family in every theme (they inherit `currentColor`).
 */
import type { SVGProps } from "react";

type P = SVGProps<SVGSVGElement> & { size?: number };

function Svg({ size = 20, children, ...rest }: P) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.6}
         strokeLinecap="round" strokeLinejoin="round" aria-hidden focusable="false" {...rest}>
      {children}
    </svg>
  );
}

// ---------- categories
const CATEGORY_PATHS: Record<string, JSX.Element> = {
  // road edges in perspective, centre dashes, a broken pothole
  road_damage: (
    <>
      <path d="M4 21 8.5 3M20 21 15.5 3M12 5v2.5" />
      <path d="m8.1 16.8 1.6-2.4 2 .7 1.5-1.5 2 1.2 1.3 2.2-2 1.5-2.6-.4-2 .7z" />
    </>
  ),
  garbage: (
    <>
      <path d="M4 7h16M9.5 7V4.5h5V7M6 7l1.1 13h9.8L18 7M10 11v5.5M14 11v5.5" />
    </>
  ),
  streetlight: (
    <>
      <path d="M7 21V7.5A3.5 3.5 0 0 1 10.5 4H15M4.5 21h5" />
      <path d="M14 4h5.5l-1.2 2.6h-3.1z" />
      <path d="M16.75 9.6v1.6M13.9 8.9l-.9 1.2M19.6 8.9l.9 1.2" />
    </>
  ),
  drainage: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <circle cx="12" cy="12" r="5.8" />
      <path d="M9.6 10.3h4.8M9.1 12h5.8M9.6 13.7h4.8" />
    </>
  ),
  water_supply: (
    <>
      <path d="M3.5 9H12a3 3 0 0 1 3 3v1.5M3.5 12.5H10a1.5 1.5 0 0 1 1.5 1.5" />
      <path d="M8 9V6M6 6h4" />
      <path d="M15 16.6c.9 1.1 1.5 1.9 1.5 2.7a1.5 1.5 0 0 1-3 0c0-.8.6-1.6 1.5-2.7z" />
    </>
  ),
  fallen_tree: (
    <>
      <path d="M3 20.5h18M5.5 20.5l7.3-7.3M9.2 16.8l-2-1" />
      <path d="M12.8 13.2c-1.5-1.6-.7-4 1.3-4.4.3-2 2.8-2.9 4.2-1.5 1.9-.2 3.1 2 1.9 3.5.8 1.8-.7 3.7-2.6 3.2-1.2 1.2-3.4 1-4.8-.8z" />
    </>
  ),
  stray_animals: (
    <>
      <path d="M8.5 6.5h7c1.7 0 3 1.4 3 3.2v3.6a6.5 6.5 0 0 1-13 0V9.7c0-1.8 1.3-3.2 3-3.2z" />
      <path d="M8.5 6.5 4.2 8.2l.6 5.6 1.7-1.6M15.5 6.5l4.3 1.7-.6 5.6-1.7-1.6" />
      <path d="M10 11h.01M14 11h.01M10.9 14.6h2.2L12 15.8zM12 15.8v1.2" />
    </>
  ),
  other: (
    <>
      <path d="M12 21s6.5-5.9 6.5-11a6.5 6.5 0 0 0-13 0c0 5.1 6.5 11 6.5 11z" />
      <path d="M12 7.5v3.2M12 13.2h.01" />
    </>
  ),
};

export function CategoryIcon({ id, ...rest }: P & { id: string }) {
  return <Svg {...rest}>{CATEGORY_PATHS[id] || CATEGORY_PATHS.other}</Svg>;
}

// ---------- interface
const UI_PATHS = {
  share: <><circle cx="17.5" cy="5.5" r="2.5" /><circle cx="6.5" cy="12" r="2.5" /><circle cx="17.5" cy="18.5" r="2.5" /><path d="m8.7 10.8 6.6-4M8.7 13.2l6.6 4" /></>,
  mic: <><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M9 21h6" /></>,
  ledger: <><path d="M6 3.5h12v17H6z" /><path d="M9 8h6M9 11.5h6M9 15h3.5" /></>,
  map: <><path d="M3.5 6.5 9 4l6 2.5L20.5 4v13.5L15 20l-6-2.5L3.5 20z" /><path d="M9 4v13.5M15 6.5V20" /></>,
  chart: <><path d="M4 20h16" /><path d="M6.5 20v-6M11 20V8M15.5 20v-9M20 20V5" /></>,
  person: <><circle cx="12" cy="8" r="3.6" /><path d="M5 20.5c.8-3.6 3.6-5.5 7-5.5s6.2 1.9 7 5.5" /></>,
  pin: <><path d="M12 21s6.5-5.9 6.5-11a6.5 6.5 0 0 0-13 0c0 5.1 6.5 11 6.5 11z" /><circle cx="12" cy="10" r="2.3" /></>,
  camera: <><path d="M4 8h3.5L9 5.5h6L16.5 8H20v11H4z" /><circle cx="12" cy="13.2" r="3.2" /></>,
  image: <><rect x="4" y="5" width="16" height="14" rx="1.5" /><circle cx="9" cy="10" r="1.6" /><path d="m4.5 17.5 5-5 3.5 3.5 2.5-2.5 4 4" /></>,
  close: <path d="M6 6l12 12M18 6 6 18" />,
  check: <path d="M5 12.5 10 17.5 19 7" />,
  cross: <path d="M7 7l10 10M17 7 7 17" />,
  plus: <path d="M12 5v14M5 12h14" />,
  reopen: <><path d="M5 12a7 7 0 0 1 12-4.9L19 9" /><path d="M19 4.5V9h-4.5" /><path d="M19 12a7 7 0 0 1-12 4.9L5 15" /></>,
  withdraw: <><path d="M9 7 4.5 11.5 9 16" /><path d="M4.5 11.5H14a5.5 5.5 0 0 1 0 11h-1" /></>,
  edit: <><path d="M4 20h4L19 9l-4-4L4 16z" /><path d="M13.5 6.5l4 4" /></>,
  speaker: <><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" /><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11" /></>,
  stop: <rect x="6.5" y="6.5" width="11" height="11" rx="1.5" />,
  back: <path d="M14.5 5.5 8 12l6.5 6.5" />,
  forward: <path d="M9.5 5.5 16 12l-6.5 6.5" />,
  download: <><path d="M12 4v11M7 10.5l5 5 5-5" /><path d="M4.5 19.5h15" /></>,
  lock: <><rect x="5" y="10.5" width="14" height="10" rx="1.5" /><path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5" /></>,
  alert: <><path d="M12 4 2.8 19.5h18.4z" /><path d="M12 10v4.2M12 17h.01" /></>,
  megaphone: <><path d="M4 10v4h3l8 4.5v-13L7 10z" /><path d="M7 14l1.2 5H10.5l-.9-4" /><path d="M18.5 9.5v5" /></>,
  people: <><circle cx="9" cy="8.5" r="3" /><path d="M3.5 19.5c.6-3 2.8-4.7 5.5-4.7s4.9 1.7 5.5 4.7" /><path d="M16 5.8a3 3 0 0 1 0 5.6M17.5 14.9c1.6.6 2.7 2.2 3 4.6" /></>,
  flag: <><path d="M5.5 21V4" /><path d="M5.5 4.5h11l-2 3.7 2 3.8h-11" /></>,
  sparkle: <path d="M12 4v4M12 16v4M4 12h4M16 12h4" />,
  heart: <path d="M12 20s-7.5-4.6-7.5-10A4.3 4.3 0 0 1 12 7.6 4.3 4.3 0 0 1 19.5 10c0 5.4-7.5 10-7.5 10z" />,
} as const;

export type IconName = keyof typeof UI_PATHS;

// Icons that point along the reading direction; mirrored in right-to-left languages.
const DIRECTIONAL = new Set<IconName>(["back", "forward", "withdraw"]);

export function Icon({ name, className, ...rest }: P & { name: IconName }) {
  const cls = DIRECTIONAL.has(name) ? `icon-dir${className ? ` ${className}` : ""}` : className;
  return <Svg className={cls} {...rest}>{UI_PATHS[name]}</Svg>;
}
