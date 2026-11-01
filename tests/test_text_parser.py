import pytest

from app.rag.text_parser import PlainTextDocumentParser


def test_text_parser_uses_conservative_structure_and_line_spans() -> None:
    source = "NX200 故障处理\n\n设备无法联网。\n请检查连接。\n\n1. 检查网线\n2. 重启设备\n"
    parsed = PlainTextDocumentParser().parse("guide.txt", source.encode())

    assert [block.block_type for block in parsed.blocks] == [
        "heading",
        "paragraph",
        "list_item",
        "list_item",
    ]
    assert parsed.blocks[0].metadata == {
        "source_format": "txt",
        "level": 1,
        "inferred": True,
    }
    assert parsed.blocks[1].text == "设备无法联网。\n请检查连接。"
    assert (parsed.blocks[1].line_start, parsed.blocks[1].line_end) == (3, 4)


def test_text_parser_keeps_ambiguous_short_content_as_paragraph() -> None:
    parsed = PlainTextDocumentParser().parse("note.txt", "请重启设备\n".encode())

    assert parsed.blocks[0].block_type == "paragraph"
    assert parsed.blocks[0].metadata["source_format"] == "txt"


def test_text_parser_rejects_invalid_utf8_and_empty_documents() -> None:
    parser = PlainTextDocumentParser()

    with pytest.raises(ValueError, match="UTF-8"):
        parser.parse("bad.txt", b"\xff")
    with pytest.raises(ValueError, match="不能为空"):
        parser.parse("empty.txt", b"\n\n")
