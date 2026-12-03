from __future__ import annotations

from pathlib import Path

import pytest


def test_candidate_configs_only_change_chunk_size_and_overlap() -> None:
    from evaluation.rag.chunking_comparison import CANDIDATE_CONFIGS

    baseline, candidate = CANDIDATE_CONFIGS

    assert baseline.name == "structured-v2-500-80"
    assert candidate.name == "structured-v2-300-50"
    assert baseline.chunk_size == 500
    assert baseline.overlap == 80
    assert candidate.chunk_size == 300
    assert candidate.overlap == 50
    assert baseline.embedding_model == candidate.embedding_model == "text-embedding-v4"
    assert baseline.embedding_dimension == candidate.embedding_dimension == 2048
    assert baseline.top_k == candidate.top_k == 5
    assert baseline.index_name != candidate.index_name
    assert "eval" in baseline.index_name
    assert "eval" in candidate.index_name


def test_prepare_candidate_corpus_uses_same_open_documents_for_both_configs() -> None:
    from evaluation.rag.chunking_comparison import (
        CANDIDATE_CONFIGS,
        prepare_candidate_corpus,
    )

    project_root = Path(__file__).parents[2]
    prepared = [
        prepare_candidate_corpus(config=config, project_root=project_root)
        for config in CANDIDATE_CONFIGS
    ]

    assert [document.filename for document in prepared[0]] == [
        "01_nx100_manual.md",
        "02_nx200_manual.md",
        "03_nx100_faults.md",
        "04_nx200_network.md",
        "05_safety_and_service.md",
        "06_nx100_firmware_notice.md",
    ]
    assert [document.filename for document in prepared[0]] == [
        document.filename for document in prepared[1]
    ]
    assert all(document.chunks for corpus in prepared for document in corpus)
    assert all(
        document.strategy_version == "structured-v2"
        for corpus in prepared
        for document in corpus
    )


@pytest.mark.asyncio
async def test_build_candidate_index_embeds_and_writes_every_prepared_chunk() -> None:
    from evaluation.rag.chunking_comparison import (
        CANDIDATE_CONFIGS,
        build_candidate_index,
        prepare_candidate_corpus,
    )

    class FakeEmbeddingClient:
        def __init__(self):
            self.texts: list[str] = []

        async def embed_texts(self, texts):
            self.texts.extend(texts)
            return [[0.1, 0.2] for _ in texts]

    class FakeStore:
        def __init__(self):
            self.index = "rag-demo-eval-test"
            self.ensured = False
            self.payloads = []

        async def ensure_index(self):
            self.ensured = True

        async def write_chunks(self, payloads):
            self.payloads.extend(payloads)

    project_root = Path(__file__).parents[2]
    config = CANDIDATE_CONFIGS[0]
    documents = prepare_candidate_corpus(config=config, project_root=project_root)
    embedding_client = FakeEmbeddingClient()
    store = FakeStore()

    build = await build_candidate_index(
        config=config,
        documents=documents,
        embedding_client=embedding_client,
        store=store,
    )

    expected_chunks = sum(len(document.chunks) for document in documents)
    assert store.ensured is True
    assert len(embedding_client.texts) == expected_chunks
    assert len(store.payloads) == expected_chunks
    assert build.chunk_count == expected_chunks
    assert build.document_count == 6
    assert build.index_name == store.index
    assert build.run_id.startswith("eval-structured-v2-500-80-")
    assert {source["run_id"] for _, source in store.payloads} == {build.run_id}


@pytest.mark.asyncio
async def test_candidate_search_is_scoped_to_the_candidate_build() -> None:
    from evaluation.rag.chunking_comparison import CANDIDATE_CONFIGS, CandidateBuild
    from evaluation.rag.target import search_candidate_index

    class FakeEmbeddingClient:
        async def embed_texts(self, texts):
            assert texts == ["NX100 E17"]
            return [[0.1, 0.2]]

    class FakeStore:
        def __init__(self):
            self.captured = None

        async def search(self, vector, **kwargs):
            self.captured = (vector, kwargs)
            return [
                {
                    "chunk_id": "chunk-1",
                    "doc_id": "doc-1",
                    "content": "MAN-NX100-S2",
                    "metadata": {"section_path": ["故障码", "E17"]},
                    "score": 0.9,
                }
            ]

    build = CandidateBuild(
        config=CANDIDATE_CONFIGS[0],
        index_name="rag-demo-eval-test",
        run_id="eval-run-1",
        document_ids=("doc-1",),
        document_titles={"doc-1": "01_nx100_manual.md"},
        document_count=1,
        chunk_count=1,
    )
    store = FakeStore()

    result = await search_candidate_index(
        build=build,
        query="NX100 E17",
        top_k=5,
        principal_spec=object(),
        embedding_client=FakeEmbeddingClient(),
        store=store,
    )

    vector, kwargs = store.captured
    assert vector == [0.1, 0.2]
    assert kwargs == {
        "run_ids": ["eval-run-1"],
        "document_ids": ["doc-1"],
        "limit": 5,
    }
    assert result["eligible_documents"] == 1
    assert result["excluded_documents"] == 0
    assert result["results"][0]["document_title"] == "01_nx100_manual.md"
    assert result["results"][0]["section"] == "故障码 / E17"


def test_comparison_reports_per_case_ranking_changes() -> None:
    from evaluation.rag.chunking_comparison import compare_candidate_summaries

    baseline = {
        "name": "structured-v2-500-80",
        "metrics": {"pass_rate": 1.0, "mrr": 0.5},
        "cases": [
            {"case_id": "DEV-001", "passed": True, "first_relevant_rank": 2},
            {"case_id": "DEV-002", "passed": False, "first_relevant_rank": None},
        ],
    }
    candidate = {
        "name": "structured-v2-300-50",
        "metrics": {"pass_rate": 1.0, "mrr": 0.75},
        "cases": [
            {"case_id": "DEV-001", "passed": True, "first_relevant_rank": 1},
            {"case_id": "DEV-002", "passed": True, "first_relevant_rank": 2},
        ],
    }

    comparison = compare_candidate_summaries(baseline, candidate)

    assert comparison["pass_rate_delta"] == 0.0
    assert comparison["mrr_delta"] == 0.25
    assert comparison["improved_cases"] == ["DEV-001", "DEV-002"]
    assert comparison["regressed_cases"] == []
    assert comparison["pass_transitions"] == {
        "failed_to_passed": ["DEV-002"],
        "passed_to_failed": [],
    }


def test_comparison_warns_when_both_configs_produce_identical_chunks() -> None:
    from evaluation.rag.chunking_comparison import compare_candidate_summaries

    common = {
        "metrics": {"pass_rate": 1.0, "mrr": 1.0},
        "chunk_corpus_fingerprint": "same-fingerprint",
        "cases": [
            {"case_id": "DEV-001", "passed": True, "first_relevant_rank": 1}
        ],
    }

    comparison = compare_candidate_summaries(
        {"name": "structured-v2-500-80", **common},
        {"name": "structured-v2-300-50", **common},
    )

    assert comparison["effective_chunk_change"] is False
    assert comparison["warning"] == (
        "两组参数生成了完全相同的 Chunk，本次实验没有实际改变检索语料。"
    )


@pytest.mark.asyncio
async def test_evaluate_candidate_summarizes_all_case_grades() -> None:
    from evaluation.rag.chunking_comparison import (
        CANDIDATE_CONFIGS,
        CandidateBuild,
        evaluate_candidate,
    )
    from evaluation.rag.dataset import RAG_RETRIEVAL_CASES

    async def fake_search(*, query, top_k, principal_spec):
        del top_k, principal_spec
        evidence = (
            "MAN-NX100-S2"
            if query == RAG_RETRIEVAL_CASES[0].retrieval_query
            else "无关内容"
        )
        return {
            "results": [
                {
                    "chunk_id": "chunk-1",
                    "document_title": "manual.md",
                    "section": "section",
                    "content": evidence,
                    "score": 0.8,
                }
            ],
            "eligible_documents": 6,
            "excluded_documents": 0,
        }

    build = CandidateBuild(
        config=CANDIDATE_CONFIGS[0],
        index_name="rag-demo-eval-test",
        run_id="eval-run-1",
        document_ids=("doc-1",),
        document_titles={"doc-1": "manual.md"},
        document_count=6,
        chunk_count=10,
    )

    summary = await evaluate_candidate(
        build=build,
        cases=RAG_RETRIEVAL_CASES[:2],
        search_func=fake_search,
    )

    assert summary["name"] == "structured-v2-500-80"
    assert summary["document_count"] == 6
    assert summary["chunk_count"] == 10
    assert summary["metrics"]["case_count"] == 2
    assert summary["metrics"]["passed"] == 1
    assert summary["metrics"]["pass_rate"] == 0.5
    assert summary["metrics"]["hit_at_5"] == 0.5
    assert summary["metrics"]["mrr"] == 0.5
    assert summary["cases"][0]["passed"] is True
    assert summary["cases"][1]["passed"] is False


@pytest.mark.asyncio
async def test_evaluate_candidate_builds_returns_two_summaries_and_comparison() -> None:
    from evaluation.rag.chunking_comparison import (
        CANDIDATE_CONFIGS,
        CandidateBuild,
        evaluate_candidate_builds,
    )

    builds = [
        CandidateBuild(
            config=config,
            index_name=config.index_name,
            run_id=f"run-{index}",
            document_ids=("doc-1",),
            document_titles={"doc-1": "manual.md"},
            document_count=1,
            chunk_count=10 + index,
        )
        for index, config in enumerate(CANDIDATE_CONFIGS)
    ]
    summaries = {
        builds[0].run_id: {
            "name": builds[0].config.name,
            "metrics": {"pass_rate": 0.5, "mrr": 0.5},
            "cases": [
                {"case_id": "DEV-001", "passed": True, "first_relevant_rank": 2}
            ],
        },
        builds[1].run_id: {
            "name": builds[1].config.name,
            "metrics": {"pass_rate": 1.0, "mrr": 1.0},
            "cases": [
                {"case_id": "DEV-001", "passed": True, "first_relevant_rank": 1}
            ],
        },
    }
    captured = []

    async def fake_evaluate(*, build, cases):
        captured.append((build.run_id, cases))
        return summaries[build.run_id]

    report = await evaluate_candidate_builds(
        builds=builds,
        cases=("fixed-case",),
        evaluate_func=fake_evaluate,
    )

    assert captured == [("run-0", ("fixed-case",)), ("run-1", ("fixed-case",))]
    assert report["candidates"] == [summaries["run-0"], summaries["run-1"]]
    assert report["comparison"]["pass_rate_delta"] == 0.5
    assert report["comparison"]["mrr_delta"] == 0.5
    assert report["comparison"]["improved_cases"] == ["DEV-001"]


def test_write_comparison_report_persists_json(tmp_path) -> None:
    from evaluation.rag.chunking_comparison import write_comparison_report

    output = tmp_path / "nested" / "comparison.json"
    report = {"comparison": {"mrr_delta": 0.25}}

    written = write_comparison_report(report, output)

    assert written == output
    assert output.read_text(encoding="utf-8").endswith("\n")
    assert '"mrr_delta": 0.25' in output.read_text(encoding="utf-8")
