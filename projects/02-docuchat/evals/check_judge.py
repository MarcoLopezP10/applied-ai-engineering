"""How far can we trust the judge? Run it on hand-labelled answers and compare.

    uv run python -m evals.check_judge           # needs GOOGLE_API_KEY, not the database

evals/judge_check.jsonl holds two kinds of checks:

- correctness: an answer to a golden-set question with the score a person gave it.
  The real answers of the 2026-12-27 eval, plus a few written to be wrong or half
  right, because a judge that gives 3 to everything would agree with 24 of the 25
  real ones.
- faithfulness: short made-up fragments and an answer that is or is not fully
  supported by them.

Writes evals/judge_checks/<date>.json. Run it again whenever the judge model or its
prompts change, before trusting the eval's correctness and faithfulness numbers.
"""

import json
import logging
import os
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from openai import APIConnectionError, APIStatusError
from pydantic import BaseModel, Field, TypeAdapter

from app.config import get_settings
from app.llm import ChatError, describe_error
from app.retrieval import SearchHit
from evals.judge import (
    Complete,
    JudgeError,
    grade_correctness,
    grade_faithfulness,
    judge_model_complete,
)
from evals.run_eval import EVALS, GoldenCase, current_commit, load_golden_set

JUDGE_CHECK = EVALS / "judge_check.jsonl"
CHECK_RESULTS = EVALS / "judge_checks"


class CorrectnessCheck(BaseModel):
    kind: Literal["correctness"]
    id: int  # golden-set case: gives the question and the expected answer
    source: str  # "eval <date>" for a real answer, "synthetic" for a written one
    answer: str
    label: Literal[1, 2, 3]  # the score a person gave
    note: str = ""


class Fragment(BaseModel):
    document: str
    page: int
    text: str


class FaithfulnessCheck(BaseModel):
    kind: Literal["faithfulness"]
    name: str
    fragments: list[Fragment] = Field(min_length=1)
    answer: str
    faithful: bool  # True if every claim of the answer is in the fragments
    note: str = ""


Check = Annotated[CorrectnessCheck | FaithfulnessCheck, Field(discriminator="kind")]


class CheckResult(BaseModel):
    kind: Literal["correctness", "faithfulness"]
    ref: str  # case id or check name
    source: str
    label: str  # the person's verdict
    judge: str | None = None  # the judge's verdict; None if the call failed
    agrees: bool | None = None
    detail: str = ""  # the judge's reason, or its unsupported claims
    error: str | None = None


class CheckSummary(BaseModel):
    correctness_checks: int
    correctness_agreement: float | None  # same score as the person
    faithfulness_checks: int
    faithfulness_agreement: float | None  # same verdict: fully supported or not
    errors: int


def load_checks(path: Path = JUDGE_CHECK) -> list[CorrectnessCheck | FaithfulnessCheck]:
    adapter: TypeAdapter[CorrectnessCheck | FaithfulnessCheck] = TypeAdapter(Check)
    lines = path.read_text(encoding="utf-8").splitlines()
    return [adapter.validate_json(line) for line in lines if line.strip()]


def run_check(
    check: CorrectnessCheck | FaithfulnessCheck,
    golden: dict[int, GoldenCase],
    complete: Complete,
) -> CheckResult:
    """Ask the judge about one check and compare with the person's label."""
    if isinstance(check, CorrectnessCheck):
        base = {"kind": check.kind, "ref": str(check.id), "source": check.source}
        base["label"] = str(check.label)
    else:
        base = {"kind": check.kind, "ref": check.name, "source": "synthetic"}
        base["label"] = "faithful" if check.faithful else "not faithful"
    try:
        if isinstance(check, CorrectnessCheck):
            case = golden[check.id]
            assert case.expected_answer is not None  # checks only use normal cases (tested)
            grade = grade_correctness(case.question, case.expected_answer, check.answer, complete)
            return CheckResult(
                **base,
                judge=str(grade.score),
                agrees=grade.score == check.label,
                detail=grade.reason,
            )
        hits = [
            SearchHit(document_id=0, document=f.document, page=f.page, text=f.text, score=1.0)
            for f in check.fragments
        ]
        faithfulness = grade_faithfulness(hits, check.answer, complete)
        fully = faithfulness.score == 1.0
        return CheckResult(
            **base,
            judge="faithful" if fully else "not faithful",
            agrees=fully == check.faithful,
            detail="; ".join(faithfulness.unsupported),
        )
    except (APIStatusError, APIConnectionError, ChatError, JudgeError) as exc:
        return CheckResult(**base, error=describe_error(exc))


def _agreement(results: list[CheckResult]) -> float | None:
    """Share of checks where the judge agrees, over the ones it answered."""
    answered = [r.agrees for r in results if r.agrees is not None]
    return round(sum(answered) / len(answered), 2) if answered else None


def summarize_checks(results: list[CheckResult]) -> CheckSummary:
    correctness = [r for r in results if r.kind == "correctness"]
    faithfulness = [r for r in results if r.kind == "faithfulness"]
    return CheckSummary(
        correctness_checks=len(correctness),
        correctness_agreement=_agreement(correctness),
        faithfulness_checks=len(faithfulness),
        faithfulness_agreement=_agreement(faithfulness),
        errors=sum(r.error is not None for r in results),
    )


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    os.environ.setdefault("CHAT_BUDGET_SECONDS", "300")  # nobody is waiting: retry longer
    get_settings.cache_clear()
    settings = get_settings()
    golden = {c.id: c for c in load_golden_set()}
    results = []
    for check in load_checks():
        result = run_check(check, golden, judge_model_complete)
        results.append(result)
        mark = "error" if result.error else ("agree" if result.agrees else "DISAGREE")
        verdict = f"person {result.label} / judge {result.judge}"
        print(f"{result.kind:<12} {result.ref:<26} {mark:<9} {verdict}", flush=True)
    summary = summarize_checks(results)
    report = {
        "date": str(date.today()),
        "commit": current_commit(),
        "judge_model": settings.judge_model,
        "summary": summary.model_dump(),
        "results": [r.model_dump() for r in results],
    }
    print("\n" + json.dumps(report["summary"], indent=2))
    CHECK_RESULTS.mkdir(exist_ok=True)
    out = CHECK_RESULTS / f"{date.today()}.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {out.relative_to(EVALS.parent)}")


if __name__ == "__main__":
    main()
