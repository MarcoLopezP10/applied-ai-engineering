"""Eval v0 of DocuChat: hit@5, citations and abstention on the golden set.

    uv run python scripts/fetch_papers.py      # once: the 3 papers into docs/pdfs/
    uv run python -m evals.run_eval            # needs the database and GOOGLE_API_KEY
    uv run python -m evals.run_eval --retry-errors   # rerun only today's API failures

Uses the real search and the real model (two API calls per question) and writes
evals/results/<date>.json. The scoring functions are pure, so tests cover them
without the API.
"""

import argparse
import json
import logging
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Literal

from openai import APIConnectionError, APIStatusError
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import Document, init_db, make_engine, make_session_factory
from app.generate import AskResponse, Source, answer
from app.ingest import ingest_pdf
from app.llm import ChatError, EmbeddingError, chat, embed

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


class Summary(BaseModel):
    cases: int
    errors: int
    hit_at_5: float  # normal questions whose page is among the 5 retrieved chunks
    cites_expected_page: float  # normal questions whose answer cites that page
    answers_when_it_should: float  # normal questions answered (not abstained)
    abstains_on_traps: float  # traps answered with "not found"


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
        error=f"{type(error).__name__}: {error}",
    )


def _share(values: list[bool]) -> float:
    return round(sum(values) / len(values), 3) if values else 0.0


def summarize(results: list[CaseResult]) -> Summary:
    """Rates over every case of each kind. A failed call counts as a miss: it is in
    the denominator, so errors can only make the numbers worse, never better."""
    normal = [r for r in results if not r.trap]
    traps = [r for r in results if r.trap]
    return Summary(
        cases=len(results),
        errors=sum(r.failure == "error" for r in results),
        hit_at_5=_share([bool(r.hit_at_5) for r in normal]),
        cites_expected_page=_share([bool(r.cites_expected_page) for r in normal]),
        answers_when_it_should=_share([r.correct_behaviour for r in normal]),
        abstains_on_traps=_share([r.correct_behaviour for r in traps]),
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


def _commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip()


def run(cases: list[GoldenCase]) -> tuple[Summary, list[CaseResult]]:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)
    results: list[CaseResult] = []
    with make_session_factory(engine)() as session:
        ensure_documents(session, cases)
        for case in cases:
            try:
                result = score(case, answer(session, case.question, K, embed, chat))
            except (APIStatusError, APIConnectionError, ChatError, EmbeddingError) as exc:
                result = failed(case, exc)
            results.append(result)
            mark = "OK " if result.correct_behaviour and not result.failure else "BAD"
            print(
                f"{case.id:>3} {mark} {result.failure or '':<10} {case.question[:70]}", flush=True
            )
    engine.dispose()
    return summarize(results), results


def previous_results(path: Path, chat_model: str) -> list[CaseResult]:
    """Today's results without the API errors, to rerun only those. Refuses to mix
    answers from two different models in one result."""
    report = json.loads(path.read_text(encoding="utf-8"))
    if report["config"]["chat_model"] != chat_model:
        sys.exit(f"{path.name} was made with {report['config']['chat_model']}, not {chat_model}")
    return [
        r for r in (CaseResult.model_validate(c) for c in report["cases"]) if r.failure != "error"
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the DocuChat eval on the golden set.")
    parser.add_argument("--only", type=int, nargs="*", help="Run only these case ids")
    parser.add_argument(
        "--retry-errors", action="store_true", help="Rerun only today's cases that hit an API error"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logger.setLevel(logging.INFO)
    # Nobody waits on the other side here: give each question up to 5 minutes of
    # retries instead of the 90 s of POST /ask. CHAT_BUDGET_SECONDS still wins.
    os.environ.setdefault("CHAT_BUDGET_SECONDS", "300")
    get_settings.cache_clear()
    settings = get_settings()

    cases = load_golden_set()
    out = RESULTS / f"{date.today()}.json"
    kept: list[CaseResult] = []
    if args.retry_errors:
        if not out.is_file():
            sys.exit(f"No results for today in {out.parent}")
        kept = previous_results(out, settings.chat_model)
        done = {r.id for r in kept}
        cases = [c for c in cases if c.id not in done]
        print(f"Keeping {len(kept)} results, rerunning {len(cases)}")
    if args.only:
        cases = [c for c in cases if c.id in set(args.only)]
    summary, results = run(cases)
    if kept:
        results = sorted(kept + results, key=lambda r: r.id)
        summary = summarize(results)
    report = {
        "date": str(date.today()),
        "commit": _commit(),
        "config": {
            "chat_model": settings.chat_model,
            "embedding_model": settings.embedding_model,
            "chunk_size": settings.chunk_size,
            "chunk_overlap": settings.chunk_overlap,
            "k": K,
        },
        "summary": summary.model_dump(),
        "cases": [r.model_dump() for r in results],
    }
    print("\n" + json.dumps(report["summary"], indent=2))
    if args.only:
        return  # a partial run is for debugging; it does not overwrite the day's result
    RESULTS.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {out.relative_to(EVALS.parent)}")


if __name__ == "__main__":
    main()
