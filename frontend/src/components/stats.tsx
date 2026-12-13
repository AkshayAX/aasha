export function Tile({ label, value, sub }: { label: string; value: number | string; sub?: string }) {
  return (
    <div className="tile">
      <span className="tile-label">{label}</span>
      {/* monospace only for figures: words ("< 1 day", Indic scripts) set in a fixed-width face spread apart */}
      <strong className={`tile-value${typeof value === "string" && !/^[\d₹,.%\s]+$/.test(value) ? " words" : ""}`}>{value}</strong>
      {sub && <span className="tile-sub">{sub}</span>}
    </div>
  );
}

export function MiniBar({ value, max }: { value: number; max: number }) {
  return (
    <span className="minibar" title={String(value)}>
      <span style={{ width: `${(value / Math.max(max, 1)) * 100}%` }} />
      <em>{value}</em>
    </span>
  );
}
