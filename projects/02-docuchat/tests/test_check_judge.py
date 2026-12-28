"""The judge check: its hand-labelled file and how agreement is counted."""

import pytest

from evals.check_judge import (
    CorrectnessCheck,
    FaithfulnessCheck,
    Fragment,
    load_checks,
    run_check,
    summarize_checks,
)
from evals.judge import JudgeError
from evals.run_eval import GoldenCase, load_golden_set

GOLDEN = {
    9: GoldenCase(
        id=9,
        type="fact",
        question="How many layers?",
        expected_answer="6",
        document="a.pdf",
        page=3,
    )
}


def replying(text: str):
    calls = []

    def complete(messages):
        calls.append(messages)
        return text

    complete.calls = calls
    return complete


def failing(messages):
    raise JudgeError("bad JSON")


WRONG = CorrectnessCheck(kind="correctness", id=9, source="synthetic", answer="12 [1].", label=1)
ADDED = FaithfulnessCheck(
    kind="faithfulness",
    name="added-claim",
    fragments=[Fragment(document="h.pdf", page=2, text="25 days of vacation.")],
    answer="25 days [1]. Part-time: 15 [1].",
    faithful=False,
)


def test_the_judge_agrees_when_it_gives_the_persons_score() -> None:
    complete = replying('{"score": 1, "reason": "Says 12, expected 6."}')
    result = run_check(WRONG, GOLDEN, complete)
    assert (result.label, result.judge, result.agrees) == ("1", "1", True)
    assert result.detail == "Says 12, expected 6."
    assert "<expected_answer>\n6\n</expected_answer>" in complete.calls[0][1]["content"]


def test_any_other_score_is_a_disagreement() -> None:
    result = run_check(WRONG, GOLDEN, replying('{"score": 2, "reason": "x"}'))
    assert (result.judge, result.agrees) == ("2", False)


def test_faithfulness_agrees_on_the_verdict_fully_supported_or_not() -> None:
    reply = (
        '{"claims": [{"text": "25 days", "supported": true},'
        ' {"text": "Part-time: 15", "supported": false}]}'
    )
    complete = replying(reply)
    result = run_check(ADDED, GOLDEN, complete)
    assert (result.label, result.judge, result.agrees) == ("not faithful", "not faithful", True)
    assert result.detail == "Part-time: 15"
    assert "[1] (h.pdf, page 2)\n25 days of vacation." in complete.calls[0][1]["content"]


def test_a_failed_judge_is_an_error_not_a_disagreement() -> None:
    result = run_check(ADDED, GOLDEN, failing)
    assert (result.agrees, result.error) == (None, "JudgeError: bad JSON")


def test_agreement_leaves_out_errors() -> None:
    results = [
        run_check(WRONG, GOLDEN, replying('{"score": 1, "reason": "x"}')),
        run_check(WRONG, GOLDEN, replying('{"score": 3, "reason": "x"}')),
        run_check(WRONG, GOLDEN, failing),
        run_check(ADDED, GOLDEN, replying('{"claims": [{"text": "a", "supported": true}]}')),
    ]
    summary = summarize_checks(results)
    assert (summary.correctness_checks, summary.correctness_agreement) == (3, 0.5)
    assert (summary.faithfulness_checks, summary.faithfulness_agreement) == (1, 0.0)
    assert summary.errors == 1


# ---- the file itself


@pytest.fixture(scope="module")
def checks():
    return load_checks()


def test_correctness_checks_use_normal_golden_cases(checks) -> None:
    golden = {c.id: c for c in load_golden_set()}
    for check in checks:
        if isinstance(check, CorrectnessCheck):
            assert not golden[check.id].is_trap


def test_the_check_set_is_not_all_threes(checks) -> None:
    correctness = [c for c in checks if isinstance(c, CorrectnessCheck)]
    real = [c for c in correctness if c.source == "eval 2026-12-27"]
    assert [c.id for c in real] == list(range(1, 26))  # every normal answer of that run
    labels = [c.label for c in correctness]
    assert (labels.count(1), labels.count(2), labels.count(3)) == (6, 3, 24)


def test_faithfulness_checks_have_both_verdicts(checks) -> None:
    verdicts = [c.faithful for c in checks if isinstance(c, FaithfulnessCheck)]
    assert (verdicts.count(True), verdicts.count(False)) == (3, 3)
