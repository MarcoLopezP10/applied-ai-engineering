"""Latency, tokens and cost per question, read back from the Langfuse traces.

    uv run python -m evals.trace_stats --since 2027-01-20
    uv run python -m evals.trace_stats --since 2027-01-20 --input-price 0.25 --output-price 1.50

Every `answer` span is one question, wherever it ran: a call to /ask or an item of an
experiment. Only the steps under it count, so the judge's calls in an experiment are
left out. Each question splits into three steps:

    embed query    the OpenAI-embedding call inside search
    vector search  the rest of search: the pgvector query
    llm            the OpenAI-generation call that writes the answer

Cost is the LLM call's: what Langfuse priced (it knows gemini-3.1-flash-lite; other
models need a price in Settings > Models), or its tokens x the prices given here, in
USD per million tokens. The example uses the paid-tier prices of gemini-3.1-flash-lite
(Gemini pricing page, read 2026-12-31); the free tier costs nothing. The query
embedding is left out: Gemini returns no token usage for it, so nothing can price it,
and it is one short question at $0.15 per million tokens.
"""

import argparse
import statistics
import sys
from collections import defaultdict
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from langfuse import get_client
from pydantic import BaseModel

from app.config import get_settings
from app.tracing import configure_tracing

STEPS = ("embed query", "vector search", "llm")
FIELDS = "core,basic,model,usage"


class Question(BaseModel):
    """One `answer` span and the steps under it, in seconds."""

    trace_id: str
    seconds: float
    steps: dict[str, float]
    input_tokens: int
    output_tokens: int
    cost: float | None  # None when Langfuse had no price for the model


class Stats(BaseModel):
    questions: int
    mean_seconds: float
    median_seconds: float
    max_seconds: float
    mean_step_seconds: dict[str, float]
    slowest_step: str
    mean_input_tokens: float
    mean_output_tokens: float
    cost_per_question: float | None  # USD
    cost_source: str  # "langfuse", "prices given" or "unknown"


def _seconds(observation: Any) -> float:
    if observation.end_time is None:
        return 0.0
    return (observation.end_time - observation.start_time).total_seconds()


def _below(root: Any, children: dict[str | None, list[Any]]) -> Iterator[Any]:
    for child in children.get(root.id, []):
        yield child
        yield from _below(child, children)


def questions(observations: list[Any]) -> list[Question]:
    """Group observations into questions, one per `answer` span."""
    by_trace: dict[str, list[Any]] = defaultdict(list)
    for observation in observations:
        by_trace[observation.trace_id].append(observation)

    found = []
    for trace_id, trace in by_trace.items():
        children: dict[str | None, list[Any]] = defaultdict(list)
        for observation in trace:
            children[observation.parent_observation_id].append(observation)
        for root in (o for o in trace if o.name == "answer"):
            found.append(_question(trace_id, root, list(_below(root, children))))
    return found


def _question(trace_id: str, root: Any, below: list[Any]) -> Question:
    def total(name: str) -> float:
        return sum(_seconds(o) for o in below if o.name == name)

    generations = [o for o in below if o.name == "OpenAI-generation"]
    usage = [o.usage_details or {} for o in generations]
    costs = [o.total_cost for o in generations]
    return Question(
        trace_id=trace_id,
        seconds=_seconds(root),
        steps={
            "embed query": total("OpenAI-embedding"),
            "vector search": max(total("search") - total("OpenAI-embedding"), 0.0),
            "llm": total("OpenAI-generation"),
        },
        input_tokens=sum(u.get("input", 0) for u in usage),
        output_tokens=sum(u.get("output", 0) for u in usage),
        cost=sum(costs) if costs and all(c is not None for c in costs) else None,
    )


def summarize(
    found: list[Question],
    input_price: float | None = None,
    output_price: float | None = None,
) -> Stats:
    """Means over the questions. Prices, in USD per million tokens, override Langfuse."""
    if not found:
        raise ValueError("no answer spans found: ask some questions with tracing on")
    mean_steps = {step: statistics.mean(q.steps[step] for q in found) for step in STEPS}
    seconds = [q.seconds for q in found]
    mean_in = statistics.mean(q.input_tokens for q in found)
    mean_out = statistics.mean(q.output_tokens for q in found)
    if input_price is not None and output_price is not None:
        cost, source = (mean_in * input_price + mean_out * output_price) / 1e6, "prices given"
    elif all(q.cost is not None for q in found):
        cost, source = statistics.mean(q.cost for q in found), "langfuse"
    else:
        cost, source = None, "unknown"
    return Stats(
        questions=len(found),
        mean_seconds=round(statistics.mean(seconds), 3),
        median_seconds=round(statistics.median(seconds), 3),
        max_seconds=round(max(seconds), 3),
        mean_step_seconds={step: round(value, 3) for step, value in mean_steps.items()},
        slowest_step=max(mean_steps, key=mean_steps.get),
        mean_input_tokens=round(mean_in, 1),
        mean_output_tokens=round(mean_out, 1),
        cost_per_question=None if cost is None else round(cost, 8),
        cost_source=source,
    )


def fetch(client: Any, since: datetime) -> list[Any]:
    """Every observation since `since`, following the cursor page by page."""
    observations, cursor = [], None
    while True:
        page = client.api.observations.get_many(
            fields=FIELDS, from_start_time=since, limit=1000, cursor=cursor
        )
        observations += page.data
        cursor = page.meta.cursor
        if not cursor:
            return observations


def main() -> None:
    parser = argparse.ArgumentParser(description="Latency, tokens and cost per question.")
    parser.add_argument("--since", required=True, help="First day to read, YYYY-MM-DD (UTC)")
    parser.add_argument("--input-price", type=float, help="USD per million input tokens")
    parser.add_argument("--output-price", type=float, help="USD per million output tokens")
    args = parser.parse_args()
    if not configure_tracing(get_settings()):
        sys.exit("Set LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY in .env first")
    since = datetime.fromisoformat(args.since).replace(tzinfo=UTC)
    found = questions(fetch(get_client(), since))
    print(summarize(found, args.input_price, args.output_price).model_dump_json(indent=2))


if __name__ == "__main__":
    main()
