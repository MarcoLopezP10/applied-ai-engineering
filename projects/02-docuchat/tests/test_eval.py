"""The eval's scoring and the golden set itself, without the API."""

import pytest

from app.generate import NOT_FOUND_MESSAGE, AskResponse, Source
from app.llm import ChatError, Usage
from evals.judge import JudgeError
from evals.prices import PRICES
from evals.run_eval import (
    ABSTAINED_REASON,
    CaseResult,
    GoldenCase,
    add_judgement,
    failed,
    load_golden_set,
    page_in,
    percentile,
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
    report = {
        "config": {"chat_model": "m1", "chunk_strategy": "sentences"},
        "cases": [good.model_dump(), bad.model_dump()],
    }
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
        "config": {"chat_model": "m1", "judge_model": "j1", "chunk_strategy": "sentences"},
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


# ---- performance: latency, tokens and cost


def timed(latency: float, tokens: tuple[int, int] | None = (1000, 20)) -> CaseResult:
    hit = source(1, 3)
    result = score(NORMAL, reply(True, [hit], [hit]))
    update: dict = {"latency_s": latency}
    if tokens:
        update |= {"input_tokens": tokens[0], "output_tokens": tokens[1]}
    return result.model_copy(update=update)


def test_percentile_interpolates_and_stays_within_the_values() -> None:
    values = [float(v) for v in range(1, 11)]  # 1..10
    assert percentile(values, 50) == pytest.approx(5.5)
    assert percentile(values, 95) == pytest.approx(9.55)
    assert percentile([2.0, 100.0], 95) <= 100.0
    assert percentile([3.0], 95) == 3.0
    with pytest.raises(ValueError):
        percentile([], 50)


def test_p95_sees_the_slow_tail_the_mean_hides() -> None:
    latencies = [1.0] * 18 + [9.0, 10.0]
    summary = summarize([timed(v) for v in latencies])
    assert summary.latency_p50_s == 1.0
    assert summary.latency_p95_s == pytest.approx(9.05)


def test_answer_tokens_come_from_the_response() -> None:
    hit = source(1, 3)
    response = reply(True, [hit], [hit]).model_copy(
        update={"usage": Usage(input_tokens=1500, output_tokens=42)}
    )
    result = score(NORMAL, response)
    assert (result.input_tokens, result.output_tokens) == (1500, 42)


def test_cost_per_question_uses_the_model_price() -> None:
    # 1000 in and 20 out at 0.25 / 1.50 per million: 0.00025 + 0.00003
    results = [timed(1.0), timed(2.0)]
    summary = summarize(results, PRICES["gemini-3.1-flash-lite"])
    assert summary.cost_per_question_usd == pytest.approx(0.00028)
    assert (summary.input_tokens_mean, summary.output_tokens_mean) == (1000.0, 20.0)


def test_cost_is_unknown_without_a_price_or_without_tokens() -> None:
    assert summarize([timed(1.0)]).cost_per_question_usd is None
    no_tokens = [timed(1.0), timed(1.0, tokens=None)]
    assert summarize(no_tokens, PRICES["gemini-3.1-flash-lite"]).cost_per_question_usd is None


def test_failed_calls_are_left_out_of_performance() -> None:
    results = [timed(1.0), failed(NORMAL, ChatError("cut"))]
    summary = summarize(results, PRICES["gemini-3.1-flash-lite"])
    assert (summary.latency_p50_s, summary.latency_p95_s) == (1.0, 1.0)
    assert summary.cost_per_question_usd == pytest.approx(0.00028)
    assert summarize([failed(NORMAL, ChatError("cut"))]).latency_p50_s is None


def test_every_price_is_positive() -> None:
    assert PRICES and all(p.input > 0 and p.output > 0 for p in PRICES.values())


def test_retry_errors_refuses_another_chunking(tmp_path, monkeypatch) -> None:
    import json

    from app.config import get_settings

    path = tmp_path / "today.json"
    config = {"chat_model": "m1", "judge_model": None, "chunk_strategy": "sentences"}
    path.write_text(json.dumps({"config": config, "cases": []}))
    assert previous_results(path, "m1") == []
    monkeypatch.setenv("CHUNK_STRATEGY", "characters")
    get_settings.cache_clear()
    with pytest.raises(SystemExit, match="chunked by sentences, not characters"):
        previous_results(path, "m1")


def test_evaluate_case_times_the_answer_but_not_the_judge(session) -> None:
    from app.ingest import ingest_pdf
    from evals.run_eval import evaluate_case
    from tests.conftest import FakeChat, FakeEmbedder, make_pdf

    ingest_pdf(session, "a.pdf", make_pdf(["The encoder has 6 layers."]), FakeEmbedder())
    ticks = iter([10.0, 11.25])  # two readings: before and after answer()
    judge = Judge(*GOOD_GRADES)
    result = evaluate_case(
        session, NORMAL, judge, FakeEmbedder(), FakeChat("6 [1]."), clock=lambda: next(ticks)
    )
    assert result.latency_s == 1.25
    assert (result.input_tokens, result.output_tokens) == (1000, 20)
    assert judge.calls == 2  # judged after the clock stopped


def test_index_stats_and_report_record_the_chunking(session) -> None:
    from app.ingest import ingest_pdf
    from evals.run_eval import build_report, index_stats
    from tests.conftest import FakeEmbedder, make_pdf

    ingest_pdf(session, "a.pdf", make_pdf(["abcd", "abcdefgh"]), FakeEmbedder())
    index = index_stats(session)
    assert (index.documents, index.chunks, index.mean_chunk_chars) == (1, 2, 6.0)
    report = build_report(summarize([]), [], None, index)
    assert report["index"] == index.model_dump()
    assert report["config"]["chunk_strategy"] == "sentences"
    assert report["config"]["chunk_overlap"] is None  # characters only
    assert report["config"]["chat_provider"] == "gemini"


@pytest.mark.parametrize("q", [0, 100, -5])
def test_percentile_outside_1_to_99_is_an_error(q: int) -> None:
    with pytest.raises(ValueError, match="1 to 99"):
        percentile([1.0, 2.0, 3.0], q)


@pytest.mark.parametrize(
    ("model", "name"),
    [
        ("gemini-3.1-flash-lite", "2027-01-01-sentences-gemini-3.1-flash-lite.json"),
        ("llama3.2:3b", "2027-01-01-sentences-llama3.2_3b.json"),
        ("hf.co/org/Model-3B", "2027-01-01-sentences-hf.co_org_Model-3B.json"),
    ],
)
def test_results_file_name_is_safe_for_any_model_name(model: str, name: str) -> None:
    from datetime import date

    from evals.run_eval import RESULTS, results_path

    path = results_path(date(2027, 1, 1), "sentences", model)
    assert path.parent == RESULTS
    assert path.name == name


# ---- prices per configuration


def test_price_for_the_configured_gemini_model(monkeypatch) -> None:
    from app.config import get_settings
    from evals.prices import price_for

    monkeypatch.setenv("CHAT_MODEL", "gemini-3.5-flash-lite")
    get_settings.cache_clear()
    assert price_for(get_settings()) == PRICES["gemini-3.5-flash-lite"]


def test_no_price_for_an_unknown_model_or_another_provider(monkeypatch) -> None:
    from app.config import get_settings
    from evals.prices import price_for

    monkeypatch.setenv("CHAT_MODEL", "llama3.2:3b")
    get_settings.cache_clear()
    assert price_for(get_settings()) is None
    # Same name as a priced Gemini model, but served by someone else: price unknown.
    monkeypatch.setenv("CHAT_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setenv("CHAT_BASE_URL", "https://example.com/v1")
    get_settings.cache_clear()
    assert price_for(get_settings()) is None


# ---- the chunking of every document is recorded and checked


def test_index_counts_documents_per_chunking(session) -> None:
    from app.db import Document
    from app.ingest import ingest_pdf
    from evals.run_eval import index_stats
    from tests.conftest import FakeEmbedder, make_pdf

    ingest_pdf(session, "a.pdf", make_pdf(["One. Two."]), FakeEmbedder())
    session.add(Document(filename="old.pdf", pages=1, chunking=None))  # before week 14
    session.commit()
    assert index_stats(session).chunkings == {"sentences/1000": 1, "unknown": 1}


def test_check_index_accepts_one_chunking_and_stops_on_a_mix() -> None:
    from evals.run_eval import IndexStats, check_index

    same = IndexStats(documents=2, chunks=9, mean_chunk_chars=800, chunkings={"sentences/1000": 2})
    check_index(same, "sentences/1000")  # no exit
    mixed = same.model_copy(update={"chunkings": {"sentences/1000": 1, "unknown": 1}})
    with pytest.raises(SystemExit, match=r"chunk by sentences/1000.*\(1 unknown\)"):
        check_index(mixed, "sentences/1000")
    with pytest.raises(SystemExit, match="2 sentences/1000"):
        check_index(same, "characters/1000/150")


def test_run_stops_on_a_mixed_database_before_ingesting_anything(
    database_url, monkeypatch, tmp_path
) -> None:
    from sqlalchemy import select

    from app.config import get_settings
    from app.db import Document, make_engine, make_session_factory
    from app.ingest import ingest_pdf
    from evals import run_eval
    from tests.conftest import FakeEmbedder, make_pdf

    engine = make_engine(database_url)
    with make_session_factory(engine)() as session:
        ingest_pdf(session, "a.pdf", make_pdf(["One. Two."]), FakeEmbedder())  # sentences
    (tmp_path / "b.pdf").write_bytes(make_pdf(["Three."]))  # needed by the case, not stored
    monkeypatch.setattr(run_eval, "PDFS", tmp_path)
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("CHUNK_STRATEGY", "characters")
    get_settings.cache_clear()
    needs_b = NORMAL.model_copy(update={"document": "b.pdf"})
    with pytest.raises(SystemExit, match="1 sentences/1000"):
        run_eval.run([needs_b], complete=None)
    with make_session_factory(engine)() as session:  # b.pdf was not added
        assert session.scalars(select(Document.filename)).all() == ["a.pdf"]
    engine.dispose()
