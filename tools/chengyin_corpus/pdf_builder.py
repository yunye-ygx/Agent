"""Build polished A4 PDFs from the Chengyin Markdown PDF sources.

The builder is intentionally strict: a source that misses required metadata,
the synthetic-corpus declaration or a stable Section ID fails instead of
producing a PDF that cannot be audited.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[2]
APPROVED_OUTPUT_ROOT = ROOT / "output" / "pdf" / "chengyin-enterprise-v2"
APPROVED_OUTPUT_LABEL = "output/pdf/chengyin-enterprise-v2"
CORPUS_DIR = ROOT / "docs" / "knowledge" / "chengyin-enterprise-v2"

DECLARATION = (
    "本资料属于原创合成企业语料，用于 Agent、RAG 与评测系统开发，"
    "不代表真实企业、产品或服务承诺。"
)

REQUIRED_METADATA = (
    "文档编号",
    "文档标题",
    "版本",
    "状态",
    "生效日期",
    "归口部门",
    "适用对象",
    "保密级别",
    "替代版本",
    "复审周期",
)

FONT_CANDIDATES = (
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/msyhbd.ttc"),
    Path("C:/Windows/Fonts/simhei.ttf"),
    Path("C:/Windows/Fonts/simsun.ttc"),
    Path("C:/Windows/Fonts/Deng.ttf"),
    Path("C:/Windows/Fonts/STSONG.TTF"),
)

DOCUMENT_ID_PATTERN = re.compile(r"^CY-[A-Z]{3}-\d{3}$")
SECTION_HEADING_PATTERN = re.compile(
    r"^(#{2,4})\s+(?P<section>CY-[A-Z]{3}-\d{3}-S\d+(?:-\d+)*)\s+(?P<title>.+)$"
)
H1_PATTERN = re.compile(r"^#\s+(?P<body>.+)$")
METADATA_PATTERN = re.compile(r"^(?P<label>[^：:]{2,8})[：:]\s*(?P<value>.+)$")
SECTION_ID_PATTERN = re.compile(r"CY-[A-Z]{3}-\d{3}-S\d+(?:-\d+)*")
VERSION_PATTERN = re.compile(r"(\d+\.\d+(?:\.\d+)?)")

FONT_NAME = "ChengyinCJK"
_FONT_REGISTERED = False


class PdfSourceError(ValueError):
    """Raised when a PDF source or builder request violates the contract."""


@dataclass(frozen=True)
class PdfBlock:
    kind: str
    text: str = ""
    items: tuple[str, ...] = ()
    rows: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True)
class PdfSection:
    section_id: str
    title: str
    level: int
    blocks: tuple[PdfBlock, ...]


@dataclass(frozen=True)
class PdfDocument:
    document_id: str
    title: str
    version: str
    metadata: tuple[tuple[str, str], ...]
    declaration: str
    sections: tuple[PdfSection, ...] = field(default_factory=tuple)

    def meta(self, label: str) -> str:
        values = dict(self.metadata)
        if label not in values:
            raise PdfSourceError(f"缺少必需元数据字段：{label}")
        return values[label]


@dataclass(frozen=True)
class ExtractedPdfContract:
    page_count: int
    document_id: str | None
    version: str | None
    section_ids: tuple[str, ...]
    text_length: int
    has_declaration: bool


def discover_chinese_font(candidates: tuple[Path, ...] | list[Path] | None = None) -> Path:
    """Return a readable CJK-capable font file or raise with the checked paths."""
    checked = tuple(candidates) if candidates is not None else FONT_CANDIDATES
    for path in checked:
        candidate = Path(path)
        try:
            if candidate.is_file() and candidate.stat().st_size > 0:
                return candidate
        except OSError:
            continue
    listing = "\n".join(f"  - {path}" for path in checked)
    raise RuntimeError(f"未找到可用的中文字体，已检查以下路径：\n{listing}")


def parse_pdf_source(path: str | Path) -> PdfDocument:
    source_path = Path(path)
    if not source_path.is_file():
        raise PdfSourceError(f"PDF 源文件不存在：{source_path}")
    text = source_path.read_text(encoding="utf-8")

    document_id, title = _parse_title(text, source_path)
    metadata = _parse_metadata(text)
    declaration = DECLARATION if _normalise(text).find(_normalise(DECLARATION)) >= 0 else ""
    if not declaration:
        raise PdfSourceError(f"{source_path.name} 缺少合成语料声明")
    sections = _parse_sections(text)
    if not sections:
        raise PdfSourceError(f"{source_path.name} 没有任何 Section ID 章节")

    declared_id = dict(metadata)["文档编号"]
    if declared_id != document_id:
        raise PdfSourceError(
            f"{source_path.name} 的标题文档编号 {document_id} 与元数据 {declared_id} 不一致"
        )

    return PdfDocument(
        document_id=document_id,
        title=title,
        version=dict(metadata)["版本"],
        metadata=tuple((label, value) for label, value in metadata),
        declaration=declaration,
        sections=tuple(sections),
    )


def build_pdf(document: PdfDocument, output: str | Path, font_path: str | Path) -> Path:
    """Render the complete PDF and return the resolved output path."""
    output_path = Path(output).resolve()
    approved = APPROVED_OUTPUT_ROOT.resolve()
    if approved not in output_path.parents:
        raise ValueError(f"输出路径必须位于 {APPROVED_OUTPUT_LABEL}，实际为 {output_path}")
    if output_path.suffix.lower() != ".pdf":
        raise ValueError("输出文件扩展名必须是 .pdf")
    for label in REQUIRED_METADATA:
        document.meta(label)

    font_file = Path(font_path)
    if not font_file.is_file():
        raise PdfSourceError(f"字体文件不存在：{font_file}")
    _register_font(font_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    styles = _build_styles()
    template = _PdfDocTemplate(
        str(output_path),
        document=document,
        styles=styles,
        leftMargin=22 * mm,
        rightMargin=22 * mm,
        topMargin=24 * mm,
        bottomMargin=22 * mm,
        title=f"{document.document_id} {document.title}",
        author=document.meta("归口部门"),
        subject=document.title,
    )
    template.multiBuild(_build_story(document, styles))
    return output_path


def extract_pdf_contract(path: str | Path) -> ExtractedPdfContract:
    reader = PdfReader(str(path))
    pages = [page.extract_text() or "" for page in reader.pages]
    text = "\n".join(pages)
    normalised = _normalise(text)

    document_match = re.search(r"CY-[A-Z]{3}-\d{3}", text)
    version = None
    version_match = re.search(r"版本\s*[：:]?\s*v?(\d+\.\d+(?:\.\d+)?)", text)
    if version_match:
        version = version_match.group(1)
    else:
        fallback = re.search(r"\bv(\d+\.\d+(?:\.\d+)?)\b", text)
        if fallback:
            version = fallback.group(1)

    section_ids: list[str] = []
    for match in SECTION_ID_PATTERN.finditer(text):
        if match.group(0) not in section_ids:
            section_ids.append(match.group(0))

    return ExtractedPdfContract(
        page_count=len(reader.pages),
        document_id=document_match.group(0) if document_match else None,
        version=version,
        section_ids=tuple(section_ids),
        text_length=len(normalised),
        has_declaration=_normalise(DECLARATION) in normalised,
    )


# ---------------------------------------------------------------------------
# parsing helpers
# ---------------------------------------------------------------------------


def _normalise(value: str) -> str:
    return "".join(value.split())


def _parse_title(text: str, source_path: Path) -> tuple[str, str]:
    for line in text.splitlines():
        match = H1_PATTERN.match(line.strip())
        if not match:
            continue
        body = match.group("body").strip()
        parts = body.split(maxsplit=1)
        if not parts or not DOCUMENT_ID_PATTERN.fullmatch(parts[0]):
            raise PdfSourceError(f"{source_path.name} 的一级标题缺少合法文档编号：{body}")
        title = parts[1].strip() if len(parts) > 1 else ""
        if not title:
            raise PdfSourceError(f"{source_path.name} 的一级标题缺少文档标题")
        return parts[0], title
    raise PdfSourceError(f"{source_path.name} 缺少一级标题")


def _parse_metadata(text: str) -> list[tuple[str, str]]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        match = METADATA_PATTERN.match(stripped)
        if not match:
            continue
        label = match.group("label").strip()
        if label in REQUIRED_METADATA and label not in values:
            values[label] = match.group("value").strip()
    for label in REQUIRED_METADATA:
        if label not in values:
            raise PdfSourceError(f"缺少必需元数据字段：{label}")
    return [(label, values[label]) for label in REQUIRED_METADATA]


def _parse_sections(text: str) -> list[PdfSection]:
    sections: list[PdfSection] = []
    seen: set[str] = set()
    current: tuple[int, str, str] | None = None
    body: list[str] = []

    def flush() -> None:
        if current is None:
            return
        level, section_id, title = current
        sections.append(
            PdfSection(
                section_id=section_id,
                title=title,
                level=level,
                blocks=tuple(_parse_blocks(body)),
            )
        )

    for line in text.splitlines():
        stripped = line.rstrip()
        match = SECTION_HEADING_PATTERN.match(stripped.strip())
        if match:
            section_id = match.group("section")
            if section_id in seen:
                raise PdfSourceError(f"重复的 Section ID：{section_id}")
            seen.add(section_id)
            flush()
            current = (len(match.group(1)) - 1, section_id, match.group("title").strip())
            body = []
            continue
        if current is not None:
            body.append(stripped)
    flush()
    return sections


def _parse_blocks(lines: list[str]) -> list[PdfBlock]:
    blocks: list[PdfBlock] = []
    index = 0
    total = len(lines)
    while index < total:
        stripped = lines[index].strip()
        if not stripped:
            index += 1
            continue

        if stripped.startswith("|"):
            rows: list[tuple[str, ...]] = []
            while index < total and lines[index].strip().startswith("|"):
                cells = _split_row(lines[index].strip())
                if cells and not all(set(cell) <= {"-", ":", " "} for cell in cells):
                    rows.append(cells)
                index += 1
            if rows:
                width = max(len(row) for row in rows)
                padded = tuple(
                    tuple(list(row) + [""] * (width - len(row))) for row in rows
                )
                blocks.append(PdfBlock("table", rows=padded))
            continue

        if stripped.startswith(("- ", "* ")):
            items: list[str] = []
            while index < total and lines[index].strip().startswith(("- ", "* ")):
                items.append(lines[index].strip()[2:].strip())
                index += 1
            blocks.append(PdfBlock("bullets", items=tuple(items)))
            continue

        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while index < total and re.match(r"^\d+\.\s+", lines[index].strip()):
                items.append(re.sub(r"^\d+\.\s+", "", lines[index].strip()))
                index += 1
            blocks.append(PdfBlock("numbered", items=tuple(items)))
            continue

        if re.match(r"^#{3,4}\s+", stripped):
            blocks.append(
                PdfBlock("subheading", text=re.sub(r"^#{3,4}\s+", "", stripped).strip())
            )
            index += 1
            continue

        paragraph: list[str] = []
        while index < total:
            candidate = lines[index].strip()
            if (
                not candidate
                or candidate.startswith(("|", "- ", "* "))
                or re.match(r"^\d+\.\s+", candidate)
                or re.match(r"^#{1,4}\s+", candidate)
            ):
                break
            paragraph.append(candidate.lstrip("> ").strip())
            index += 1
        joined = "".join(paragraph).strip()
        if joined:
            blocks.append(PdfBlock("paragraph", text=joined))
    return blocks


def _split_row(line: str) -> tuple[str, ...]:
    inner = line.strip().removeprefix("|").removesuffix("|")
    return tuple(cell.strip().replace("\\|", "|") for cell in inner.split("|"))


# ---------------------------------------------------------------------------
# layout
# ---------------------------------------------------------------------------


def _register_font(font_path: Path) -> None:
    global _FONT_REGISTERED
    if _FONT_REGISTERED:
        return
    if font_path.suffix.lower() == ".ttc":
        font = TTFont(FONT_NAME, str(font_path), subfontIndex=0)
    else:
        font = TTFont(FONT_NAME, str(font_path))
    pdfmetrics.registerFont(font)
    _FONT_REGISTERED = True


def _build_styles() -> dict[str, ParagraphStyle]:
    base = ParagraphStyle(
        "ChengyinBody",
        fontName=FONT_NAME,
        fontSize=10.5,
        leading=17,
        spaceAfter=6,
        firstLineIndent=0,
        wordWrap="CJK",
        allowWidows=0,
        allowOrphans=0,
    )
    return {
        "cover_title": ParagraphStyle(
            "ChengyinCoverTitle",
            parent=base,
            fontSize=24,
            leading=34,
            alignment=1,
            spaceAfter=12,
        ),
        "cover_id": ParagraphStyle(
            "ChengyinCoverId", parent=base, fontSize=14, leading=22, alignment=1
        ),
        "cover_meta": ParagraphStyle("ChengyinCoverMeta", parent=base, fontSize=10, leading=16),
        "toc_heading": ParagraphStyle(
            "ChengyinTocHeading", parent=base, fontSize=16, leading=24, spaceAfter=10
        ),
        "section": ParagraphStyle(
            "ChengyinSection",
            parent=base,
            fontSize=14,
            leading=22,
            spaceBefore=12,
            spaceAfter=6,
            keepWithNext=1,
        ),
        "subheading": ParagraphStyle(
            "ChengyinSubheading",
            parent=base,
            fontSize=11.5,
            leading=18,
            spaceBefore=6,
            keepWithNext=1,
        ),
        "body": base,
        "list": ParagraphStyle("ChengyinList", parent=base, leftIndent=12, spaceAfter=3),
        "table_cell": ParagraphStyle(
            "ChengyinCell", parent=base, fontSize=9, leading=13, spaceAfter=0
        ),
        "table_header": ParagraphStyle(
            "ChengyinCellHeader",
            parent=base,
            fontSize=9,
            leading=13,
            spaceAfter=0,
            textColor=colors.white,
        ),
    }


class _PdfDocTemplate(BaseDocTemplate):
    def __init__(self, filename: str, *, document: PdfDocument, styles: dict, **kwargs):
        super().__init__(filename, **kwargs)
        self.corpus_document = document
        self.corpus_styles = styles
        self._toc_counter = 0
        frame = Frame(
            self.leftMargin,
            self.bottomMargin,
            self.width,
            self.height,
            id="body",
            leftPadding=0,
            rightPadding=0,
            topPadding=0,
            bottomPadding=0,
        )
        cover_frame = Frame(
            self.leftMargin,
            self.bottomMargin,
            self.width,
            self.height,
            id="cover",
            leftPadding=0,
            rightPadding=0,
            topPadding=0,
            bottomPadding=0,
        )
        self.addPageTemplates(
            [
                PageTemplate(id="cover", frames=[cover_frame], onPage=self._draw_cover_chrome),
                PageTemplate(id="body", frames=[frame], onPage=self._draw_page_chrome),
            ]
        )

    def afterFlowable(self, flowable) -> None:
        if isinstance(flowable, Paragraph) and flowable.style.name == "ChengyinSection":
            text = flowable.getPlainText()
            # A stable key keeps multiBuild idempotent across passes; an
            # incrementing counter would never converge.
            key = "sec-" + text.split(maxsplit=1)[0]
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(text, key, level=0, closed=False)
            self.notify("TOCEntry", (0, text, self.page, key))

    def _draw_cover_chrome(self, canvas, doc) -> None:
        canvas.saveState()
        width, _height = A4
        canvas.setStrokeColor(colors.HexColor("#1F3A5F"))
        canvas.setLineWidth(2)
        canvas.line(22 * mm, 40 * mm, width - 22 * mm, 40 * mm)
        canvas.setFont(FONT_NAME, 8)
        canvas.setFillColor(colors.HexColor("#555555"))
        canvas.drawString(
            22 * mm,
            30 * mm,
            f"{self.corpus_document.document_id} v{self.corpus_document.version}",
        )
        canvas.restoreState()

    def _draw_page_chrome(self, canvas, doc) -> None:
        canvas.saveState()
        width, height = A4
        document = self.corpus_document
        canvas.setStrokeColor(colors.HexColor("#1F3A5F"))
        canvas.setLineWidth(0.8)
        canvas.line(22 * mm, height - 18 * mm, width - 22 * mm, height - 18 * mm)
        canvas.setFont(FONT_NAME, 8)
        canvas.setFillColor(colors.HexColor("#1F3A5F"))
        canvas.drawString(22 * mm, height - 15 * mm, f"{document.document_id} v{document.version}")
        canvas.drawRightString(width - 22 * mm, height - 15 * mm, document.title)
        canvas.setStrokeColor(colors.HexColor("#AAAAAA"))
        canvas.line(22 * mm, 16 * mm, width - 22 * mm, 16 * mm)
        canvas.setFont(FONT_NAME, 6.5)
        canvas.setFillColor(colors.HexColor("#555555"))
        canvas.drawString(22 * mm, 12 * mm, DECLARATION)
        canvas.setFont(FONT_NAME, 8)
        canvas.drawRightString(width - 22 * mm, 12 * mm, f"第 {doc.page} 页")
        canvas.restoreState()


def _build_story(document: PdfDocument, styles: dict) -> list:
    story: list = [NextPageTemplate("cover")]
    story.append(Spacer(1, 40 * mm))
    story.append(Paragraph(escape(document.meta("文档标题")), styles["cover_title"]))
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(escape(document.document_id), styles["cover_id"]))
    story.append(Spacer(1, 4 * mm))
    story.append(
        Paragraph(
            escape(f"版本 {document.version}    状态 {document.meta('状态')}"),
            styles["cover_id"],
        )
    )
    story.append(Spacer(1, 14 * mm))

    cover_rows = [
        [Paragraph(escape(label), styles["cover_meta"]), Paragraph(escape(value), styles["cover_meta"])]
        for label, value in document.metadata
    ]
    cover_table = Table(cover_rows, colWidths=[38 * mm, 110 * mm], hAlign="CENTER")
    cover_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDDDDD")),
            ]
        )
    )
    story.append(cover_table)
    story.append(Spacer(1, 16 * mm))
    story.append(Paragraph(escape(DECLARATION), styles["cover_meta"]))

    story.append(NextPageTemplate("body"))
    story.append(PageBreak())
    story.append(Paragraph("目录", styles["toc_heading"]))
    toc = TableOfContents()
    toc.levelStyles = [ParagraphStyle("TOCEntry", fontName=FONT_NAME, fontSize=10, leading=18)]
    story.append(toc)
    story.append(PageBreak())

    for section in document.sections:
        heading = Paragraph(
            escape(f"{section.section_id} {section.title}"), styles["section"]
        )
        story.append(heading)
        for block in section.blocks:
            story.append(_render_block(block, styles))
    return story


def _render_block(block: PdfBlock, styles: dict) -> object:
    if block.kind == "paragraph":
        return Paragraph(escape(block.text), styles["body"])
    if block.kind == "subheading":
        return Paragraph(escape(block.text), styles["subheading"])
    if block.kind == "bullets":
        rows = [[Paragraph(escape("• " + item), styles["list"])] for item in block.items]
        table = Table(rows, colWidths=[160 * mm])
        table.setStyle(
            TableStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 1),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ]
            )
        )
        return table
    if block.kind == "numbered":
        rows = [
            [Paragraph(escape(str(index + 1)), styles["list"]), Paragraph(escape(item), styles["list"])]
            for index, item in enumerate(block.items)
        ]
        table = Table(rows, colWidths=[8 * mm, 152 * mm])
        table.setStyle(
            TableStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 1),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ]
            )
        )
        return table
    if block.kind == "table":
        return _render_table(block, styles)
    return Spacer(1, 1)


def _render_table(block: PdfBlock, styles: dict) -> Table:
    rows = list(block.rows)
    if not rows:
        return Table([[""]])
    columns = len(rows[0])
    available = A4[0] - 44 * mm
    widths = [available / columns] * columns
    data = []
    for row_index, row in enumerate(rows):
        style = styles["table_header"] if row_index == 0 else styles["table_cell"]
        data.append([Paragraph(escape(cell), style) for cell in row])
    table = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3A5F")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#8899AA")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return KeepTogether([table, Spacer(1, 4)])


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_all(output_root: str | Path | None = None) -> list[Path]:
    from tools.chengyin_corpus.contracts import load_corpus_spec

    spec = load_corpus_spec(CORPUS_DIR / "corpus-spec.json")
    global APPROVED_OUTPUT_ROOT
    if output_root is not None:
        APPROVED_OUTPUT_ROOT = Path(output_root)
    font = discover_chinese_font()
    produced: list[Path] = []
    for document_spec in spec.documents:
        if not document_spec.is_pdf or not document_spec.source_path:
            continue
        source = ROOT / document_spec.source_path
        document = parse_pdf_source(source)
        if document.document_id != document_spec.document_id:
            raise PdfSourceError(
                f"{source.name} 文档编号 {document.document_id} 与契约 "
                f"{document_spec.document_id} 不一致"
            )
        if document.version != document_spec.version:
            raise PdfSourceError(
                f"{source.name} 版本 {document.version} 与契约 {document_spec.version} 不一致"
            )
        missing = [
            section_id
            for section_id in document_spec.required_section_ids
            if section_id not in {section.section_id for section in document.sections}
        ]
        if missing:
            raise PdfSourceError(f"{source.name} 缺少契约声明的 Section ID：{missing}")
        target = ROOT / document_spec.final_path
        produced.append(build_pdf(document, target, font))
    return produced


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chengyin corpus PDF builder")
    subparsers = parser.add_subparsers(dest="command", required=True)
    build_parser = subparsers.add_parser("build-all", help="build every PDF final file")
    build_parser.add_argument("--output-root", default=None)
    subparsers.add_parser("verify", help="verify extracted contracts for every PDF")
    args = parser.parse_args(argv)

    if args.command == "build-all":
        produced = build_all(args.output_root)
        for path in produced:
            contract = extract_pdf_contract(path)
            print(
                json.dumps(
                    {
                        "path": str(path.relative_to(ROOT)).replace("\\", "/"),
                        "pages": contract.page_count,
                        "text_length": contract.text_length,
                        "sections": len(contract.section_ids),
                        "has_declaration": contract.has_declaration,
                    },
                    ensure_ascii=False,
                )
            )
        return 0

    from tools.chengyin_corpus.contracts import load_corpus_spec

    spec = load_corpus_spec(CORPUS_DIR / "corpus-spec.json")
    failures = 0
    for document_spec in spec.documents:
        if not document_spec.is_pdf:
            continue
        path = ROOT / document_spec.final_path
        if not path.is_file():
            print(f"MISSING {document_spec.final_path}", file=sys.stderr)
            failures += 1
            continue
        contract = extract_pdf_contract(path)
        missing = [
            section_id
            for section_id in document_spec.required_section_ids
            if section_id not in contract.section_ids
        ]
        ok = (
            not missing
            and contract.document_id == document_spec.document_id
            and contract.version == document_spec.version
            and contract.has_declaration
            and contract.text_length >= document_spec.minimum_non_whitespace_chars
        )
        print(
            json.dumps(
                {
                    "document_id": document_spec.document_id,
                    "pages": contract.page_count,
                    "missing_sections": missing,
                    "ok": ok,
                },
                ensure_ascii=False,
            )
        )
        if not ok:
            failures += 1
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())