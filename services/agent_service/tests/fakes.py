"""Test doubles: a scripted chat model and an in-memory issue-service client."""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

CATEGORIES = [
    {"id": "road_damage", "name_en": "Potholes & road damage", "names": {"en": "Potholes & road damage"},
     "spoken": None, "icon": "", "department": "Roads", "dedup_radius_m": 30, "dedup_window_days": 30,
     "deletion_window_hours": 24, "keywords": ["pothole"]},
    {"id": "garbage", "name_en": "Garbage & waste", "names": {"en": "Garbage & waste"}, "spoken": None,
     "icon": "", "department": "Waste", "dedup_radius_m": 75, "dedup_window_days": 14,
     "deletion_window_hours": 12, "keywords": ["garbage"]},
]

Step = Callable[[list[BaseMessage]], AIMessage]


class ScriptedChat(BaseChatModel):
    """Plays back one step per model call; each step sees the messages, like a real model would."""

    steps: list[Any]
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> ScriptedChat:
        return self

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None,
                  **kwargs: Any) -> ChatResult:
        step = self.steps[self.calls]
        self.calls += 1
        msg = step(messages) if callable(step) else step
        return ChatResult(generations=[ChatGeneration(message=msg)])


class FailingChat(ScriptedChat):
    def _generate(self, *args: Any, **kwargs: Any) -> ChatResult:
        self.calls += 1
        raise RuntimeError("503 provider unavailable")


def call(name: str, call_id: str, **args: Any) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


def last_tool_result(messages: list[BaseMessage]) -> dict:
    tool = next(m for m in reversed(messages) if isinstance(m, ToolMessage))
    return json.loads(tool.content)


class FakeIssues:
    """Stands in for IssueClient; records writes."""

    def __init__(self, logged_in: bool = True) -> None:
        self.logged_in = logged_in
        self.created: list[dict] = []
        self.votes: list[tuple[str, str]] = []

    async def categories(self) -> list[dict]:
        return CATEGORIES

    async def areas(self) -> list[dict]:
        return []

    async def geocode(self, lat: float, lng: float) -> dict:
        return {"area": {"id": 1, "name": "Kengeri", "city": "Bengaluru", "district": "Bengaluru Urban",
                         "state": "Karnataka", "lat": lat, "lng": lng, "names": {}}, "address": "Kengeri"}

    async def nearby(self, *args: Any, **kwargs: Any) -> list[dict]:
        return []

    async def my_issues(self, *args: Any, **kwargs: Any) -> list[dict]:
        return []

    async def count_mine(self, *args: Any, **kwargs: Any) -> int:
        return 0

    async def mine_among(self, ids: list[str]) -> list[dict]:
        return []

    async def my_issue_by_code(self, code: str) -> dict | None:
        return None

    async def list_issues(self, **kwargs: Any) -> dict:
        return {"items": [], "next_cursor": None}

    async def create_report(self, payload: dict) -> dict:
        self.created.append(payload)
        issue = {"id": "i1", "code": "AAS-00007", "category_id": payload["category_id"],
                 "category_name": "Potholes & road damage", "title": payload["title"], "titles": {},
                 "status": "open", "reporters_count": 1, "resolved_votes": 0, "unresolved_votes": 0,
                 "area": None, "created_at": "2026-12-01T00:00:00Z", "last_reported_at": "2026-12-01T00:00:00Z",
                 "resolved_at": None, "severity": payload["severity"]}
        return {"merged": False, "reopened": False, "already_reported": False, "issue": issue, "report_id": "r1"}

    async def vote(self, issue_id: str, vote: str) -> dict:
        self.votes.append((issue_id, vote))
        raise AssertionError("not expected in these tests")
