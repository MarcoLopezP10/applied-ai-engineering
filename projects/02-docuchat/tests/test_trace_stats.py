"""Per-question latency, tokens and cost from observations shaped like Langfuse's."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from evals.trace_stats import fetch, questions, summarize

T0 = datetime(2027, 1, 20, 10, 0, tzinfo=UTC)


def obs(
    id: str,
    name: str,
    start: float,
    end: float,
    parent: str | None = None,
    trace: str = "t1",
    **fields: Any,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=id,
        trace_id=trace,
        name=name,
        parent_observation_id=parent,
        start_time=T0 + timedelta(seconds=start),
        end_time=T0 + timedelta(seconds=end),
        usage_details=fields.get("usage"),
        total_cost=fields.get("cost"),
    )


def one_question(trace: str = "t1", parent: str | None = None, llm: float = 2.0, cost=None):
    """answer 0-3 s: search 0-0.5 (embedding 0-0.4), then the LLM."""
    p = trace
    return [
        obs(f"{p}a", "answer", 0, 0.5 + llm, parent, trace),
        obs(f"{p}s", "search", 0, 0.5, f"{p}a", trace),
        obs(f"{p}e", "embed", 0, 0.4, f"{p}s", trace),
        obs(f"{p}oe", "OpenAI-embedding", 0, 0.4, f"{p}e", trace, cost=cost),
        obs(
            f"{p}og",
            "OpenAI-generation",
            0.5,
            0.5 + llm,
            f"{p}a",
            trace,
            usage={"input": 1200, "output": 40, "total": 1240},
            cost=cost,
        ),
    ]


def test_a_question_splits_into_embedding_search_and_llm() -> None:
    [question] = questions(one_question())
    assert question.seconds == 2.5
    assert question.steps == pytest.approx({"embed query": 0.4, "vector search": 0.1, "llm": 2.0})
    assert (question.input_tokens, question.output_tokens) == (1200, 40)


def test_the_judge_calls_in_an_experiment_trace_do_not_count() -> None:
    trace = [obs("run", "experiment-item-run", 0, 10)]
    trace += one_question(parent="run")
    trace.append(obs("judge", "OpenAI-generation", 3, 9, "run", usage={"input": 900, "output": 30}))
    [question] = questions(trace)
    assert (question.steps["llm"], question.input_tokens) == (2.0, 1200)


def test_summary_means_slowest_step_and_given_prices() -> None:
    found = questions(one_question("t1", llm=2.0) + one_question("t2", llm=4.0))
    stats = summarize(found, input_price=0.10, output_price=0.40)
    assert stats.questions == 2
    assert (stats.mean_seconds, stats.max_seconds) == (3.5, 4.5)
    assert stats.slowest_step == "llm"
    assert stats.mean_step_seconds["llm"] == 3.0
    # (1200 x 0.10 + 40 x 0.40) / 1e6
    assert stats.cost_per_question == pytest.approx(0.000136)
    assert stats.cost_source == "prices given"


def test_cost_is_the_llm_calls_priced_by_langfuse() -> None:
    stats = summarize(questions(one_question(cost=0.0001)))
    assert (stats.cost_per_question, stats.cost_source) == (0.0001, "langfuse")


def test_an_unpriced_embedding_does_not_hide_the_llm_cost() -> None:
    trace = one_question(cost=0.0001)
    next(o for o in trace if o.name == "OpenAI-embedding").total_cost = None
    assert summarize(questions(trace)).cost_source == "langfuse"


def test_cost_is_unknown_without_prices() -> None:
    stats = summarize(questions(one_question()))
    assert (stats.cost_per_question, stats.cost_source) == (None, "unknown")


def test_no_questions_is_an_error_not_a_zero() -> None:
    with pytest.raises(ValueError, match="no answer spans"):
        summarize(questions([obs("x", "experiment-item-run", 0, 1)]))


def test_fetch_follows_the_cursor_to_the_last_page() -> None:
    pages = {
        None: SimpleNamespace(data=[1, 2], meta=SimpleNamespace(cursor="next")),
        "next": SimpleNamespace(data=[3], meta=SimpleNamespace(cursor=None)),
    }
    calls = []

    def get_many(**kwargs: Any) -> SimpleNamespace:
        calls.append(kwargs)
        return pages[kwargs["cursor"]]

    client = SimpleNamespace(api=SimpleNamespace(observations=SimpleNamespace(get_many=get_many)))
    assert fetch(client, T0) == [1, 2, 3]
    assert calls[0]["from_start_time"] == T0 and "usage" in calls[0]["fields"]
