"""The golden set as a Langfuse dataset, and named runs over it to compare versions.

    uv run python -m evals.experiment upload            # once, or after editing the golden set
    uv run python -m evals.experiment run v1-base       # one named run over the dataset

Needs LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY (and the database and GOOGLE_API_KEY
for a run). Each run answers, scores and judges every question with the same code as
evals/run_eval.py, and in Langfuse:

- every question is a trace linked to its dataset item, with the answer, the chunks,
  the prompt and the judge calls inside;
- the page metrics and the judge's grades are scores on that trace;
- the summary (hit@5, correctness_mean...) is attached to the run, so two runs can be
  compared side by side.

The run is also saved locally as evals/results/<date>-<run name>.json.
"""

import argparse
import json
import logging
import os
import sys
from collections.abc import Callable
from typing import Any

from langfuse import Evaluation, get_client

from app.config import get_settings
from app.db import init_db, make_engine, make_session_factory
from app.llm import ChatModel, Embedder, chat, embed
from app.tracing import configure_tracing
from evals.judge import Complete, judge_model_complete
from evals.prices import price_for
from evals.run_eval import (
    EVALS,
    RESULTS,
    CaseResult,
    GoldenCase,
    build_report,
    check_index,
    ensure_documents,
    evaluate_case,
    index_stats,
    load_golden_set,
    summarize,
)

DATASET = "docuchat-golden"

logger = logging.getLogger("experiment")


# ---- the dataset


def item_id(case: GoldenCase) -> str:
    """Fixed id per case: uploading again updates the items instead of adding copies."""
    return f"{DATASET}-{case.id:02d}"


def dataset_item(case: GoldenCase) -> dict[str, Any]:
    """The arguments of create_dataset_item for one golden case."""
    return {
        "id": item_id(case),
        "input": {"question": case.question},
        "expected_output": {
            "answer": case.expected_answer,
            "document": case.document,
            "page": case.page,
        },
        "metadata": {"id": case.id, "type": case.type},
    }


def case_from_item(item: Any) -> GoldenCase:
    """Back from a dataset item (or a dict shaped like one) to a GoldenCase."""

    def field(name: str) -> Any:
        return item[name] if isinstance(item, dict) else getattr(item, name)

    expected, metadata = field("expected_output"), field("metadata")
    return GoldenCase(
        id=metadata["id"],
        type=metadata["type"],
        question=field("input")["question"],
        expected_answer=expected["answer"],
        document=expected["document"],
        page=expected["page"],
    )


def upload(cases: list[GoldenCase], client: Any) -> int:
    client.create_dataset(
        name=DATASET,
        description="DocuChat golden set: 30 questions over 3 arXiv papers (5 traps)",
        metadata={"source": "projects/02-docuchat/evals/golden_set.jsonl"},
    )
    for case in cases:
        client.create_dataset_item(dataset_name=DATASET, **dataset_item(case))
    return len(cases)


# ---- a run: task and evaluators


def make_task(
    session_factory: Callable[[], Any],
    complete: Complete | None,
    embedder: Embedder = embed,
    chat_model: ChatModel = chat,
) -> Callable:
    """The work for one dataset item: the same evaluate_case as the local eval."""

    def task(*, item: Any, **kwargs: Any) -> dict[str, Any]:
        case = case_from_item(item)
        with session_factory() as session:
            return evaluate_case(session, case, complete, embedder, chat_model).model_dump()

    return task


def case_scores(*, output: dict[str, Any], **kwargs: Any) -> list[Evaluation]:
    """One item's metrics as Langfuse scores. Judge scores only when the judge ran."""
    result = CaseResult.model_validate(output)
    comment = result.error or result.judge_error
    scores = [
        Evaluation(
            name="correct_behaviour",
            value=result.correct_behaviour,
            data_type="BOOLEAN",
            comment=comment,
        )
    ]
    if not result.trap:
        scores += [
            Evaluation(name="hit_at_5", value=bool(result.hit_at_5), data_type="BOOLEAN"),
            Evaluation(
                name="cites_expected_page",
                value=bool(result.cites_expected_page),
                data_type="BOOLEAN",
            ),
        ]
    if result.correctness is not None:
        scores.append(
            Evaluation(
                name="correctness",
                value=result.correctness,
                data_type="NUMERIC",
                comment=result.correctness_reason,
            )
        )
    if result.faithfulness is not None:
        unsupported = "; ".join(result.unsupported_claims) or None
        scores.append(
            Evaluation(
                name="faithfulness",
                value=result.faithfulness,
                data_type="NUMERIC",
                comment=unsupported,
            )
        )
    return scores


def results_of(item_results: list[Any]) -> list[CaseResult]:
    """The CaseResults of a finished run, leaving out items whose task crashed."""
    return [CaseResult.model_validate(r.output) for r in item_results if r.output is not None]


def run_scores(*, item_results: list[Any], **kwargs: Any) -> list[Evaluation]:
    """The run's summary as scores on the run, the numbers to compare between runs."""
    summary = summarize(results_of(item_results), price_for(get_settings()))
    names = (
        "hit_at_5",
        "cites_expected_page",
        "answers_when_it_should",
        "abstains_on_traps",
        "correctness_mean",
        "faithfulness_mean",
        "errors",
        "judge_errors",
        "latency_p50_s",
        "latency_p95_s",
        "input_tokens_mean",
        "output_tokens_mean",
        "cost_per_question_usd",
    )
    values = summary.model_dump()
    return [
        Evaluation(name=name, value=values[name], data_type="NUMERIC")
        for name in names
        if values[name] is not None
    ]


# ---- command line


def _require_tracing() -> None:
    if not configure_tracing(get_settings()):
        sys.exit("Set LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY in .env first")


def main() -> None:
    parser = argparse.ArgumentParser(description="The golden set in Langfuse.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("upload", help="Create or update the dataset from golden_set.jsonl")
    run_parser = commands.add_parser("run", help="Run DocuChat over the dataset")
    run_parser.add_argument("name", help='Run name, e.g. "v1-base"')
    run_parser.add_argument("--no-judge", action="store_true", help="Skip the LLM judge")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    # Nobody waits on the other side: retry longer, as evals/run_eval.py does.
    os.environ.setdefault("CHAT_BUDGET_SECONDS", "300")
    get_settings.cache_clear()
    _require_tracing()
    client = get_client()

    if args.command == "upload":
        count = upload(load_golden_set(), client)
        client.flush()
        print(f"Dataset {DATASET}: {count} items")
        return

    settings = get_settings()
    judge_model = None if args.no_judge else settings.judge_model
    engine = make_engine(settings.database_url)
    init_db(engine)
    session_factory = make_session_factory(engine)
    with session_factory() as session:
        check_index(index_stats(session), settings.chunking)  # before adding anything
        ensure_documents(session, load_golden_set())
        index = index_stats(session)
    dataset = client.get_dataset(DATASET)
    result = dataset.run_experiment(
        name="docuchat-golden-eval",
        run_name=args.name,
        description=(
            f"chunking {settings.chunk_strategy}, chat {settings.chat_model}, judge {judge_model}"
        ),
        task=make_task(session_factory, None if args.no_judge else judge_model_complete),
        evaluators=[case_scores],
        run_evaluators=[run_scores],
        max_concurrency=1,  # the free tier allows a few requests a minute
        metadata={
            "chat_model": settings.chat_model,
            "judge_model": str(judge_model),
            "chunk_strategy": settings.chunk_strategy,
            "chunks": str(index.chunks),
        },
    )
    client.flush()
    engine.dispose()

    results = sorted(results_of(result.item_results), key=lambda r: r.id)
    summary = summarize(results, price_for(settings))
    # The run name only: the run's URL holds the Langfuse project id, kept out of git.
    report = build_report(summary, results, judge_model, index, langfuse_run=args.name)
    print(json.dumps(report["summary"], indent=2))
    if len(results) != len(result.item_results):
        print(f"{len(result.item_results) - len(results)} items crashed: see the Langfuse run")
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"{report['date']}-{args.name}.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {out.relative_to(EVALS.parent)}")
    print(f"Langfuse: {result.experiment_url}")


if __name__ == "__main__":
    main()
