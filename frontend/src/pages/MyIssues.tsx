import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Api, Issue } from "../api/client";
import { ErrorNote, IssueCard, Spinner } from "../components/common";
import { Icon } from "../components/icons";
import { useApp } from "../state/AppContext";

export default function MyIssues() {
  const { t, user, lang, refreshUser } = useApp();
  const [items, setItems] = useState<Issue[] | null>(null);
  const [filter, setFilter] = useState<"all" | "open" | "resolved">("all");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setItems((await Api.issues({ mine: true, status: filter, limit: 100 })).items);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [filter]);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  if (!user) {
    return (
      <section className="card center">
        <p>{lang === "kn" ? "ನಿಮ್ಮ ದೂರುಗಳನ್ನು ನೋಡಲು ಲಾಗಿನ್ ಆಗಿ." : "Log in to see the issues you reported."}</p>
        <Link className="btn primary" to="/login">{t("login")}</Link>
      </section>
    );
  }

  const vote = async (id: string, v: "resolved" | "unresolved") => {
    setError("");
    try {
      await Api.vote(id, v);
      await Promise.all([load(), refreshUser()]);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <section>
      <div className="page-head">
        <h2>{t("navMine")}</h2>
        <div className="seg small">
          {(["all", "open", "resolved"] as const).map((f) => (
            <button key={f} className={filter === f ? "on" : ""} onClick={() => setFilter(f)}>
              {f === "all" ? t("allStatus") : t(f)}
            </button>
          ))}
        </div>
      </div>
      <p className="muted small" style={{ marginBottom: "0.9rem" }}>
        {lang === "kn"
          ? "ವರದಿ ಮಾಡಿದ ಎಲ್ಲರ ಬಹುಮತದಿಂದ ಸ್ಥಿತಿ ನಿರ್ಧಾರವಾಗುತ್ತದೆ. ನೀವು ಯಾವಾಗ ಬೇಕಾದರೂ ನಿಮ್ಮ ಮತ ಬದಲಾಯಿಸಬಹುದು."
          : "Status follows the majority of everyone who reported the issue. You can change your vote any time — the history is kept."}
      </p>
      <ErrorNote error={error} />
      {items === null ? <Spinner /> : items.length === 0 ? <p className="muted">{t("empty")}</p> : (
        <div className="list">
          {items.map((i) => (
            <IssueCard key={i.id} issue={i} actions={
              <>
                <span className="tally" title={lang === "kn" ? "ಮತಗಳು: ಸರಿಯಾಗಿದೆ / ಇಲ್ಲ" : "Votes: fixed / not fixed"}>
                  <span><Icon name="check" size={14} />{i.resolved_votes}</span>
                  <span><Icon name="cross" size={14} />{i.unresolved_votes}</span>
                </span>
                <button className="btn small good" onClick={() => vote(i.id, "resolved")}><Icon name="check" size={16} /> {t("markResolved")}</button>
                <button className="btn small ghost" onClick={() => vote(i.id, "unresolved")}><Icon name="cross" size={16} /> {t("markUnresolved")}</button>
              </>
            } />
          ))}
        </div>
      )}
    </section>
  );
}
