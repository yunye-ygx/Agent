"""Idempotent HTTP client that drives the real Chengyin ingestion pipeline.

The client only talks to the project's FastAPI surface: it authenticates with a
cookie session plus CSRF header, uploads multipart files, starts parsing, polls
publication and opens public documents. It never writes to MySQL, MinIO or
Elasticsearch directly and never removes anything.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import mimetypes
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Self

import httpx

from tools.chengyin_corpus.contracts import CorpusSpec, load_corpus_spec
from tools.chengyin_corpus.manifest import validate_manifest

ROOT = Path(__file__).resolve().parents[2]
CORPUS_DIR = ROOT / "docs" / "knowledge" / "chengyin-enterprise-v2"
SPEC_PATH = CORPUS_DIR / "corpus-spec.json"
MANIFEST_PATH = CORPUS_DIR / "manifest.json"
RESULTS_DIR = ROOT / "evaluation" / "results"
CST = timezone(timedelta(hours=8))

SESSION_COOKIE = "business_session"
CSRF_COOKIE = "business_csrf"
CSRF_HEADER = "X-CSRF-Token"
DEFAULT_BASE_URL = "http://127.0.0.1:8001"

PUBLISHED_STATUS = "success"
TERMINAL_FAILURE_STATUSES = frozenset({"failed", "canceled", "cancelled"})


class UploadError(RuntimeError):
    """Raised for any contract violation during ingestion."""


@dataclass(frozen=True)
class UploadConfig:
    base_url: str = DEFAULT_BASE_URL
    username: str = ""
    password: str = ""
    request_timeout: float = 60.0
    poll_interval: float = 2.0
    ingestion_timeout: float = 1800.0

    @property
    def origin(self) -> str:
        return self.base_url.rstrip("/")

    @classmethod
    def from_env(cls, base_url: str | None = None) -> UploadConfig:
        return cls(
            base_url=base_url or os.environ.get("CHENGYIN_API_BASE_URL", DEFAULT_BASE_URL),
            username=os.environ.get("CHENGYIN_ADMIN_USERNAME", ""),
            password=os.environ.get("CHENGYIN_ADMIN_PASSWORD", ""),
        )

    def redacted(self) -> dict:
        return {
            "base_url": self.origin,
            "username_configured": bool(self.username),
            "password_configured": bool(self.password),
            "request_timeout": self.request_timeout,
            "poll_interval": self.poll_interval,
            "ingestion_timeout": self.ingestion_timeout,
        }


@dataclass
class DocumentResult:
    document_id: str
    filename: str
    version: str
    visibility: str
    upload_status: int
    reused: bool
    parsed: bool
    generation_id: str | None
    publish_status: str | None
    published_at: str | None
    chunk_count: int | None
    support_open: bool

    def to_dict(self) -> dict:
        return {
            "document_id": self.document_id,
            "filename": self.filename,
            "version": self.version,
            "visibility": self.visibility,
            "upload_status": self.upload_status,
            "reused": self.reused,
            "parsed": self.parsed,
            "generation_id": self.generation_id,
            "publish_status": self.publish_status,
            "published_at": self.published_at,
            "chunk_count": self.chunk_count,
            "support_open": self.support_open,
        }


@dataclass
class ApplyResult:
    knowledge_base_id: str
    knowledge_base_name: str
    knowledge_base_created: bool
    corpus_id: str
    started_at: str
    finished_at: str
    api_base_url: str
    documents: list[DocumentResult] = field(default_factory=list)

    @property
    def public_count(self) -> int:
        return sum(1 for item in self.documents if item.visibility == "public")

    @property
    def internal_count(self) -> int:
        return sum(1 for item in self.documents if item.visibility == "internal")

    @property
    def published_count(self) -> int:
        return sum(
            1
            for item in self.documents
            if item.publish_status == PUBLISHED_STATUS and item.published_at
        )

    def to_dict(self) -> dict:
        return {
            "corpus_id": self.corpus_id,
            "knowledge_base_id": self.knowledge_base_id,
            "knowledge_base_name": self.knowledge_base_name,
            "knowledge_base_created": self.knowledge_base_created,
            "api_base_url": self.api_base_url,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "document_count": len(self.documents),
            "public_count": self.public_count,
            "internal_count": self.internal_count,
            "published_count": self.published_count,
            "documents": [item.to_dict() for item in self.documents],
        }


def _now() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def _generation_of(payload: dict) -> dict:
    return payload.get("latest_run") or payload.get("current_generation") or {}


def _is_published(payload: dict) -> bool:
    generation = _generation_of(payload)
    return (
        str(generation.get("status") or "").lower() == PUBLISHED_STATUS
        and bool(generation.get("published_at"))
    )


class CorpusUploadClient:
    """Cookie-session HTTP client with CSRF mirroring and bounded polling."""

    def __init__(
        self,
        config: UploadConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep=None,
        clock=None,
    ) -> None:
        self.config = config
        self._sleep = sleep or asyncio.sleep
        self._clock = clock or time.monotonic
        self._client = httpx.AsyncClient(
            base_url=config.origin,
            timeout=config.request_timeout,
            transport=transport,
            follow_redirects=False,
        )
        self._csrf = ""

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

    async def close(self) -> None:
        await self._client.aclose()

    @property
    def csrf_token(self) -> str:
        return self._csrf

    @property
    def has_session(self) -> bool:
        return bool(self._client.cookies.get(SESSION_COOKIE))

    # -- request plumbing ------------------------------------------------
    def _origin_headers(self) -> dict[str, str]:
        return {"Origin": self.config.origin}

    def _write_headers(self) -> dict[str, str]:
        if not self._csrf:
            raise UploadError("写请求前必须先登录并取得 CSRF 令牌")
        return {**self._origin_headers(), CSRF_HEADER: self._csrf}

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            response = await self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise UploadError(f"{method} {path} 请求失败：{exc.__class__.__name__}") from None
        if response.status_code >= 400:
            raise UploadError(
                f"{method} {path} 返回 {response.status_code}：{_safe_detail(response)}"
            )
        return response

    async def health_ready(self) -> dict:
        try:
            response = await self._client.get("/health/ready")
        except httpx.HTTPError as exc:
            raise UploadError(f"GET /health/ready 请求失败：{exc.__class__.__name__}") from None
        try:
            payload = response.json()
        except ValueError as exc:
            raise UploadError("GET /health/ready 返回非 JSON") from exc
        return {"status_code": response.status_code, **payload}

    # -- authentication --------------------------------------------------
    async def login(self) -> dict:
        if not self.config.username or not self.config.password:
            raise UploadError("缺少管理员用户名或密码环境变量")
        response = await self._request(
            "POST",
            "/api/v1/auth/login",
            json={"username": self.config.username, "password": self.config.password},
            headers=self._origin_headers(),
        )
        csrf = self._client.cookies.get(CSRF_COOKIE)
        if not csrf:
            raise UploadError("登录成功但未收到 CSRF Cookie")
        self._csrf = csrf
        try:
            return response.json()
        except ValueError:
            return {}

    # -- knowledge bases -------------------------------------------------
    async def list_knowledge_bases(self) -> list[dict]:
        response = await self._request("GET", "/api/v1/knowledge-bases")
        payload = response.json()
        if not isinstance(payload, list):
            raise UploadError("知识库列表响应不是数组")
        return payload

    async def create_knowledge_base(self, name: str, description: str) -> dict:
        response = await self._request(
            "POST",
            "/api/v1/knowledge-bases",
            json={"name": name, "description": description},
            headers=self._write_headers(),
        )
        return response.json()

    async def ensure_knowledge_base(self, spec: CorpusSpec) -> tuple[dict, bool]:
        existing = await self.list_knowledge_bases()
        matches = [item for item in existing if item.get("name") == spec.knowledge_base_name]
        if len(matches) > 1:
            raise UploadError(
                f"存在 {len(matches)} 个同名知识库，拒绝自动选择："
                f"{[item.get('id') for item in matches]}"
            )
        if len(matches) == 1:
            return matches[0], False
        created = await self.create_knowledge_base(
            spec.knowledge_base_name, spec.knowledge_base_description
        )
        return created, True

    # -- documents -------------------------------------------------------
    async def upload_document(
        self, knowledge_base_id: str, path: Path
    ) -> tuple[int, dict]:
        content = path.read_bytes()
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        response = await self._request(
            "POST",
            f"/api/v1/knowledge-bases/{knowledge_base_id}/documents",
            files={"file": (path.name, content, mime)},
            headers=self._write_headers(),
        )
        payload = response.json()
        if not payload.get("id"):
            raise UploadError(f"{path.name} 上传响应缺少文档 ID")
        return response.status_code, payload

    async def document_status(self, document_id: str) -> dict:
        response = await self._request("GET", f"/api/v1/documents/{document_id}/status")
        return response.json()

    async def list_documents(self, knowledge_base_id: str) -> list[dict]:
        response = await self._request(
            "GET", f"/api/v1/knowledge-bases/{knowledge_base_id}/documents"
        )
        payload = response.json()
        if not isinstance(payload, list):
            raise UploadError("文档列表响应不是数组")
        return payload

    async def download_document(self, document_id: str) -> bytes:
        response = await self._request("GET", f"/api/v1/documents/{document_id}/file")
        return response.content

    async def document_chunks(self, document_id: str) -> list[dict]:
        response = await self._request("GET", f"/api/v1/documents/{document_id}/chunks")
        payload = response.json()
        if not isinstance(payload, list):
            raise UploadError("Chunk 列表响应不是数组")
        return payload

    async def search(self, query: str, knowledge_base_id: str, top_k: int = 5) -> dict:
        response = await self._request(
            "GET",
            "/api/v1/search",
            params={"q": query, "knowledge_base_id": knowledge_base_id, "top_k": top_k},
        )
        return response.json()

    async def execute_tool(self, name: str, arguments: dict, call_id: str) -> dict:
        response = await self._request(
            "POST",
            "/api/v1/tool-lab/execute",
            json={"call_id": call_id, "name": name, "arguments": arguments},
            headers=self._write_headers(),
        )
        return response.json()

    async def request_parse(self, document_id: str) -> dict:
        response = await self._request(
            "POST", f"/api/v1/documents/{document_id}/parse", headers=self._write_headers()
        )
        return response.json()

    async def open_support(self, document_id: str) -> dict:
        response = await self._request(
            "PATCH",
            f"/api/v1/documents/{document_id}/support",
            json={"open": True},
            headers=self._write_headers(),
        )
        return response.json()

    async def wait_for_published(self, document_id: str) -> dict:
        deadline = self._clock() + self.config.ingestion_timeout
        while True:
            payload = await self.document_status(document_id)
            generation = _generation_of(payload)
            status = str(generation.get("status") or "").lower()
            if status in TERMINAL_FAILURE_STATUSES:
                raise UploadError(
                    f"文档 {document_id} 的 Generation 进入 {status}"
                    f"（failed_task={generation.get('failed_task_count')},"
                    f" canceled_task={generation.get('canceled_task_count')}）"
                )
            if _is_published(payload):
                return payload
            if self._clock() >= deadline:
                raise UploadError(
                    f"文档 {document_id} 等待发布超时（{self.config.ingestion_timeout}s），"
                    f"最后状态={status or 'unknown'}"
                )
            await self._sleep(self.config.poll_interval)


def _safe_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return "非 JSON 错误响应"
    if isinstance(payload, dict):
        detail = payload.get("detail", payload)
        if isinstance(detail, dict):
            return str(detail.get("code") or detail.get("message") or detail)
        return str(detail)
    return str(payload)


async def apply_corpus(
    client: CorpusUploadClient,
    spec: CorpusSpec,
    *,
    wait: bool = True,
    open_public: bool = True,
) -> ApplyResult:
    started_at = _now()
    knowledge_base, created = await client.ensure_knowledge_base(spec)
    knowledge_base_id = knowledge_base["id"]
    result = ApplyResult(
        knowledge_base_id=knowledge_base_id,
        knowledge_base_name=knowledge_base.get("name", spec.knowledge_base_name),
        knowledge_base_created=created,
        corpus_id=spec.corpus_id,
        started_at=started_at,
        finished_at="",
        api_base_url=client.config.origin,
    )

    for document in spec.documents:
        path = ROOT / document.final_path
        if not path.is_file():
            raise UploadError(f"最终文件不存在：{document.final_path}")
        status_code, uploaded = await client.upload_document(knowledge_base_id, path)
        document_id = uploaded["id"]
        reused = status_code == 200

        parsed = False
        status_payload = await client.document_status(document_id)
        if not _is_published(status_payload):
            await client.request_parse(document_id)
            parsed = True
            if wait:
                status_payload = await client.wait_for_published(document_id)

        generation = _generation_of(status_payload)
        support_open = bool(status_payload.get("support_open"))
        if open_public and document.visibility == "public" and wait:
            opened = await client.open_support(document_id)
            support_open = bool(opened.get("support_open", True))

        result.documents.append(
            DocumentResult(
                document_id=document_id,
                filename=path.name,
                version=document.version,
                visibility=document.visibility,
                upload_status=status_code,
                reused=reused,
                parsed=parsed,
                generation_id=generation.get("id"),
                publish_status=str(generation.get("status") or "").lower() or None,
                published_at=generation.get("published_at"),
                chunk_count=generation.get("chunk_count"),
                support_open=support_open,
            )
        )

    result.finished_at = _now()
    return result


async def dry_run(client: CorpusUploadClient, spec: CorpusSpec) -> dict:
    """Validate corpus + manifest and probe readiness; never authenticates or writes."""
    manifest_failures = validate_manifest(spec, MANIFEST_PATH)
    health = await client.health_ready()
    return {
        "corpus_valid": True,
        "manifest_valid": not manifest_failures,
        "manifest_failures": manifest_failures,
        "upload_candidates": len(spec.documents),
        "public_documents": len(spec.public_documents),
        "internal_documents": len(spec.internal_documents),
        "knowledge_base_name": spec.knowledge_base_name,
        "api_base_url": client.config.origin,
        "api_ready": health.get("status_code") == 200 and health.get("status") == "ready",
        "health": health,
        "writes_performed": False,
    }


def _write_report(result: ApplyResult) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(CST).strftime("%Y%m%d-%H%M%S")
    path = RESULTS_DIR / f"{stamp}-chengyin-v2-upload.json"
    payload = {
        "created_at": _now(),
        "source_kind": "real_api_upload",
        **result.to_dict(),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


async def _run_dry_run(base_url: str | None) -> int:
    spec = load_corpus_spec(SPEC_PATH)
    config = UploadConfig.from_env(base_url)
    async with CorpusUploadClient(config) as client:
        report = await dry_run(client, spec)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    ok = report["corpus_valid"] and report["manifest_valid"] and report["api_ready"]
    return 0 if ok else 1


async def _run_apply(base_url: str | None, *, wait: bool, open_public: bool) -> int:
    spec = load_corpus_spec(SPEC_PATH)
    config = UploadConfig.from_env(base_url)
    async with CorpusUploadClient(config) as client:
        await client.login()
        result = await apply_corpus(client, spec, wait=wait, open_public=open_public)
    path = _write_report(result)
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    print(f"report: {path.relative_to(ROOT)}")
    complete = (
        result.published_count == len(spec.documents)
        and sum(1 for item in result.documents if item.support_open) == len(spec.public_documents)
    )
    return 0 if complete else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chengyin corpus upload client")
    subparsers = parser.add_subparsers(dest="command", required=True)
    dry = subparsers.add_parser("dry-run", help="validate corpus and probe readiness")
    dry.add_argument("--base-url", default=None)
    apply_parser = subparsers.add_parser("apply", help="run the real ingestion")
    apply_parser.add_argument("--base-url", default=None)
    apply_parser.add_argument("--wait", action="store_true")
    apply_parser.add_argument("--open-public", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "dry-run":
        return asyncio.run(_run_dry_run(args.base_url))
    return asyncio.run(
        _run_apply(args.base_url, wait=args.wait, open_public=args.open_public)
    )


if __name__ == "__main__":
    sys.exit(main())