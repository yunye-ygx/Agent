from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.rag.chunking_schemas import DocumentBlock, ParsedDocument
from app.rag.errors import DocumentValidationError

_NUMBERED_ITEM = re.compile(r"^\s*((?:\d+\.)*\d+)([.)、]?)\s+(.+)$")
_BULLET_ITEM = re.compile(r"^(\s*)([-*+•●◦▪])\s+(.+)$")
_SENTENCE_END = tuple("。！？!?；;：:，,.")


@dataclass(frozen=True)
class _LineGroup:
    lines: list[str]
    line_start: int
    line_end: int


class PlainTextDocumentParser:
    """Parse only high-confidence plain-text structure."""

    name = "plain-text"
    version = "text-v1"

    def parse(self, filename: str, content: bytes) -> ParsedDocument:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DocumentValidationError("TXT 文件必须使用 UTF-8 编码") from exc

        groups = _line_groups(text)
        blocks: list[DocumentBlock] = []
        for group_index, group in enumerate(groups):
            list_items = [_list_item(line) for line in group.lines]
            if all(item is not None for item in list_items):
                for offset, item in enumerate(list_items):
                    assert item is not None
                    blocks.append(
                        _block(
                            blocks,
                            "list_item",
                            item["text"],
                            group.line_start + offset,
                            group.line_start + offset,
                            {key: value for key, value in item.items() if key != "text"},
                        )
                    )
                continue

            content_text = "\n".join(line.rstrip() for line in group.lines).strip()
            if (
                len(group.lines) == 1
                and group_index < len(groups) - 1
                and _looks_like_heading(content_text)
            ):
                blocks.append(
                    _block(
                        blocks,
                        "heading",
                        content_text,
                        group.line_start,
                        group.line_end,
                        {"level": 1, "inferred": True},
                    )
                )
            elif content_text:
                blocks.append(
                    _block(
                        blocks,
                        "paragraph",
                        content_text,
                        group.line_start,
                        group.line_end,
                    )
                )

        if not blocks:
            raise DocumentValidationError("可解析的文本内容不能为空")
        return ParsedDocument(filename, blocks, text)


def _line_groups(text: str) -> list[_LineGroup]:
    result: list[_LineGroup] = []
    current: list[str] = []
    start = 0
    lines = text.splitlines()
    for line_number, line in enumerate(lines, 1):
        if line.strip():
            if not current:
                start = line_number
            current.append(line)
        elif current:
            result.append(_LineGroup(current, start, line_number - 1))
            current = []
    if current:
        result.append(_LineGroup(current, start, len(lines)))
    return result


def _list_item(line: str) -> dict[str, Any] | None:
    numbered = _NUMBERED_ITEM.match(line)
    if numbered:
        number = numbered.group(1)
        suffix = numbered.group(2) or "."
        return {
            "text": numbered.group(3).strip(),
            "list_level": len(number.rstrip(".").split(".")),
            "ordered": True,
            "ordinal": int(number.rstrip(".").split(".")[-1]),
            "marker": f"{number}{suffix}",
            "inferred": True,
        }

    bullet = _BULLET_ITEM.match(line)
    if bullet:
        return {
            "text": bullet.group(3).strip(),
            "list_level": max(1, len(bullet.group(1)) // 2 + 1),
            "ordered": False,
            "ordinal": None,
            "marker": bullet.group(2),
            "inferred": True,
        }
    return None


def _looks_like_heading(text: str) -> bool:
    return bool(text) and len(text) <= 40 and not text.endswith(_SENTENCE_END)


def _block(
    existing: list[DocumentBlock],
    block_type: str,
    text: str,
    line_start: int,
    line_end: int,
    metadata: dict[str, Any] | None = None,
) -> DocumentBlock:
    index = len(existing)
    return DocumentBlock(
        block_id=f"block-{index:04d}",
        block_index=index,
        block_type=block_type,
        page_number=None,
        text=text,
        metadata={"source_format": "txt", **(metadata or {})},
        line_start=line_start,
        line_end=line_end,
    )
