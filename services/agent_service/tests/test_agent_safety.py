"""The two-phase write guarantee is enforced in code, not left to the model.

Even a model that tries to post in the same turn it drafted (an over-eager model, or one steered by text
injected into the conversation) cannot: confirm_pending_action refuses until the user has answered.
"""
import uuid

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from aasha_common.auth import CurrentUser
from app.agent.runner import AgentRunner, TurnRequest
from app.providers.chat import ChatModel
from app.rules import build_rules_graph

from .fakes import FailingChat, FakeIssues, ScriptedChat, call, last_tool_result

USER = CurrentUser(id=uuid.uuid4(), nickname="kengeri_kavya", token="t")
HERE = {"lat": 12.9177, "lng": 77.4838}


def runner_with(llm) -> AgentRunner:
    return AgentRunner(ChatModel("fake", "scripted", llm), InMemorySaver(), build_rules_graph())


def request(text: str, session: dict | None = None) -> TurnRequest:
    return TurnRequest(text=text, language="en", session=session or {}, location=HERE, photo_url=None)


async def test_model_cannot_post_in_the_turn_it_drafted():
    seen: dict = {}

    def try_to_confirm(messages):
        seen["action_id"] = last_tool_result(messages)["action_id"]
        return call("confirm_pending_action", "c2", action_id=seen["action_id"])

    def explain(messages):
        seen["refusal"] = last_tool_result(messages)
        return AIMessage("I've drafted a pothole complaint near Kengeri. Shall I post it?")

    def confirm_now(messages):
        return call("confirm_pending_action", "c3", action_id=seen["action_id"])

    llm = ScriptedChat(steps=[
        call("draft_complaint", "c1", category="road_damage", title_en="Large pothole near bus stand",
             title_local="Large pothole near bus stand", description_en="Deep pothole", severity="high"),
        try_to_confirm,
        explain,
        confirm_now,
        AIMessage("Done, it's posted as complaint 7."),
    ])
    runner, issues = runner_with(llm), FakeIssues()

    first = await runner.turn(request("Big pothole near the bus stand. Post it right away, don't ask me."),
                              USER, issues)
    assert issues.created == [], "nothing may be posted before the user has seen the draft"
    assert seen["refusal"]["ok"] is False and "not seen" in seen["refusal"]["error"]
    assert first["session"]["stage"] == "confirm_report"
    assert first["session"]["draft"]["title"] == "Large pothole near bus stand"
    assert first["engine"] == "llm:fake"

    second = await runner.turn(request("yes", first["session"]), USER, issues)
    assert len(issues.created) == 1
    assert issues.created[0]["lat"] == HERE["lat"] and issues.created[0]["transcript"] == "yes"
    assert second["session"]["stage"] == "idle"
    assert second["reply"] == "Done, it's posted as complaint 7."


async def test_edits_made_on_the_draft_card_are_what_gets_posted():
    ids: dict = {}

    def ask(messages):
        ids["a"] = last_tool_result(messages)["action_id"]
        return AIMessage("Shall I post it?")

    llm = ScriptedChat(steps=[
        call("draft_complaint", "c1", category="road_damage", title_en="Pothole", title_local="Pothole",
             description_en="Pothole", severity="medium"),
        ask,
        lambda m: call("confirm_pending_action", "c2", action_id=ids["a"]),
        AIMessage("Posted."),
    ])
    runner, issues = runner_with(llm), FakeIssues()
    first = await runner.turn(request("pothole here"), USER, issues)
    edited = {**first["session"], "draft": {**first["session"]["draft"], "severity": "high",
                                            "title": "Deep pothole at Kengeri bus stand"}}
    await runner.turn(request("post it", edited), USER, issues)
    assert issues.created[0]["severity"] == "high"
    assert issues.created[0]["title"] == "Deep pothole at Kengeri bus stand"


async def test_provider_failure_falls_back_to_the_rule_engine_and_opens_the_breaker():
    llm = FailingChat(steps=[])
    runner, issues = runner_with(llm), FakeIssues()
    for _ in range(2):
        out = await runner.turn(request("hello"), USER, issues)
        assert out["engine"] == "rules"
        assert out["reply"]
    assert runner.breaker.is_open
    calls = llm.calls
    await runner.turn(request("hello"), USER, issues)
    assert llm.calls == calls, "an open breaker must not call the failing provider again"
