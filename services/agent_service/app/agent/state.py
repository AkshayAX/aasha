"""Agent state, persisted per conversation thread by the LangGraph checkpointer."""
from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


def merge_ui(old: dict | None, new: dict | None) -> dict:
    """UI payload for the current turn. The runner sends `None` at the start of a turn to clear it."""
    if new is None:
        return {}
    return {**(old or {}), **new}


def keep_latest(old: Any, new: Any) -> Any:
    return new


class AgentState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    # A write the user has not confirmed yet: {"id", "kind": report|vote|withdraw, "created_turn", ...}.
    pending: Annotated[dict | None, keep_latest]
    turn: int                        # incremented by the runner on every user message
    language: str                    # reply language for this turn
    location: dict | None            # {"lat", "lng"} — device GPS or the pin on the draft map
    photo_url: str | None            # photo attached in the UI, used when a report is posted
    ui: Annotated[dict, merge_ui]    # cards for the frontend: issues / draft / created
    tool_rounds: int                 # model→tools round-trips in this turn (loop guard)
