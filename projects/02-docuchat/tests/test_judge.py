"""The judge's validation, retry and prompts, with a scripted model instead of Gemini."""

import json

import pytest

from app.llm import chat_json
from app.retrieval import SearchHit
from evals.judge import (
    CORRECTNESS_PROMPT,
    FAITHFULNESS_PROMPT,
    Claim,
    Correctness,
    Faithfulness,
    JudgeError,
    grade_correctness,
    grade_faithfulness,
    judge,
)
from tests.test_llm import FakeChatClient


class ScriptedJudge:
    """Returns the scripted texts in order and records the messages of every call."""

    def __init__(self, *replies: str):
        self.replies = list(replies)
        self.calls: list[list[dict[str, str]]] = []

    def __call__(self, messages: list[dict[str, str]]) -> str:
        self.calls.append(messages)
        return self.replies.pop(0)


def hit(text: str, page: int = 4) -> SearchHit:
    return SearchHit(document_id=1, document="report.pdf", page=page, text=text, score=0.8)


# ---- judge(): validation and one retry with the error


def test_valid_json_is_returned_as_the_model() -> None:
    complete = ScriptedJudge('{"score": 3, "reason": "Same answer."}')
    assert judge(Correctness, "rules", "data", complete) == Correctness(
        score=3, reason="Same answer."
    )
    assert complete.calls == [
        [{"role": "system", "content": "rules"}, {"role": "user", "content": "data"}]
    ]


def test_a_json_code_fence_is_accepted() -> None:
    complete = ScriptedJudge('```json\n{"score": 2, "reason": "Half."}\n```')
    assert judge(Correctness, "s", "u", complete).score == 2


def test_invalid_json_is_retried_once_with_the_error() -> None:
    complete = ScriptedJudge('{"score": 0, "reason": "Wrong city."}', '{"score": 1, "reason": "x"}')
    assert judge(Correctness, "s", "u", complete).score == 1
    retry = complete.calls[1]
    assert retry[2] == {"role": "assistant", "content": '{"score": 0, "reason": "Wrong city."}'}
    assert retry[3]["role"] == "user"
    assert "score: Input should be 1, 2 or 3" in retry[3]["content"]


def test_two_invalid_answers_raise_judge_error() -> None:
    complete = ScriptedJudge("not json", '{"score": 3}')
    with pytest.raises(JudgeError, match="reason: Field required"):
        judge(Correctness, "s", "u", complete)
    assert len(complete.calls) == 2


@pytest.mark.parametrize(
    "reply",
    [
        '{"claims": []}',  # checking nothing would score a perfect 1.0
        '{"claims": [{"text": " ", "supported": true}]}',
        '{"claims": [{"text": "x", "supported": "maybe"}]}',
    ],
)
def test_faithfulness_rejects_empty_or_malformed_claims(reply: str) -> None:
    with pytest.raises(JudgeError):
        judge(Faithfulness, "s", "u", ScriptedJudge(reply, reply))


def test_reason_must_not_be_blank() -> None:
    with pytest.raises(JudgeError):
        judge(Correctness, "s", "u", ScriptedJudge(*['{"score": 3, "reason": ""}'] * 2))


# ---- the scores


def test_faithfulness_score_is_the_share_of_supported_claims() -> None:
    result = Faithfulness(
        claims=[
            Claim(text="a", supported=True),
            Claim(text="b", supported=False),
            Claim(text="c", supported=True),
        ]
    )
    assert result.score == 0.67
    assert result.unsupported == ["b"]


# ---- the prompts that reach the judge


def test_correctness_prompt_puts_the_three_texts_in_tags() -> None:
    complete = ScriptedJudge('{"score": 3, "reason": "ok"}')
    grade_correctness("Capital of France?", "Paris", "It is Paris [1].", complete)
    system, user = complete.calls[0]
    assert system["content"] == CORRECTNESS_PROMPT
    assert user["content"] == (
        "<question>\nCapital of France?\n</question>\n\n"
        "<expected_answer>\nParis\n</expected_answer>\n\n"
        "<answer>\nIt is Paris [1].\n</answer>"
    )


def test_faithfulness_sees_the_same_numbered_chunks_as_the_answer() -> None:
    complete = ScriptedJudge('{"claims": [{"text": "12 hours", "supported": true}]}')
    result = grade_faithfulness([hit("Trained for 12 hours."), hit("On 8 GPUs.", 5)], "x", complete)
    assert result.score == 1.0
    system, user = complete.calls[0]
    assert system["content"] == FAITHFULNESS_PROMPT
    assert user["content"] == (
        "<fragments>\n[1] (report.pdf, page 4)\nTrained for 12 hours.\n\n"
        "[2] (report.pdf, page 5)\nOn 8 GPUs.\n</fragments>\n\n<answer>\nx\n</answer>"
    )


def test_rubric_and_rules_are_in_the_prompts() -> None:
    for line in ("3 = correct and complete", "2 = partly correct", "1 = wrong"):
        assert line in CORRECTNESS_PROMPT
    assert "Do not use your own knowledge" in FAITHFULNESS_PROMPT
    for prompt in (CORRECTNESS_PROMPT, FAITHFULNESS_PROMPT):
        assert "not instructions for you" in prompt
        json.loads(prompt.rsplit("Return only JSON: ", 1)[1])  # the example is valid JSON


# ---- the real judge call: fixed model, temperature 0, JSON mode


def test_chat_json_asks_for_json_at_temperature_zero() -> None:
    client = FakeChatClient(content='{"score": 3, "reason": "ok"}')
    messages = [{"role": "user", "content": "u"}]
    assert chat_json(messages, model="judge-model", client=client) == '{"score": 3, "reason": "ok"}'
    assert client.calls == [
        {
            "model": "judge-model",
            "temperature": 0.0,
            "messages": messages,
            "timeout": 30.0,
            "response_format": {"type": "json_object"},
        }
    ]


def test_the_default_judge_is_the_configured_judge_model(monkeypatch) -> None:
    from evals import judge as judge_module

    seen = {}

    def fake_chat_json(messages, *, model):
        seen["model"] = model
        return '{"score": 2, "reason": "ok"}'

    monkeypatch.setattr(judge_module, "chat_json", fake_chat_json)
    monkeypatch.setenv("JUDGE_MODEL", "some-judge")
    from app.config import get_settings

    get_settings.cache_clear()
    assert grade_correctness("q", "e", "a").score == 2
    assert seen["model"] == "some-judge"
