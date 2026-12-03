from __future__ import annotations

from typing import Any

from evaluation.rag.dataset import RagRetrievalCase


def _result_text(result: dict[str, Any]) -> str:
    return "\n".join(
        str(result.get(field) or "")
        for field in ("document_title", "section", "content")
    )


def grade_retrieval(
    *, case: RagRetrievalCase, results: list[dict[str, Any]]
) -> dict[str, Any]:
    result_texts = [_result_text(result) for result in results[: case.top_k]]
    matched_groups: list[list[str]] = []
    missing_groups: list[list[str]] = []
    for group in case.required_evidence_groups:
        destination = (
            matched_groups
            if any(evidence_id in text for evidence_id in group for text in result_texts)
            else missing_groups
        )
        destination.append(list(group))

    first_relevant_rank = next(
        (
            rank
            for rank, text in enumerate(result_texts, 1)
            if any(
                evidence_id in text
                for group in case.required_evidence_groups
                for evidence_id in group
            )
        ),
        None,
    )
    group_recall = len(matched_groups) / len(case.required_evidence_groups)
    return {
        "passed": not missing_groups,
        "hit_at_k": 1 if first_relevant_rank is not None else 0,
        "evidence_group_recall": group_recall,
        "reciprocal_rank": 1 / first_relevant_rank if first_relevant_rank else 0.0,
        "first_relevant_rank": first_relevant_rank,
        "matched_evidence_groups": matched_groups,
        "missing_evidence_groups": missing_groups,
    }
