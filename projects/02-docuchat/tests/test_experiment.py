"""The Langfuse dataset and experiment, offline: tracing is off in tests, and the
SDK's run_experiment still calls our task and evaluators the way a real run does."""

from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

import pytest
from langfuse import get_client

from app.ingest import ingest_pdf
from app.llm import ChatError
from evals.experiment import (
    DATASET,
    case_from_item,
    case_scores,
    dataset_item,
    item_id,
    make_task,
    results_of,
    run_scores,
    upload,
)
from evals.run_eval import CaseResult, GoldenCase, load_golden_set
from tests.conftest import FakeChat, FakeEmbedder, make_pdf
from tests.test_eval import GOOD_GRADES, NORMAL, TRAP, Judge

# ---- dataset items


def test_a_case_survives_the_round_trip_through_a_dataset_item() -> None:
    for case in (NORMAL, TRAP):
        assert case_from_item(dataset_item(case)) == case


def test_a_case_comes_back_from_an_sdk_item_object_too() -> None:
    item = SimpleNamespace(**{k: v for k, v in dataset_item(NORMAL).items() if k != "id"})
    assert case_from_item(item) == NORMAL


def test_the_item_holds_the_question_as_input_and_the_answer_as_expected_output() -> None:
    item = dataset_item(NORMAL)
    assert item["input"] == {"question": "How many layers?"}
    assert item["expected_output"] == {"answer": "6", "document": "a.pdf", "page": 3}


def test_item_ids_are_fixed_so_a_second_upload_updates_instead_of_copying() -> None:
    assert item_id(NORMAL) == "docuchat-golden-01"
    assert len({item_id(case) for case in load_golden_set()}) == 30


class FakeLangfuse:
    def __init__(self) -> None:
        self.datasets: list[dict[str, Any]] = []
        self.items: dict[str, dict[str, Any]] = {}

    def create_dataset(self, **kwargs: Any) -> None:
        self.datasets.append(kwargs)

    def create_dataset_item(self, **kwargs: Any) -> None:
        self.items[kwargs["id"]] = kwargs  # the server upserts by id


def test_upload_creates_the_dataset_and_one_item_per_case() -> None:
    client = FakeLangfuse()
    cases = load_golden_set()
    assert upload(cases, client) == 30
    upload(cases, client)
    assert client.datasets[0]["name"] == DATASET
    assert len(client.items) == 30
    assert all(item["dataset_name"] == DATASET for item in client.items.values())


# ---- scores per question


def judged_result(**changes: Any) -> dict[str, Any]:
    result = CaseResult(
        id=1,
        type="fact",
        question="q",
        trap=False,
        hit_at_5=True,
        cites_expected_page=False,
        answered=True,
        correct_behaviour=True,
        correctness=2,
        correctness_reason="Misses the unit.",
        faithfulness=0.5,
        unsupported_claims=["on TPUs"],
    )
    return result.model_copy(update=changes).model_dump()


def by_name(scores: list) -> dict[str, Any]:
    return {score.name: score for score in scores}


def test_a_judged_question_gets_page_and_judge_scores_with_reasons() -> None:
    scores = by_name(case_scores(output=judged_result()))
    assert {name: score.value for name, score in scores.items()} == {
        "correct_behaviour": True,
        "hit_at_5": True,
        "cites_expected_page": False,
        "correctness": 2,
        "faithfulness": 0.5,
    }
    assert scores["correctness"].comment == "Misses the unit."
    assert scores["faithfulness"].comment == "on TPUs"
    assert scores["hit_at_5"].data_type == "BOOLEAN"


def test_a_trap_only_gets_correct_behaviour() -> None:
    output = CaseResult(id=2, type="trap", question="q", trap=True, correct_behaviour=True)
    assert list(by_name(case_scores(output=output.model_dump()))) == ["correct_behaviour"]


def test_without_a_judge_there_are_no_judge_scores_and_errors_go_in_the_comment() -> None:
    output = judged_result(correctness=None, faithfulness=None, judge_error="APIError: x")
    scores = by_name(case_scores(output=output))
    assert "correctness" not in scores and "faithfulness" not in scores
    assert scores["correct_behaviour"].comment == "APIError: x"


# ---- scores per run


def test_the_run_gets_the_summary_and_skips_items_whose_task_crashed() -> None:
    items = [SimpleNamespace(output=judged_result()), SimpleNamespace(output=None)]
    assert len(results_of(items)) == 1
    scores = {score.name: score.value for score in run_scores(item_results=items)}
    assert scores["hit_at_5"] == 1.0
    assert scores["correctness_mean"] == 2
    assert scores["errors"] == 0


# ---- the task, on a real database with fakes for the APIs


def golden_item(case: GoldenCase) -> dict[str, Any]:
    item = dataset_item(case)
    del item["id"]
    return item


def test_a_run_answers_scores_and_judges_every_item(session) -> None:
    ingest_pdf(session, "a.pdf", make_pdf(["x", "y", "The encoder has 6 layers."]), FakeEmbedder())
    task = make_task(
        lambda: nullcontext(session), Judge(*GOOD_GRADES), FakeEmbedder(), FakeChat("6 [1].")
    )

    result = get_client().run_experiment(
        name="test",
        data=[golden_item(NORMAL)],
        task=task,
        evaluators=[case_scores],
        run_evaluators=[run_scores],
        max_concurrency=1,
    )

    [item] = result.item_results
    assert item.output["answer"] == "6 [1]."
    assert {e.name: e.value for e in item.evaluations}["correctness"] == 3
    assert {e.name: e.value for e in result.run_evaluations}["faithfulness_mean"] == 0.5


def test_a_failed_model_call_is_an_error_result_not_a_crash(session) -> None:
    ingest_pdf(session, "a.pdf", make_pdf(["The encoder has 6 layers."]), FakeEmbedder())
    task = make_task(
        lambda: nullcontext(session), None, FakeEmbedder(), FakeChat(error=ChatError("cut"))
    )
    output = task(item=golden_item(NORMAL))
    assert (output["failure"], output["error"]) == ("error", "ChatError: cut")
    assert by_name(case_scores(output=output))["correct_behaviour"].value is False


def test_the_run_gets_latency_tokens_and_cost(monkeypatch) -> None:
    from app.config import get_settings

    monkeypatch.setenv("CHAT_MODEL", "gemini-3.1-flash-lite")
    get_settings.cache_clear()
    output = judged_result() | {"latency_s": 1.5, "input_tokens": 1000, "output_tokens": 20}
    scores = {s.name: s.value for s in run_scores(item_results=[SimpleNamespace(output=output)])}
    assert (scores["latency_p50_s"], scores["latency_p95_s"]) == (1.5, 1.5)
    assert scores["input_tokens_mean"] == 1000
    assert scores["cost_per_question_usd"] == pytest.approx(0.00028)
