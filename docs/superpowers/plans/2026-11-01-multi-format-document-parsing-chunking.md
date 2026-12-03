# Multi-Format Document Parsing and Chunking Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Parse PDF, Markdown, and TXT into one canonical block model and produce structure-aware v2 chunks with source locations and working overlap.

**Architecture:** Keep format knowledge inside three parser adapters and normalize their output to `ParsedDocument`/`DocumentBlock`. Route all normalized blocks through one `StructuredChunker`, which dispatches by canonical block type while retaining legacy type compatibility during migration.

**Tech Stack:** Python 3.12, dataclasses, markdown-it-py with the table rule, tiktoken, pytest, existing MinerU adapter and async worker pipeline.

---

## File map

- Modify `pyproject.toml`: declare the Markdown parser as a direct dependency.
- Modify `app/rag/chunking_schemas.py`: introduce canonical document names and compatibility aliases.
- Create `app/rag/markdown_parser.py`: convert Markdown tokens into canonical blocks with line spans.
- Create `app/rag/text_parser.py`: conservatively convert plain text into canonical blocks with line spans.
- Modify `app/rag/document_parser.py`: select the PDF, Markdown, or TXT parser explicitly.
- Modify `app/rag/mineru_parser.py`: map MinerU types to canonical block types.
- Modify `app/rag/run_creation.py`: snapshot parser identity and `structured-v2`.
- Modify `app/rag/structured_chunker.py`: consume canonical types, handle code/quotes, and apply structural overlap.
- Modify `app/rag/task_processor.py`: preserve line source ranges in chunk metadata.
- Add `tests/test_document_models.py`, `tests/test_markdown_parser.py`, and `tests/test_text_parser.py`.
- Modify `tests/test_structured_chunker.py`, `tests/test_a1_pipeline.py`, `tests/test_mineru_parser.py`, `tests/test_task_processor.py`, and `tests/test_generation_reuse.py`.
- Modify `README.md`: document parser routing and reparse/version behavior.

### Task 1: Canonical document model with compatibility aliases

**Files:**
- Modify: `app/rag/chunking_schemas.py`
- Create: `tests/test_document_models.py`

- [ ] **Step 1: Write the failing model test**

```python
from app.rag.chunking_schemas import DocumentBlock, ParsedDocument, PdfBlock, ParsedPdf


def test_canonical_document_models_keep_legacy_aliases() -> None:
    block = DocumentBlock(
        block_id="block-0000",
        block_index=0,
        block_type="heading",
        page_number=None,
        text="Guide",
        metadata={"level": 1},
        line_start=1,
        line_end=1,
    )
    parsed = ParsedDocument("guide.md", [block], "# Guide")

    assert PdfBlock is DocumentBlock
    assert ParsedPdf is ParsedDocument
    assert parsed.to_dict()["blocks"][0]["line_start"] == 1
```

- [ ] **Step 2: Run the test and verify RED**

Run: `.venv/Scripts/python.exe -m pytest tests/test_document_models.py -q`

Expected: import failure because `DocumentBlock` and `ParsedDocument` do not exist.

- [ ] **Step 3: Implement canonical names and aliases**

```python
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


PdfBlock = DocumentBlock
ParsedPdf = ParsedDocument
```

Keep the existing `TokenChunk` unchanged to avoid an unrelated storage migration.

- [ ] **Step 4: Run focused and compatibility tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_document_models.py tests/test_token_chunker.py tests/test_mineru_parser.py -q`

Expected: all pass.

### Task 2: Markdown AST parser

**Files:**
- Modify: `pyproject.toml`
- Create: `app/rag/markdown_parser.py`
- Create: `tests/test_markdown_parser.py`

- [ ] **Step 1: Write failing tests for headings, lists, tables, code, quotes, images, and line spans**

```python
from app.rag.markdown_parser import MarkdownDocumentParser


def test_markdown_parser_emits_canonical_structural_blocks() -> None:
    source = """# Guide

Intro text.

## Steps

1. Check cable
   - Check port

| State | Action |
| --- | --- |
| Red | Restart |

```bash
ping 127.0.0.1
```

> Keep the device powered.
"""
    parsed = MarkdownDocumentParser().parse("guide.md", source.encode())

    assert [block.block_type for block in parsed.blocks] == [
        "heading", "paragraph", "heading", "list_item", "list_item",
        "table", "code", "quote",
    ]
    assert parsed.blocks[0].metadata["level"] == 1
    assert parsed.blocks[3].metadata == {
        "list_level": 1, "ordered": True, "ordinal": 1, "marker": "1."
    }
    assert parsed.blocks[4].metadata["list_level"] == 2
    assert parsed.blocks[5].metadata["columns"] == ["State", "Action"]
    assert parsed.blocks[6].metadata["language"] == "bash"
    assert parsed.blocks[0].line_start == 1
    assert parsed.blocks[0].line_end == 1


def test_markdown_parser_emits_image_alt_text_and_source() -> None:
    parsed = MarkdownDocumentParser().parse(
        "image.md", b'![network diagram](network.png "Topology")\n'
    )
    block = parsed.blocks[0]
    assert block.block_type == "image"
    assert block.text == "network diagram\nTopology"
    assert block.metadata["source"] == "network.png"
```

- [ ] **Step 2: Run tests and verify RED**

Run: `.venv/Scripts/python.exe -m pytest tests/test_markdown_parser.py -q`

Expected: module import failure because the parser does not exist.

- [ ] **Step 3: Declare and implement the parser**

Add `"markdown-it-py>=4.0,<5.0"` to the main dependency list. Implement:

```python
class MarkdownDocumentParser:
    name = "markdown-it-py"
    version = "markdown-v1"

    def __init__(self) -> None:
        self._parser = MarkdownIt("commonmark").enable("table")

    def parse(self, filename: str, content: bytes) -> ParsedDocument:
        text = content.decode("utf-8-sig")
        tokens = self._parser.parse(text)
        blocks = self._tokens_to_blocks(tokens, text)
        if not any(block.text.strip() for block in blocks):
            raise DocumentValidationError("可解析的 Markdown 内容不能为空")
        return ParsedDocument(filename, blocks, text)
```

Use token `map=[zero_based_start, exclusive_end]` to produce one-based inclusive line spans. Walk block tokens while tracking list depth, list ordering, blockquote scope, table rows, and inline image children. Do not render HTML and do not preserve raw HTML as executable content.

- [ ] **Step 4: Run Markdown tests and related table tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_markdown_parser.py tests/test_structured_chunker.py -q`

Expected: all pass.

### Task 3: Conservative TXT parser

**Files:**
- Create: `app/rag/text_parser.py`
- Create: `tests/test_text_parser.py`

- [ ] **Step 1: Write failing tests for paragraphs, lists, inferred headings, and encoding errors**

```python
import pytest

from app.rag.text_parser import PlainTextDocumentParser


def test_text_parser_uses_conservative_structure_and_line_spans() -> None:
    source = "NX200 故障处理\n\n设备无法联网。\n请检查连接。\n\n1. 检查网线\n2. 重启设备\n"
    parsed = PlainTextDocumentParser().parse("guide.txt", source.encode())

    assert [block.block_type for block in parsed.blocks] == [
        "heading", "paragraph", "list_item", "list_item"
    ]
    assert parsed.blocks[0].metadata == {"level": 1, "inferred": True}
    assert parsed.blocks[1].text == "设备无法联网。\n请检查连接。"
    assert (parsed.blocks[1].line_start, parsed.blocks[1].line_end) == (3, 4)


def test_text_parser_rejects_invalid_utf8() -> None:
    with pytest.raises(ValueError, match="UTF-8"):
        PlainTextDocumentParser().parse("bad.txt", b"\xff")
```

- [ ] **Step 2: Run tests and verify RED**

Run: `.venv/Scripts/python.exe -m pytest tests/test_text_parser.py -q`

Expected: module import failure.

- [ ] **Step 3: Implement the parser**

```python
class PlainTextDocumentParser:
    name = "plain-text"
    version = "text-v1"

    def parse(self, filename: str, content: bytes) -> ParsedDocument:
        text = _decode_utf8(content)
        groups = _line_groups(text)
        blocks = _groups_to_blocks(groups)
        if not blocks:
            raise DocumentValidationError("可解析的文本内容不能为空")
        return ParsedDocument(filename, blocks, text)
```

Recognize explicit numbered and bullet list lines. Infer a heading only when an isolated non-punctuated line is short, is followed by a blank line and body content, and does not look like a sentence. Mark all inferred headings in metadata. Preserve ambiguous content as `paragraph`.

- [ ] **Step 4: Run TXT tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_text_parser.py -q`

Expected: all pass.

- [ ] **Step 5: Commit parser foundation**

```powershell
git add -- pyproject.toml app/rag/chunking_schemas.py app/rag/markdown_parser.py app/rag/text_parser.py tests/test_document_models.py tests/test_markdown_parser.py tests/test_text_parser.py
git commit -m "feat: add structured Markdown and text parsers"
```

### Task 4: Route each file type through its parser and version the snapshot

**Files:**
- Modify: `app/rag/document_parser.py`
- Modify: `app/rag/mineru_parser.py`
- Modify: `app/rag/run_creation.py`
- Modify: `tests/test_a1_pipeline.py`
- Modify: `tests/test_mineru_parser.py`
- Modify: `tests/test_generation_reuse.py`

- [ ] **Step 1: Write failing dispatch and canonical MinerU tests**

```python
@pytest.mark.asyncio
async def test_markdown_task_uses_markdown_parser() -> None:
    parsed = await parse_task_document(
        filename="guide.md",
        content=b"# Guide\n\nBody",
        file_type="md",
        range_start=0,
        range_end=0,
    )
    assert [block.block_type for block in parsed.blocks] == ["heading", "paragraph"]


def test_mineru_normalization_uses_canonical_types() -> None:
    blocks = normalize_content_list([
        {"type": "title", "text": "Guide", "page_idx": 0},
        {"type": "text", "text": "Body", "page_idx": 0},
        {"type": "list", "text": "1. Step", "page_idx": 0},
    ])
    assert [block.block_type for block in blocks] == ["heading", "paragraph", "list_item"]
```

Add a snapshot assertion that PDF uses MinerU identity, Markdown uses `markdown-it-py/markdown-v1`, TXT uses `plain-text/text-v1`, and the chunker version is `structured-v2`.

- [ ] **Step 2: Run tests and verify RED**

Run: `.venv/Scripts/python.exe -m pytest tests/test_a1_pipeline.py tests/test_mineru_parser.py tests/test_generation_reuse.py -q`

Expected: canonical type and parser snapshot assertions fail.

- [ ] **Step 3: Implement dispatch and snapshots**

In `parse_task_document`, dispatch `md` to `MarkdownDocumentParser` and `txt` to `PlainTextDocumentParser`; retain sub-PDF slicing and the injected MinerU adapter for `pdf`. In `build_config_snapshot`, persist the selected parser name/version/config rather than writing `utf8-text` for both formats.

Update MinerU mappings:

```python
CANONICAL_TYPES = {
    "text": "paragraph",
    "title": "heading",
    "heading": "heading",
    "table": "table",
    "image": "image",
    "figure": "image",
    "list": "list_item",
    "code": "code",
    "quote": "quote",
}
```

Preserve the raw MinerU type in metadata for traceability.

- [ ] **Step 4: Run dispatch and pipeline tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_a1_pipeline.py tests/test_mineru_parser.py tests/test_generation_reuse.py -q`

Expected: all pass.

### Task 5: Upgrade the shared structured chunker to canonical types

**Files:**
- Modify: `app/rag/structured_chunker.py`
- Modify: `tests/test_structured_chunker.py`

- [ ] **Step 1: Write failing canonical, code, and quote tests**

```python
def test_canonical_heading_and_paragraph_share_section_context() -> None:
    result = StructuredChunker(chunk_size=100, overlap=0).split([
        block(0, "heading", "Guide", level=1),
        block(1, "paragraph", "Body text."),
    ])
    assert result[0].text == "Guide\nBody text."
    assert result[0].metadata["section_path"] == ["Guide"]


def test_code_and_quote_are_hard_structural_regions() -> None:
    result = StructuredChunker(chunk_size=100, overlap=0).split([
        block(0, "heading", "Guide", level=1),
        block(1, "code", "print('ok')", language="python"),
        block(2, "quote", "Keep power connected."),
    ])
    assert [chunk.metadata["chunk_region"] for chunk in result] == ["code", "quote"]
    assert result[0].metadata["language"] == "python"
```

- [ ] **Step 2: Run and verify RED**

Run: `.venv/Scripts/python.exe -m pytest tests/test_structured_chunker.py -q`

Expected: canonical types and code/quote region assertions fail.

- [ ] **Step 3: Implement canonical analysis and region handlers**

Set `strategy_version = "structured-v2"`. `_analyze` must accept both canonical and legacy names:

```python
type_aliases = {
    "title": "heading",
    "text": "paragraph",
    "list": "list_item",
}
```

Add hard-boundary handlers for `code` and `quote`. Code overflow splits only on logical lines and token fallback; quote overflow uses paragraph/sentence recursion. Both include the current heading prefix and source blocks.

- [ ] **Step 4: Run structured and legacy tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_structured_chunker.py tests/test_token_chunker.py -q`

Expected: all pass, including legacy input tests.

### Task 6: Implement structure-aware overlap

**Files:**
- Modify: `app/rag/structured_chunker.py`
- Modify: `tests/test_structured_chunker.py`

- [ ] **Step 1: Write failing overlap tests**

```python
def test_text_overlap_reuses_complete_tail_units_within_same_section() -> None:
    result = StructuredChunker(chunk_size=14, overlap=4).split([
        block(0, "heading", "Guide", level=1),
        block(1, "paragraph", "First sentence. Second sentence. Third sentence."),
    ])
    assert len(result) > 1
    assert result[1].metadata["overlap_token_count"] > 0
    assert result[0].metadata["section_path"] == result[1].metadata["section_path"]


def test_overlap_does_not_cross_hard_table_boundary() -> None:
    result = StructuredChunker(chunk_size=12, overlap=4).split([
        block(0, "paragraph", "Before table sentence."),
        block(1, "table", "| A | B |\n| --- | --- |\n| x | y |"),
    ])
    table = next(chunk for chunk in result if chunk.metadata["chunk_region"] == "table")
    assert "Before table" not in table.text
    assert table.metadata["overlap_token_count"] == 0
```

- [ ] **Step 2: Run and verify RED**

Run: `.venv/Scripts/python.exe -m pytest tests/test_structured_chunker.py -q`

Expected: missing or zero overlap metadata on adjacent text chunks.

- [ ] **Step 3: Implement overlap at the fragment packing layer**

Represent text/list fragment candidates as structural units before creating chunks. When a new chunk is started inside the same region and section, prepend as many complete trailing units as fit within `overlap`, then enforce the total `chunk_size`. Use token tails only when one unit itself is larger than the overlap budget. Set `overlap_token_count` on every chunk, including zero for hard-boundary regions.

- [ ] **Step 4: Run structured tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_structured_chunker.py -q`

Expected: all pass and every chunk exposes deterministic overlap metadata.

- [ ] **Step 5: Commit chunker v2**

```powershell
git add -- app/rag/document_parser.py app/rag/mineru_parser.py app/rag/run_creation.py app/rag/structured_chunker.py tests/test_a1_pipeline.py tests/test_mineru_parser.py tests/test_generation_reuse.py tests/test_structured_chunker.py
git commit -m "feat: add canonical structured chunking v2"
```

### Task 7: Preserve line provenance through embedding and storage

**Files:**
- Modify: `app/rag/task_processor.py`
- Modify: `tests/test_task_processor.py`
- Modify: `tests/test_offline_ingestion_acceptance.py`

- [ ] **Step 1: Write failing line provenance tests**

```python
def test_chunk_payloads_store_line_range_for_text_documents() -> None:
    blocks = [{
        "block_id": "block-0000",
        "block_index": 0,
        "block_type": "paragraph",
        "page_number": None,
        "line_start": 3,
        "line_end": 5,
        "text": "Body",
        "metadata": {},
    }]
    payloads = chunk_source_payloads(
        blocks,
        document_id="doc",
        task_id="task",
        generation_id="run",
        parse_fingerprint="fp",
        embedding=[[1.0, 2.0]],
    )
    metadata = payloads[0][1]["metadata"]
    assert metadata["line_start"] == 3
    assert metadata["line_end"] == 5
```

Add a Worker acceptance test that parses Markdown, embeds structured chunk text, and stores `source_format="md"` plus line ranges.

- [ ] **Step 2: Run and verify RED**

Run: `.venv/Scripts/python.exe -m pytest tests/test_task_processor.py tests/test_offline_ingestion_acceptance.py -q`

Expected: line metadata assertions fail.

- [ ] **Step 3: Implement source metadata propagation**

When normalizing block dictionaries, populate `line_start` and `line_end`. For each chunk, compute the minimum and maximum non-null lines across referenced blocks and add them to metadata together with `source_format`. Keep top-level page fields unchanged for backward compatibility.

- [ ] **Step 4: Run integration tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_task_processor.py tests/test_offline_ingestion_acceptance.py tests/test_a1_pipeline.py -q`

Expected: all pass.

### Task 8: Documentation, regression checks, and final verification

**Files:**
- Modify: `README.md`
- Modify: `docs/superpowers/specs/2026-11-01-multi-format-document-parsing-chunking-design.md` only if implementation reveals a necessary correction.

- [ ] **Step 1: Document the actual parser routing**

Add a concise README section showing:

```text
PDF -> MinerU -> canonical blocks
MD  -> markdown-it-py -> canonical blocks
TXT -> conservative text parser -> canonical blocks
canonical blocks -> StructuredChunker v2 -> embeddings -> Elasticsearch
```

State that upgrading the strategy requires reparse and that Markdown tables require the enabled table rule.

- [ ] **Step 2: Run format-focused test suite**

Run:

```powershell
.venv/Scripts/python.exe -m pytest tests/test_document_models.py tests/test_markdown_parser.py tests/test_text_parser.py tests/test_mineru_parser.py tests/test_structured_chunker.py tests/test_task_processor.py tests/test_a1_pipeline.py tests/test_offline_ingestion_acceptance.py -q
```

Expected: all pass.

- [ ] **Step 3: Run the complete suite**

Run: `.venv/Scripts/python.exe -m pytest -q`

Expected: all tests pass; existing environment-dependent tests may remain skipped.

- [ ] **Step 4: Verify repository quality**

Run:

```powershell
git diff --check
git status --short
```

Expected: no whitespace errors; only the intended spec, plan, source, test, and README changes are present.

- [ ] **Step 5: Commit implementation and documentation**

```powershell
git add -- README.md app/rag/task_processor.py tests/test_task_processor.py tests/test_offline_ingestion_acceptance.py
git commit -m "feat: preserve multi-format chunk provenance"
```

Keep the spec and plan uncommitted unless the user explicitly asks to commit them.

