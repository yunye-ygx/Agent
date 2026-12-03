from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_first_rag_case_uses_normalized_query_and_stable_evidence_id() -> None:
    from evaluation.rag.dataset import RAG_RETRIEVAL_CASES

    case = RAG_RETRIEVAL_CASES[0]

    assert case.case_id == "DEV-001"
    assert case.question == "刚换了纸，现在显示 E17，怎么处理？"
    assert case.retrieval_query == "NX100 刚换纸后显示 E17，怎么处理？"
    assert case.required_evidence_groups == (("MAN-NX100-S2",),)
    assert case.top_k == 5


def test_rag_dataset_contains_all_cases_supported_by_open_knowledge() -> None:
    from evaluation.rag.dataset import RAG_RETRIEVAL_CASES

    assert [case.case_id for case in RAG_RETRIEVAL_CASES] == [
        "DEV-001",
        "DEV-002",
        "DEV-003",
        "DEV-004",
        "DEV-005",
        "DEV-006",
        "DEV-007",
        "DEV-008",
        "DEV-009",
        "DEV-011",
        "DEV-012",
    ]
    assert "DEV-010" not in {case.case_id for case in RAG_RETRIEVAL_CASES}


def test_every_ground_truth_evidence_id_exists_in_the_open_corpus() -> None:
    from evaluation.rag.dataset import RAG_RETRIEVAL_CASES

    project_root = Path(__file__).parents[2]
    manifest_path = (
        project_root / "docs" / "samples" / "after-sales-business-v1" / "knowledge-manifest.json"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    corpus_dir = project_root / "docs" / "samples" / "rag-eval-after-sales-v1" / "corpus"
    open_corpus = "\n".join(
        (corpus_dir / document["source"]).read_text(encoding="utf-8")
        for document in manifest["documents"]
    )

    missing = {
        evidence_id
        for case in RAG_RETRIEVAL_CASES
        for group in case.required_evidence_groups
        for evidence_id in group
        if evidence_id not in open_corpus
    }

    assert missing == set()


def test_retrieval_grader_scores_group_recall_hit_at_k_and_reciprocal_rank() -> None:
    from evaluation.rag.dataset import RAG_RETRIEVAL_CASES
    from evaluation.rag.graders import grade_retrieval

    results = [
        {"content": "无关内容", "document_title": "other.md"},
        {
            "content": "## MAN-NX100-S2：E17 上盖未闭合\n正确处理步骤",
            "document_title": "01_nx100_manual.md",
        },
    ]

    grade = grade_retrieval(case=RAG_RETRIEVAL_CASES[0], results=results)

    assert grade == {
        "passed": True,
        "hit_at_k": 1,
        "evidence_group_recall": 1.0,
        "reciprocal_rank": 0.5,
        "first_relevant_rank": 2,
        "matched_evidence_groups": [["MAN-NX100-S2"]],
        "missing_evidence_groups": [],
    }


def test_retrieval_grader_reports_missing_evidence_instead_of_using_similarity_score() -> None:
    from evaluation.rag.dataset import RAG_RETRIEVAL_CASES
    from evaluation.rag.graders import grade_retrieval

    results = [
        {
            "content": "NX200 的 E17 表示打印头过热",
            "document_title": "02_nx200_manual.md",
            "score": 0.99,
        }
    ]

    grade = grade_retrieval(case=RAG_RETRIEVAL_CASES[0], results=results)

    assert grade["passed"] is False
    assert grade["hit_at_k"] == 0
    assert grade["evidence_group_recall"] == 0.0
    assert grade["reciprocal_rank"] == 0.0
    assert grade["first_relevant_rank"] is None
    assert grade["missing_evidence_groups"] == [["MAN-NX100-S2"]]


@pytest.mark.asyncio
async def test_retrieval_target_calls_real_boundary_with_case_query_and_top_k() -> None:
    from evaluation.rag.dataset import RAG_RETRIEVAL_CASES
    from evaluation.rag.target import run_retrieval_case

    captured = {}

    async def fake_search(*, query, top_k, principal_spec):
        captured.update(
            query=query,
            top_k=top_k,
            principal_spec=principal_spec,
        )
        return {
            "results": [{"content": "MAN-NX100-S2"}],
            "eligible_documents": 6,
            "excluded_documents": 0,
        }

    case = RAG_RETRIEVAL_CASES[0]
    output = await run_retrieval_case(case=case, search_func=fake_search)

    assert captured["query"] == case.retrieval_query
    assert captured["top_k"] == 5
    assert captured["principal_spec"] == case.principal
    assert output["results"] == [{"content": "MAN-NX100-S2"}]
    assert output["eligible_documents"] == 6
    assert output["latency_ms"] >= 0


def test_rag_case_maps_to_langsmith_without_leaking_reference_evidence() -> None:
    from evaluation.rag.dataset import RAG_RETRIEVAL_CASES
    from evaluation.rag.langsmith_eval import case_to_langsmith_example

    example = case_to_langsmith_example(RAG_RETRIEVAL_CASES[0])

    assert example["inputs"]["retrieval_query"] == "NX100 刚换纸后显示 E17，怎么处理？"
    assert "required_evidence_groups" not in example["inputs"]
    assert example["outputs"] == {
        "required_evidence_groups": [["MAN-NX100-S2"]]
    }
    assert example["metadata"] == {
        "case_id": "DEV-001",
        "category": "model_specific_code",
        "priority": "regular",
        "schema_version": 1,
    }


@pytest.mark.asyncio
async def test_langsmith_rag_target_runs_only_from_example_inputs() -> None:
    from evaluation.rag.dataset import RAG_RETRIEVAL_CASES
    from evaluation.rag.langsmith_eval import (
        case_to_langsmith_example,
        make_rag_target,
    )

    captured = {}

    async def fake_search(*, query, top_k, principal_spec):
        captured.update(query=query, top_k=top_k, principal_spec=principal_spec)
        return {
            "results": [{"content": "MAN-NX100-S2"}],
            "eligible_documents": 6,
            "excluded_documents": 0,
        }

    inputs = case_to_langsmith_example(RAG_RETRIEVAL_CASES[0])["inputs"]
    output = await make_rag_target(search_func=fake_search)(inputs)

    assert captured["query"] == inputs["retrieval_query"]
    assert captured["top_k"] == inputs["top_k"]
    assert output["results"] == [{"content": "MAN-NX100-S2"}]
    assert output["latency_ms"] >= 0


@pytest.mark.asyncio
async def test_langsmith_rag_evaluator_returns_retrieval_feedback() -> None:
    from evaluation.rag.dataset import RAG_RETRIEVAL_CASES
    from evaluation.rag.langsmith_eval import (
        case_to_langsmith_example,
        rag_retrieval_evaluator,
    )

    example = case_to_langsmith_example(RAG_RETRIEVAL_CASES[0])
    feedback = await rag_retrieval_evaluator(
        inputs=example["inputs"],
        outputs={"results": [{"content": "## MAN-NX100-S2：E17"}]},
        reference_outputs=example["outputs"],
    )

    assert feedback == [
        {
            "key": "retrieval_pass",
            "score": 1,
            "comment": "已覆盖 1/1 个必要证据组；首个正确证据排名 1。",
        },
        {"key": "hit_at_5", "score": 1, "comment": "首个正确证据排名 1。"},
        {"key": "evidence_group_recall", "score": 1.0, "comment": "已覆盖 1/1 个证据组。"},
        {"key": "reciprocal_rank", "score": 1.0, "comment": "首个正确证据排名 1。"},
    ]


@pytest.mark.asyncio
async def test_rag_experiment_uses_dataset_and_trial_count() -> None:
    from evaluation.rag.langsmith_eval import run_rag_langsmith_experiment

    captured = {}
    sentinel = object()

    async def fake_aevaluate(target, **kwargs):
        captured["target"] = target
        captured.update(kwargs)
        return sentinel

    result = await run_rag_langsmith_experiment(
        client=object(),
        dataset_name="printer-rag-retrieval-v1",
        experiment_prefix="rag-baseline-500-80",
        trials=2,
        retrieval_config={
            "chunker": {"version": "structured-v1", "size": 500, "overlap": 80},
            "embedding_model": "text-embedding-v4",
        },
        aevaluate_fn=fake_aevaluate,
    )

    assert result is sentinel
    assert captured["data"] == "printer-rag-retrieval-v1"
    assert captured["num_repetitions"] == 2
    assert captured["max_concurrency"] == 1
    assert captured["metadata"]["retrieval_config"]["chunker"]["size"] == 500
    assert captured["evaluators"] == [captured["evaluators"][0]]


@pytest.mark.asyncio
async def test_rag_experiment_can_run_against_an_isolated_candidate_search() -> None:
    from evaluation.rag.langsmith_eval import run_rag_langsmith_experiment

    captured = {}

    async def candidate_search(*, query, top_k, principal_spec):
        return {
            "query": query,
            "results": [{"content": "MAN-NX100-S2"}],
            "eligible_documents": 6,
            "excluded_documents": 0,
        }

    async def fake_aevaluate(target, **kwargs):
        captured["target"] = target
        captured.update(kwargs)
        return object()

    await run_rag_langsmith_experiment(
        client=object(),
        dataset_name="printer-rag-retrieval-v1",
        experiment_prefix="rag-structured-v2-300-50",
        trials=1,
        retrieval_config={
            "chunker": {"version": "structured-v2", "size": 300, "overlap": 50},
            "embedding_model": "text-embedding-v4",
        },
        search_func=candidate_search,
        aevaluate_fn=fake_aevaluate,
    )

    inputs = {
        "retrieval_query": "NX100 E17",
        "top_k": 5,
        "principal": {
            "user_id": "user-alice",
            "username": "alice",
            "display_name": "Alice",
            "role": "customer",
        },
    }
    output = await captured["target"](inputs)

    assert output["results"] == [{"content": "MAN-NX100-S2"}]
    assert captured["metadata"]["retrieval_config"]["chunker"] == {
        "version": "structured-v2",
        "size": 300,
        "overlap": 50,
    }


def test_sync_rag_dataset_creates_every_case_as_an_example() -> None:
    from evaluation.rag.dataset import RAG_RETRIEVAL_CASES
    from evaluation.rag.langsmith_eval import sync_rag_dataset

    class FakeClient:
        def __init__(self):
            self.created_examples = []

        def list_datasets(self, **kwargs):
            return iter([])

        def create_dataset(self, dataset_name, **kwargs):
            return SimpleNamespace(id="rag-dataset-1", name=dataset_name)

        def list_examples(self, **kwargs):
            return iter([])

        def create_examples(self, **kwargs):
            self.created_examples.extend(kwargs["examples"])

        def update_example(self, example_id, **kwargs):
            raise AssertionError("新数据集不应更新 Example")

    client = FakeClient()
    result = sync_rag_dataset(
        client=client,
        dataset_name="printer-rag-retrieval-v1",
        cases=RAG_RETRIEVAL_CASES,
    )

    assert result.created_examples == len(RAG_RETRIEVAL_CASES)
    assert result.updated_examples == 0
    assert client.created_examples[0]["inputs"]["case_id"] == "DEV-001"
