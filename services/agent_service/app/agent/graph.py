"""Tool-calling agent graph:

    START ─► agent ──(tool calls?)──► tools ─► agent ... ─► END

`agent` calls the chat model with the tools bound; `tools` runs them (LangGraph ToolNode) and their
`Command`s update the pending action / UI cards. State is checkpointed per conversation thread.
"""
from __future__ import annotations

import re
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, RemoveMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from .prompt import build_system_prompt
from .state import AgentState
from .tools import TOOLS, TurnContext

MAX_TOOL_ROUNDS = 6        # model↔tools round-trips per user turn before forcing an answer
CONTEXT_TURNS = 8          # user turns of history sent to the model
STORED_TURNS = 20          # user turns kept in the checkpoint (older ones are pruned)


def _turn_starts(messages: list[AnyMessage]) -> list[int]:
    return [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]


def recent_history(messages: list[AnyMessage], turns: int) -> list[AnyMessage]:
    """The last `turns` user turns, cut at a human message so no tool result is orphaned."""
    starts = _turn_starts(messages)
    if len(starts) <= turns:
        return messages
    return messages[starts[-turns]:]


def prune(messages: list[AnyMessage]) -> list[RemoveMessage]:
    starts = _turn_starts(messages)
    if len(starts) <= STORED_TURNS:
        return []
    cut = starts[-STORED_TURNS]
    return [RemoveMessage(id=m.id) for m in messages[:cut] if m.id]


_LIST_MARK = re.compile(r"^\s*(?:[-*•·]|\d+[.)])\s+", re.MULTILINE)
_MARKDOWN = re.compile(r"[*_`#>|]+")
_CODE = re.compile(r"\bAAS-0*(\d+)\b")


def text_of(message: AIMessage) -> str:
    """Gemini/Anthropic may return content as a list of parts; keep only the text."""
    content = message.content
    if isinstance(content, str):
        return content.strip()
    parts = [p.get("text", "") if isinstance(p, dict) else str(p) for p in content
             if not isinstance(p, dict) or p.get("type") in (None, "text")]
    return " ".join(p for p in parts if p).strip()


def for_speech(text: str) -> str:
    """The reply is spoken: make sure it is one paragraph of plain sentences whatever the model did."""
    text = _LIST_MARK.sub("", text)
    text = _MARKDOWN.sub("", text)
    text = _CODE.sub(r"\1", text)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    joined = ""
    for ln in lines:
        if joined and joined[-1] not in ".!?।:;,":
            joined += "."
        joined += (" " if joined else "") + ln
    return re.sub(r"\s{2,}", " ", joined).strip()


def build_agent_graph(checkpointer: Any = None) -> Any:
    async def agent(state: AgentState, config: RunnableConfig) -> dict:
        ctx: TurnContext = config["configurable"]["ctx"]
        llm: BaseChatModel = config["configurable"]["llm"]
        rounds = state.get("tool_rounds", 0)
        system = build_system_prompt(language=state.get("language", "en"), nickname=ctx.nickname,
                                     categories=ctx.categories, location=state.get("location"),
                                     pending=state.get("pending"))
        history = recent_history(state["messages"], CONTEXT_TURNS)
        # Out of tool budget: answer with what we have.
        model = llm.bind_tools(TOOLS) if rounds < MAX_TOOL_ROUNDS else llm
        response = await model.ainvoke([SystemMessage(system), *history], config)
        update: dict = {"messages": [response], "tool_rounds": rounds + 1}
        if not getattr(response, "tool_calls", None):
            update["messages"] = [*prune(state["messages"]), response]
        return update

    g = StateGraph(AgentState)
    g.add_node("agent", agent)
    g.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    g.add_edge("tools", "agent")
    return g.compile(checkpointer=checkpointer)
