"""The eval's scoring and the golden set itself, without the API."""

import pytest

from app.generate import NOT_FOUND_MESSAGE, AskResponse, Source
from app.llm import ChatError
from evals.run_eval import (
    CaseResult,
    GoldenCase,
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
