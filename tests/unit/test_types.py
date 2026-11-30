import pytest
from pydantic import ValidationError

from unified_ai import ChatRequest, Message, Usage


def test_from_prompt_builds_system_and_user_messages() -> None:
    req = ChatRequest.from_prompt("r", "hi", system="be brief")
    assert [m.role for m in req.messages] == ["system", "user"]
    assert ChatRequest.from_prompt("r", "hi").messages == (Message(role="user", content="hi"),)


@pytest.mark.parametrize(
    "payload",
    [
        {"model": "r", "messages": []},
        {"model": "", "messages": [{"role": "user", "content": "x"}]},
        {"model": "r", "messages": [{"role": "tool", "content": "x"}]},
        {"model": "r", "messages": [{"role": "user", "content": "x"}], "temperature": 2.5},
        {"model": "r", "messages": [{"role": "user", "content": "x"}], "max_tokens": 0},
        {"model": "r", "messages": [{"role": "user", "content": "x"}], "api_key": "leak"},
    ],
)
def test_invalid_requests_rejected(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ChatRequest.model_validate(payload)


def test_usage_total() -> None:
    assert Usage(prompt_tokens=3, completion_tokens=4).total_tokens == 7
