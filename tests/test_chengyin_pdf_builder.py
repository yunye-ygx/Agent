"""Tests for the ReportLab PDF builder used by the Chengyin corpus."""

from __future__ import annotations

from pathlib import Path

import pytest
from pypdf import PdfReader

from tools.chengyin_corpus import pdf_builder
from tools.chengyin_corpus.pdf_builder import (
    PdfSourceError,
    build_pdf,
    discover_chinese_font,
    extract_pdf_contract,
    parse_pdf_source,
)

ROOT = Path(__file__).resolve().parents[1]
DECLARATION = (
    "本资料属于原创合成企业语料，用于 Agent、RAG 与评测系统开发，"
    "不代表真实企业、产品或服务承诺。"
)

MINIMAL_SOURCE = f"""# CY-TST-001 测试用最小文档

文档编号：CY-TST-001
文档标题：测试用最小文档
版本：0.1
状态：生效
生效日期：2026-01-01
归口部门：测试部
适用对象：测试人员
保密级别：公开
替代版本：无
复审周期：12 个月

> {DECLARATION}

## CY-TST-001-S1 适用范围

本段用于验证 PDF 构建器能够渲染中文正文，并保证段落可以自动换行。本段同时用于验证页脚与页码是否正常生成。

## CY-TST-001-S2 不适用与升级条件

本段用于验证第二个章节的标题层级与正文间距是否正常。
"""


def _write(tmp_path: Path, text: str, name: str = "CY-TST-001.md") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture()
def approved_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "output" / "pdf" / "chengyin-enterprise-v2"
    target.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(pdf_builder, "APPROVED_OUTPUT_ROOT", target)
    return target


def test_discover_chinese_font_returns_readable_file() -> None:
    font = discover_chinese_font()
    assert font.is_file()
    assert font.stat().st_size > 0


def test_discover_chinese_font_reports_checked_paths(tmp_path: Path) -> None:
    missing = tmp_path / "missing-font.ttf"
    with pytest.raises(RuntimeError) as error:
        discover_chinese_font(candidates=[missing])
    assert str(missing) in str(error.value)


def test_parse_reads_metadata_heading_and_declaration(tmp_path: Path) -> None:
    document = parse_pdf_source(_write(tmp_path, MINIMAL_SOURCE))
    assert document.document_id == "CY-TST-001"
    assert document.version == "0.1"
    assert dict(document.metadata)["文档标题"] == "测试用最小文档"
    assert document.declaration == DECLARATION
    assert [section.section_id for section in document.sections] == [
        "CY-TST-001-S1",
        "CY-TST-001-S2",
    ]


def test_parse_rejects_missing_required_metadata(tmp_path: Path) -> None:
    source = MINIMAL_SOURCE.replace("版本：0.1\n", "")
    with pytest.raises(PdfSourceError, match="版本"):
        parse_pdf_source(_write(tmp_path, source))


def test_parse_rejects_missing_declaration(tmp_path: Path) -> None:
    source = MINIMAL_SOURCE.replace(DECLARATION, "本文件为测试文件。")
    with pytest.raises(PdfSourceError, match="声明"):
        parse_pdf_source(_write(tmp_path, source))


def test_parse_rejects_duplicate_section_ids(tmp_path: Path) -> None:
    source = MINIMAL_SOURCE.replace(
        "## CY-TST-001-S2 不适用与升级条件", "## CY-TST-001-S1 重复章节"
    )
    with pytest.raises(PdfSourceError, match="重复"):
        parse_pdf_source(_write(tmp_path, source))


def test_parse_rejects_unknown_document_id(tmp_path: Path) -> None:
    source = MINIMAL_SOURCE.replace("CY-TST-001", "TST-001")
    with pytest.raises(PdfSourceError):
        parse_pdf_source(_write(tmp_path, source))


def test_build_renders_a_readable_pdf(
    tmp_path: Path, approved_root: Path
) -> None:
    document = parse_pdf_source(_write(tmp_path, MINIMAL_SOURCE))
    output = build_pdf(document, approved_root / "CY-TST-001.pdf", discover_chinese_font())

    assert output.is_file()
    assert output.suffix == ".pdf"
    assert len(PdfReader(str(output)).pages) >= 1


def test_build_rejects_output_outside_approved_directory(
    tmp_path: Path, approved_root: Path
) -> None:
    document = parse_pdf_source(_write(tmp_path, MINIMAL_SOURCE))
    outside = tmp_path / "elsewhere" / "CY-TST-001.pdf"
    outside.parent.mkdir(parents=True, exist_ok=True)
    with pytest.raises(ValueError, match="output/pdf/chengyin-enterprise-v2"):
        build_pdf(document, outside, discover_chinese_font())


def test_extract_pdf_contract_returns_metadata_and_sections(
    tmp_path: Path, approved_root: Path
) -> None:
    document = parse_pdf_source(_write(tmp_path, MINIMAL_SOURCE))
    output = build_pdf(document, approved_root / "CY-TST-001.pdf", discover_chinese_font())

    contract = extract_pdf_contract(output)
    assert contract.page_count >= 1
    assert contract.document_id == "CY-TST-001"
    assert contract.version == "0.1"
    assert contract.section_ids == ("CY-TST-001-S1", "CY-TST-001-S2")
    assert contract.has_declaration is True
    assert contract.text_length > 0


def test_build_is_deterministic_in_page_count(
    tmp_path: Path, approved_root: Path
) -> None:
    document = parse_pdf_source(_write(tmp_path, MINIMAL_SOURCE))
    first = build_pdf(document, approved_root / "a.pdf", discover_chinese_font())
    second = build_pdf(document, approved_root / "b.pdf", discover_chinese_font())
    assert len(PdfReader(str(first)).pages) == len(PdfReader(str(second)).pages)