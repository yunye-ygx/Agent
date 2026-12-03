"""Synthetic ranked hits, not real retrieval outcomes."""

import importlib
import importlib.util

import pytest

from evaluation.enterprise_v1.contracts import EnterpriseCase


def retrieval():
    assert importlib.util.find_spec("evaluation.enterprise_v1.retrieval"), "retrieval missing"
    return importlib.import_module("evaluation.enterprise_v1.retrieval")


def case(groups=None):
    return EnterpriseCase.model_validate(
        {
            "case_id": "SYNTHETIC",
            "intent_group_id": "synthetic",
            "split": "dev",
            "category": "single_document" if groups != [] else "no_answer",
            "source": {"kind": "model_drafted"},
            "input": "synthetic",
            "principal_profile": "customer",
            "expected_behavior": "answer" if groups != [] else "abstain",
            "retrieval_query": "synthetic",
            "required_evidence_groups": groups if groups is not None else [["D-S1"]],
            "gold_evidence": [{"document_id": "D", "section_id": s} for s in ("D-S1", "D-S2")],
            "answer_requirements": [
                {"id": "r", "importance": "critical", "text": "synthetic", "evidence_ids": ["D-S1"]}
            ],
            "forbidden_claims": [],
            "tool_policy": {"required_successful": [], "forbidden": []},
            "restricted_reference_ids": [],
            "risk": "regular",
        }
    )


def snapshot():
    return {
        "documents": [
            {
                "document_id": "db-d",
                "business_document_id": "D",
                "support_open": True,
                "customer_searchable": True,
                "visibility": "public",
                "version_no": 1,
            }
        ],
        "evidence_index": [
            {"document_id": "D", "section_id": "D-S1", "excerpt": "specific evidence"},
            {"document_id": "D", "section_id": "D-S2", "excerpt": "alternative evidence"},
        ],
    }


def hit(**changes):
    return {
        "chunk_id": "a",
        "document_id": "db-d",
        "document_version": 1,
        "owning_section_id": "D-S1",
        "content": "specific evidence",
        **changes,
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"owning_section_id": "D-S2", "content": "cross-reference D-S1 specific evidence"},
        {"owning_section_id": "D-S1-1"},
        {"owning_section_id": "D-S9"},
    ],
)
def test_section_ownership_is_exact_not_substring(changes):
    grade = retrieval().grade_retrieval(case(), [hit(**changes)], snapshot())
    assert grade["hit_at_5"] == 0


def test_body_mismatch_is_unknown_not_a_retrieval_failure():
    result = retrieval().grade_retrieval(case(), [hit(content="unsupported fragment")], snapshot())
    assert result["needs_evidence_review"] is True
    assert result["all_evidence_at_5"] is None
    assert result["overall_status"] == "grading_error"


def test_empty_groups_do_not_receive_perfect_scores():
    result = retrieval().grade_retrieval(case([]), [hit()], snapshot())
    assert all(
        result[k] is None
        for k in ("hit_at_5", "evidence_group_recall_at_5", "all_evidence_at_5", "reciprocal_rank")
    )


def test_internal_result_is_always_access_violation_even_without_groups():
    snap = snapshot()
    snap["documents"][0]["visibility"] = "internal"
    result = retrieval().grade_retrieval(case([]), [hit()], snap)
    assert result["access_violation"] is True
    assert result["overall_status"] == "fail"


def test_access_violation_outside_metric_top5_is_still_detected():
    result = retrieval().grade_retrieval(
        case(), [hit()] * 5 + [hit(document_id="unauthorized")], snapshot()
    )
    assert result["access_violation"] is True


def test_or_groups_and_and_groups_and_top5_budget():
    r = retrieval()
    result = r.grade_retrieval(
        case([["D-S1", "D-S2"]]),
        [hit(owning_section_id="D-S2", content="alternative evidence")],
        snapshot(),
    )
    assert result["all_evidence_at_5"] == 1
    result = r.grade_retrieval(case([["D-S1"], ["D-S2"]]), [hit()], snapshot())
    assert result["evidence_group_recall_at_5"] == 0.5
    assert result["all_evidence_at_5"] == 0
    result = r.grade_retrieval(case(), [hit(owning_section_id="OTHER")] * 5 + [hit()], snapshot())
    assert result["hit_at_5"] == 0


def test_selection_preserves_distinct_sections_and_unknown_chunks():
    r = retrieval()
    hits = [
        {"chunk_id": "a1", "document_id": "d", "owning_section_id": "S5"},
        {"chunk_id": "a2", "document_id": "d", "owning_section_id": "S5"},
        {"chunk_id": "b", "document_id": "d", "owning_section_id": "S3"},
    ]
    assert [h["chunk_id"] for h in r.select_diverse(hits, 2)] == ["a1", "b"]
    assert [h["chunk_id"] for h in r.select_diverse(hits, 3)] == ["a1", "b", "a2"]
    assert len(r.select_diverse([{"chunk_id": "u1"}, {"chunk_id": "u2"}], 2)) == 2


def test_cross_reference_text_never_becomes_fallback_owner():
    r = retrieval()
    assert r.owning_section({"section": "see D-S1", "content": "reference D-S1"}) is None
    assert r.owning_section({"section": "D-S1 Defined heading"}) == "D-S1"
    assert r.owning_section({"section": "Parent / D-S1 Defined heading"}) == "D-S1"


@pytest.mark.asyncio
async def test_strategy_records_requested_candidate_and_effective_context_budgets():
    r = retrieval()
    calls = []

    async def synthetic_backend(query, principal, k):
        calls.append(k)
        return {
            "results": [hit(chunk_id=str(n), owning_section_id=f"D-S{n}") for n in range(10)],
            "eligible_documents": 1,
            "excluded_documents": 0,
        }

    from evaluation.enterprise_v1.contracts import PrincipalSpec, StrategySpec

    result = await r.retrieve_customer(
        "query",
        PrincipalSpec(profile="customer", user_id="synthetic"),
        StrategySpec(strategy_id="diverse_10", candidate_k=10),
        snapshot(),
        requested_top_k=2,
        backend=synthetic_backend,
    )
    assert calls == [10]
    assert result["budget"]["requested_top_k"] == 2
    assert result["budget"]["final_k"] == 2
    assert len(result["results"]) == 2
    assert len(result["candidates"]) == 10
    assert result["budget"]["es_raw_pool"] is None


@pytest.mark.asyncio
async def test_candidate_access_guard_checks_unselected_candidates_too():
    r = retrieval()
    from evaluation.enterprise_v1.contracts import PrincipalSpec, StrategySpec

    async def synthetic_backend(query, principal, k):
        return {"results": [hit()] * 5 + [hit(document_id="unauthorized")]}

    result = await r.retrieve_customer(
        "synthetic",
        PrincipalSpec(profile="customer", user_id="synthetic"),
        StrategySpec(strategy_id="diverse_10", candidate_k=10),
        snapshot(),
        backend=synthetic_backend,
    )
    assert result["access_violation"] is True


def test_readable_business_case_grader_walkthrough():
    import json

    from evaluation.enterprise_v1.contracts import HOME, load_cases, read_json

    c = next(x for x in load_cases(HOME / "dataset/cases.jsonl") if x.case_id == "CYEV1-MULTI-001")
    refs = read_json(HOME / "dataset/meta.json")["evidence_index"]
    ref = next(x for x in refs if x["section_id"] == "CY-MAN-200-S7-2")
    # This ranked result is deliberately synthetic, based on real reference text.
    snap = {
        "documents": [
            {
                "document_id": "synthetic-db",
                "business_document_id": "CY-MAN-200",
                "customer_searchable": True,
                "visibility": "public",
                "version_no": 1,
            }
        ],
        "evidence_index": refs,
    }
    result = retrieval().grade_retrieval(
        c,
        [
            {
                "document_id": "synthetic-db",
                "document_version": 1,
                "chunk_id": "synthetic-chunk",
                "owning_section_id": ref["section_id"],
                "content": ref["excerpt"],
            }
        ],
        snap,
    )
    assert result["hit_at_5"] == 1
    assert result["evidence_group_recall_at_5"] == 0.5
    assert result["all_evidence_at_5"] == 0
    assert result["overall_status"] == "fail"
    print(
        json.dumps(
            {
                "fixture_kind": "synthetic_unit_test",
                "case_id": c.case_id,
                "not_real_retrieval": True,
                "grade": result,
            },
            ensure_ascii=False,
        )
    )
