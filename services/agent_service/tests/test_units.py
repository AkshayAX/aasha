from app.agent.graph import for_speech, recent_history
from app.providers.chat import CircuitBreaker


def test_for_speech_flattens_markdown_lists_and_codes():
    text = "Here are your complaints:\n- **AAS-00012** pothole\n- AAS-00003 garbage\n\nAnything else?"
    assert for_speech(text) == "Here are your complaints: 12 pothole. 3 garbage. Anything else?"


def test_recent_history_cuts_at_a_human_message():
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    msgs = [HumanMessage("1"), AIMessage("a"), HumanMessage("2"), AIMessage("", tool_calls=[
        {"name": "x", "args": {}, "id": "t"}]), ToolMessage("r", tool_call_id="t"), AIMessage("b"), HumanMessage("3")]
    out = recent_history(msgs, 2)
    assert out[0].content == "2" and len(out) == 5


class _Err(Exception):
    def __init__(self, msg: str, status_code: int | None = None) -> None:
        super().__init__(msg)
        self.status_code = status_code


def test_breaker_opens_after_repeated_failures_and_resets_on_success():
    b = CircuitBreaker()
    b.failure(_Err("timeout"))
    assert not b.is_open
    b.failure(_Err("timeout"))
    assert b.is_open
    b.success()
    assert not b.is_open and b.last_error is None


def test_breaker_opens_immediately_and_longer_for_bad_keys():
    b = CircuitBreaker()
    b.failure(_Err("400 API key not valid. reason: API_KEY_INVALID"))
    assert b.is_open
    assert b._open_until - __import__("time").monotonic() > b.cooldown_s


def test_breaker_opens_immediately_on_rate_limit():
    b = CircuitBreaker()
    b.failure(_Err("quota", status_code=429))
    assert b.is_open
