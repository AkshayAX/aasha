export function Tile({ label, value, sub }: { label: string; value: number | string; sub?: string }) {
  return (
    <div className="tile">
      <span className="tile-label">{label}</span>
      <strong className="tile-value">{value}</strong>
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
