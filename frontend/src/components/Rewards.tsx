import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Api, LeaderRow, Rewards as RewardsData } from "../api/client";
import { Key } from "../i18n";
import { useApp } from "../state/AppContext";

// Badge, rule and level text is translated here from their stable ids (the server sends English).
const TIERS: Key[] = ["tierBronze", "tierSilver", "tierGold"];
const camel = (id: string) => id.split("_").map((w) => w[0].toUpperCase() + w.slice(1)).join("");
const levelKey = (n: number) => `level${n}` as Key;
const badgeKey = (id: string, part = "") => `badge${camel(id)}${part}` as Key;
const ruleKey = (id: string) => `rule${camel(id)}` as Key;

/** Level, badges with progress, how points are earned, and the points history. */
export function MyRewards() {
  const { user, t, lang } = useApp();
  const [r, setR] = useState<RewardsData | null>(null);
  useEffect(() => { if (user) Api.myRewards().then(setR).catch(() => undefined); }, [user]);
  if (!r) return null;
  const next = r.level.next;
  const historyLabel = (rule: string, note: string | null) => {
    if (rule !== "reversal") return t(ruleKey(rule));
    const original = (note || "").replace(/^withdrawn: /, "");
    return original && original !== note ? t("ruleReversed", { what: t(ruleKey(original)).toLowerCase() }) : t("reversed");
  };
  const span = next ? next.at - r.level.floor : 1;
  const done = next ? r.points - r.level.floor : 1;

  return (
    <div className="card stack rewards">
      <div className="level-row">
        <div>
          <div className="muted small">{t("levelN", { n: r.level.level })}</div>
          <h3 className="level-name">{t(levelKey(r.level.level))}</h3>
        </div>
        <div className="level-points"><strong>{r.points}</strong> <span className="muted small">{t("pointsWord", { count: r.points })}</span></div>
      </div>
      {next && (
        <div>
          <div className="meter" role="progressbar" aria-valuemin={0} aria-valuemax={span} aria-valuenow={done}
            aria-label={t("progressTo", { level: t(levelKey(r.level.level + 1)) })}>
            <span style={{ width: `${Math.min(100, (done / span) * 100)}%` }} />
          </div>
          <p className="muted small">{t("pointsTo", { count: next.remaining, level: t(levelKey(r.level.level + 1)) })}</p>
        </div>
      )}

      <h4 className="eyebrow">{t("badges")}</h4>
      <ul className="badges">
        {r.badges.map((b) => (
          <li key={b.id} className={`badge tier-${b.tier}`} title={t(badgeKey(b.id, "Desc"))}>
            <span className="badge-medal" aria-hidden>{b.tier ? t(TIERS[b.tier - 1]).slice(0, 1) : "·"}</span>
            <span className="badge-text">
              <strong>{t(badgeKey(b.id))}</strong>
              <span className="small">{b.tier ? `${t(TIERS[b.tier - 1])} · ` : ""}{t(badgeKey(b.id, "Desc"))}</span>
              <span className="small muted">
                {b.next_at ? t(badgeKey(b.id, "Progress"), { count: b.count, target: b.next_at, tier: t(TIERS[b.tier]) })
                  : t(badgeKey(b.id, "Top"), { count: b.count })}
              </span>
            </span>
          </li>
        ))}
      </ul>

      {r.rules && (
        <details>
          <summary className="small">{t("howPointsEarned")}</summary>
          <p className="muted small">{t("pointsExplainer", { cap: r.daily_cap ?? 0 })}</p>
          <table className="board compact">
            <tbody>
              {r.rules.map((rule) => <tr key={rule.id}><td>{t(ruleKey(rule.id))}</td><td className="num">+{rule.points}</td></tr>)}
            </tbody>
          </table>
        </details>
      )}

      {r.history && r.history.length > 0 && (
        <details>
          <summary className="small">{t("pointsHistory")}</summary>
          <table className="board compact">
            <tbody>
              {r.history.map((h, i) => (
                <tr key={i}>
                  <td className="small">{historyLabel(h.rule, h.note)}{h.issue_id && h.issue_code && <> · <Link to={`/issues/${h.issue_id}`}>{h.issue_code}</Link></>}
                    {h.note === "daily cap" && <span className="muted"> · {t("dailyCapReached")}</span>}
                    <div className="muted">{new Date(h.earned_at).toLocaleDateString(`${lang}-IN`)}</div></td>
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

const PERIODS = [["week", "thisWeek"], ["month", "thisMonth"], ["all", "allTime"]] as const;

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
              onClick={() => { setPicked(true); setPeriod(id); }}>{t(label)}</button>
          ))}
        </div>
        <select value={state} onChange={(e) => setState(e.target.value)} aria-label={t("state")}>
          <option value="">{t("allStates")}</option>
          {states.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}
        </select>
      </div>
      {rows.length === 0 ? <p className="muted small">{t("noContributionsYet")}</p> : (
        <table className="board">
          <tbody>
            {rows.map((b) => (
              <tr key={b.nickname} className={b.nickname === user?.nickname ? "me" : ""}>
                <td>{b.rank}</td>
                <td>@{b.nickname}{b.level_number && <span className="muted small"> · {t(levelKey(b.level_number))}</span>}</td>
                <td>{b.points}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
