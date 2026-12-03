"""Immutable contract models for the Chengyin enterprise knowledge corpus.

The corpus spec is the single source of truth for document identity, version,
visibility, final paths and the Section IDs that must be extractable from the
final uploaded file.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

CORPUS_ID = "chengyin-enterprise-v2"
KNOWLEDGE_BASE_NAME = "澄印科技企业知识中心 v2"
DOCUMENT_COUNT = 14
SUPPORTED_SUFFIXES = {".pdf", ".md", ".txt"}
MINIMUM_SECTIONS_PER_DOCUMENT = 5
_SECTION_ID_PATTERN = re.compile(r"^[A-Z]{2}-[A-Z]{3}-\d{3}-S\d+(?:-\d+)*$")


class CorpusContractError(ValueError):
    """Raised when corpus-spec.json violates the approved design."""


@dataclass(frozen=True)
class DocumentSpec:
    document_id: str
    title: str
    version: str
    status: str
    effective_date: date
    owner: str
    audience: tuple[str, ...]
    visibility: Literal["public", "internal"]
    support_open: bool
    final_path: str
    source_path: str | None
    minimum_non_whitespace_chars: int
    required_section_ids: tuple[str, ...]

    @property
    def final_suffix(self) -> str:
        return Path(self.final_path).suffix.lower()

    @property
    def is_pdf(self) -> bool:
        return self.final_suffix == ".pdf"

    @property
    def corpus_dir_relative_path(self) -> str:
        """Path relative to the corpus directory, for authoring conveniences."""
        return self.final_path.split("chengyin-enterprise-v2/", 1)[-1]


@dataclass(frozen=True)
class CorpusSpec:
    schema_version: int
    corpus_id: str
    synthetic: bool
    knowledge_base_name: str
    knowledge_base_description: str
    documents: tuple[DocumentSpec, ...]

    def by_id(self) -> dict[str, DocumentSpec]:
        return {document.document_id: document for document in self.documents}

    @property
    def public_documents(self) -> tuple[DocumentSpec, ...]:
        return tuple(item for item in self.documents if item.visibility == "public")

    @property
    def internal_documents(self) -> tuple[DocumentSpec, ...]:
        return tuple(item for item in self.documents if item.visibility == "internal")

    def all_section_ids(self) -> dict[str, str]:
        """Map every declared Section ID to its owning document ID."""
        result: dict[str, str] = {}
        for document in self.documents:
            for section_id in document.required_section_ids:
                result[section_id] = document.document_id
        return result


_DOCUMENT_FIELDS = (
    "document_id",
    "title",
    "version",
    "status",
    "effective_date",
    "owner",
    "audience",
    "visibility",
    "support_open",
    "final_path",
    "minimum_non_whitespace_chars",
    "required_section_ids",
)


def load_corpus_spec(path: str | Path) -> CorpusSpec:
    """Load and validate corpus-spec.json, raising CorpusContractError on drift."""
    spec_path = Path(path)
    if not spec_path.is_file():
        raise CorpusContractError(f"语料契约文件不存在：{spec_path}")
    try:
        payload = json.loads(spec_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CorpusContractError(f"语料契约不是合法 JSON：{exc}") from exc
    if not isinstance(payload, dict):
        raise CorpusContractError("语料契约顶层必须是 JSON 对象")
    return parse_corpus_spec(payload)


def parse_corpus_spec(payload: dict[str, Any]) -> CorpusSpec:
    schema_version = payload.get("schema_version")
    if schema_version != 1:
        raise CorpusContractError(f"不支持的 schema_version：{schema_version!r}")

    corpus_id = _require_text(payload, "corpus_id")
    if corpus_id != CORPUS_ID:
        raise CorpusContractError(f"corpus_id 必须是 {CORPUS_ID}，实际为 {corpus_id}")

    knowledge_base_name = _require_text(payload, "knowledge_base_name")
    if knowledge_base_name != KNOWLEDGE_BASE_NAME:
        raise CorpusContractError(
            f"knowledge_base_name 必须是 {KNOWLEDGE_BASE_NAME}，实际为 {knowledge_base_name}"
        )
    knowledge_base_description = _require_text(payload, "knowledge_base_description")
    if payload.get("synthetic") is not True:
        raise CorpusContractError("synthetic 必须为 true，语料为原创合成企业语料")

    raw_documents = payload.get("documents")
    if not isinstance(raw_documents, list):
        raise CorpusContractError("documents 必须是数组")
    if len(raw_documents) != DOCUMENT_COUNT:
        raise CorpusContractError(
            f"文档数量必须是 {DOCUMENT_COUNT}，实际为 {len(raw_documents)}"
        )

    documents = tuple(_parse_document(item, index) for index, item in enumerate(raw_documents))
    _reject_duplicate_ids(documents)
    _reject_duplicate_section_ids(documents)

    return CorpusSpec(
        schema_version=schema_version,
        corpus_id=corpus_id,
        synthetic=True,
        knowledge_base_name=knowledge_base_name,
        knowledge_base_description=knowledge_base_description,
        documents=documents,
    )


def _parse_document(raw: Any, index: int) -> DocumentSpec:
    if not isinstance(raw, dict):
        raise CorpusContractError(f"documents[{index}] 必须是 JSON 对象")
    for field in _DOCUMENT_FIELDS:
        if field not in raw:
            raise CorpusContractError(
                f"documents[{index}] 缺少必需字段 {field}（文档 {raw.get('document_id', '?')}）"
            )

    document_id = _require_text(raw, "document_id")
    if not re.fullmatch(r"CY-[A-Z]{3}-\d{3}", document_id):
        raise CorpusContractError(f"文档编号格式无效：{document_id}")
    title = _require_text(raw, "title")
    version = _require_text(raw, "version")
    status = _require_text(raw, "status")
    owner = _require_text(raw, "owner")

    effective_date = _parse_date(raw.get("effective_date"), document_id)

    audience = raw.get("audience")
    if not isinstance(audience, list) or not audience:
        raise CorpusContractError(f"{document_id} 的 audience 必须是非空数组")
    audience_tuple = tuple(str(item).strip() for item in audience if str(item).strip())
    if not audience_tuple:
        raise CorpusContractError(f"{document_id} 的 audience 不能为空")

    visibility = raw.get("visibility")
    if visibility not in {"public", "internal"}:
        raise CorpusContractError(f"{document_id} 的 visibility 必须是 public 或 internal")

    support_open = raw.get("support_open")
    if not isinstance(support_open, bool):
        raise CorpusContractError(f"{document_id} 的 support_open 必须是布尔值")
    if support_open is not (visibility == "public"):
        raise CorpusContractError(
            f"{document_id} 的 support_open={support_open} 与 visibility={visibility} 不一致；"
            "只有 public 文档可以 support_open=true"
        )

    final_path = _require_text(raw, "final_path")
    _validate_relative_path(final_path, f"{document_id}.final_path")
    suffix = Path(final_path).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise CorpusContractError(
            f"{document_id} 的 final_path 扩展名必须是 .pdf/.md/.txt，实际为 {suffix or '(无)'}"
        )
    if "_pdf_sources" in Path(final_path).parts:
        raise CorpusContractError(
            f"{document_id} 的 final_path 不能指向 _pdf_sources，那是 PDF 生成源而非上传文件"
        )

    source_path = raw.get("source_path")
    if source_path is not None:
        source_path = str(source_path)
        _validate_relative_path(source_path, f"{document_id}.source_path")
        if Path(source_path).suffix.lower() != ".md":
            raise CorpusContractError(f"{document_id} 的 source_path 必须是 Markdown 源文件")
        if suffix != ".pdf":
            raise CorpusContractError(f"{document_id} 只有 PDF 最终文件才应声明 source_path")

    minimum_chars = raw.get("minimum_non_whitespace_chars")
    if not isinstance(minimum_chars, int) or minimum_chars <= 0:
        raise CorpusContractError(f"{document_id} 的 minimum_non_whitespace_chars 必须是正整数")
    expected_minimum = _expected_minimum(suffix)
    if minimum_chars < expected_minimum:
        raise CorpusContractError(
            f"{document_id} 的 minimum_non_whitespace_chars 不能低于设计下限 {expected_minimum}"
        )

    section_ids = _parse_section_ids(raw.get("required_section_ids"), document_id)

    return DocumentSpec(
        document_id=document_id,
        title=title,
        version=version,
        status=status,
        effective_date=effective_date,
        owner=owner,
        audience=audience_tuple,
        visibility=visibility,
        support_open=support_open,
        final_path=final_path,
        source_path=source_path,
        minimum_non_whitespace_chars=minimum_chars,
        required_section_ids=section_ids,
    )


def _parse_section_ids(raw: Any, document_id: str) -> tuple[str, ...]:
    if not isinstance(raw, list):
        raise CorpusContractError(f"{document_id} 的 required_section_ids 必须是数组")
    section_ids: list[str] = []
    for value in raw:
        section_id = str(value).strip()
        if not _SECTION_ID_PATTERN.fullmatch(section_id):
            raise CorpusContractError(f"{document_id} 的 Section ID 格式无效：{section_id}")
        if not section_id.startswith(f"{document_id}-S"):
            raise CorpusContractError(
                f"{document_id} 声明了不属于自己的 Section ID：{section_id}"
            )
        if section_id in section_ids:
            raise CorpusContractError(f"{document_id} 重复声明 Section ID：{section_id}")
        section_ids.append(section_id)
    if len(section_ids) < MINIMUM_SECTIONS_PER_DOCUMENT:
        raise CorpusContractError(
            f"{document_id} 至少必须声明 {MINIMUM_SECTIONS_PER_DOCUMENT} 个 Section ID，"
            f"实际为 {len(section_ids)}"
        )
    return tuple(section_ids)


def _expected_minimum(suffix: str) -> int:
    return {".md": 1800, ".txt": 1200, ".pdf": 3000}[suffix]


def _reject_duplicate_ids(documents: tuple[DocumentSpec, ...]) -> None:
    seen: set[str] = set()
    for document in documents:
        if document.document_id in seen:
            raise CorpusContractError(f"重复的文档编号：{document.document_id}")
        seen.add(document.document_id)


def _reject_duplicate_section_ids(documents: tuple[DocumentSpec, ...]) -> None:
    seen: dict[str, str] = {}
    for document in documents:
        for section_id in document.required_section_ids:
            owner = seen.get(section_id)
            if owner is not None:
                raise CorpusContractError(
                    f"Section ID 在 {owner} 与 {document.document_id} 之间重复定义：{section_id}"
                )
            seen[section_id] = document.document_id


def _validate_relative_path(value: str, label: str) -> None:
    if not value.strip():
        raise CorpusContractError(f"{label} 不能为空")
    if "\\" in value:
        raise CorpusContractError(f"{label} 必须使用正斜杠并保持相对路径：{value}")
    path = Path(value)
    if path.is_absolute() or path.drive or value.startswith("/"):
        raise CorpusContractError(f"{label} 必须是相对路径，不能包含盘符或绝对路径：{value}")
    if ".." in path.parts:
        raise CorpusContractError(f"{label} 必须是相对路径，不能包含 ..：{value}")


def _parse_date(value: Any, document_id: str) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise CorpusContractError(
            f"{document_id} 的 effective_date 必须是 ISO 日期（YYYY-MM-DD）：{value!r}"
        ) from exc


def _require_text(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise CorpusContractError(f"字段 {key} 必须是非空字符串")
    return value.strip()