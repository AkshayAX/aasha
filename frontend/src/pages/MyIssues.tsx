import { useState } from "react";
import { Link } from "react-router-dom";
import { Api, Issue } from "../api/client";
import { ErrorNote, IssueCard, Spinner } from "../components/common";
import { Icon } from "../components/icons";
import { useApp } from "../state/AppContext";
import { usePaged } from "../state/usePaged";

export default function MyIssues() {
  const { t, user, refreshUser } = useApp();
  const [filter, setFilter] = useState<"all" | "open" | "resolved">("all");
  const [voteError, setVoteError] = useState("");
  const list = usePaged<Issue>(
    (cursor) => Api.issues({ mine: true, status: filter, limit: 20, cursor: cursor ?? undefined }),
    [filter, user?.id], !!user,
  );
  const items = list.items;
  const error = voteError || list.error;

  if (!user) {
    return (
      <section className="card center">
        <p>{t("loginToSeeMine")}</p>
        <Link className="btn primary" to="/login">{t("login")}</Link>
      </section>
    );
  }

  // Update the voted complaint in place, so the list (and the pages already loaded) stays where it is.
  const vote = async (id: string, v: "resolved" | "unresolved") => {
    setVoteError("");
    try {
      const { issue } = await Api.vote(id, v);
      list.setItems((prev) => prev && prev.map((i) => (i.id === issue.id ? issue : i)));
      await refreshUser();
    } catch (e) {
      setVoteError((e as Error).message);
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
        {t("statusFollowsMajority")}
      </p>
      <ErrorNote error={error} />
      {items === null ? <Spinner /> : items.length === 0 ? <p className="muted">{t("empty")}</p> : (
        <div className="list">
          {items.map((i) => (
            <IssueCard key={i.id} issue={i} actions={
              <>
                <span className="tally" title={t("votesFixedNotFixed")}>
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
      {list.hasMore && (
        <button className="btn ghost load-more" onClick={list.loadMore} disabled={list.loading}>
          {list.loading ? t("loading") : t("loadMore")}
        </button>
      )}
    </section>
  );
}
