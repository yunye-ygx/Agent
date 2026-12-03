"""Tests for the Chengyin corpus HTTP upload client (MockTransport, no network)."""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path

import httpx
import pytest

from tools.chengyin_corpus.contracts import load_corpus_spec
from tools.chengyin_corpus.upload import (
    ApplyResult,
    CorpusUploadClient,
    UploadConfig,
    UploadError,
    apply_corpus,
    dry_run,
)

ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "docs" / "knowledge" / "chengyin-enterprise-v2" / "corpus-spec.json"
BASE_URL = "http://127.0.0.1:8001"
ADMIN_USER = "kbv2-admin"
ADMIN_PASS = "kbv2-secret-value-123"
CSRF_TOKEN = "csrf-token-for-tests"
SESSION_TOKEN = "session-token-for-tests"


class FakeApi:
    """Minimal in-memory stand-in for the real FastAPI surface."""

    def __init__(
        self,
        *,
        existing_kb=None,
        published_filenames=(),
        duplicate_hashes=False,
        failed_filenames=(),
        canceled_filenames=(),
        never_published=(),
    ):
        self.knowledge_bases: list[dict] = list(existing_kb or [])
        self.documents: dict[str, dict] = {}
        self.requests: list[httpx.Request] = []
        self.uploads: list[dict] = []
        self.parse_requests: list[str] = []
        self.support_requests: list[dict] = []
        self.failed_filenames = set(failed_filenames)
        self.canceled_filenames = set(canceled_filenames)
        self.never_published = set(never_published)
        self.published_filenames = set(published_filenames)
        self.duplicate_hashes = duplicate_hashes
        self.by_filename: dict[str, str] = {}
        self.csrf = CSRF_TOKEN
        self.login_calls = 0

    # -- helpers ---------------------------------------------------------
    def _document(self, document_id: str) -> dict:
        return self.documents[document_id]

    def _generation(self, filename: str) -> dict:
        if filename in self.failed_filenames:
            status, published = "failed", None
        elif filename in self.canceled_filenames:
            status, published = "canceled", None
        elif filename in self.never_published:
            status, published = "running", None
        else:
            status, published = "success", "2026-11-04T16:00:00+08:00"
        return {
            "id": f"gen-{filename[:12]}",
            "version_no": 1,
            "status": status,
            "expected_task_count": 1,
            "completed_task_count": 1,
            "failed_task_count": 1 if status == "failed" else 0,
            "canceled_task_count": 1 if status == "canceled" else 0,
            "created_at": "2026-11-04T15:59:00+08:00",
            "finished_at": published,
            "chunk_count": 3 if published else 0,
            "published_at": published,
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        method = request.method

        if method == "DELETE":
            return httpx.Response(405, json={"detail": "DELETE is not part of this client"})

        if path == "/health/ready":
            return httpx.Response(200, json={"status": "ready", "business": {"ready": True}})

        if path == "/api/v1/auth/login":
            self.login_calls += 1
            if request.headers.get("origin") != BASE_URL:
                return httpx.Response(403, json={"detail": "ORIGIN_REQUIRED"})
            payload = json.loads(request.content.decode())
            if payload.get("username") != ADMIN_USER or payload.get("password") != ADMIN_PASS:
                return httpx.Response(
                    401, json={"detail": {"code": "INVALID_CREDENTIALS", "message": "bad"}}
                )
            return httpx.Response(
                200,
                json={"id": "u1", "username": ADMIN_USER, "role": "admin", "permissions": []},
                headers=[
                    ("set-cookie", f"business_session={SESSION_TOKEN}; Path=/; HttpOnly"),
                    ("set-cookie", f"business_csrf={self.csrf}; Path=/"),
                ],
            )

        if method != "GET":
            if request.headers.get("origin") != BASE_URL:
                return httpx.Response(403, json={"detail": "ORIGIN_REQUIRED"})
            if request.headers.get("x-csrf-token") != self.csrf:
                return httpx.Response(403, json={"detail": "CSRF_INVALID"})

        if path == "/api/v1/knowledge-bases" and method == "GET":
            return httpx.Response(200, json=self.knowledge_bases)

        if path == "/api/v1/knowledge-bases" and method == "POST":
            payload = json.loads(request.content.decode())
            item = {
                "id": str(uuid.uuid4())[:36],
                "name": payload["name"],
                "description": payload.get("description"),
                "status": "active",
                "document_count": 0,
                "created_at": "2026-11-04T15:00:00+08:00",
                "updated_at": "2026-11-04T15:00:00+08:00",
            }
            self.knowledge_bases.append(item)
            return httpx.Response(201, json=item)

        if path.startswith("/api/v1/knowledge-bases/") and path.endswith("/documents"):
            kb_id = path.split("/")[4]
            body = request.content
            if b'name="file"' not in body:
                return httpx.Response(422, json={"detail": "multipart file required"})
            filename = _multipart_filename(body)
            self.uploads.append(
                {
                    "content_type": request.headers.get("content-type", ""),
                    "filename": filename,
                    "size": len(body),
                }
            )
            existing_id = self.by_filename.get(filename)
            if self.duplicate_hashes and existing_id:
                return httpx.Response(200, json=self._document_response(existing_id))
            document_id = existing_id or str(uuid.uuid4())[:36]
            self.by_filename[filename] = document_id
            self.documents[document_id] = {
                "id": document_id,
                "knowledge_base_id": kb_id,
                "filename": filename,
                "status": "active",
                "support_open": False,
                "current_generation": (
                    self._generation(filename) if filename in self.published_filenames else None
                ),
                "latest_run": (
                    self._generation(filename) if filename in self.published_filenames else None
                ),
            }
            return httpx.Response(201, json=self._document_response(document_id))

        if path.endswith("/parse") and method == "POST":
            document_id = path.split("/")[4]
            self.parse_requests.append(document_id)
            document = self.documents[document_id]
            generation = self._generation(document["filename"])
            document["latest_run"] = generation
            if generation["published_at"]:
                document["current_generation"] = generation
            return httpx.Response(200, json={"generation_id": generation["id"]})

        if path.endswith("/status") and method == "GET":
            document_id = path.split("/")[4]
            document = self.documents[document_id]
            if document.get("latest_run") and document["latest_run"]["status"] == "running":
                # Advance a running generation to its final state on the next poll.
                generation = self._generation(document["filename"])
                document["latest_run"] = generation
                if generation["published_at"]:
                    document["current_generation"] = generation
            return httpx.Response(200, json=self._document_response(document_id))

        if path.endswith("/support") and method == "PATCH":
            document_id = path.split("/")[4]
            payload = json.loads(request.content.decode())
            self.support_requests.append({"document_id": document_id, "payload": payload})
            self.documents[document_id]["support_open"] = payload["open"]
            return httpx.Response(
                200,
                json={
                    "document_id": document_id,
                    "support_open": payload["open"],
                    "searchable": payload["open"],
                },
            )

        return httpx.Response(404, json={"detail": f"unhandled {method} {path}"})

    def _document_response(self, document_id: str) -> dict:
        document = self.documents[document_id]
        return {
            "id": document_id,
            "knowledge_base_id": document["knowledge_base_id"],
            "filename": document["filename"],
            "file_size": 1024,
            "mime_type": "application/octet-stream",
            "status": "active",
            "support_open": document.get("support_open", False),
            "current_generation_id": (document.get("current_generation") or {}).get("id"),
            "building_generation_id": None,
            "active_run_id": (document.get("current_generation") or {}).get("id"),
            "current_run_id": (document.get("current_generation") or {}).get("id"),
            "created_at": "2026-11-04T15:00:00+08:00",
            "updated_at": "2026-11-04T15:00:00+08:00",
            "current_generation": document.get("current_generation"),
            "building_generation": None,
            "latest_run": document.get("latest_run"),
        }


def _multipart_filename(body: bytes) -> str:
    marker = b'name="file"; filename="'
    start = body.index(marker) + len(marker)
    end = body.index(b'"', start)
    return body[start:end].decode("utf-8")


@pytest.fixture()
def spec():
    return load_corpus_spec(SPEC_PATH)


def _make_client(api: FakeApi, *, ingestion_timeout: float = 30.0) -> CorpusUploadClient:
    transport = httpx.MockTransport(api.handler)
    config = UploadConfig(
        base_url=BASE_URL,
        username=ADMIN_USER,
        password=ADMIN_PASS,
        request_timeout=5.0,
        poll_interval=0.0,
        ingestion_timeout=ingestion_timeout,
    )
    return CorpusUploadClient(config, transport=transport, sleep=_no_sleep)


async def _no_sleep(_seconds: float) -> None:
    await asyncio.sleep(0)


def test_login_posts_json_with_same_origin_header() -> None:
    api = FakeApi()
    client = _make_client(api)

    async def scenario() -> None:
        async with client:
            await client.login()
            login = next(r for r in api.requests if r.url.path == "/api/v1/auth/login")
            assert login.headers["content-type"].startswith("application/json")
            assert json.loads(login.content.decode())["username"] == ADMIN_USER
            assert login.headers["origin"] == BASE_URL

    asyncio.run(scenario())


def test_csrf_cookie_is_mirrored_into_header_on_writes() -> None:
    api = FakeApi()
    client = _make_client(api)

    async def scenario() -> None:
        async with client:
            await client.login()
            assert client.csrf_token == CSRF_TOKEN
            await client.create_knowledge_base(name="测试库", description="测试")
            write = next(
                r
                for r in api.requests
                if r.method == "POST" and r.url.path == "/api/v1/knowledge-bases"
            )
            assert write.headers["x-csrf-token"] == CSRF_TOKEN
            assert write.headers["origin"] == BASE_URL

    asyncio.run(scenario())


def test_existing_exact_name_knowledge_base_is_reused(spec) -> None:
    existing = {
        "id": "kb-existing",
        "name": spec.knowledge_base_name,
        "description": spec.knowledge_base_description,
        "status": "active",
        "document_count": 0,
        "created_at": "2026-11-01T00:00:00+08:00",
        "updated_at": "2026-11-01T00:00:00+08:00",
    }
    api = FakeApi(existing_kb=[existing])
    client = _make_client(api)

    async def scenario() -> None:
        async with client:
            await client.login()
            kb, created = await client.ensure_knowledge_base(spec)
            assert kb["id"] == "kb-existing"
            assert created is False
            assert not [
                r for r in api.requests if r.method == "POST" and r.url.path == "/api/v1/knowledge-bases"
            ]

    asyncio.run(scenario())


def test_missing_knowledge_base_is_created(spec) -> None:
    api = FakeApi()
    client = _make_client(api)

    async def scenario() -> None:
        async with client:
            await client.login()
            kb, created = await client.ensure_knowledge_base(spec)
            assert created is True
            assert kb["name"] == spec.knowledge_base_name
            assert any(
                r.method == "POST" and r.url.path == "/api/v1/knowledge-bases"
                for r in api.requests
            )

    asyncio.run(scenario())


def test_multiple_matching_knowledge_bases_fail(spec) -> None:
    duplicated = [
        {
            "id": f"kb-{index}",
            "name": spec.knowledge_base_name,
            "description": "dup",
            "status": "active",
            "document_count": 0,
            "created_at": "2026-11-01T00:00:00+08:00",
            "updated_at": "2026-11-01T00:00:00+08:00",
        }
        for index in range(2)
    ]
    api = FakeApi(existing_kb=duplicated)
    client = _make_client(api)

    async def scenario() -> None:
        async with client:
            await client.login()
            with pytest.raises(UploadError, match="同名知识库"):
                await client.ensure_knowledge_base(spec)

    asyncio.run(scenario())


def test_apply_uploads_all_fourteen_documents_as_multipart(spec) -> None:
    api = FakeApi()
    client = _make_client(api)

    async def scenario() -> ApplyResult:
        async with client:
            await client.login()
            return await apply_corpus(client, spec, wait=True, open_public=True)

    result = asyncio.run(scenario())
    assert len(api.uploads) == 14
    assert all("multipart/form-data" in item["content_type"] for item in api.uploads)
    assert len(result.documents) == 14
    assert all(item.document_id for item in result.documents)
    assert {item.document_id for item in result.documents} == set(api.documents)


def test_duplicate_hash_response_is_idempotent_reuse(spec) -> None:
    api = FakeApi(duplicate_hashes=True)
    first_client = _make_client(api)

    async def first_pass() -> None:
        async with first_client:
            await first_client.login()
            await apply_corpus(first_client, spec, wait=True, open_public=True)

    asyncio.run(first_pass())
    uploads_after_first = len(api.uploads)

    second_client = _make_client(api)

    async def second_pass() -> ApplyResult:
        async with second_client:
            await second_client.login()
            return await apply_corpus(second_client, spec, wait=True, open_public=True)

    result = asyncio.run(second_pass())
    assert len(api.uploads) == uploads_after_first + 14
    assert all(item.reused for item in result.documents)
    assert all(item.publish_status == "success" for item in result.documents)


def test_parse_is_requested_once_and_skipped_when_already_published(spec) -> None:
    already = {item.final_path.rsplit("/", 1)[-1] for item in spec.documents}
    api = FakeApi(published_filenames=already)
    client = _make_client(api)

    async def scenario() -> None:
        async with client:
            await client.login()
            await apply_corpus(client, spec, wait=True, open_public=True)

    asyncio.run(scenario())
    assert api.parse_requests == []


def test_parse_is_requested_for_unpublished_documents(spec) -> None:
    api = FakeApi()
    client = _make_client(api)

    async def scenario() -> None:
        async with client:
            await client.login()
            await apply_corpus(client, spec, wait=True, open_public=True)

    asyncio.run(scenario())
    assert len(api.parse_requests) == 14
    assert len(set(api.parse_requests)) == 14


def test_polling_stops_on_failed_generation(spec) -> None:
    api = FakeApi(failed_filenames={spec.documents[0].final_path.rsplit("/", 1)[-1]})
    client = _make_client(api)

    async def scenario() -> None:
        async with client:
            await client.login()
            with pytest.raises(UploadError, match="failed"):
                await apply_corpus(client, spec, wait=True, open_public=True)

    asyncio.run(scenario())


def test_polling_stops_on_canceled_generation(spec) -> None:
    api = FakeApi(canceled_filenames={spec.documents[1].final_path.rsplit("/", 1)[-1]})
    client = _make_client(api)

    async def scenario() -> None:
        async with client:
            await client.login()
            with pytest.raises(UploadError, match="canceled"):
                await apply_corpus(client, spec, wait=True, open_public=True)

    asyncio.run(scenario())


def test_polling_times_out_when_never_published(spec) -> None:
    api = FakeApi(never_published={spec.documents[2].final_path.rsplit("/", 1)[-1]})
    client = _make_client(api, ingestion_timeout=0.0)

    async def scenario() -> None:
        async with client:
            await client.login()
            with pytest.raises(UploadError, match="超时"):
                await apply_corpus(client, spec, wait=True, open_public=True)

    asyncio.run(scenario())


def test_only_public_documents_are_opened(spec) -> None:
    api = FakeApi()
    client = _make_client(api)

    async def scenario() -> ApplyResult:
        async with client:
            await client.login()
            return await apply_corpus(client, spec, wait=True, open_public=True)

    result = asyncio.run(scenario())
    opened_ids = {item["document_id"] for item in api.support_requests}
    expected_public = {
        api.by_filename[item.final_path.rsplit("/", 1)[-1]]
        for item in spec.documents
        if item.visibility == "public"
    }
    expected_internal = {
        api.by_filename[item.final_path.rsplit("/", 1)[-1]]
        for item in spec.documents
        if item.visibility == "internal"
    }
    assert opened_ids == expected_public
    assert not (opened_ids & expected_internal)
    assert all(item["payload"] == {"open": True} for item in api.support_requests)
    assert sum(1 for item in result.documents if item.support_open) == 10


def test_no_delete_requests_are_issued(spec) -> None:
    api = FakeApi(duplicate_hashes=True)
    client = _make_client(api)

    async def scenario() -> None:
        async with client:
            await client.login()
            await apply_corpus(client, spec, wait=True, open_public=True)

    asyncio.run(scenario())
    assert not [r for r in api.requests if r.method == "DELETE"]
    source = Path("tools/chengyin_corpus/upload.py").read_text(encoding="utf-8")
    assert ".delete(" not in source
    assert "DELETE" not in source


def test_secrets_are_absent_from_errors_and_reports(spec) -> None:
    api = FakeApi()
    client = CorpusUploadClient(
        UploadConfig(
            base_url=BASE_URL,
            username=ADMIN_USER,
            password="wrong-password-value",
            request_timeout=5.0,
            poll_interval=0.0,
            ingestion_timeout=30.0,
        ),
        transport=httpx.MockTransport(api.handler),
        sleep=_no_sleep,
    )

    async def scenario() -> None:
        async with client:
            with pytest.raises(UploadError) as error:
                await client.login()
            message = str(error.value)
            assert "wrong-password-value" not in message
            assert SESSION_TOKEN not in message
            assert CSRF_TOKEN not in message

    asyncio.run(scenario())

    good = FakeApi()
    good_client = _make_client(good)

    async def report_scenario() -> ApplyResult:
        async with good_client:
            await good_client.login()
            return await apply_corpus(good_client, spec, wait=True, open_public=True)

    result = asyncio.run(report_scenario())
    payload = json.dumps(result.to_dict(), ensure_ascii=False)
    assert ADMIN_PASS not in payload
    assert SESSION_TOKEN not in payload
    assert CSRF_TOKEN not in payload
    for key in ("password", "csrf", "cookie", "session"):
        assert key not in payload.lower()


def test_dry_run_checks_health_without_authenticating(spec) -> None:
    api = FakeApi()
    client = _make_client(api)

    async def scenario() -> dict:
        async with client:
            return await dry_run(client, spec)

    report = asyncio.run(scenario())
    assert report["api_ready"] is True
    assert report["upload_candidates"] == 14
    assert report["writes_performed"] is False
    assert report["corpus_valid"] is True
    assert api.login_calls == 0
    assert not [r for r in api.requests if r.method != "GET"]