from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from app.retrieval.schemas import ExperimentRequest
from app.retrieval.service import ExperimentService


class MemorySnapshots:
    def __init__(self):
        self.values = {}

    async def put(self, owner, value):
        self.values[owner, value["report"]["experiment_id"]] = deepcopy(value)

    async def get(self, owner, identity):
        return deepcopy(self.values.get((owner, identity)))


def setup_service():
    search = AsyncMock()
    search.search.return_value = [
        {
            "chunk_id": "c",
            "kb_id": "kb",
            "doc_id": "d",
            "run_id": "r",
            "content": "printer error",
            "embedding": [1.0, 0.0],
            "initial_rank": 1,
            "initial_score": 3.0,
        }
    ]
    embed = AsyncMock(return_value=[[1.0, 0.0]])
    return ExperimentService(MemorySnapshots(), search, embed), search, embed


def scope():
    return {
        "kb_id": "kb",
        "doc_runs": {"d": "r"},
        "titles": {"d": "printer"},
        "embedding": {"model": "test", "dimension": 2},
        "warnings": [],
    }


@pytest.mark.asyncio
async def test_success_exposes_diagnostics_without_vectors():
    service, search, embed = setup_service()
    report = await service.run(
        "owner", ExperimentRequest(query="printer", knowledge_base_id="kb"), scope()
    )
    assert report["status"] == "SUCCESS" and report["mode"] == "vector"
    assert report["candidates"][0]["final_score"] == pytest.approx(1.0)
    assert "embedding" not in report["candidates"][0]
    assert report["result_count"] == 1
    embed.assert_awaited_once_with(["printer"])
    search.search.assert_awaited_once()


@pytest.mark.asyncio
async def test_shared_document_title_does_not_hide_the_relevant_section():
    service, search, _ = setup_service()
    document_title = "退换货DOA与运输损坏规则"
    active_scope = scope()
    active_scope["titles"]["d"] = document_title
    base = search.search.return_value[0]
    search.search.return_value = [
        {
            **base,
            "chunk_id": "s5",
            "content": "xyz",
            "initial_rank": 1,
            "metadata": {"section_path": [document_title, "CY-RET-001-S5 三类流程判定对照"]},
        },
        {
            **base,
            "chunk_id": "s3",
            "content": "xyz",
            "initial_rank": 2,
            "metadata": {"section_path": [document_title, "CY-RET-001-S3 运输损坏"]},
        },
    ]
    report = await service.run(
        "owner",
        ExperimentRequest(
            query="设备签收时外箱破损，应该走七日退货还是运输损坏流程？两者和 DOA 有什么区别？",
            knowledge_base_id="kb",
        ),
        active_scope,
    )

    assert report["status"] == "SUCCESS"
    damage, comparison = report["candidates"]
    assert [damage["chunk_id"], comparison["chunk_id"]] == ["s3", "s5"]
    assert damage["cosine_score"] == comparison["cosine_score"] == 1
    assert damage["content_score"] == comparison["content_score"] == 0
    assert damage["document_title"] == comparison["document_title"] == document_title
    assert damage["section_title"] == "CY-RET-001-S3 运输损坏"
    assert damage["document_title_score"] == pytest.approx(7 / 32)
    assert damage["section_title_score"] == pytest.approx(4 / 32)
    assert comparison["section_title_score"] == pytest.approx(2 / 32)
    assert damage["title_score"] == pytest.approx(0.14375)
    assert comparison["title_score"] == pytest.approx(0.09375)
    assert report["scoring_version"] == "field-coverage-doc-section-v2"
    assert report["title_profile"] == {
        "document_share": 0.2,
        "section_share": 0.8,
        "missing_field_policy": "use_available_title",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "section_path",
    [
        ["printer", "E17", "maintenance"],
        ["printer", "E17", "maintenance", " "],
        "printer / E17 / maintenance",
        "printer\nE17\nmaintenance",
    ],
)
async def test_section_coverage_uses_only_the_leaf_heading(section_path):
    service, search, _ = setup_service()
    search.search.return_value[0]["metadata"] = {"section_path": section_path}
    report = await service.run(
        "owner", ExperimentRequest(query="E17", knowledge_base_id="kb"), scope()
    )
    assert report["status"] == "SUCCESS"
    row = report["candidates"][0]
    assert row["section_title"] == "maintenance"
    assert row["document_title_score"] == row["section_title_score"] == 0
    assert row["title_score"] == row["token_score"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("section_path", [None, [], "", ["打印机"], ["打印机.md"]])
async def test_document_only_heading_is_not_fabricated_as_a_section(section_path):
    service, search, _ = setup_service()
    active_scope = scope()
    active_scope["titles"]["d"] = "打印机.md"
    search.search.return_value[0]["metadata"] = {"section_path": section_path}
    report = await service.run(
        "owner", ExperimentRequest(query="打印机", knowledge_base_id="kb"), active_scope
    )
    assert report["status"] == "SUCCESS"
    row = report["candidates"][0]
    assert row["section_title"] == ""
    assert row["section_title_score"] == 0
    assert row["title_score_source"] == "document"
    assert row["title_score"] == 1


@pytest.mark.asyncio
async def test_failure_retained_and_idempotent_fallback_reuses_exact_candidates():
    service, search, embed = setup_service()
    rerank = AsyncMock()
    rerank.score.side_effect = TimeoutError("secret")
    req = ExperimentRequest(query="printer", knowledge_base_id="kb")
    report = await service.run("owner", req, scope(), rerank=rerank)
    assert report["status"] == "FAILED" and report["error"]["stage"] == "rerank"
    assert report["fallback_available"] and report["candidates"][0]["final_score"] is None
    assert "secret" not in str(report)
    child = await service.fallback("owner", report["experiment_id"])
    again = await service.fallback("owner", report["experiment_id"])
    assert child == again and child["mode"] == "vector"
    assert child["parent_experiment_id"] == report["experiment_id"]
    assert child["candidates"][0]["chunk_id"] == "c"
    assert child["scoring_version"] == report["scoring_version"]
    assert child["title_profile"] == report["title_profile"]
    assert child["candidates"][0]["title_score_source"] == "document"
    assert (await service.store.get("owner", report["experiment_id"]))["report"][
        "status"
    ] == "FAILED"
    embed.assert_awaited_once()
    search.search.assert_awaited_once()


@pytest.mark.asyncio
async def test_partial_recall_and_bad_vector_never_offer_fallback():
    service, search, _ = setup_service()
    search.search.side_effect = ValueError("partial shards")
    report = await service.run(
        "owner", ExperimentRequest(query="q", knowledge_base_id="kb"), scope()
    )
    assert report["status"] == "FAILED" and not report["fallback_available"]
    assert report["error"]["stage"] == "recall"


@pytest.mark.asyncio
async def test_snapshot_failure_does_not_claim_recoverability():
    service, _, _ = setup_service()
    service.store.put = AsyncMock(side_effect=RuntimeError("private endpoint"))
    report = await service.run(
        "owner", ExperimentRequest(query="q", knowledge_base_id="kb"), scope()
    )
    assert report["status"] == "FAILED" and report["error"]["stage"] == "snapshot"
    assert not report["fallback_available"] and not report["persisted"]


@pytest.mark.asyncio
async def test_empty_recall_skips_reranker_and_is_successful_empty_result():
    service, search, _ = setup_service()
    search.search.return_value = []
    rerank = AsyncMock()
    report = await service.run(
        "owner", ExperimentRequest(query="q", knowledge_base_id="kb"), scope(), rerank
    )
    assert report["status"] == "SUCCESS" and report["result_count"] == 0
    rerank.score.assert_not_called()


@pytest.mark.asyncio
async def test_bad_candidate_vector_keeps_recalled_content_for_diagnosis():
    service, search, _ = setup_service()
    search.search.return_value[0]["embedding"] = [0.0, 0.0]
    report = await service.run(
        "owner", ExperimentRequest(query="q", knowledge_base_id="kb"), scope()
    )
    assert report["error"]["stage"] == "candidate_scoring"
    assert report["candidate_count"] == 1
    assert report["candidates"][0]["content"] == "printer error"
    assert report["candidates"][0]["final_score"] is None
    assert not report["fallback_available"]
