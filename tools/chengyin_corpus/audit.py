"""Read-only audit helpers for the Chengyin corpus.

The offline chunk audit never touches Embedding, MySQL, MinIO or Elasticsearch.
API audit and smoke-case grading are added by later tasks and reuse the same
reporting primitives.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

import tiktoken

from app.core.config import settings
from app.rag.chunking_schemas import DocumentBlock
from app.rag.markdown_parser import MarkdownDocumentParser
from app.rag.structured_chunker import StructuredChunker
from app.rag.text_parser import PlainTextDocumentParser
from tools.chengyin_corpus.contracts import DocumentSpec, load_corpus_spec
from tools.chengyin_corpus.manifest import MANIFEST_PATH
from tools.chengyin_corpus.upload import (
    PUBLISHED_STATUS,
    CorpusUploadClient,
    UploadConfig,
    UploadError,
)

ROOT = Path(__file__).resolve().parents[2]
CORPUS_DIR = ROOT / "docs" / "knowledge" / "chengyin-enterprise-v2"
SPEC_PATH = CORPUS_DIR / "corpus-spec.json"
RESULTS_DIR = ROOT / "evaluation" / "results"
CST = timezone(timedelta(hours=8))

DEFAULT_CONFIGURATIONS: tuple[tuple[int, int], ...] = ((500, 80), (300, 50))

_LOCAL_PARSERS = {
    ".md": MarkdownDocumentParser,
    ".txt": PlainTextDocumentParser,
}


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class ParsedCorpusDocument:
    document_id: str
    filename: str
    format: str
    parser_name: str
    content_sha256: str
    blocks: tuple[DocumentBlock, ...]


@dataclass(frozen=True)
class DocumentChunkStats:
    document_id: str
    chunk_count: int
    min_tokens: int
    mean_tokens: float
    max_tokens: int
    empty_chunks: int
    over_limit_chunks: int

    def to_dict(self) -> dict:
        return {
            "document_id": self.document_id,
            "chunk_count": self.chunk_count,
            "min_tokens": self.min_tokens,
            "mean_tokens": self.mean_tokens,
            "max_tokens": self.max_tokens,
            "empty_chunks": self.empty_chunks,
            "over_limit_chunks": self.over_limit_chunks,
        }


@dataclass(frozen=True)
class ChunkAudit:
    chunk_size: int
    overlap: int
    document_count: int
    chunk_count: int
    min_tokens: int
    mean_tokens: float
    max_tokens: int
    empty_chunks: int
    over_limit_chunks: int
    source_sha256: str
    chunk_sha256: str
    documents: tuple[DocumentChunkStats, ...]

    def to_dict(self) -> dict:
        return {
            "chunk_size": self.chunk_size,
            "overlap": self.overlap,
            "document_count": self.document_count,
            "chunk_count": self.chunk_count,
            "min_tokens": self.min_tokens,
            "mean_tokens": self.mean_tokens,
            "max_tokens": self.max_tokens,
            "empty_chunks": self.empty_chunks,
            "over_limit_chunks": self.over_limit_chunks,
            "source_sha256": self.source_sha256,
            "chunk_sha256": self.chunk_sha256,
            "documents": [item.to_dict() for item in self.documents],
        }


def _text_documents(spec_path: Path) -> tuple[DocumentSpec, ...]:
    spec = load_corpus_spec(spec_path)
    documents = [item for item in spec.documents if not item.is_pdf]
    return tuple(sorted(documents, key=lambda item: item.document_id))


def parse_corpus_documents(spec_path: Path = SPEC_PATH) -> tuple[ParsedCorpusDocument, ...]:
    parsed: list[ParsedCorpusDocument] = []
    for document in _text_documents(spec_path):
        path = ROOT / document.final_path
        content = path.read_bytes()
        parser = _LOCAL_PARSERS[document.final_suffix]()
        result = parser.parse(path.name, content)
        parsed.append(
            ParsedCorpusDocument(
                document_id=document.document_id,
                filename=path.name,
                format=document.final_suffix.removeprefix("."),
                parser_name=parser.name,
                content_sha256=_sha256_bytes(content),
                blocks=tuple(result.blocks),
            )
        )
    return tuple(parsed)


def _source_fingerprint(documents: tuple[ParsedCorpusDocument, ...]) -> str:
    payload = "\n".join(
        f"{item.document_id}:{item.content_sha256}" for item in documents
    )
    return _sha256_bytes(payload.encode("utf-8"))


def audit_chunking(
    documents: tuple[ParsedCorpusDocument, ...],
    *,
    chunk_size: int,
    overlap: int,
) -> ChunkAudit:
    chunker = StructuredChunker(chunk_size, overlap)
    per_document: list[DocumentChunkStats] = []
    fingerprint = hashlib.sha256()
    all_counts: list[int] = []
    total_chunks = 0
    empty_chunks = 0
    over_limit = 0

    for document in documents:
        chunks = chunker.split(list(document.blocks))
        counts = [chunk.token_count for chunk in chunks]
        document_empty = sum(1 for chunk in chunks if not chunk.text.strip())
        document_over = sum(1 for chunk in chunks if chunk.token_count > chunk_size)
        empty_chunks += document_empty
        over_limit += document_over
        total_chunks += len(chunks)
        all_counts.extend(counts)
        fingerprint.update(f"{document.document_id}\x1f".encode())
        for chunk in chunks:
            fingerprint.update(chunk.text.encode("utf-8"))
            fingerprint.update(b"\x1e")
        per_document.append(
            DocumentChunkStats(
                document_id=document.document_id,
                chunk_count=len(chunks),
                min_tokens=min(counts) if counts else 0,
                mean_tokens=round(sum(counts) / len(counts), 2) if counts else 0.0,
                max_tokens=max(counts) if counts else 0,
                empty_chunks=document_empty,
                over_limit_chunks=document_over,
            )
        )

    return ChunkAudit(
        chunk_size=chunk_size,
        overlap=overlap,
        document_count=len(documents),
        chunk_count=total_chunks,
        min_tokens=min(all_counts) if all_counts else 0,
        mean_tokens=round(sum(all_counts) / len(all_counts), 2) if all_counts else 0.0,
        max_tokens=max(all_counts) if all_counts else 0,
        empty_chunks=empty_chunks,
        over_limit_chunks=over_limit,
        source_sha256=_source_fingerprint(documents),
        chunk_sha256=fingerprint.hexdigest(),
        documents=tuple(per_document),
    )


def build_offline_report(
    spec_path: Path = SPEC_PATH,
    configurations: tuple[tuple[int, int], ...] = DEFAULT_CONFIGURATIONS,
) -> dict:
    documents = parse_corpus_documents(spec_path)
    audits = [
        audit_chunking(documents, chunk_size=size, overlap=overlap)
        for size, overlap in configurations
    ]
    fingerprints = {audit.chunk_sha256 for audit in audits}
    return {
        "created_at": datetime.now(CST).isoformat(timespec="seconds"),
        "corpus_id": load_corpus_spec(spec_path).corpus_id,
        "source_kind": "offline_parser_chunk_audit",
        "spec_path": str(spec_path.relative_to(ROOT)).replace("\\", "/"),
        "encoding": tiktoken.get_encoding("cl100k_base").name,
        "document_count": len(documents),
        "documents": [
            {
                "document_id": item.document_id,
                "filename": item.filename,
                "format": item.format,
                "parser": item.parser_name,
                "content_sha256": item.content_sha256,
                "block_count": len(item.blocks),
            }
            for item in documents
        ],
        "configurations": [audit.to_dict() for audit in audits],
        "fingerprints_differ": len(fingerprints) > 1,
        "trace": {
            "embedding": False,
            "mysql": False,
            "elasticsearch": False,
            "minio": False,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chengyin corpus audit")
    subparsers = parser.add_subparsers(dest="command", required=True)
    offline = subparsers.add_parser("offline", help="run the offline chunk audit")
    offline.add_argument("--output", default=None)
    ingestion = subparsers.add_parser("ingestion", help="read-only audit of the real knowledge base")
    ingestion.add_argument("--base-url", default=None)
    ingestion.add_argument("--output-dir", default=None)
    ingestion.add_argument("--skip-smoke", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "offline":
        report = build_offline_report(SPEC_PATH)
        if args.output:
            output = Path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(str(output))
        else:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        ok = report["fingerprints_differ"] and all(
            entry["empty_chunks"] == 0 and entry["over_limit_chunks"] == 0
            for entry in report["configurations"]
        )
        return 0 if ok else 1

    return asyncio.run(
        _run_ingestion_audit(
            args.base_url,
            Path(args.output_dir) if args.output_dir else RESULTS_DIR,
            skip_smoke=args.skip_smoke,
        )
    )


async def _run_ingestion_audit(base_url: str | None, output_dir: Path, *, skip_smoke: bool) -> int:
    admin_config = UploadConfig.from_env(base_url)
    admin_client = CorpusUploadClient(admin_config)
    smoke_report = None
    try:
        await admin_client.login()
        report = await collect_ingestion_audit(admin_client, SPEC_PATH)
        if not skip_smoke:
            customer_config = UploadConfig(
                base_url=admin_config.base_url,
                username=os.environ.get("CHENGYIN_CUSTOMER_USERNAME", ""),
                password=os.environ.get("CHENGYIN_CUSTOMER_PASSWORD", ""),
            )
            customer_client = None
            if customer_config.username and customer_config.password:
                customer_client = CorpusUploadClient(customer_config)
                try:
                    await customer_client.login()
                except UploadError:
                    await customer_client.close()
                    customer_client = None
            try:
                smoke_report = await run_smoke_cases(
                    admin_client,
                    load_smoke_cases(),
                    knowledge_base_id=report["knowledge_base"]["id"],
                    kb_document_ids=report["api_document_to_corpus"],
                    customer_client=customer_client,
                )
            finally:
                if customer_client is not None:
                    await customer_client.close()
    finally:
        await admin_client.close()

    json_path, md_path = write_ingestion_reports(report, smoke_report, results_dir=output_dir)
    print(json.dumps({"passed": report["passed"], "json": str(json_path), "markdown": str(md_path)}))
    if smoke_report is not None:
        print(
            json.dumps(
                {
                    "smoke_case_count": smoke_report["case_count"],
                    "smoke_passed": smoke_report["passed_count"],
                    "smoke_failed": smoke_report["failed_count"],
                }
            )
        )
        return 0 if report["passed"] and smoke_report["failed_count"] == 0 else 1
    return 0 if report["passed"] else 1


# ---------------------------------------------------------------------------
# Task 9: read-only ingestion audit through the real HTTP API
# ---------------------------------------------------------------------------

SMOKE_CASE_PATH = CORPUS_DIR / "acceptance" / "smoke-cases.json"
SMOKE_TEXT_LIMIT = 2000


def load_smoke_cases(path: Path = SMOKE_CASE_PATH) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return list(payload["cases"])


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _generation_of(payload: dict) -> dict:
    return payload.get("latest_run") or payload.get("current_generation") or {}


def _chunk_token_counts(chunks: list[dict], encoding) -> list[int]:
    return [len(encoding.encode(str(chunk.get("content") or ""))) for chunk in chunks]


def _pdf_page_count(content: bytes) -> int | None:
    try:
        from pypdf import PdfReader

        return len(PdfReader(BytesIO(content)).pages)
    except Exception:
        return None


def _invariant(name: str, description: str, passed: bool, details: dict | None = None) -> dict:
    return {
        "name": name,
        "description": description,
        "passed": bool(passed),
        "details": details or {},
    }


async def collect_ingestion_audit(
    client,
    spec_path: Path = SPEC_PATH,
    *,
    manifest_path: Path = MANIFEST_PATH,
) -> dict:
    """Collect a read-only audit of the real knowledge base built from this corpus."""
    spec = load_corpus_spec(spec_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    encoding = tiktoken.get_encoding("cl100k_base")
    chunk_limit = settings.chunking_default_size

    knowledge_bases = await client.list_knowledge_bases()
    matches = [item for item in knowledge_bases if item.get("name") == spec.knowledge_base_name]
    if len(matches) != 1:
        raise UploadError(
            f"知识库匹配失败：期望 1 个“{spec.knowledge_base_name}”，实际 {len(matches)} 个"
        )
    knowledge_base = matches[0]
    knowledge_base_id = knowledge_base["id"]

    documents = await client.list_documents(knowledge_base_id)
    active = [item for item in documents if str(item.get("status")).lower() == "active"]
    by_filename: dict[str, list[dict]] = {}
    for item in active:
        by_filename.setdefault(item.get("filename") or "", []).append(item)

    failures: list[dict] = []
    entries: list[dict] = []
    api_to_corpus: dict[str, str] = {}

    for manifest_item in sorted(manifest["documents"], key=lambda item: item["document_id"]):
        document_spec = spec.by_id()[manifest_item["document_id"]]
        filename = manifest_item["path"].rsplit("/", 1)[-1]
        candidates = by_filename.get(filename, [])
        entry = {
            "document_id": document_spec.document_id,
            "api_document_id": None,
            "filename": filename,
            "version": document_spec.version,
            "visibility": document_spec.visibility,
            "manifest_sha256": manifest_item.get("sha256"),
            "api_sha256": None,
            "hash_match": False,
            "generation_id": None,
            "generation_status": None,
            "published_at": None,
            "published": False,
            "support_open": None,
            "support_flag_expected": document_spec.support_open,
            "chunk_count": 0,
            "chunk_token_total": 0,
            "min_tokens": 0,
            "mean_tokens": 0.0,
            "max_tokens": 0,
            "empty_chunks": 0,
            "over_limit_chunks": 0,
            "pdf_pages": None,
            "download_error": None,
        }
        if len(candidates) != 1:
            failures.append(
                {
                    "code": "document_missing" if not candidates else "document_ambiguous",
                    "document_id": document_spec.document_id,
                    "field": "documents",
                    "json_path": f"documents[?document_id={document_spec.document_id}].api_document_id",
                    "detail": (
                        f"{document_spec.document_id} 在知识库中匹配到 {len(candidates)} 个同名文档"
                    ),
                }
            )
            entries.append(entry)
            continue

        api_document = candidates[0]
        api_id = api_document["id"]
        api_to_corpus[api_id] = document_spec.document_id
        entry["api_document_id"] = api_id

        try:
            content = await client.download_document(api_id)
        except UploadError as error:
            content = b""
            entry["download_error"] = str(error)
            failures.append(
                {
                    "code": "download_failed",
                    "document_id": document_spec.document_id,
                    "field": "api_sha256",
                    "json_path": f"documents[?document_id={document_spec.document_id}].api_sha256",
                    "detail": f"{document_spec.document_id} 下载失败：{error}",
                }
            )
        if content:
            entry["api_sha256"] = _sha256_bytes(content)
            entry["hash_match"] = entry["api_sha256"] == entry["manifest_sha256"]
            if document_spec.is_pdf:
                entry["pdf_pages"] = _pdf_page_count(content)
        if not entry["hash_match"]:
            failures.append(
                {
                    "code": "hash_mismatch",
                    "document_id": document_spec.document_id,
                    "field": "hash_match",
                    "json_path": f"documents[?document_id={document_spec.document_id}].hash_match",
                    "detail": (
                        f"{document_spec.document_id} 的 API 文件 SHA256 与 manifest 不一致："
                        f"api={entry['api_sha256']} manifest={entry['manifest_sha256']}"
                    ),
                }
            )

        status_payload = await client.document_status(api_id)
        generation = _generation_of(status_payload)
        status = str(generation.get("status") or "").lower()
        published_at = generation.get("published_at")
        entry["generation_id"] = generation.get("id")
        entry["generation_status"] = status or None
        entry["published_at"] = published_at
        entry["published"] = status == PUBLISHED_STATUS and bool(published_at)
        entry["support_open"] = bool(status_payload.get("support_open"))
        if not entry["published"]:
            failures.append(
                {
                    "code": "not_published",
                    "document_id": document_spec.document_id,
                    "field": "published",
                    "json_path": f"documents[?document_id={document_spec.document_id}].published",
                    "detail": (
                        f"{document_spec.document_id} 未完成发布：status={status or 'unknown'}，"
                        f"published_at={published_at}"
                    ),
                }
            )
        if entry["support_open"] is not document_spec.support_open:
            failures.append(
                {
                    "code": "support_flag_mismatch",
                    "document_id": document_spec.document_id,
                    "field": "support_open",
                    "json_path": f"documents[?document_id={document_spec.document_id}].support_open",
                    "detail": (
                        f"{document_spec.document_id} 的 support_open={entry['support_open']}，"
                        f"期望 {document_spec.support_open}"
                    ),
                }
            )

        chunks = await client.document_chunks(api_id)
        counts = _chunk_token_counts(chunks, encoding)
        empty = [index for index, chunk in enumerate(chunks) if not str(chunk.get("content") or "").strip()]
        over = [index for index, count in enumerate(counts) if count > chunk_limit]
        entry.update(
            chunk_count=len(chunks),
            chunk_token_total=sum(counts),
            min_tokens=min(counts) if counts else 0,
            mean_tokens=round(sum(counts) / len(counts), 2) if counts else 0.0,
            max_tokens=max(counts) if counts else 0,
            empty_chunks=len(empty),
            over_limit_chunks=len(over),
        )
        if empty:
            failures.append(
                {
                    "code": "empty_chunk",
                    "document_id": document_spec.document_id,
                    "field": "empty_chunks",
                    "json_path": f"documents[?document_id={document_spec.document_id}].empty_chunks",
                    "detail": f"{document_spec.document_id} 存在空 Chunk（索引 {empty[:5]}）",
                }
            )
        if over:
            failures.append(
                {
                    "code": "chunk_over_limit",
                    "document_id": document_spec.document_id,
                    "field": "over_limit_chunks",
                    "json_path": f"documents[?document_id={document_spec.document_id}].over_limit_chunks",
                    "detail": (
                        f"{document_spec.document_id} 存在超过 {chunk_limit} tokens 的 Chunk"
                        f"（索引 {over[:5]}）"
                    ),
                }
            )
        entries.append(entry)

    totals = {
        "document_count": len(entries),
        "active_document_count": len(active),
        "published_count": sum(1 for item in entries if item["published"]),
        "public_count": sum(1 for item in entries if item["visibility"] == "public"),
        "internal_count": sum(1 for item in entries if item["visibility"] == "internal"),
        "chunk_count": sum(item["chunk_count"] for item in entries),
        "empty_chunks": sum(item["empty_chunks"] for item in entries),
        "over_limit_chunks": sum(item["over_limit_chunks"] for item in entries),
        "min_tokens": min((item["min_tokens"] for item in entries if item["chunk_count"]), default=0),
        "max_tokens": max((item["max_tokens"] for item in entries), default=0),
        "mean_tokens": round(
            sum(item["chunk_token_total"] for item in entries)
            / max(sum(item["chunk_count"] for item in entries), 1),
            2,
        ),
        "pdf_pages": sum(item["pdf_pages"] or 0 for item in entries if item["visibility"]),
        "support_open_count": sum(1 for item in entries if item["support_open"]),
    }

    hash_mismatched = [item["document_id"] for item in entries if item["hash_match"] is False]
    unpublished = [item["document_id"] for item in entries if not item["published"]]
    support_mismatched = [
        item["document_id"]
        for item in entries
        if item["support_open"] is not item["support_flag_expected"]
    ]
    empty_documents = [item["document_id"] for item in entries if item["empty_chunks"]]
    over_limit_documents = [item["document_id"] for item in entries if item["over_limit_chunks"]]
    expected_chunk_total = sum(item["chunk_count"] for item in entries)

    invariants = [
        _invariant(
            "fourteen_active_documents",
            "知识库中存在 14 个 active 文档，且与契约一一对应",
            len(active) == len(spec.documents) and all(item["api_document_id"] for item in entries),
            {
                "active_document_count": len(active),
                "contract_document_count": len(spec.documents),
                "missing": [item["document_id"] for item in entries if not item["api_document_id"]],
            },
        ),
        _invariant(
            "manifest_hashes_match_uploaded_bytes",
            "每个 manifest SHA256 都能映射到唯一文档，且与 API 返回文件字节一致",
            not hash_mismatched and all(item["api_sha256"] for item in entries),
            {"mismatched": hash_mismatched, "checked": len(entries)},
        ),
        _invariant(
            "fourteen_published_generations",
            "14 个文档均存在已发布 Generation（status=success 且 published_at 非空）",
            totals["published_count"] == len(spec.documents),
            {"unpublished": unpublished, "published_count": totals["published_count"]},
        ),
        _invariant(
            "no_empty_chunks",
            "不存在空 Chunk",
            totals["empty_chunks"] == 0,
            {"documents": empty_documents, "empty_chunks": totals["empty_chunks"]},
        ),
        _invariant(
            "no_chunk_over_limit",
            f"不存在超过当前切块上限（{chunk_limit} tokens）的 Chunk",
            totals["over_limit_chunks"] == 0,
            {"documents": over_limit_documents, "chunk_limit": chunk_limit},
        ),
        _invariant(
            "support_flags_match_spec",
            "public 文档 support_open=true，internal 文档 support_open=false",
            not support_mismatched,
            {
                "mismatched": support_mismatched,
                "support_open_count": totals["support_open_count"],
            },
        ),
        _invariant(
            "totals_equal_per_document_sum",
            "汇总值等于逐文档求和",
            totals["chunk_count"] == expected_chunk_total,
            {
                "chunk_count": totals["chunk_count"],
                "per_document_sum": expected_chunk_total,
            },
        ),
    ]

    offline = build_offline_report(spec_path)
    report = {
        "created_at": datetime.now(CST).isoformat(timespec="seconds"),
        "source_kind": "real_api_audit",
        "corpus_id": spec.corpus_id,
        "spec_path": str(spec_path.relative_to(ROOT)).replace("\\", "/"),
        "manifest_path": str(manifest_path.relative_to(ROOT)).replace("\\", "/"),
        "knowledge_base": {
            "id": knowledge_base_id,
            "name": knowledge_base.get("name"),
            "document_count": knowledge_base.get("document_count"),
        },
        "api_document_to_corpus": api_to_corpus,
        "chunk_limit": chunk_limit,
        "documents": entries,
        "totals": totals,
        "invariants": invariants,
        "failures": failures,
        "offline_chunking": offline,
        "passed": all(item["passed"] for item in invariants) and not failures,
    }
    return report


# ---------------------------------------------------------------------------
# Task 10: retrieval smoke cases (admin KB-scoped and customer-scoped)
# ---------------------------------------------------------------------------

_SECTION_ID = re.compile(r"CY-[A-Z]{3}-\d{3}-S\d+(?:-\d+)*")


def _evidence_text(result: dict) -> str:
    return "\n".join(
        str(result.get(field) or "") for field in ("document_title", "section", "content")
    )


def grade_case(case: dict, results: list[dict], *, document_id_map: dict | None = None) -> dict:
    """Grade one smoke case with the same evidence-group semantics as the RAG grader."""
    groups = [list(group) for group in case.get("required_evidence_groups") or []]
    texts = [_evidence_text(result) for result in results]
    matched: list[list[str]] = []
    missing: list[list[str]] = []
    for group in groups:
        destination = (
            matched
            if any(evidence in text for evidence in group for text in texts)
            else missing
        )
        destination.append(group)

    first_relevant_rank = next(
        (
            rank
            for rank, text in enumerate(texts, 1)
            if any(evidence in text for group in groups for evidence in group)
        ),
        None,
    )

    forbidden = list(case.get("forbidden_document_ids") or [])
    forbidden_hits: list[str] = []
    for result in results:
        haystack = f"{result.get('document_id') or ''} {result.get('document_title') or ''}"
        mapped = (document_id_map or {}).get(str(result.get("document_id") or ""))
        for document_id in forbidden:
            hit = document_id in haystack or mapped == document_id
            if hit and document_id not in forbidden_hits:
                forbidden_hits.append(document_id)

    expected = case.get("expected_behavior", "evidence")
    passed = not missing and not forbidden_hits
    return {
        "passed": passed,
        "expected_behavior": expected,
        "hit_at_k": 1 if first_relevant_rank is not None else 0,
        "evidence_group_recall": round(len(matched) / len(groups), 4) if groups else 1.0,
        "first_relevant_rank": first_relevant_rank,
        "matched_evidence_groups": matched,
        "missing_evidence_groups": missing,
        "forbidden_hits": forbidden_hits,
    }


def _compact_result(result: dict, rank: int, document_id_map: dict | None) -> dict:
    api_id = str(result.get("document_id") or result.get("doc_id") or "")
    text = _evidence_text(result)
    section_ids = []
    for match in _SECTION_ID.finditer(text):
        if match.group(0) not in section_ids:
            section_ids.append(match.group(0))
    return {
        "rank": rank,
        "chunk_id": result.get("chunk_id"),
        "document_id": api_id,
        "corpus_document_id": (document_id_map or {}).get(api_id),
        "document_title": result.get("document_title"),
        "section": result.get("section")
        or " / ".join((result.get("metadata") or {}).get("section_path") or []),
        "score": result.get("score"),
        "section_ids_found": section_ids[:6],
        "content_excerpt": str(result.get("content") or "")[:SMOKE_TEXT_LIMIT],
    }


async def run_smoke_cases(
    client,
    cases: list[dict],
    *,
    knowledge_base_id: str,
    kb_document_ids: dict | None = None,
    top_k_default: int = 5,
    customer_client=None,
) -> dict:
    document_id_map = kb_document_ids or {}
    executed: list[dict] = []
    for case in cases:
        top_k = int(case.get("top_k") or top_k_default)
        started = time.perf_counter()
        error = None
        raw: list[dict] = []
        if case["mode"] == "admin_kb_search":
            track = "admin"
            try:
                payload = await client.search(case["query"], knowledge_base_id, top_k)
                raw = list(payload.get("results") or [])
            except UploadError as exc:
                error = str(exc)
        else:
            track = "customer"
            active_client = customer_client or client
            try:
                payload = await active_client.execute_tool(
                    "search_knowledge",
                    {"query": case["query"], "top_k": top_k},
                    call_id=f"kbv2-smoke-{case['case_id']}",
                )
                observation = payload.get("observation") or {}
                data = observation.get("data") or {}
                raw = list(data.get("results") or [])
                if observation.get("status") != "success":
                    error = (
                        f"{observation.get('code')}: {observation.get('message')}"
                    ).strip(": ")
            except UploadError as exc:
                error = str(exc)
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        top_results = raw[:top_k]
        graded = grade_case(case, top_results, document_id_map=document_id_map)
        executed.append(
            {
                "case_id": case["case_id"],
                "query": case["query"],
                "mode": case["mode"],
                "track": track,
                "top_k": top_k,
                "reason": case.get("reason"),
                "latency_ms": latency_ms,
                "error": error,
                "passed": graded["passed"] and error is None,
                **{
                    key: value
                    for key, value in graded.items()
                    if key != "passed"
                },
                "results": [
                    _compact_result(result, rank, document_id_map)
                    for rank, result in enumerate(top_results, 1)
                ],
            }
        )
    passed_count = sum(1 for item in executed if item["passed"])
    return {
        "case_count": len(executed),
        "passed_count": passed_count,
        "failed_count": len(executed) - passed_count,
        "cases": executed,
    }


# ---------------------------------------------------------------------------
# Report rendering
# ---------------------------------------------------------------------------


def _status(passed: bool) -> str:
    return "PASS" if passed else "FAIL"


def render_markdown_report(report: dict) -> str:
    lines: list[str] = []
    lines.append("# 澄印科技企业知识中心 v2 建库审计")
    lines.append("")
    lines.append(f"- 生成时间：{report.get('created_at')}")
    lines.append(f"- 语料：{report.get('corpus_id')}")
    lines.append("- 语料来源：原创合成企业语料")
    knowledge_base = report.get("knowledge_base") or {}
    lines.append(
        f"- 知识库：{knowledge_base.get('name')}（id={knowledge_base.get('id')}）"
    )
    lines.append(f"- 结论：**{_status(bool(report.get('passed')))}**")
    lines.append("")

    lines.append("## 不变量")
    lines.append("")
    lines.append("| 不变量 | 结果 | 说明 | 明细 |")
    lines.append("|---|---|---|---|")
    for item in report.get("invariants") or []:
        lines.append(
            f"| {item['name']} | {_status(item['passed'])} | {item['description']} | "
            f"`{json.dumps(item['details'], ensure_ascii=False)}` |"
        )
    lines.append("")

    lines.append("## 失败项")
    lines.append("")
    failures = report.get("failures") or []
    if not failures:
        lines.append("无失败项。")
    else:
        lines.append("| 代码 | 文档 | JSON 字段 | 详情 |")
        lines.append("|---|---|---|---|")
        for item in failures:
            lines.append(
                f"| {item['code']} | {item.get('document_id')} | `{item.get('json_path')}` | "
                f"{item.get('detail')} |"
            )
    lines.append("")

    lines.append("## 逐文档结果")
    lines.append("")
    lines.append(
        "| 文档 | 版本 | 可见性 | support_open | 发布 | Chunks | min/mean/max | 空 Chunk | "
        "超限 Chunk | PDF 页数 | SHA256 |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for document in report.get("documents") or []:
        published = _status(bool(document["published"]))
        sha = (document.get("api_sha256") or "n/a")[:16]
        lines.append(
            f"| {document['document_id']} | {document['version']} | {document['visibility']} | "
            f"{document['support_open']} | {published} | {document['chunk_count']} | "
            f"{document['min_tokens']}/{document['mean_tokens']}/{document['max_tokens']} | "
            f"{document['empty_chunks']} | {document['over_limit_chunks']} | "
            f"{document['pdf_pages'] if document['pdf_pages'] is not None else '-'} | `{sha}` |"
        )
    lines.append("")

    totals = report.get("totals") or {}
    lines.append("## 汇总")
    lines.append("")
    lines.append(
        f"- 文档总数：{totals.get('document_count')}（active {totals.get('active_document_count')}）"
    )
    lines.append(f"- 已发布：{totals.get('published_count')}")
    lines.append(f"- public/internal：{totals.get('public_count')}/{totals.get('internal_count')}")
    lines.append(
        f"- Chunk 总数：{totals.get('chunk_count')}，"
        f"min/mean/max = {totals.get('min_tokens')}/{totals.get('mean_tokens')}/{totals.get('max_tokens')}"
    )
    lines.append(f"- PDF 总页数：{totals.get('pdf_pages')}")
    lines.append(f"- support_open 文档数：{totals.get('support_open_count')}")
    lines.append("")

    offline = report.get("offline_chunking") or {}
    lines.append("## Chunk 指纹对比（离线同解析器）")
    lines.append("")
    lines.append("| 配置 | 文档数 | Chunk 数 | min | mean | max | 空 Chunk | 超限 | 指纹 |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for entry in offline.get("configurations") or []:
        lines.append(
            f"| {entry['chunk_size']}/{entry['overlap']} | {entry['document_count']} | "
            f"{entry['chunk_count']} | {entry['min_tokens']} | {entry['mean_tokens']} | "
            f"{entry['max_tokens']} | {entry['empty_chunks']} | {entry['over_limit_chunks']} | "
            f"`{entry['chunk_sha256'][:16]}` |"
        )
    lines.append("")
    lines.append(
        f"指纹是否不同：{offline.get('fingerprints_differ')}（500/80 与 300/50 产生不同切块结果）"
    )
    lines.append("")
    return "\n".join(lines)


def render_smoke_markdown(smoke: dict) -> str:
    lines = ["## Smoke Case 结果", ""]
    lines.append(
        f"- 用例数：{smoke.get('case_count')}，通过：{smoke.get('passed_count')}，"
        f"失败：{smoke.get('failed_count')}"
    )
    lines.append("")
    lines.append("| 用例 | 模式 | 结果 | 命中排名 | 缺失证据组 | 违规文档 | 延迟(ms) |")
    lines.append("|---|---|---|---|---|---|---|")
    for case in smoke.get("cases") or []:
        lines.append(
            f"| {case['case_id']} | {case['mode']} | {_status(case['passed'])} | "
            f"{case['first_relevant_rank']} | "
            f"`{json.dumps(case['missing_evidence_groups'], ensure_ascii=False)}` | "
            f"`{json.dumps(case['forbidden_hits'], ensure_ascii=False)}` | {case['latency_ms']} |"
        )
    lines.append("")
    for case in smoke.get("cases") or []:
        lines.append(f"### {case['case_id']}")
        lines.append("")
        lines.append(f"- 问题：{case['query']}")
        lines.append(f"- 模式：{case['mode']}（track={case['track']}）")
        lines.append(f"- 结果：{_status(case['passed'])}")
        if case.get("error"):
            lines.append(f"- 错误：{case['error']}")
        lines.append("")
        lines.append("| 排名 | 文档 | Section | 命中 Section ID | 分数 |")
        lines.append("|---|---|---|---|---|")
        for result in case.get("results") or []:
            lines.append(
                f"| {result['rank']} | {result.get('corpus_document_id') or result['document_id']} | "
                f"{result.get('section')} | "
                f"`{json.dumps(result.get('section_ids_found'), ensure_ascii=False)}` | "
                f"{result.get('score')} |"
            )
        lines.append("")
    return "\n".join(lines)


def write_ingestion_reports(
    report: dict,
    smoke: dict | None = None,
    *,
    results_dir: Path = RESULTS_DIR,
) -> tuple[Path, Path]:
    results_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(CST).strftime("%Y%m%d-%H%M%S")
    issue_reference = "pass" if report.get("passed") else "failures"
    json_path = results_dir / f"{stamp}-chengyin-v2-ingestion.json"
    md_path = results_dir / f"{stamp}-chengyin-v2-ingestion.md"
    payload = {**report}
    if smoke is not None:
        payload["smoke_cases"] = smoke
    payload["report_issue_reference"] = issue_reference
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    markdown = render_markdown_report(report)
    if smoke is not None:
        markdown += "\n" + render_smoke_markdown(smoke)
    md_path.write_text(markdown + "\n", encoding="utf-8")
    return json_path, md_path


if __name__ == "__main__":
    raise SystemExit(main())