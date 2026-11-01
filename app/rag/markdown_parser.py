from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from markdown_it import MarkdownIt
from markdown_it.token import Token

from app.rag.chunking_schemas import DocumentBlock, ParsedDocument
from app.rag.errors import DocumentValidationError


@dataclass
class _BlockDraft:
    block_type: str
    text: str
    line_start: int | None
    line_end: int | None
    metadata: dict[str, Any] = field(default_factory=dict)


class MarkdownDocumentParser:
    """Parse Markdown syntax into retrieval-oriented canonical blocks."""

    name = "markdown-it-py"
    version = "markdown-v1"

    def __init__(self) -> None:
        self._parser = MarkdownIt("commonmark").enable("table")

    def parse(self, filename: str, content: bytes) -> ParsedDocument:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DocumentValidationError("Markdown 文件必须使用 UTF-8 编码") from exc

        drafts = self._tokens_to_blocks(self._parser.parse(text))
        blocks = [
            DocumentBlock(
                block_id=f"block-{index:04d}",
                block_index=index,
                block_type=draft.block_type,
                page_number=None,
                text=draft.text,
                metadata={"source_format": "md", **draft.metadata},
                line_start=draft.line_start,
                line_end=draft.line_end,
            )
            for index, draft in enumerate(drafts)
            if draft.text.strip()
        ]
        if not blocks:
            raise DocumentValidationError("可解析的 Markdown 内容不能为空")
        return ParsedDocument(filename, blocks, text)

    def _tokens_to_blocks(self, tokens: list[Token]) -> list[_BlockDraft]:
        result: list[_BlockDraft] = []
        list_stack: list[dict[str, Any]] = []
        item_stack: list[dict[str, Any]] = []
        quote_depth = 0
        index = 0

        while index < len(tokens):
            token = tokens[index]
            if token.type == "table_open":
                draft, index = self._table(tokens, index)
                result.append(draft)
                continue
            if token.type in {"ordered_list_open", "bullet_list_open"}:
                ordered = token.type == "ordered_list_open"
                list_stack.append(
                    {
                        "ordered": ordered,
                        "next": int(token.attrGet("start") or 1) if ordered else None,
                    }
                )
            elif token.type in {"ordered_list_close", "bullet_list_close"}:
                list_stack.pop()
            elif token.type == "list_item_open":
                current = list_stack[-1]
                ordinal = int(token.attrGet("start") or current["next"] or 1) if current["ordered"] else None
                item_stack.append(
                    {
                        "level": len(list_stack),
                        "ordered": current["ordered"],
                        "ordinal": ordinal,
                        "map": token.map,
                        "emitted": False,
                    }
                )
                if current["ordered"]:
                    current["next"] = ordinal + 1
            elif token.type == "list_item_close":
                item_stack.pop()
            elif token.type == "blockquote_open":
                quote_depth += 1
            elif token.type == "blockquote_close":
                quote_depth -= 1
            elif token.type == "heading_open":
                inline = tokens[index + 1]
                start, end = _line_span(token)
                result.append(
                    _BlockDraft(
                        "heading",
                        _inline_text(inline.children),
                        start,
                        end,
                        {"level": int(token.tag.removeprefix("h"))},
                    )
                )
            elif token.type == "inline":
                if item_stack and not item_stack[-1]["emitted"]:
                    item = item_stack[-1]
                    start, end = _line_span(token, item["map"])
                    ordinal = item["ordinal"]
                    result.append(
                        _BlockDraft(
                            "list_item",
                            _inline_text(token.children),
                            start,
                            end,
                            {
                                "list_level": item["level"],
                                "ordered": item["ordered"],
                                "ordinal": ordinal,
                                "marker": f"{ordinal}." if item["ordered"] else "-",
                            },
                        )
                    )
                    item["emitted"] = True
                elif quote_depth:
                    start, end = _line_span(token)
                    result.append(_BlockDraft("quote", _inline_text(token.children), start, end))
                elif index > 0 and tokens[index - 1].type == "heading_open":
                    pass
                else:
                    start, end = _line_span(token)
                    images = [child for child in token.children or [] if child.type == "image"]
                    non_image_text = _inline_text(
                        [child for child in token.children or [] if child.type != "image"]
                    ).strip()
                    if images and not non_image_text:
                        result.extend(_image_drafts(images, start, end))
                    else:
                        result.append(
                            _BlockDraft("paragraph", _inline_text(token.children), start, end)
                        )
                        result.extend(_image_drafts(images, start, end))
            elif token.type in {"fence", "code_block"}:
                start, end = _line_span(token)
                result.append(
                    _BlockDraft(
                        "code",
                        token.content.rstrip("\n"),
                        start,
                        end,
                        {"language": token.info.strip().split(maxsplit=1)[0] if token.info.strip() else ""},
                    )
                )
            elif token.type in {"html_block", "html_inline"} and token.content.strip():
                start, end = _line_span(token)
                result.append(_BlockDraft("paragraph", token.content.strip(), start, end))
            index += 1
        return result

    @staticmethod
    def _table(tokens: list[Token], start_index: int) -> tuple[_BlockDraft, int]:
        table_token = tokens[start_index]
        rows: list[list[str]] = []
        row: list[str] | None = None
        index = start_index + 1
        while index < len(tokens) and tokens[index].type != "table_close":
            token = tokens[index]
            if token.type == "tr_open":
                row = []
            elif token.type == "inline" and row is not None:
                row.append(_inline_text(token.children))
            elif token.type == "tr_close" and row is not None:
                rows.append(row)
                row = None
            index += 1

        columns = rows[0] if rows else []
        data_rows = rows[1:] if len(rows) > 1 else []
        rendered = _render_table(columns, data_rows)
        line_start, line_end = _line_span(table_token)
        return (
            _BlockDraft(
                "table",
                rendered,
                line_start,
                line_end,
                {"columns": columns, "rows": data_rows},
            ),
            index + 1,
        )


def _line_span(token: Token, fallback: list[int] | None = None) -> tuple[int | None, int | None]:
    mapping = token.map or fallback
    if not mapping:
        return None, None
    return mapping[0] + 1, mapping[1]


def _inline_text(children: list[Token] | None) -> str:
    parts: list[str] = []
    for child in children or []:
        if child.type in {"text", "code_inline", "html_inline"}:
            parts.append(child.content)
        elif child.type in {"softbreak", "hardbreak"}:
            parts.append("\n")
        elif child.type == "image":
            parts.append(child.content or child.attrGet("alt") or "")
    return "".join(parts).strip()


def _image_drafts(images: list[Token], line_start: int | None, line_end: int | None) -> list[_BlockDraft]:
    result = []
    for image in images:
        alt = (image.content or image.attrGet("alt") or "").strip()
        title = (image.attrGet("title") or "").strip()
        text = "\n".join(part for part in (alt, title) if part)
        if text:
            result.append(
                _BlockDraft(
                    "image",
                    text,
                    line_start,
                    line_end,
                    {"source": image.attrGet("src") or "", "title": title, "alt": alt},
                )
            )
    return result


def _render_table(columns: list[str], rows: list[list[str]]) -> str:
    if not columns:
        return ""

    def render_row(row: list[str]) -> str:
        padded = [*row, *([""] * max(0, len(columns) - len(row)))]
        return "| " + " | ".join(cell.replace("|", "\\|") for cell in padded[: len(columns)]) + " |"

    return "\n".join(
        [render_row(columns), render_row(["---"] * len(columns)), *(render_row(row) for row in rows)]
    )
