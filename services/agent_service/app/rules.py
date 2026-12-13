"""Offline rule engine: the voice assistant as a deterministic LangGraph state machine.

Used when no LLM provider is configured (the app must run with no secrets) or the provider is failing
(see providers/chat.py CircuitBreaker). The graph is stateless: the client sends back the `session`
it received (stage + draft + pending action), so any replica can serve any turn.

    understand ─┬─ report ──────────► draft_report
                ├─ edit ────────────► edit_draft
                ├─ confirm ─────────► submit_report | submit_vote
                ├─ list ────────────► list_issues
                ├─ mark_(un)resolved► pick_issue ─► (confirm_vote | choose_issue)
                ├─ choose ──────────► choose_issue
                └─ cancel | help ───► cancel | help
    every action node ─► localize (languages without templates get the English reply) ─► END
"""
import logging
from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from aasha_common.languages import detect_language

from . import nlu
from .clients import IssueClient, ServiceError
from .messages import (
    CURRENT_LOCATION,
    STATUS_SPOKEN,
    describe,
    has_templates,
    number,
    ordinal,
    people,
    pick,
    r_of_n,
    say,
    who_reported,
)

log = logging.getLogger(__name__)


class TurnState(TypedDict, total=False):
    text: str
    language: str
    location: dict | None
    photo_url: str | None
    session: dict
    intent: str
    nlu: dict
    engine: str
    reply: str
    reply_language: str
    ui: dict


def _deps(config: RunnableConfig) -> tuple[None, IssueClient, list[dict]]:
    c = config["configurable"]
    return None, c["issues"], c["categories"]


def _cat(categories: list[dict], cid: str | None) -> dict:
    return next((c for c in categories if c["id"] == cid), None) or next(c for c in categories if c["id"] == "other")


def _cat_name(cat: dict, lang: str) -> str:
    return (cat.get("names") or {}).get(lang) or cat["name_en"]


def _area_name(area: dict | None, lang: str) -> str | None:
    if not area:
        return None
    return (area.get("names") or {}).get(lang) or area.get("name")


def _spoken(cat: dict, lang: str) -> str:
    spoken = cat.get("spoken") or {}
    return spoken.get(lang) or spoken.get("en") or cat["name_en"].lower()


def _sentence_case(text: str) -> str:
    """Lower-case the first letter so a title reads naturally mid-sentence (keeps 'MG Road', 'BTM')."""
    first = text.split(" ", 1)[0] if text else ""
    if len(first) > 1 and first.isupper():
        return text
    return text[:1].lower() + text[1:]


def _issue_desc(issue: dict, lang: str, categories: list[dict]) -> str:
    """How Aasha *says* an issue in `lang`: the reporter's own words when stored in that language,
    else '<spoken category> in <local area name>'. Never an English sentence inside a Kannada reply."""
    titles = issue.get("titles") or {}
    cat = _cat(categories, issue.get("category_id"))
    if lang == "en":
        # Auto titles like "Potholes & road damage near Kengeri" read badly aloud: say "the pothole in Kengeri".
        if issue["title"].startswith(cat["name_en"]):
            return describe(_spoken(cat, "en"), _area_name(issue.get("area"), "en"), "en")
        return _sentence_case(issue["title"])
    if titles.get(lang):
        return titles[lang]
    if not has_templates(lang):  # AI-tier language: English phrase, translated later by `localize`
        return describe(_spoken(cat, "en"), _area_name(issue.get("area"), "en"), "en")
    return describe(_spoken(cat, lang), _area_name(issue.get("area"), lang), lang)


# ------------------------------------------------------------------ understanding
async def understand(state: TurnState, config: RunnableConfig) -> TurnState:
    _, _, categories = _deps(config)
    text = state.get("text", "")
    lang = detect_language(text, state.get("language", "en"))
    stage = (state.get("session") or {}).get("stage", "idle")

    # Cheap deterministic checks first: yes/no at a confirmation step should never need an LLM.
    # The "is your own complaint fixed?" question is always answered by rules.
    if stage == "confirm_own" or (
            stage in {"confirm_report", "confirm_vote", "choose_issue"} and (nlu.is_cancel(text) or nlu.is_confirm(text))):
        return {"language": lang, "intent": nlu.detect_intent(text, stage, categories), "nlu": {}, "engine": "rules"}

    return {"language": lang, "intent": nlu.detect_intent(text, stage, categories), "nlu": {}, "engine": "rules"}


def route(state: TurnState) -> str:
    intent = state["intent"]
    stage = (state.get("session") or {}).get("stage", "idle")
    if stage == "confirm_own":
        # "it's fixed" (or "yes" when we asked whether it is fixed) -> vote; "new complaint" -> the draft.
        ask_fixed = (state.get("session") or {}).get("ask_fixed")
        if intent == "mark_resolved" or (intent == "confirm" and ask_fixed):
            return "submit_vote"
        return "keep_draft" if intent == "new" else "own_kept"
    if intent == "confirm":
        return {"confirm_report": "submit_report", "confirm_vote": "submit_vote"}.get(stage, "help")
    if intent in {"mark_resolved", "mark_unresolved"}:
        return "pick_issue"
    if intent == "choose":
        return "choose_issue" if stage == "choose_issue" else "help"
    if intent == "edit":
        return "edit_draft" if stage == "confirm_report" else "draft_report"
    return {"report": "draft_report", "list": "list_issues", "cancel": "cancel"}.get(intent, "help")


# ------------------------------------------------------------------ report flow
def _draft_desc(draft: dict, cat: dict, lang: str, place_local: str | None) -> str:
    if lang == "en":
        desc = _sentence_case(draft["title"])
        place = draft.get("place")
        return desc if not place or place.lower() in desc.lower() else f"{desc}, in {place}"
    if draft.get("title_local"):
        return draft["title_local"]
    return describe(_spoken(cat, "en"), draft.get("place") or None, "en") if not has_templates(lang) \
        else describe(_spoken(cat, lang), place_local, lang) or pick(CURRENT_LOCATION, lang)


async def draft_report(state: TurnState, config: RunnableConfig) -> TurnState:
    _, issues, categories = _deps(config)
    lang, text, data = state["language"], state["text"], state.get("nlu") or {}
    cat_id = data.get("category") or nlu.classify_category(text, categories)[0]
    cat = _cat(categories, cat_id)
    loc = state.get("location") or {}
    place, place_local, nearby = None, None, []
    if loc.get("lat") is not None:
        try:
            geo = await issues.geocode(loc["lat"], loc["lng"])
            area = geo.get("area")
            place = area["name"] if area else None
            place_local = _area_name(area, lang)
            nearby = await issues.nearby(loc["lat"], loc["lng"], cat["id"])
        except ServiceError as exc:
            log.warning("geocode/nearby failed: %s", exc)
    nearby_count = len(nearby)
    title = (data.get("title") or nlu.make_title(text, _spoken(cat, "en").capitalize(), place, lang))[:160]
    draft = {
        "category_id": cat["id"],
        "title": title,
        "title_local": data.get("title_local") or (
            title if lang == "en" else describe(_spoken(cat, lang), place_local, lang) if has_templates(lang) else None),
        "description": (data.get("description") or text).strip()[:4000],
        "severity": data.get("severity") if data.get("severity") in {"low", "medium", "high"} else nlu.severity_of(text),
        "transcript": text,
        "language": lang,
        "lat": loc.get("lat"),
        "lng": loc.get("lng"),
        "place": place,
        "place_local": place_local,
        "photo_url": state.get("photo_url"),
    }
    # Safety net: describing an open problem *you* already reported here usually means "it's fixed"
    # (or the rules missed the word for fixed). Ask instead of drafting a duplicate.
    own = await _own_open_issue(issues, nearby)
    if own:
        chosen = _candidate(own, lang, categories)
        spoken = _spoken(cat, lang if has_templates(lang) else "en")  # "the garbage problem in Kengeri"
        own_desc = describe(spoken, _area_name(own.get("area"), lang if has_templates(lang) else "en") or place_local,
                            lang if has_templates(lang) else "en")
        # "The light is *not working*" says it is still broken: don't ask whether it's fixed.
        ask_fixed = not nlu.negated(nlu.normalize(text))
        return {"reply": say("own_duplicate" if ask_fixed else "own_still_open", lang, desc=own_desc,
                             num=int(own["code"].split("-")[-1])),
                "session": {"stage": "confirm_own", "draft": draft, "ask_fixed": ask_fixed,
                            "pending_vote": {**chosen, "vote": "resolved"}},
                "ui": {"issues": [own], "draft": draft}}
    hint = say("nearby_hint", lang) if nearby_count else ""
    reply = say("draft_ready", lang, desc=_draft_desc(draft, cat, lang, place_local), nearby=hint)
    return {"reply": reply, "session": {"stage": "confirm_report", "draft": draft}, "ui": {"draft": draft}}


async def _own_open_issue(issues: IssueClient, nearby: list[dict]) -> dict | None:
    open_near = [i for i in nearby if i["status"] == "open"]
    if not open_near or not issues.headers:
        return None
    try:
        mine = {i["id"] for i in await issues.mine_among([i["id"] for i in open_near])}
    except ServiceError:
        return None
    return next((i for i in open_near if i["id"] in mine), None)


async def own_kept(state: TurnState, config: RunnableConfig) -> TurnState:
    return {"reply": say("own_kept", state["language"]), "session": {"stage": "idle"}}


async def keep_draft(state: TurnState, config: RunnableConfig) -> TurnState:
    """The user said it's a different problem: show the new draft as usual."""
    _, _, categories = _deps(config)
    lang = state["language"]
    draft = (state.get("session") or {}).get("draft") or {}
    cat = _cat(categories, draft.get("category_id"))
    reply = say("draft_ready", lang, desc=_draft_desc(draft, cat, lang, draft.get("place_local")), nearby="")
    return {"reply": reply, "session": {"stage": "confirm_report", "draft": draft}, "ui": {"draft": draft}}


async def edit_draft(state: TurnState, config: RunnableConfig) -> TurnState:
    _, _, categories = _deps(config)
    lang, text = state["language"], state["text"]
    draft = dict((state.get("session") or {}).get("draft") or {})
    edits = (state.get("nlu") or {}).get("edits") or {}
    if not edits:  # rules: a category keyword switches category, anything else adds detail
        cat_id, score = nlu.classify_category(text, categories)
        if score >= 1 and cat_id != draft.get("category_id"):
            edits = {"category": cat_id}
        else:
            edits = {"description": f"{draft.get('description', '')} {text}".strip()}
    if edits.get("category"):
        draft["category_id"] = _cat(categories, edits["category"])["id"]
        if lang != "en" and has_templates(lang) and not (state.get("nlu") or {}).get("edits", {}).get("title_local"):
            # regenerate the auto local phrase for the new category
            draft["title_local"] = describe(_spoken(_cat(categories, draft["category_id"]), lang),
                                            draft.get("place_local"), lang)
    for key in ("title", "title_local", "description", "severity"):
        if edits.get(key):
            draft[key] = edits[key]
    if state.get("photo_url"):
        draft["photo_url"] = state["photo_url"]
    cat = _cat(categories, draft.get("category_id"))
    reply = say("draft_updated", lang, desc=_draft_desc(draft, cat, lang, draft.get("place_local")))
    return {"reply": reply, "session": {"stage": "confirm_report", "draft": draft}, "ui": {"draft": draft}}


async def submit_report(state: TurnState, config: RunnableConfig) -> TurnState:
    _, issues, _ = _deps(config)
    lang = state["language"]
    session = state.get("session") or {}
    draft = dict(session.get("draft") or {})
    loc = state.get("location") or {}
    if draft.get("lat") is None and loc.get("lat") is not None:
        draft["lat"], draft["lng"] = loc["lat"], loc["lng"]
    if state.get("photo_url"):
        draft["photo_url"] = state["photo_url"]
    if not issues.headers:
        return {"reply": say("login_required", lang), "session": session, "ui": {"draft": draft}}
    if draft.get("lat") is None:
        return {"reply": say("need_location", lang), "session": {**session, "draft": draft}, "ui": {"draft": draft}}
    payload = {k: draft.get(k) for k in ("category_id", "title", "title_local", "description", "severity", "lat",
                                         "lng", "photo_url", "transcript", "language")}
    payload["source"] = "voice"
    try:
        res = await issues.create_report(payload)
    except ServiceError as exc:
        return {"reply": say("service_error", lang, detail=exc.detail), "session": session, "ui": {"draft": draft}}
    issue = res["issue"]
    key = ("already_reported" if res["already_reported"] else "posted_reopened" if res["reopened"]
           else "posted_merged" if res["merged"] else "posted_new")
    num = int(issue["code"].split("-")[-1])
    return {"reply": say(key, lang, num=num, people=people(issue["reporters_count"], lang)),
            "session": {"stage": "idle"}, "ui": {"created": res}}


# ------------------------------------------------------------------ tracking flow
def _list_items(items: list[dict], lang: str, categories: list[dict]) -> str:
    return " ".join(
        say("item_lead", lang, ord=ordinal(i, lang), desc=_issue_desc(it, lang, categories),
            status=pick(STATUS_SPOKEN[it["status"]], lang), who=who_reported(it["reporters_count"], lang))
        for i, it in enumerate(items))


async def list_issues(state: TurnState, config: RunnableConfig) -> TurnState:
    _, issues, categories = _deps(config)
    lang = state["language"]
    if not issues.headers:
        return {"reply": say("login_required", lang), "session": {"stage": "idle"}}
    try:
        mine = await issues.my_issues()
    except ServiceError as exc:
        return {"reply": say("service_error", lang, detail=exc.detail), "session": {"stage": "idle"}}
    if not mine:
        return {"reply": say("list_none", lang), "session": {"stage": "idle"}, "ui": {"issues": []}}
    wanted = (state.get("nlu") or {}).get("status_filter") or nlu.status_filter(nlu.normalize(state["text"]))
    if wanted in {"resolved", "open"}:
        return _filtered_list(mine, wanted, lang, categories)
    if len(mine) == 1:
        it = mine[0]
        item = say("item_single", lang, desc=_issue_desc(it, lang, categories),
                   status=pick(STATUS_SPOKEN[it["status"]], lang), who=who_reported(it["reporters_count"], lang))
        reply = say("list_one", lang, item=item, closing=say(f"closing_{'resolved' if it['status'] == 'resolved' else 'open'}", lang))
    else:
        reply = say("list_many", lang, n=number(len(mine), lang), items=_list_items(mine[:5], lang, categories),
                    latest=say("list_latest", lang) if len(mine) > 5 else "")
    return {"reply": reply,
            "session": {"stage": "idle"}, "ui": {"issues": mine}}


def _filtered_list(mine: list[dict], wanted: str, lang: str, categories: list[dict]) -> TurnState:
    """Answer "has any been solved?" / "which are still pending?"."""
    hits = [i for i in mine if i["status"] == wanted]
    if not hits:
        key = "filtered_none_resolved" if wanted == "resolved" else "filtered_none_open"
        return {"reply": say(key, lang, n=number(len(mine), lang)), "session": {"stage": "idle"}, "ui": {"issues": mine}}
    items = " ".join(
        say("filtered_item", lang, ord=ordinal(i, lang), desc=_issue_desc(it, lang, categories),
            who=who_reported(it["reporters_count"], lang))
        for i, it in enumerate(hits[:5])) if len(hits) > 1 else say(
        "filtered_item_single", lang, desc=_issue_desc(hits[0], lang, categories),
        who=who_reported(hits[0]["reporters_count"], lang))
    key = f"filtered_{wanted}_one" if len(hits) == 1 else f"filtered_{wanted}_many"
    closing = say("closing_resolved" if wanted == "resolved" else "closing_open", lang)
    return {"reply": say(key, lang, k=number(len(hits), lang), n=number(len(mine), lang), items=items, closing=closing),
            "session": {"stage": "idle"}, "ui": {"issues": hits}}


def _candidate(it: dict, lang: str, categories: list[dict]) -> dict:
    return {"id": it["id"], "title": _issue_desc(it, lang, categories), "code": it["code"],
            "status": it["status"], "category_id": it["category_id"]}


def _choose_items(options: list[dict], lang: str) -> str:
    return " ".join(say("choose_item", lang, ord=ordinal(n, lang), desc=o["title"]) for n, o in enumerate(options))


async def pick_issue(state: TurnState, config: RunnableConfig) -> TurnState:
    _, issues, categories = _deps(config)
    lang, text = state["language"], state["text"]
    vote = "resolved" if state["intent"] == "mark_resolved" else "unresolved"
    if not issues.headers:
        return {"reply": say("login_required", lang), "session": {"stage": "idle"}}
    try:
        mine = await issues.my_issues()
    except ServiceError as exc:
        return {"reply": say("service_error", lang, detail=exc.detail), "session": {"stage": "idle"}}
    if not mine:
        return {"reply": say("list_none", lang), "session": {"stage": "idle"}}

    # Prefer issues whose current status the vote would change.
    preferred = [i for i in mine if i["status"] == ("open" if vote == "resolved" else "resolved")] or mine
    target = (state.get("nlu") or {}).get("target") or {}
    cat_id = target.get("category")
    if not cat_id:
        cid, score = nlu.classify_category(text, categories)
        cat_id = cid if score else None
    pool = [i for i in preferred if i["category_id"] == cat_id] if cat_id else preferred
    pool = pool or preferred
    code_hit = [i for i in pool if i["code"].lower().replace("-", "") in nlu.normalize(text).replace("-", "")]
    if code_hit:
        pool = code_hit
    elif len(pool) > 1:
        idx, score = nlu.fuzzy_pick(target.get("keywords") or text, pool,
                                    key=lambda i: " ".join([i["title"], *(i.get("titles") or {}).values()]))
        if idx is not None and score >= 75:
            pool = [pool[idx]]

    if len(pool) == 1:
        chosen = _candidate(pool[0], lang, categories)
        return {"reply": say(f"confirm_vote_{vote}", lang, desc=chosen["title"]),
                "session": {"stage": "confirm_vote", "pending_vote": {**chosen, "vote": vote}},
                "ui": {"issues": [pool[0]]}}
    options = [_candidate(i, lang, categories) for i in pool[:5]]
    items = _choose_items(options, lang)
    return {"reply": say("choose", lang, items=items),
            "session": {"stage": "choose_issue", "candidates": options, "vote": vote},
            "ui": {"issues": pool[:5]}}


async def choose_issue(state: TurnState, config: RunnableConfig) -> TurnState:
    lang = state["language"]
    session = state.get("session") or {}
    options = session.get("candidates") or []
    choice = (state.get("nlu") or {}).get("choice")
    if not isinstance(choice, int):
        choice = nlu.parse_choice(state["text"], len(options))
    if choice is None:
        idx, score = nlu.fuzzy_pick(state["text"], options)
        choice = idx + 1 if idx is not None and score >= 70 else None
    if choice is None or not 1 <= choice <= len(options):
        return {"reply": say("choose", lang, items=_choose_items(options, lang)), "session": session}
    chosen, vote = options[choice - 1], session.get("vote", "resolved")
    return {"reply": say(f"confirm_vote_{vote}", lang, desc=chosen["title"]),
            "session": {"stage": "confirm_vote", "pending_vote": {**chosen, "vote": vote}}}


async def submit_vote(state: TurnState, config: RunnableConfig) -> TurnState:
    _, issues, _ = _deps(config)
    lang = state["language"]
    pending = (state.get("session") or {}).get("pending_vote") or {}
    try:
        res = await issues.vote(pending["id"], pending["vote"])
    except (ServiceError, KeyError) as exc:
        detail = exc.detail if isinstance(exc, ServiceError) else "nothing to confirm"
        return {"reply": say("service_error", lang, detail=detail), "session": {"stage": "idle"}}
    issue = res["issue"]
    if pending["vote"] == "resolved":
        if issue["status"] != "resolved":
            key = "voted_still_open"
        else:
            key = "voted_resolved_solo" if issue["reporters_count"] <= 1 else "voted_resolved_now"
    else:
        key = "voted_reopened" if res.get("status_changed") else "voted_unresolved"
    reply = say(key, lang, r_of_n=r_of_n(issue["resolved_votes"], issue["reporters_count"], lang))
    return {"reply": reply,
            "session": {"stage": "idle"}, "ui": {"issues": [issue]}}


async def cancel(state: TurnState, config: RunnableConfig) -> TurnState:
    return {"reply": say("cancelled", state["language"]), "session": {"stage": "idle"}}


async def help_(state: TurnState, config: RunnableConfig) -> TurnState:
    session = state.get("session") or {"stage": "idle"}
    return {"reply": say("help", state["language"]), "session": session}


async def localize(state: TurnState, config: RunnableConfig) -> TurnState:
    """Reply templates exist for en/kn/hi; other languages get English from the rule engine
    (the LLM agent answers them natively)."""
    lang = state.get("language", "en")
    return {"reply_language": lang if has_templates(lang) else "en"}


def build_rules_graph() -> Any:
    g = StateGraph(TurnState)
    g.add_node("understand", understand)
    for name, fn in [("draft_report", draft_report), ("edit_draft", edit_draft), ("submit_report", submit_report),
                     ("list_issues", list_issues), ("pick_issue", pick_issue), ("choose_issue", choose_issue),
                     ("submit_vote", submit_vote), ("keep_draft", keep_draft), ("own_kept", own_kept), ("cancel", cancel), ("help", help_)]:
        g.add_node(name, fn)
        g.add_edge(name, "localize")
    g.add_node("localize", localize)
    g.add_edge("localize", END)
    g.add_edge(START, "understand")
    g.add_conditional_edges("understand", route)
    return g.compile()
