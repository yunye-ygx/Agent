from app.rag.chunking_schemas import DocumentBlock, ParsedDocument, ParsedPdf, PdfBlock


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
