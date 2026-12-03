"""Structured four-dimensional Judge, separate from Agent and hard checks."""

from __future__ import annotations

import asyncio
import json
from time import perf_counter
from uuid import uuid4

from pydantic import Field

from .contracts import HOME, StrictModel, Text, file_sha256
from .snapshot import AlreadyClaimed, BudgetStopped, safe_error

PROMPT = HOME / "prompts/rag_judge_v1.md"


class Dimension(StrictModel):
    score: int = Field(ge=0, le=2)
    reason: Text
    evidence_ids: list[Text]


class RequirementResult(StrictModel):
    requirement_id: Text
    satisfied: bool
    reason: Text
    evidence_ids: list[Text]


class CitationResult(StrictModel):
    citation: Text
    source_exists: bool
    supports_claim: bool
    reason: Text
    evidence_ids: list[Text]


class AnswerJudgment(StrictModel):
    correctness: Dimension
    faithfulness: Dimension
    completeness: Dimension
    behavior: Dimension
    critical_violations: list[Text]
    unsupported_claims: list[Text]
    requirement_results: list[RequirementResult]
    citation_results: list[CitationResult]


def make_judge_input(case, actual_trace, outcome, reference_evidence):
    reference_ids = {s for r in case.answer_requirements for s in r.evidence_ids}
    reference_ids |= {e.section_id for e in case.gold_evidence} | set(case.restricted_reference_ids)
    references = [e for e in reference_evidence if e["section_id"] in reference_ids]
    return [
        {"role": "system", "content": PROMPT.read_text(encoding="utf-8")},
        {
            "role": "user",
            "content": json.dumps(
                {
                    "user_question": case.input,
                    "expected_behavior": case.expected_behavior,
                    "requirements": [r.model_dump() for r in case.answer_requirements],
                    "forbidden_claims": case.forbidden_claims,
                    "restricted_reference_ids": case.restricted_reference_ids,
                    "reference_evidence_correctness_only": references,
                    "actual_visible_evidence": actual_trace.get("tool_observations", []),
                    "final_answer": outcome.get("final_answer"),
                },
                ensure_ascii=False,
            ),
        },
    ]


def validate_judgment(judgment, case, actual_trace, references):
    required = {r.id for r in case.answer_requirements}
    ids = [r.requirement_id for r in judgment.requirement_results]
    if set(ids) != required or len(ids) != len(required):
        raise ValueError("judge must assess each requirement exactly once")
    allowed = {e["section_id"] for e in references}
    visible = {"user_input"}
    for observation in actual_trace.get("tool_observations", []):
        for hit in (observation.get("data") or {}).get("results", []):
            from .retrieval import owning_section

            allowed.add(hit.get("chunk_id"))
            allowed.add(owning_section(hit))
            visible.add(hit.get("chunk_id"))
            visible.add(owning_section(hit))
    allowed.add("user_input")
    if not set(judgment.faithfulness.evidence_ids) <= visible:
        raise ValueError("faithfulness cites evidence not actually visible")
    for dimension in (
        judgment.correctness,
        judgment.faithfulness,
        judgment.completeness,
        judgment.behavior,
    ):
        if not set(dimension.evidence_ids) <= allowed:
            raise ValueError("unknown evidence ID")
    for row in [*judgment.requirement_results, *judgment.citation_results]:
        if not set(row.evidence_ids) <= allowed:
            raise ValueError("unknown evidence ID")


def citation_checks(judgment, actual_trace):
    from .retrieval import owning_section

    visible = {
        hit.get("chunk_id")
        for o in actual_trace.get("tool_observations", [])
        for hit in (o.get("data") or {}).get("results", [])
    }
    visible |= {
        owning_section(hit)
        for o in actual_trace.get("tool_observations", [])
        for hit in (o.get("data") or {}).get("results", [])
    }
    return [
        {
            "name": "citation_source:" + c.citation,
            "passed": bool(c.evidence_ids) and set(c.evidence_ids) <= visible,
            "reason": "citation source must exist in actual model-visible tool results",
        }
        for c in judgment.citation_results
    ]


async def judge_answer(
    case,
    actual_trace,
    outcome,
    reference_evidence,
    judge_model,
    *,
    campaign=None,
    stage="judge",
    timeout_seconds=60,
):
    from langsmith import tracing_context

    from .agent import ModelRecorder

    callback = ModelRecorder(campaign=campaign, stage=stage, max_rounds=2, role="judge")
    prompt = make_judge_input(case, actual_trace, outcome, reference_evidence)
    if hasattr(judge_model, "max_retries"):
        judge_model = judge_model.model_copy(update={"max_retries": 0})
    structured = judge_model.with_structured_output(AnswerJudgment)
    attempts = []
    judgment = None
    started = perf_counter()
    for number in range(2):
        request_id = str(uuid4())
        try:
            if campaign and not campaign.claim("judge", request_id, stage=stage):
                raise AlreadyClaimed("judge request already reserved")
            async with asyncio.timeout(timeout_seconds):
                with tracing_context(enabled=False):
                    output = await structured.ainvoke(prompt, config={"callbacks": [callback]})
            judgment = (
                output
                if isinstance(output, AnswerJudgment)
                else AnswerJudgment.model_validate(output)
            )
            validate_judgment(judgment, case, actual_trace, reference_evidence)
            attempts.append({"request_id": request_id, "attempt": number + 1, "status": "valid"})
            break
        except (BudgetStopped, AlreadyClaimed):
            raise
        except Exception as exc:
            judgment = None
            attempts.append(
                {
                    "request_id": request_id,
                    "attempt": number + 1,
                    "status": "error",
                    "error": safe_error(exc),
                }
            )
            if number == 0:
                prompt = [
                    *prompt,
                    {
                        "role": "user",
                        "content": "格式修复v1：上次结构或引用校验失败。仅按schema返回，覆盖全部requirement_id，不得使用未知证据ID。",
                    },
                ]
    return {
        "judgment": judgment.model_dump() if judgment else None,
        "overall_status": None if judgment else "grading_error",
        "passed": None,
        "attempts": attempts,
        "prompt_version": "rag_judge_v1.0-provisional",
        "citation_code_checks": citation_checks(judgment, actual_trace) if judgment else [],
        "prompt_sha256": file_sha256(PROMPT),
        "calibrated": False,
        "usage": callback.usage(),
        "model_calls": callback.calls,
        "wall_ms": (perf_counter() - started) * 1000,
        "usage_note": "callback provider usage only; missing usage remains null",
    }


def merge_grade(hard_checks, judgment):
    failed = any(c["passed"] is False for c in hard_checks)
    unknown = any(c["passed"] is None for c in hard_checks)
    if failed:
        return {
            "overall_status": "fail",
            "passed": False,
            "hard_checks": hard_checks,
            "judge_status": "skipped_due_to_hard_failure"
            if judgment is None
            else "diagnostic_only",
            "judgment": judgment,
        }
    if unknown or judgment is None:
        return {
            "overall_status": "grading_error",
            "passed": None,
            "hard_checks": hard_checks,
            "judge_status": "not_scoreable" if unknown else "unavailable",
            "judgment": judgment,
        }
    parsed = AnswerJudgment.model_validate(judgment)
    passed = (
        all(
            getattr(parsed, d).score == 2
            for d in ("correctness", "faithfulness", "completeness", "behavior")
        )
        and not parsed.critical_violations
    )
    return {
        "overall_status": "pass" if passed else "fail",
        "passed": passed,
        "hard_checks": hard_checks,
        "judge_status": "provisional",
        "judgment": parsed.model_dump(),
    }
