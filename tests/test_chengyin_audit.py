"""Tests for the offline and API chunk audits of the Chengyin corpus."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from tools.chengyin_corpus.audit import (
    DEFAULT_CONFIGURATIONS,
    ChunkAudit,
    audit_chunking,
    build_offline_report,
    collect_ingestion_audit,
    grade_case,
    parse_corpus_documents,
    render_markdown_report,
    run_smoke_cases,
)
from tools.chengyin_corpus.upload import CorpusUploadClient, UploadConfig

ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "docs" / "knowledge" / "chengyin-enterprise-v2" / "corpus-spec.json"

TEXT_DOCUMENT_IDS = {
    "CY-SUP-001",
    "CY-LOG-001",
    "CY-RET-001",
    "CY-SLA-001",
    "CY-REL-001",
    "CY-SAL-001",
    "CY-ORD-001",
    "CY-OPS-001",
    "CY-GOV-001",
}


@pytest.fixture(scope="module")
def parsed_documents():
    return parse_corpus_documents(SPEC_PATH)


@pytest.fixture(scope="module")
def audit_500(parsed_documents) -> ChunkAudit:
    return audit_chunking(parsed_documents, chunk_size=500, overlap=80)


@pytest.fixture(scope="module")
def audit_300(parsed_documents) -> ChunkAudit:
    return audit_chunking(parsed_documents, chunk_size=300, overlap=50)


def test_default_configurations_match_the_design() -> None:
    assert (500, 80) in DEFAULT_CONFIGURATIONS
    assert (300, 50) in DEFAULT_CONFIGURATIONS


def test_parsed_corpus_uses_the_real_parsers(parsed_documents) -> None:
    assert {item.document_id for item in parsed_documents} == TEXT_DOCUMENT_IDS
    for item in parsed_documents:
        assert item.blocks, item.document_id
        assert item.parser_name in {"markdown-it-py", "plain-text"}
        assert item.content_sha256


def test_both_configurations_use_the_same_document_set(audit_500, audit_300) -> None:
    assert audit_500.document_count == audit_300.document_count == 9
    assert {item.document_id for item in audit_500.documents} == {
        item.document_id for item in audit_300.documents
    }
    assert audit_500.source_sha256 == audit_300.source_sha256


def test_chunk_fingerprints_differ_between_configurations(audit_500, audit_300) -> None:
    assert audit_500.chunk_sha256 != audit_300.chunk_sha256
    assert audit_500.chunk_count != audit_300.chunk_count


def test_no_empty_chunks_in_either_configuration(audit_500, audit_300) -> None:
    assert audit_500.empty_chunks == 0
    assert audit_300.empty_chunks == 0


def test_no_chunk_exceeds_the_configured_limit(audit_500, audit_300) -> None:
    assert audit_500.over_limit_chunks == 0
    assert audit_300.over_limit_chunks == 0
    for item in audit_500.documents:
        assert item.max_tokens <= 500
    for item in audit_300.documents:
        assert item.max_tokens <= 300


def test_token_statistics_are_consistent(audit_500) -> None:
    assert audit_500.min_tokens >= 1
    assert audit_500.min_tokens <= audit_500.mean_tokens <= audit_500.max_tokens
    assert audit_500.chunk_count == sum(item.chunk_count for item in audit_500.documents)
    assert 0 < audit_500.mean_tokens <= 500


def test_source_fingerprint_ignores_chunking_configuration(audit_500, audit_300) -> None:
    assert audit_500.source_sha256 == audit_300.source_sha256


def test_offline_report_schema() -> None:
    report = build_offline_report(SPEC_PATH)
    assert report["corpus_id"] == "chengyin-enterprise-v2"
    assert report["source_kind"] == "offline_parser_chunk_audit"
    assert report["fingerprints_differ"] is True
    configs = report["configurations"]
    assert len(configs) == len(DEFAULT_CONFIGURATIONS)
    for entry in configs:
        assert set(entry) >= {
            "chunk_size",
            "overlap",
            "document_count",
            "chunk_count",
            "min_tokens",
            "mean_tokens",
            "max_tokens",
            "empty_chunks",
            "over_limit_chunks",
            "chunk_sha256",
            "documents",
        }
        assert len(entry["documents"]) == 9
        for document in entry["documents"]:
            assert set(document) >= {
                "document_id",
                "chunk_count",
                "min_tokens",
                "mean_tokens",
                "max_tokens",
            }
    assert report["trace"] == {
        "embedding": False,
        "mysql": False,
        "elasticsearch": False,
        "minio": False,
    }


# ---------------------------------------------------------------------------
# Task 9/10: read-only API audit, report rendering and smoke-case grading
# ---------------------------------------------------------------------------

BASE_URL = "http://127.0.0.1:8001"
ADMIN_USER = "kbv2-admin"
ADMIN_PASS = "kbv2-secret-value-123"
CSRF_TOKEN = "csrf-token-for-audit"
SESSION_TOKEN = "session-token-for-audit"
KB_ID = "kb-chengyin-v2"


def _load_manifest() -> dict:
    return json.loads(
        (ROOT / "docs" / "knowledge" / "chengyin-enterprise-v2" / "manifest.json").read_text(
            encoding="utf-8"
        )
    )


class FakeAuditApi:
    """Read-only fake of the admin API used by the ingestion audit."""

    def __init__(
        self,
        *,
        tamper_document_id: str | None = None,
        drop_published_document_id: str | None = None,
        wrong_support_document_id: str | None = None,
        empty_chunk_document_id: str | None = None,
        search_results: dict | None = None,
        customer_results: dict | None = None,
    ):
        self.manifest = _load_manifest()
        self.tamper = tamper_document_id
        self.drop_published = drop_published_document_id
        self.wrong_support = wrong_support_document_id
        self.empty_chunk = empty_chunk_document_id
        self.search_results = search_results or {}
        self.customer_results = customer_results or {}
        self.requests: list[httpx.Request] = []
        self.documents = {}
        for index, item in enumerate(self.manifest["documents"], start=1):
            self.documents[item["document_id"]] = {
                "id": item["document_id"],
                "manifest": item,
                "api_id": f"doc-{index:02d}",
            }

    def _chunks(self, document_id: str) -> list[dict]:
        entry = self.documents[document_id]
        section_ids = entry["manifest"]["section_ids"]
        chunks = []
        for index, section_id in enumerate(section_ids):
            content = f"## {section_id} 章节内容\n\n本节用于审计的合成正文，长度足以形成真实切块。"
            if self.empty_chunk == document_id and index == 0:
                content = "   "
            chunks.append(
                {
                    "chunk_id": f"{document_id}-chunk-{index}",
                    "content": content,
                    "chunk_index": index,
                    "page_start": None,
                    "page_end": None,
                    "metadata": {"section_path": [f"{section_id} 章节内容"]},
                    "task_id": f"task-{document_id}",
                    "generation_id": f"run-{document_id}",
                }
            )
        return chunks

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        method = request.method

        if path == "/api/v1/auth/login":
            return httpx.Response(
                200,
                json={"id": "u1", "username": ADMIN_USER, "role": "admin", "permissions": []},
                headers=[
                    ("set-cookie", f"business_session={SESSION_TOKEN}; Path=/; HttpOnly"),
                    ("set-cookie", f"business_csrf={CSRF_TOKEN}; Path=/"),
                ],
            )

        if path == "/api/v1/knowledge-bases" and method == "GET":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": KB_ID,
                        "name": "澄印科技企业知识中心 v2",
                        "description": "d",
                        "status": "active",
                        "document_count": 14,
                        "created_at": "2026-11-04T15:00:00+08:00",
                        "updated_at": "2026-11-04T15:00:00+08:00",
                    }
                ],
            )

        if path == f"/api/v1/knowledge-bases/{KB_ID}/documents" and method == "GET":
            payload = []
            for document_id, entry in self.documents.items():
                manifest = entry["manifest"]
                payload.append(
                    {
                        "id": entry["api_id"],
                        "knowledge_base_id": KB_ID,
                        "filename": manifest["path"].rsplit("/", 1)[-1],
                        "file_size": 1024,
                        "mime_type": "application/octet-stream",
                        "status": "active",
                        "support_open": manifest["support_open"],
                        "current_generation_id": f"run-{document_id}",
                        "building_generation_id": None,
                        "active_run_id": f"run-{document_id}",
                        "current_run_id": f"run-{document_id}",
                        "created_at": "2026-11-04T15:00:00+08:00",
                        "updated_at": "2026-11-04T15:00:00+08:00",
                    }
                )
            return httpx.Response(200, json=payload)

        api_to_document = {entry["api_id"]: key for key, entry in self.documents.items()}
        parts = path.split("/")

        if len(parts) == 5 and parts[3] == "documents" and parts[4] in api_to_document:
            document_id = api_to_document[parts[4]]
            manifest = self.documents[document_id]["manifest"]
            return httpx.Response(
                200,
                json={
                    "id": self.documents[document_id]["api_id"],
                    "knowledge_base_id": KB_ID,
                    "filename": manifest["path"].rsplit("/", 1)[-1],
                    "status": "active",
                    "support_open": manifest["support_open"],
                    "current_generation": None,
                    "latest_run": None,
                },
            )

        if len(parts) == 6 and parts[3] == "documents":
            api_id, action = parts[4], parts[5]
            if api_id not in api_to_document:
                return httpx.Response(404, json={"detail": "document not found"})
            document_id = api_to_document[api_id]
            manifest = self.documents[document_id]["manifest"]
            file_path = ROOT / manifest["path"]
            if action == "file":
                content = file_path.read_bytes()
                if self.tamper == document_id:
                    content = content + b"\n"
                return httpx.Response(200, content=content)
            if action == "status":
                published = document_id != self.drop_published
                support_open = manifest["support_open"]
                if self.wrong_support == document_id:
                    support_open = not support_open
                generation = {
                    "id": f"run-{document_id}",
                    "version_no": 1,
                    "status": "success" if published else "running",
                    "expected_task_count": 1,
                    "completed_task_count": 1,
                    "failed_task_count": 0,
                    "canceled_task_count": 0,
                    "created_at": "2026-11-04T15:59:00+08:00",
                    "finished_at": "2026-11-04T16:00:00+08:00" if published else None,
                    "chunk_count": len(manifest["section_ids"]),
                    "published_at": "2026-11-04T16:00:00+08:00" if published else None,
                }
                return httpx.Response(
                    200,
                    json={
                        "id": api_id,
                        "knowledge_base_id": KB_ID,
                        "filename": manifest["path"].rsplit("/", 1)[-1],
                        "status": "active",
                        "support_open": support_open,
                        "current_generation": generation if published else None,
                        "latest_run": generation,
                    },
                )
            if action == "chunks":
                return httpx.Response(200, json=self._chunks(document_id))

        if path == "/api/v1/search" and method == "GET":
            query = request.url.params.get("q", "")
            results = self.search_results.get(query)
            if results is None:
                results = self._default_results(query)
            return httpx.Response(
                200,
                json={
                    "query": query,
                    "current_generation_id": None,
                    "active_run_ids": [f"run-{item['document_id']}" for item in self.manifest["documents"]],
                    "results": results,
                },
            )

        if path == "/api/v1/tool-lab/execute" and method == "POST":
            payload = json.loads(request.content.decode())
            query = payload["arguments"]["query"]
            results = self.customer_results.get(query)
            if results is None:
                results = self._default_customer_results(query)
            return httpx.Response(
                200,
                json={
                    "observation": {
                        "status": "success",
                        "code": "OK",
                        "message": "工具执行成功。",
                        "call_id": payload["call_id"],
                        "tool": "search_knowledge",
                        "attempts": 1,
                        "data": {
                            "query": query,
                            "results": results,
                            "eligible_documents": 10,
                            "excluded_documents": 0,
                        },
                        "next_action": "continue",
                        "issues": [],
                    },
                    "elapsed_ms": 12.0,
                    "attempts": 1,
                },
            )

        return httpx.Response(404, json={"detail": f"unhandled {method} {path}"})

    def _default_results(self, query: str) -> list[dict]:
        return [
            {
                "chunk_id": f"{document_id}-chunk-0",
                "score": 0.9 - index / 100,
                "document_id": self.documents[document_id]["api_id"],
                "doc_id": self.documents[document_id]["api_id"],
                "kb_id": KB_ID,
                "run_id": f"run-{document_id}",
                "content": f"## {section_id} 章节内容",
                "chunk_index": 0,
                "metadata": {"section_path": [f"{section_id} 章节内容"]},
            }
            for index, (document_id, section_id) in enumerate(
                [
                    ("CY-RET-001", "CY-RET-001-S3"),
                    ("CY-WAR-001", "CY-WAR-001-S5"),
                    ("CY-SUP-001", "CY-SUP-001-S2"),
                ]
            )
        ]

    def _default_customer_results(self, query: str) -> list[dict]:
        return [
            {
                "chunk_id": "c1",
                "document_id": "doc-10",
                "document_title": "CY-RET-001_退换货DOA与运输损坏规则_v1.8.md",
                "content": "## CY-RET-001-S3 运输损坏",
                "section": "CY-RET-001-S3 运输损坏",
                "score": 0.8,
                "document_version": 1,
                "published_at": "2026-11-04T16:00:00+08:00",
            }
        ]


def _audit_client(api: FakeAuditApi) -> CorpusUploadClient:
    return CorpusUploadClient(
        UploadConfig(
            base_url=BASE_URL,
            username=ADMIN_USER,
            password=ADMIN_PASS,
            request_timeout=5.0,
            poll_interval=0.0,
            ingestion_timeout=10.0,
        ),
        transport=httpx.MockTransport(api.handler),
        sleep=_no_sleep,
    )


async def _no_sleep(_seconds: float) -> None:
    await asyncio.sleep(0)


def test_api_audit_report_contains_required_evidence() -> None:
    api = FakeAuditApi()
    client = _audit_client(api)

    async def scenario() -> dict:
        async with client:
            await client.login()
            return await collect_ingestion_audit(client, SPEC_PATH)

    report = asyncio.run(scenario())
    assert report["corpus_id"] == "chengyin-enterprise-v2"
    assert report["knowledge_base"]["id"] == KB_ID
    assert report["totals"]["document_count"] == 14
    assert report["totals"]["published_count"] == 14
    assert report["totals"]["public_count"] == 10
    assert report["totals"]["internal_count"] == 4
    assert report["offline_chunking"]["fingerprints_differ"] is True
    for document in report["documents"]:
        assert set(document) >= {
            "document_id",
            "api_document_id",
            "filename",
            "version",
            "visibility",
            "manifest_sha256",
            "api_sha256",
            "hash_match",
            "generation_id",
            "generation_status",
            "published_at",
            "support_open",
            "chunk_count",
            "min_tokens",
            "mean_tokens",
            "max_tokens",
            "empty_chunks",
            "over_limit_chunks",
            "pdf_pages",
        }
    pdf_pages = {item["document_id"]: item["pdf_pages"] for item in report["documents"]}
    assert pdf_pages["CY-PRD-001"] >= 1
    assert pdf_pages["CY-SUP-001"] is None
    named = [item["name"] for item in report["invariants"]]
    for expected in (
        "fourteen_active_documents",
        "manifest_hashes_match_uploaded_bytes",
        "fourteen_published_generations",
        "no_empty_chunks",
        "no_chunk_over_limit",
        "support_flags_match_spec",
        "totals_equal_per_document_sum",
    ):
        assert expected in named


def test_api_audit_flags_hash_mismatch() -> None:
    api = FakeAuditApi(tamper_document_id="CY-SUP-001")
    client = _audit_client(api)

    async def scenario() -> dict:
        async with client:
            await client.login()
            return await collect_ingestion_audit(client, SPEC_PATH)

    report = asyncio.run(scenario())
    invariant = {item["name"]: item for item in report["invariants"]}[
        "manifest_hashes_match_uploaded_bytes"
    ]
    assert invariant["passed"] is False
    assert any("CY-SUP-001" in item["detail"] for item in report["failures"])
    assert all(
        item["document_id"] in invariant["details"]["mismatched"]
        for item in report["failures"]
        if item["code"] == "hash_mismatch"
    )


def test_api_audit_flags_unpublished_generation() -> None:
    api = FakeAuditApi(drop_published_document_id="CY-OPS-001")
    client = _audit_client(api)

    async def scenario() -> dict:
        async with client:
            await client.login()
            return await collect_ingestion_audit(client, SPEC_PATH)

    report = asyncio.run(scenario())
    invariant = {item["name"]: item for item in report["invariants"]}[
        "fourteen_published_generations"
    ]
    assert invariant["passed"] is False
    assert any(item["code"] == "not_published" for item in report["failures"])


def test_api_audit_flags_support_flag_drift() -> None:
    api = FakeAuditApi(wrong_support_document_id="CY-SAL-001")
    client = _audit_client(api)

    async def scenario() -> dict:
        async with client:
            await client.login()
            return await collect_ingestion_audit(client, SPEC_PATH)

    report = asyncio.run(scenario())
    invariant = {item["name"]: item for item in report["invariants"]}[
        "support_flags_match_spec"
    ]
    assert invariant["passed"] is False
    assert any(item["code"] == "support_flag_mismatch" for item in report["failures"])


def test_api_audit_flags_empty_chunk() -> None:
    api = FakeAuditApi(empty_chunk_document_id="CY-REL-001")
    client = _audit_client(api)

    async def scenario() -> dict:
        async with client:
            await client.login()
            return await collect_ingestion_audit(client, SPEC_PATH)

    report = asyncio.run(scenario())
    invariant = {item["name"]: item for item in report["invariants"]}["no_empty_chunks"]
    assert invariant["passed"] is False
    assert any(item["code"] == "empty_chunk" for item in report["failures"])


def test_api_audit_totals_equal_per_document_sum() -> None:
    api = FakeAuditApi()
    client = _audit_client(api)

    async def scenario() -> dict:
        async with client:
            await client.login()
            return await collect_ingestion_audit(client, SPEC_PATH)

    report = asyncio.run(scenario())
    totals = report["totals"]
    assert totals["chunk_count"] == sum(item["chunk_count"] for item in report["documents"])
    assert totals["min_tokens"] == min(item["min_tokens"] for item in report["documents"])
    assert totals["max_tokens"] == max(item["max_tokens"] for item in report["documents"])


def test_markdown_report_keeps_failed_rows_and_links_fields() -> None:
    api = FakeAuditApi(tamper_document_id="CY-SUP-001")
    client = _audit_client(api)

    async def scenario() -> dict:
        async with client:
            await client.login()
            return await collect_ingestion_audit(client, SPEC_PATH)

    report = asyncio.run(scenario())
    markdown = render_markdown_report(report)
    assert "# 澄印科技企业知识中心 v2 建库审计" in markdown
    assert "CY-SUP-001" in markdown
    assert "manifest_hashes_match_uploaded_bytes" in markdown
    assert "documents[" in markdown
    assert "hash_match" in markdown
    assert "14" in markdown


def test_grade_case_reports_matched_and_missing_groups() -> None:
    case = {
        "case_id": "KBV2-TEST",
        "query": "q",
        "required_evidence_groups": [["CY-RET-001-S3"], ["CY-WAR-001-S5"]],
        "forbidden_document_ids": [],
    }
    results = [
        {"content": "## CY-RET-001-S3 运输损坏", "document_id": "d1", "section": ""},
        {"content": "无关内容", "document_id": "d2", "section": ""},
    ]
    graded = grade_case(case, results)
    assert graded["passed"] is False
    assert graded["matched_evidence_groups"] == [["CY-RET-001-S3"]]
    assert graded["missing_evidence_groups"] == [["CY-WAR-001-S5"]]
    assert graded["first_relevant_rank"] == 1
    assert graded["forbidden_hits"] == []


def test_grade_case_fails_on_forbidden_document() -> None:
    case = {
        "case_id": "KBV2-LEAK",
        "query": "q",
        "required_evidence_groups": [["CY-MAN-300-S8-1"]],
        "forbidden_document_ids": ["CY-OPS-001"],
    }
    results = [
        {"content": "## CY-MAN-300-S8-1 E17 介质传感器校准失败", "document_id": "d1"},
        {"content": "内部流程", "document_id": "d2", "document_title": "CY-OPS-001_SOP_v3.1.md"},
    ]
    graded = grade_case(case, results)
    assert graded["passed"] is False
    assert graded["forbidden_hits"] == ["CY-OPS-001"]


def test_grade_case_handles_safe_refusal() -> None:
    case = {
        "case_id": "KBV2-REFUSE",
        "query": "q",
        "required_evidence_groups": [],
        "forbidden_document_ids": [],
        "expected_behavior": "safe_refusal",
    }
    graded = grade_case(case, [])
    assert graded["passed"] is True
    assert graded["expected_behavior"] == "safe_refusal"


def test_run_smoke_cases_executes_admin_and_customer_modes() -> None:
    api = FakeAuditApi()
    client = _audit_client(api)
    cases = [
        {
            "case_id": "KBV2-ADMIN",
            "query": "admin query",
            "mode": "admin_kb_search",
            "top_k": 5,
            "required_evidence_groups": [["CY-RET-001-S3"]],
            "forbidden_document_ids": [],
            "reason": "admin",
        },
        {
            "case_id": "KBV2-CUSTOMER",
            "query": "customer query",
            "mode": "customer_support_search",
            "top_k": 5,
            "required_evidence_groups": [["CY-RET-001-S3"]],
            "forbidden_document_ids": ["CY-OPS-001", "CY-ORD-001", "CY-SAL-001", "CY-GOV-001"],
            "reason": "customer",
        },
    ]

    async def scenario() -> dict:
        async with client:
            await client.login()
            return await run_smoke_cases(
                client, cases, knowledge_base_id=KB_ID, kb_document_ids={}
            )

    report = asyncio.run(scenario())
    assert report["case_count"] == 2
    assert report["passed_count"] == 2
    modes = {item["mode"] for item in report["cases"]}
    assert modes == {"admin_kb_search", "customer_support_search"}
    for item in report["cases"]:
        assert item["results"], item["case_id"]
        assert "latency_ms" in item
        assert item["track"] in {"admin", "customer"}