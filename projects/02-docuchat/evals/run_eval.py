"""DocuChat eval: retrieval, citations, abstention, and an LLM judge for correctness
and faithfulness, on the golden set.

    uv run python scripts/fetch_papers.py      # once: the 3 papers into docs/pdfs/
    uv run python -m evals.run_eval            # needs the database and GOOGLE_API_KEY
    uv run python -m evals.run_eval --retry-errors   # rerun only today's failed calls
    uv run python -m evals.run_eval --no-judge       # page metrics only, two calls a question

Uses the real search, the real model and the judge (up to four API calls per question)
and writes evals/results/<date>-<chunking>-<model>.json. The scoring functions are pure,
so tests cover them without the API.
"""

import argparse
import json
import logging
import os
import re
import statistics
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Literal

from openai import APIConnectionError, APIStatusError
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import Chunk, Document, init_db, make_engine, make_session_factory
from app.generate import AskResponse, Source, answer
from app.ingest import ingest_pdf
from app.llm import (
    ChatError,
    ChatModel,
    Embedder,
    EmbeddingError,
    Usage,
    chat,
    describe_error,
    embed,
)
from evals.judge import (
    Complete,
    JudgeError,
    grade_correctness,
    grade_faithfulness,
    judge_model_complete,
)
from evals.prices import Price, cost_usd, price_for

EVALS = Path(__file__).resolve().parent
GOLDEN_SET = EVALS / "golden_set.jsonl"
RESULTS = EVALS / "results"
PDFS = EVALS.parent / "docs" / "pdfs"
K = 5

logger = logging.getLogger("eval")


class GoldenCase(BaseModel):
    id: int
    type: Literal["definition", "fact", "paraphrase", "combine", "trap"]
    question: str
    expected_answer: str | None
    document: str | None  # None for a trap: the answer is in no document
    page: int | None

    @property
    def is_trap(self) -> bool:
        return self.page is None


class CaseResult(BaseModel):
    id: int
    type: str
    question: str
    trap: bool
    hit_at_5: bool | None = None  # None for traps
    cites_expected_page: bool | None = None  # None for traps
    answered: bool | None = None  # found=True; None if the call failed
    correct_behaviour: bool  # answers a normal question, abstains on a trap
    failure: Literal["search", "generation", "error"] | None = None
    answer: str | None = None
    cited_pages: list[str] = []
    retrieved_pages: list[str] = []
    error: str | None = None
    # The judge, only on normal questions (None when it did not run)
    correctness: Literal[1, 2, 3] | None = None
    correctness_reason: str | None = None
    faithfulness: float | None = None  # share of the answer's claims found in the chunks
    unsupported_claims: list[str] = []
    judge_error: str | None = None
    # Performance of the answer alone (search + model, without the judge). None when
    # the call failed or the provider gave no token counts.
    latency_s: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


class Summary(BaseModel):
    cases: int
    errors: int
    hit_at_5: float  # normal questions whose page is among the 5 retrieved chunks
    cites_expected_page: float  # normal questions whose answer cites that page
    answers_when_it_should: float  # normal questions answered (not abstained)
    abstains_on_traps: float  # traps answered with "not found"
    # The judge. Means over the normal questions it graded; None if it did not run.
    judged: int = 0
    judge_errors: int = 0
    correctness_mean: float | None = None  # 1 to 3
    correctness_counts: dict[str, int] = {}  # how many 1s, 2s and 3s
    faithfulness_mean: float | None = None  # 0 to 1, over answers (not abstentions)
    # Performance, over the questions whose call did not fail. p50 is a normal
    # question, p95 the slow ones users remember; the mean would hide them.
    latency_p50_s: float | None = None
    latency_p95_s: float | None = None
    input_tokens_mean: float | None = None
    output_tokens_mean: float | None = None
    # Paid-tier price (evals/prices.py); None if the model has no known price or a
    # call has no token counts: an unknown cost is not a cost of zero.
    cost_per_question_usd: float | None = None


class IndexStats(BaseModel):
    """What the database being searched holds. Stored with every result so two runs
    that claim different chunking cannot silently share one index."""

    documents: int
    chunks: int
    mean_chunk_chars: float
    # Documents per chunking label (Settings.chunking); "unknown" for those ingested
    # before it was recorded.
    chunkings: dict[str, int] = {}


def load_golden_set(path: Path = GOLDEN_SET) -> list[GoldenCase]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [GoldenCase.model_validate_json(line) for line in lines if line.strip()]


def _label(source: Source) -> str:
    return f"{source.document} p.{source.page}"


def page_in(case: GoldenCase, sources: list[Source]) -> bool:
    """True if any of `sources` is the expected document and page."""
    return any(s.document == case.document and s.page == case.page for s in sources)


def score(case: GoldenCase, response: AskResponse) -> CaseResult:
    """Score one answered question. Failures are classified automatically when the
    data says it: the page was not retrieved (search) or it was but the answer did
    not use it (generation). Mistakes in the golden set itself need a human."""
    base = {
        "id": case.id,
        "type": case.type,
        "question": case.question,
        "trap": case.is_trap,
        "answered": response.found,
        "answer": response.answer,
        "cited_pages": [_label(s) for s in response.sources],
        "retrieved_pages": [_label(s) for s in response.retrieved],
        "input_tokens": response.usage.input_tokens if response.usage else None,
        "output_tokens": response.usage.output_tokens if response.usage else None,
    }
    if case.is_trap:
        return CaseResult(
            **base,
            correct_behaviour=not response.found,
            failure=None if not response.found else "generation",
        )
    hit = page_in(case, response.retrieved)
    cites = page_in(case, response.sources)
    failure = None if cites else ("search" if not hit else "generation")
    return CaseResult(
        **base,
        hit_at_5=hit,
        cites_expected_page=cites,
        correct_behaviour=response.found,
        failure=failure,
    )


def failed(case: GoldenCase, error: Exception) -> CaseResult:
    """A question whose API call failed: counted as wrong, and reported apart."""
    return CaseResult(
        id=case.id,
        type=case.type,
        question=case.question,
        trap=case.is_trap,
        correct_behaviour=False,
        failure="error",
        error=describe_error(error),
    )


ABSTAINED_REASON = "Abstained on a question the documents answer."


def add_judgement(
    case: GoldenCase, response: AskResponse, result: CaseResult, complete: Complete
) -> CaseResult:
    """Grade a normal question's answer with the judge.

    An abstention scores 1 for correctness without a call (the documents have the
    answer, so not giving it is wrong) and has no faithfulness (it claims nothing).
    A judge that fails is reported in `judge_error`; it does not make the answer wrong.
    """
    if case.is_trap or result.failure == "error":
        return result
    if not response.found:
        return result.model_copy(update={"correctness": 1, "correctness_reason": ABSTAINED_REASON})
    assert case.expected_answer is not None  # every normal case has one (tested)
    try:
        correctness = grade_correctness(
            case.question, case.expected_answer, response.answer, complete
        )
        faithfulness = grade_faithfulness(response.retrieved, response.answer, complete)
    except (APIStatusError, APIConnectionError, ChatError, JudgeError) as exc:
        return result.model_copy(update={"judge_error": describe_error(exc)})
    return result.model_copy(
        update={
            "correctness": correctness.score,
            "correctness_reason": correctness.reason,
            "faithfulness": faithfulness.score,
            "unsupported_claims": faithfulness.unsupported,
        }
    )


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def _share(values: list[bool]) -> float:
    return round(sum(values) / len(values), 3) if values else 0.0


def percentile(values: list[float], q: int) -> float:
    """The q-th percentile (0-100), interpolating between the two nearest values.

    "inclusive" never goes beyond the slowest value measured: with 30 questions the
    default ("exclusive") would guess a p95 slower than any of them.
    """
    if not 1 <= q <= 99:
        raise ValueError(f"Percentile must be 1 to 99, got {q}")
    if not values:
        raise ValueError("No values")
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=100, method="inclusive")[q - 1]


def _cost_per_question(done: list[CaseResult], price: Price | None) -> float | None:
    if price is None or not done or any(r.input_tokens is None for r in done):
        return None
    costs = [
        cost_usd(Usage(input_tokens=r.input_tokens, output_tokens=r.output_tokens or 0), price)
        for r in done
        if r.input_tokens is not None
    ]
    return round(sum(costs) / len(costs), 8)


def summarize(results: list[CaseResult], price: Price | None = None) -> Summary:
    """Rates over every case of each kind. A failed call counts as a miss: it is in
    the denominator, so errors can only make the numbers worse, never better.

    Latency, tokens and cost are over the calls that did not fail; without a `price`
    (evals/prices.py, price_for) the cost is None."""
    done = [r for r in results if r.failure != "error"]
    latencies = [r.latency_s for r in done if r.latency_s is not None]
    input_tokens = [float(r.input_tokens) for r in done if r.input_tokens is not None]
    output_tokens = [float(r.output_tokens) for r in done if r.output_tokens is not None]
    normal = [r for r in results if not r.trap]
    traps = [r for r in results if r.trap]
    graded = [r.correctness for r in normal if r.correctness is not None]
    faithful = [r.faithfulness for r in normal if r.faithfulness is not None]
    return Summary(
        cases=len(results),
        errors=sum(r.failure == "error" for r in results),
        hit_at_5=_share([bool(r.hit_at_5) for r in normal]),
        cites_expected_page=_share([bool(r.cites_expected_page) for r in normal]),
        answers_when_it_should=_share([r.correct_behaviour for r in normal]),
        abstains_on_traps=_share([r.correct_behaviour for r in traps]),
        judged=len(graded),
        judge_errors=sum(r.judge_error is not None for r in results),
        correctness_mean=_mean([float(s) for s in graded]),
        correctness_counts={str(s): graded.count(s) for s in (1, 2, 3)} if graded else {},
        faithfulness_mean=_mean(faithful),
        latency_p50_s=round(percentile(latencies, 50), 3) if latencies else None,
        latency_p95_s=round(percentile(latencies, 95), 3) if latencies else None,
        input_tokens_mean=_mean(input_tokens),
        output_tokens_mean=_mean(output_tokens),
        cost_per_question_usd=_cost_per_question(done, price),
    )


def ensure_documents(session: Session, cases: list[GoldenCase]) -> None:
    """Ingest any document the golden set needs that is not stored yet."""
    needed = {c.document for c in cases if c.document}
    stored = set(session.scalars(select(Document.filename)))
    for name in sorted(needed - stored):
        path = PDFS / name
        if not path.is_file():
            sys.exit(f"{name} is not in the database nor in {PDFS}: run scripts/fetch_papers.py")
        logger.info("Ingesting %s", name)
        ingest_pdf(session, name, path.read_bytes(), embed)


def index_stats(session: Session) -> IndexStats:
    documents = session.scalar(select(func.count(Document.id))) or 0
    chunks, mean = session.execute(
        select(func.count(Chunk.id), func.avg(func.length(Chunk.text)))
    ).one()
    chunkings = session.execute(
        select(Document.chunking, func.count(Document.id)).group_by(Document.chunking)
    ).all()
    return IndexStats(
        documents=documents,
        chunks=chunks,
        mean_chunk_chars=round(mean or 0, 1),
        chunkings={label or "unknown": count for label, count in sorted(chunkings, key=str)},
    )


def check_index(index: IndexStats, chunking: str) -> None:
    """Stop if any document was chunked otherwise than the settings say: search covers
    every document, so the result would claim one chunking and measure a mix."""
    other = {label: n for label, n in index.chunkings.items() if label != chunking}
    if other:
        found = ", ".join(f"{n} {label}" for label, n in other.items())
        sys.exit(
            f"The settings chunk by {chunking}, but the database also has documents chunked "
            f"otherwise ({found}). Use a database with one chunking (DATABASE_URL), or "
            "delete those documents and ingest them again."
        )


def results_path(day: date, chunk_strategy: str, chat_model: str) -> Path:
    """evals/results/<day>-<chunking>-<model>.json. The model name is made safe for a
    file name: providers name models like "hf.co/org/model" or "llama3.2:3b"."""
    model = re.sub(r"[^A-Za-z0-9._-]+", "_", chat_model)
    return RESULTS / f"{day}-{chunk_strategy}-{model}.json"


def current_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip()


def _progress(case: GoldenCase, result: CaseResult) -> str:
    mark = "OK " if result.correct_behaviour and not result.failure else "BAD"
    judged = ""
    if result.correctness is not None:
        f = "-" if result.faithfulness is None else f"{result.faithfulness:.2f}"
        judged = f"c={result.correctness} f={f}"
    elif result.judge_error:
        judged = "judge failed"
    return f"{case.id:>3} {mark} {result.failure or '':<10} {judged:<13} {case.question[:60]}"


def evaluate_case(
    session: Session,
    case: GoldenCase,
    complete: Complete | None,
    embedder: Embedder = embed,
    chat_model: ChatModel = chat,
    clock: Callable[[], float] = time.perf_counter,
) -> CaseResult:
    """Answer one case (real search and model by default), score it, and with
    `complete` ask the judge. API failures become an error result, not an exception.

    The latency is the answer's alone, retries included (a user waits for them too),
    and without the judge, which a user never waits for."""
    started = clock()
    try:
        response = answer(session, case.question, K, embedder, chat_model)
    except (APIStatusError, APIConnectionError, ChatError, EmbeddingError) as exc:
        return failed(case, exc)
    latency = round(clock() - started, 3)
    result = score(case, response).model_copy(update={"latency_s": latency})
    if complete is not None:
        result = add_judgement(case, response, result, complete)
    return result


def run(
    cases: list[GoldenCase], complete: Complete | None = judge_model_complete
) -> tuple[Summary, list[CaseResult], IndexStats]:
    """Answer and score every case; with `complete`, also ask the judge."""
    settings = get_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)
    results: list[CaseResult] = []
    with make_session_factory(engine)() as session:
        # Before ingesting anything: a missing document would be added with the current
        # chunking, and the database would end up mixed.
        check_index(index_stats(session), settings.chunking)
        ensure_documents(session, cases)
        index = index_stats(session)
        for case in cases:
            result = evaluate_case(session, case, complete)
            results.append(result)
            print(_progress(case, result), flush=True)
    engine.dispose()
    return summarize(results, price_for(settings)), results, index


def previous_results(
    path: Path, chat_model: str, judge_model: str | None = None
) -> list[CaseResult]:
    """Today's results without the failed calls (answer or judge), to rerun only those.
    Refuses to mix answers from two models, or grades from two judges, in one result."""
    report = json.loads(path.read_text(encoding="utf-8"))
    config = report["config"]
    if config["chat_model"] != chat_model:
        sys.exit(f"{path.name} was made with {config['chat_model']}, not {chat_model}")
    if config.get("judge_model") != judge_model:
        sys.exit(f"{path.name} was judged by {config.get('judge_model')}, not {judge_model}")
    strategy = get_settings().chunk_strategy
    stored = config.get("chunk_strategy", "characters")  # results before week 14 had no field
    if stored != strategy:
        sys.exit(f"{path.name} was chunked by {stored}, not {strategy}")
    results = (CaseResult.model_validate(c) for c in report["cases"])
    return [r for r in results if r.failure != "error" and r.judge_error is None]


def build_report(
    summary: Summary,
    results: list[CaseResult],
    judge_model: str | None,
    index: IndexStats | None = None,
    **extra: str,
) -> dict:
    """What a results file holds: when, which code, which models and settings, what
    the database held, the summary and every case. `extra` adds fields such as the
    Langfuse run name."""
    settings = get_settings()
    return {
        "date": str(date.today()),
        "commit": current_commit(),
        **extra,
        "config": {
            "chat_model": settings.chat_model,
            # Only whether answers came from another provider: the URL can be private.
            "chat_provider": "other" if settings.chat_base_url else "gemini",
            "judge_model": judge_model,
            "embedding_model": settings.embedding_model,
            "chunk_strategy": settings.chunk_strategy,
            "chunking": settings.chunking,
            "chunk_size": settings.chunk_size,
            "chunk_overlap": settings.chunk_overlap
            if settings.chunk_strategy == "characters"
            else None,
            "k": K,
        },
        "index": index.model_dump() if index else None,
        "summary": summary.model_dump(),
        "cases": [r.model_dump() for r in results],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the DocuChat eval on the golden set.")
    parser.add_argument("--only", type=int, nargs="*", help="Run only these case ids")
    parser.add_argument(
        "--retry-errors",
        action="store_true",
        help="Rerun only today's cases whose answer or judge call failed",
    )
    parser.add_argument(
        "--no-judge", action="store_true", help="Skip the LLM judge (page metrics only)"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logger.setLevel(logging.INFO)
    # Nobody waits on the other side here: give each question up to 5 minutes of
    # retries instead of the 90 s of POST /ask. CHAT_BUDGET_SECONDS still wins.
    os.environ.setdefault("CHAT_BUDGET_SECONDS", "300")
    get_settings.cache_clear()
    settings = get_settings()
    judge_model = None if args.no_judge else settings.judge_model

    cases = load_golden_set()
    # One file per day and configuration, so runs A, B and C on one day do not collide.
    out = results_path(date.today(), settings.chunk_strategy, settings.chat_model)
    kept: list[CaseResult] = []
    if args.retry_errors:
        if not out.is_file():
            sys.exit(f"No results for today in {out.parent}")
        kept = previous_results(out, settings.chat_model, judge_model)
        done = {r.id for r in kept}
        cases = [c for c in cases if c.id not in done]
        print(f"Keeping {len(kept)} results, rerunning {len(cases)}")
    if args.only:
        cases = [c for c in cases if c.id in set(args.only)]
    summary, results, index = run(cases, None if args.no_judge else judge_model_complete)
    if kept:
        results = sorted(kept + results, key=lambda r: r.id)
        summary = summarize(results, price_for(settings))
    report = build_report(summary, results, judge_model, index)
    print("\n" + json.dumps(report["summary"], indent=2))
    if args.only:
        return  # a partial run is for debugging; it does not overwrite the day's result
    RESULTS.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {out.relative_to(EVALS.parent)}")


if __name__ == "__main__":
    main()
