"""One user turn: the LLM tool-calling agent when a provider is configured and healthy, otherwise the
offline rule engine. Both speak the same API, so the frontend never knows which one answered.

The response `session` mirrors the pending action in the shape the UI (and the rule engine) understand:
    {"conversation_id", "stage": idle|confirm_report|confirm_vote|confirm_action, "draft"?, "pending_vote"?}
so the draft card can be edited in the form, and a turn can fall back to rules mid-conversation.
"""
from __future__ import annotations

import logging
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from aasha_common.auth import CurrentUser
from aasha_common.languages import detect_language

from ..clients import IssueClient
from ..providers.chat import ChatModel, CircuitBreaker
from .graph import build_agent_graph, for_speech, text_of
from .tools import TurnContext

log = logging.getLogger(__name__)

_CONV_ID = re.compile(r"^[0-9a-f]{32}$")
EDITABLE_DRAFT_FIELDS = {"category_id", "title", "title_local", "description", "severity", "lat", "lng",
                         "place", "place_local", "photo_url"}
FALLBACK_REPLY = {
    "en": "Sorry, I didn't catch that. Could you say it again?",
    "kn": "ಕ್ಷಮಿಸಿ, ನನಗೆ ಅರ್ಥವಾಗಲಿಲ್ಲ. ಇನ್ನೊಮ್ಮೆ ಹೇಳುತ್ತೀರಾ?",
    "hi": "माफ़ कीजिए, मैं समझ नहीं पाई। क्या आप दोबारा कहेंगे?",
}


@dataclass
class TurnRequest:
    text: str
    language: str
    session: dict
    location: dict | None
    photo_url: str | None


def session_from_pending(pending: dict | None, conversation_id: str) -> dict:
    base: dict[str, Any] = {"conversation_id": conversation_id, "stage": "idle"}
    if not pending:
        return base
    if pending["kind"] == "report":
        return {**base, "stage": "confirm_report", "draft": pending["draft"], "action_id": pending["id"]}
    if pending["kind"] == "vote":
        return {**base, "stage": "confirm_vote", "action_id": pending["id"],
                "pending_vote": {"id": pending["issue_id"], "code": pending["code"], "title": pending["title"],
                                 "vote": pending["vote"]}}
    return {**base, "stage": "confirm_action", "action_id": pending["id"],
            "action": {"kind": pending["kind"], "code": pending.get("code"), "title": pending.get("title")}}


def pending_from_session(session: dict, turn: int) -> dict | None:
    """Rule-engine session -> agent pending action (keeps context when the LLM comes back)."""
    if session.get("stage") == "confirm_report" and session.get("draft"):
        return {"id": uuid.uuid4().hex[:8], "kind": "report", "created_turn": turn, "draft": session["draft"]}
    pv = session.get("pending_vote")
    if session.get("stage") == "confirm_vote" and pv:
        return {"id": uuid.uuid4().hex[:8], "kind": "vote", "created_turn": turn, "issue_id": pv["id"],
                "code": pv.get("code"), "vote": pv["vote"], "title": pv.get("title")}
    return None


class AgentRunner:
    def __init__(self, chat: ChatModel | None, checkpointer: Any, rules_graph: Any) -> None:
        self.chat = chat
        self.breaker = CircuitBreaker()
        self.graph = build_agent_graph(checkpointer) if chat else None
        self.rules = rules_graph

    @property
    def llm_ready(self) -> bool:
        return self.graph is not None and not self.breaker.is_open

    async def turn(self, req: TurnRequest, user: CurrentUser | None, issues: IssueClient) -> dict:
        categories = await issues.categories()
        language = detect_language(req.text, req.language)
        conv = req.session.get("conversation_id")
        conversation_id = conv if isinstance(conv, str) and _CONV_ID.match(conv) else uuid.uuid4().hex
        # The thread id is bound to the authenticated user: a client can't read someone else's thread.
        thread_id = f"{user.id if user else 'anon'}:{conversation_id}"
        cfg: dict = {"configurable": {"thread_id": thread_id}}

        if self.llm_ready:
            started = time.perf_counter()
            try:
                out = await self._agent_turn(req, user, issues, categories, language, conversation_id, cfg)
                self.breaker.success()
                log.info("turn engine=%s tools=%s %.0fms", out["engine"], out["intent"],
                         (time.perf_counter() - started) * 1000)
                return out
            except Exception as exc:  # noqa: BLE001 - any provider failure degrades to rules
                self.breaker.failure(exc)
        return await self._rules_turn(req, issues, categories, language, conversation_id, cfg)

    async def _agent_turn(self, req: TurnRequest, user: CurrentUser | None, issues: IssueClient,
                          categories: list[dict], language: str, conversation_id: str, cfg: dict) -> dict:
        assert self.graph is not None and self.chat is not None
        snapshot = await self.graph.aget_state(cfg)
        values = snapshot.values or {}
        turn = values.get("turn", 0) + 1
        pending = values.get("pending")
        # Edits the user made on the draft card are the user's own input: apply them.
        client_draft = req.session.get("draft")
        if pending and pending.get("kind") == "report" and isinstance(client_draft, dict):
            edits = {k: v for k, v in client_draft.items() if k in EDITABLE_DRAFT_FIELDS}
            pending = {**pending, "draft": {**pending["draft"], **edits}}

        ctx = TurnContext(issues=issues, categories=categories, language=language,
                          nickname=user.nickname if user else None)
        run_cfg = {"configurable": {**cfg["configurable"], "ctx": ctx, "llm": self.chat.llm},
                   "recursion_limit": 30}
        result = await self.graph.ainvoke({
            "messages": [HumanMessage(req.text)], "turn": turn, "language": language,
            "location": req.location, "photo_url": req.photo_url, "pending": pending,
            "ui": None, "tool_rounds": 0,
        }, run_cfg)

        this_turn = result["messages"][-(1 + _since_last_human(result["messages"])):]
        tools_used = [c["name"] for m in this_turn if isinstance(m, AIMessage) for c in (m.tool_calls or [])]
        last = result["messages"][-1]
        reply = for_speech(text_of(last)) if isinstance(last, AIMessage) else ""
        if not reply:
            raise RuntimeError("model returned an empty reply")
        return {
            "reply": reply, "language": language, "intent": ",".join(tools_used) or "chat",
            "engine": f"llm:{self.chat.provider}",
            "session": session_from_pending(result.get("pending"), conversation_id),
            "ui": result.get("ui") or {},
        }

    async def _rules_turn(self, req: TurnRequest, issues: IssueClient, categories: list[dict], language: str,
                          conversation_id: str, cfg: dict) -> dict:
        session = {k: v for k, v in (req.session or {}).items() if k not in {"conversation_id", "action_id"}}
        if session.get("stage") not in {"confirm_report", "confirm_vote", "choose_issue", "confirm_own"}:
            session = {"stage": "idle"}
        result = await self.rules.ainvoke(
            {"text": req.text, "language": language, "session": session, "location": req.location,
             "photo_url": req.photo_url},
            config={"configurable": {"issues": issues, "categories": categories}},
        )
        out_session = {**(result.get("session") or {"stage": "idle"}), "conversation_id": conversation_id}
        reply = result.get("reply") or FALLBACK_REPLY.get(language, FALLBACK_REPLY["en"])
        if self.graph is not None:
            await self._remember_rules_turn(cfg, req.text, reply, out_session)
        return {"reply": reply, "language": result.get("reply_language", language),
                "intent": result.get("intent", "unknown"), "engine": "rules",
                "session": out_session, "ui": result.get("ui") or {}}

    async def _remember_rules_turn(self, cfg: dict, text: str, reply: str, session: dict) -> None:
        """Keep the LLM thread in sync so it has the context when the provider is healthy again."""
        assert self.graph is not None
        try:
            values = (await self.graph.aget_state(cfg)).values or {}
            turn = values.get("turn", 0) + 1
            await self.graph.aupdate_state(cfg, {
                "messages": [HumanMessage(text), AIMessage(reply)], "turn": turn,
                "pending": pending_from_session(session, turn),
            }, as_node="agent")
        except Exception as exc:  # noqa: BLE001 - memory sync is best-effort
            log.warning("could not record rules turn in agent memory: %s", exc)


def _since_last_human(messages: list) -> int:
    for i, m in enumerate(reversed(messages)):
        if isinstance(m, HumanMessage):
            return i
    return len(messages) - 1
