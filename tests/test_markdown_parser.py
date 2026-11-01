import pytest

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
        "heading",
        "paragraph",
        "heading",
        "list_item",
        "list_item",
        "table",
        "code",
        "quote",
    ]
    assert parsed.blocks[0].metadata["level"] == 1
    assert parsed.blocks[3].metadata == {
        "source_format": "md",
        "list_level": 1,
        "ordered": True,
        "ordinal": 1,
        "marker": "1.",
    }
    assert parsed.blocks[4].metadata["list_level"] == 2
    assert parsed.blocks[5].metadata["columns"] == ["State", "Action"]
    assert parsed.blocks[5].metadata["rows"] == [["Red", "Restart"]]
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
    assert block.metadata["source_format"] == "md"


def test_markdown_parser_rejects_invalid_utf8_and_empty_documents() -> None:
    parser = MarkdownDocumentParser()

    with pytest.raises(ValueError, match="UTF-8"):
        parser.parse("bad.md", b"\xff")
    with pytest.raises(ValueError, match="不能为空"):
        parser.parse("empty.md", b"\n\n")
