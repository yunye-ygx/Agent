from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class DocumentBlock:
    block_id: str
    block_index: int
    block_type: str
    page_number: int | None
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)
    line_start: int | None = None
    line_end: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ParsedDocument:
    filename: str
    blocks: list[DocumentBlock]
    parsed_text: str
    warnings: list[str] = field(default_factory=list)
    raw_outputs: list[dict[str, Any]] = field(default_factory=list)
    processing_trace: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Compatibility aliases keep the existing PDF pipeline and imports stable while
# the rest of the codebase migrates to format-neutral names.
PdfBlock = DocumentBlock
ParsedPdf = ParsedDocument


@dataclass(frozen=True)
class TokenChunk:
    chunk_index: int
    text: str
    token_count: int
    start_token: int
    end_token: int
    start_char: int
    end_char: int
    block_types: list[str]
    block_indexes: list[int]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
