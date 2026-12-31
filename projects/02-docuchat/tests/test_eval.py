"""The eval's scoring and the golden set itself, without the API."""

import pytest

from app.generate import NOT_FOUND_MESSAGE, AskResponse, Source
from app.llm import ChatError
from evals.judge import JudgeError
from evals.run_eval import (
    ABSTAINED_REASON,
    CaseResult,
    GoldenCase,
    add_judgement,
    failed,
    load_golden_set,
    page_in,
    previous_results,
    score,
    summarize,
)

NORMAL = GoldenCase(
    id=1,
    type="fact",
    question="How many layers?",
    expected_answer="6",
    document="a.pdf",
    page=3,
)
TRAP = GoldenCase(
    id=2, type="trap", question="GPT-3?", expected_answer=None, document=None, page=None
)


def source(n: int, page: int, document: str = "a.pdf") -> Source:
    return Source(n=n, document_id=1, document=document, page=page, text="t", score=0.8)


def reply(found: bool, cited: list[Source], retrieved: list[Source]) -> AskResponse:
    return AskResponse(
        answer="6 [1]" if found else NOT_FOUND_MESSAGE,
        found=found,
        sources=cited,
        retrieved=retrieved,
    )


# ---- the guide's pagina_recuperada, as page_in


def test_page_in_needs_same_document_and_page() -> None:
    assert page_in(NORMAL, [source(1, 7), source(2, 3)])
    assert not page_in(NORMAL, [source(1, 3, document="b.pdf")])
    assert not page_in(NORMAL, [])


# ---- score


def test_a_correct_cited_answer_has_no_failure() -> None:
    hit = source(1, 3)
    result = score(NORMAL, reply(True, [hit], [hit, source(2, 9)]))
    assert (result.hit_at_5, result.cites_expected_page, result.correct_behaviour) == (
        True,
        True,
        True,
    )
    assert result.failure is None
    assert result.cited_pages == ["a.pdf p.3"]


def test_page_not_retrieved_is_a_search_failure() -> None:
    result = score(NORMAL, reply(True, [source(1, 9)], [source(1, 9)]))
    assert (result.hit_at_5, result.failure) == (False, "search")


def test_page_retrieved_but_not_used_is_a_generation_failure() -> None:
    retrieved = [source(1, 9), source(2, 3)]
    assert score(NORMAL, reply(True, [source(1, 9)], retrieved)).failure == "generation"
    assert score(NORMAL, reply(False, [], retrieved)).failure == "generation"


def test_abstaining_on_a_normal_question_is_wrong() -> None:
    result = score(NORMAL, reply(False, [], [source(1, 3)]))
    assert result.correct_behaviour is False


def test_a_trap_is_right_only_when_it_abstains() -> None:
    assert score(TRAP, reply(False, [], [source(1, 3)])).correct_behaviour is True
    wrong = score(TRAP, reply(True, [source(1, 3)], [source(1, 3)]))
    assert (wrong.correct_behaviour, wrong.failure) == (False, "generation")
    assert wrong.hit_at_5 is None


def test_a_failed_call_is_recorded_as_an_error() -> None:
    result = failed(NORMAL, ChatError("The answer was cut (finish_reason=length)"))
    assert (result.correct_behaviour, result.failure) == (False, "error")
    assert result.error == "ChatError: The answer was cut (finish_reason=length)"


# ---- summarize


def test_summary_rates() -> None:
    hit = source(1, 3)
    results = [
        score(NORMAL, reply(True, [hit], [hit])),  # all good
        score(NORMAL, reply(True, [], [hit])),  # retrieved, not cited
        score(NORMAL, reply(True, [], [source(1, 9)])),  # not retrieved
        failed(NORMAL, ChatError("x")),  # API failed
        score(TRAP, reply(False, [], [hit])),  # abstained: right
        score(TRAP, reply(True, [hit], [hit])),  # answered a trap: wrong
    ]
    summary = summarize(results)
    assert summary.cases == 6
    assert summary.errors == 1
    assert summary.hit_at_5 == 0.5  # 2 of 4: the error counts as a miss
    assert summary.cites_expected_page == 0.25
    assert summary.answers_when_it_should == 0.75
    assert summary.abstains_on_traps == 0.5


def test_summary_of_nothing_is_zero() -> None:
    assert summarize([]).hit_at_5 == 0.0


# ---- the golden set file


@pytest.fixture(scope="module")
def golden() -> list[GoldenCase]:
    return load_golden_set()


def test_golden_set_has_30_cases_with_the_guide_mix(golden: list[GoldenCase]) -> None:
    counts = {t: sum(c.type == t for c in golden) for t in {c.type for c in golden}}
    assert counts == {"definition": 8, "fact": 6, "paraphrase": 6, "combine": 5, "trap": 5}


def test_golden_set_ids_are_unique_and_in_order(golden: list[GoldenCase]) -> None:
    assert [c.id for c in golden] == list(range(1, 31))


def test_traps_have_no_page_and_the_rest_have_one(golden: list[GoldenCase]) -> None:
    for case in golden:
        if case.type == "trap":
            assert (case.document, case.page, case.expected_answer) == (None, None, None)
        else:
            assert case.document in {"attention-is-all-you-need.pdf", "bert.pdf", "rag.pdf"}
            assert case.page is not None and case.page >= 1
            assert case.expected_answer


def test_result_model_round_trips(golden: list[GoldenCase]) -> None:
    result = failed(golden[0], ChatError("x"))
    assert CaseResult.model_validate_json(result.model_dump_json()) == result


def test_retry_errors_keeps_good_results_of_the_same_model(tmp_path) -> None:
    import json

    good = score(NORMAL, reply(True, [source(1, 3)], [source(1, 3)]))
    bad = failed(TRAP, ChatError("x"))
    path = tmp_path / "today.json"
    report = {"config": {"chat_model": "m1"}, "cases": [good.model_dump(), bad.model_dump()]}
    path.write_text(json.dumps(report))
    assert previous_results(path, "m1") == [good]
    with pytest.raises(SystemExit, match="made with m1, not m2"):
        previous_results(path, "m2")


# ---- the judge in the eval


class Judge:
    """Scripted judge: one reply per call, in order, and a count of calls."""

    def __init__(self, *replies: str, error: Exception | None = None):
        self.replies = list(replies)
        self.error = error
        self.calls = 0

    def __call__(self, messages: list[dict[str, str]]) -> str:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.replies.pop(0)


GOOD_GRADES = (
    '{"score": 3, "reason": "Same number."}',
    '{"claims": [{"text": "6 layers", "supported": true},'
    ' {"text": "on TPUs", "supported": false}]}',
)


def judged(case: GoldenCase, response: AskResponse, judge: Judge) -> CaseResult:
    return add_judgement(case, response, score(case, response), judge)


def test_an_answer_gets_correctness_and_faithfulness() -> None:
    hit = source(1, 3)
    result = judged(NORMAL, reply(True, [hit], [hit]), Judge(*GOOD_GRADES))
    assert (result.correctness, result.correctness_reason) == (3, "Same number.")
    assert (result.faithfulness, result.unsupported_claims) == (0.5, ["on TPUs"])
    assert result.judge_error is None


def test_an_abstention_on_a_normal_question_scores_1_without_a_call() -> None:
    judge = Judge()
    result = judged(NORMAL, reply(False, [], [source(1, 3)]), judge)
    assert (result.correctness, result.correctness_reason) == (1, ABSTAINED_REASON)
    assert result.faithfulness is None
    assert judge.calls == 0


def test_traps_and_failed_calls_are_not_judged() -> None:
    judge = Judge()
    trap = judged(TRAP, reply(True, [source(1, 3)], [source(1, 3)]), judge)
    error = add_judgement(NORMAL, reply(True, [], []), failed(NORMAL, ChatError("x")), judge)
    assert (trap.correctness, error.correctness, judge.calls) == (None, None, 0)


def test_a_failed_judge_is_reported_and_does_not_grade_the_answer() -> None:
    hit = source(1, 3)
    result = judged(NORMAL, reply(True, [hit], [hit]), Judge(error=JudgeError("bad JSON")))
    assert result.judge_error == "JudgeError: bad JSON"
    assert (result.correctness, result.faithfulness) == (None, None)
    assert (result.correct_behaviour, result.failure) == (True, None)  # still a good answer


def test_summary_of_the_judge() -> None:
    hit = source(1, 3)
    answered = reply(True, [hit], [hit])
    results = [
        judged(NORMAL, answered, Judge(*GOOD_GRADES)),  # 3, faithfulness 0.5
        judged(
            NORMAL,
            answered,
            Judge(
                '{"score": 2, "reason": "Half."}', '{"claims": [{"text": "a", "supported": true}]}'
            ),
        ),  # 2, faithfulness 1.0
        judged(NORMAL, reply(False, [], [hit]), Judge()),  # abstained: 1, no faithfulness
        judged(NORMAL, answered, Judge(error=JudgeError("x"))),  # judge failed: left out
        judged(TRAP, reply(False, [], [hit]), Judge()),  # traps are not judged
    ]
    summary = summarize(results)
    assert (summary.judged, summary.judge_errors) == (3, 1)
    assert summary.correctness_mean == 2.0
    assert summary.correctness_counts == {"1": 1, "2": 1, "3": 1}
    assert summary.faithfulness_mean == 0.75


def test_summary_without_the_judge_has_no_judge_metrics() -> None:
    hit = source(1, 3)
    summary = summarize([score(NORMAL, reply(True, [hit], [hit]))])
    assert (summary.judged, summary.correctness_mean, summary.faithfulness_mean) == (0, None, None)
    assert summary.correctness_counts == {}


def test_retry_errors_reruns_failed_judges_and_refuses_another_judge(tmp_path) -> None:
    import json

    hit = source(1, 3)
    good = judged(NORMAL, reply(True, [hit], [hit]), Judge(*GOOD_GRADES))
    judge_failed = judged(NORMAL, reply(True, [hit], [hit]), Judge(error=JudgeError("x")))
    path = tmp_path / "today.json"
    report = {
        "config": {"chat_model": "m1", "judge_model": "j1"},
        "cases": [good.model_dump(), judge_failed.model_dump()],
    }
    path.write_text(json.dumps(report))
    assert previous_results(path, "m1", "j1") == [good]
    with pytest.raises(SystemExit, match="judged by j1, not j2"):
        previous_results(path, "m1", "j2")


# ---- one case end to end, on a real database with fakes for the APIs


def test_evaluate_case_answers_scores_and_judges(session) -> None:
    from app.ingest import ingest_pdf
    from evals.run_eval import evaluate_case
    from tests.conftest import FakeChat, FakeEmbedder, make_pdf

    ingest_pdf(session, "a.pdf", make_pdf(["x", "y", "The encoder has 6 layers."]), FakeEmbedder())
    result = evaluate_case(session, NORMAL, Judge(*GOOD_GRADES), FakeEmbedder(), FakeChat("6 [1]."))
    assert (result.answered, result.hit_at_5, result.correctness, result.faithfulness) == (
        True,
        True,
        3,
        0.5,
    )


def test_evaluate_case_turns_an_api_failure_into_an_error_result(session) -> None:
    from app.ingest import ingest_pdf
    from evals.run_eval import evaluate_case
    from tests.conftest import FakeChat, FakeEmbedder, make_pdf

    ingest_pdf(session, "a.pdf", make_pdf(["The encoder has 6 layers."]), FakeEmbedder())
    judge = Judge()
    result = evaluate_case(session, NORMAL, judge, FakeEmbedder(), FakeChat(error=ChatError("cut")))
    assert (result.failure, result.error, judge.calls) == ("error", "ChatError: cut", 0)
