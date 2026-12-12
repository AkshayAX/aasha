import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Api, LeaderRow, Rewards as RewardsData } from "../api/client";
import { useApp } from "../state/AppContext";

const TIER_LABEL = ["", "Bronze", "Silver", "Gold"];

/** Level, badges with progress, how points are earned, and the points history. */
export function MyRewards() {
  const { user } = useApp();
  const [r, setR] = useState<RewardsData | null>(null);
  useEffect(() => { if (user) Api.myRewards().then(setR).catch(() => undefined); }, [user]);
  if (!r) return null;
  const next = r.level.next;
  const span = next ? next.at - r.level.floor : 1;
  const done = next ? r.points - r.level.floor : 1;

  return (
    <div className="card stack rewards">
      <div className="level-row">
        <div>
          <div className="muted small">Level {r.level.level}</div>
          <h3 className="level-name">{r.level.name}</h3>
        </div>
        <div className="level-points"><strong>{r.points}</strong> <span className="muted small">points</span></div>
      </div>
      {next && (
        <div>
          <div className="meter" role="progressbar" aria-valuemin={0} aria-valuemax={span} aria-valuenow={done}
            aria-label={`Progress to ${next.name}`}>
            <span style={{ width: `${Math.min(100, (done / span) * 100)}%` }} />
          </div>
          <p className="muted small">{next.remaining} points to {next.name}</p>
        </div>
      )}

      <h4 className="eyebrow">Badges</h4>
      <ul className="badges">
        {r.badges.map((b) => (
          <li key={b.id} className={`badge tier-${b.tier}`} title={b.description}>
            <span className="badge-medal" aria-hidden>{b.tier ? TIER_LABEL[b.tier][0] : "·"}</span>
            <span className="badge-text">
              <strong>{b.name}</strong>
              <span className="small">{b.tier ? `${TIER_LABEL[b.tier]} · ` : ""}{b.description}</span>
              <span className="small muted">
                {b.next_at ? `${b.count} / ${b.next_at} ${b.unit} for ${TIER_LABEL[b.tier + 1].toLowerCase()}`
                  : `${b.count} ${b.unit} · top tier`}
              </span>
            </span>
          </li>
        ))}
      </ul>

      {r.rules && (
        <details>
          <summary className="small">How points are earned</summary>
          <p className="muted small">Points come only from what other citizens confirm, so they can't be farmed by
            filing reports. Withdrawing a report takes back what it earned. Up to {r.daily_cap} points a day.</p>
          <table className="board compact">
            <tbody>
              {r.rules.map((rule) => <tr key={rule.id}><td>{rule.label}</td><td className="num">+{rule.points}</td></tr>)}
            </tbody>
          </table>
        </details>
      )}

      {r.history && r.history.length > 0 && (
        <details>
          <summary className="small">Points history</summary>
          <table className="board compact">
            <tbody>
              {r.history.map((h, i) => (
                <tr key={i}>
                  <td className="small">{h.label}{h.issue_id && h.issue_code && <> · <Link to={`/issues/${h.issue_id}`}>{h.issue_code}</Link></>}
                    {h.note === "daily cap" && <span className="muted"> · daily cap reached</span>}
                    <div className="muted">{new Date(h.earned_at).toLocaleDateString()}</div></td>
                  <td className="num">{h.points > 0 ? `+${h.points}` : h.points}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </div>
  );
}

const PERIODS = [["week", "This week"], ["month", "This month"], ["all", "All time"]] as const;

/** Leaderboard by period, across India or one state. */
export function Leaderboard() {
  const { t, user } = useApp();
  const [period, setPeriod] = useState<"week" | "month" | "all">("month");
  const [state, setState] = useState("");
  const [rows, setRows] = useState<LeaderRow[]>([]);
  const [states, setStates] = useState<{ code: string; name: string }[]>([]);

  const [picked, setPicked] = useState(false);   // until the user picks, an empty month falls back to all time
  useEffect(() => {
    Api.leaderboard(period, state || undefined).then((r) => {
      if (!picked && r.length === 0 && period === "month") setPeriod("all");
      else setRows(r);
    }).catch(() => setRows([]));
  }, [period, state, user, picked]);
  useEffect(() => {
    fetch("/api/issues/directory/coverage").then((r) => r.json())
      .then((c: { regions: { code: string | null; name: string }[] }) =>
        setStates(c.regions.filter((x) => x.code).map((x) => ({ code: x.code!, name: x.name }))
          .sort((a, b) => a.name.localeCompare(b.name))))
      .catch(() => undefined);
  }, []);

  return (
    <div className="card">
      <h3 style={{ marginTop: 0 }}>{t("leaderboard")}</h3>
      <div className="row-actions">
        <div className="segmented" role="tablist">
          {PERIODS.map(([id, label]) => (
            <button key={id} role="tab" aria-selected={period === id} className={period === id ? "active" : ""}
              onClick={() => { setPicked(true); setPeriod(id); }}>{label}</button>
          ))}
        </div>
        <select value={state} onChange={(e) => setState(e.target.value)} aria-label="State">
          <option value="">All of India</option>
          {states.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}
        </select>
      </div>
      {rows.length === 0 ? <p className="muted small">No confirmed contributions yet for this period.</p> : (
        <table className="board">
          <tbody>
            {rows.map((b) => (
              <tr key={b.nickname} className={b.nickname === user?.nickname ? "me" : ""}>
                <td>{b.rank}</td>
                <td>@{b.nickname}{b.level && <span className="muted small"> · {b.level}</span>}</td>
                <td>{b.points}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
