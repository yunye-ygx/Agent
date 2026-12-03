"""Contract tests for the Chengyin enterprise knowledge corpus (v2)."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

import pytest

from tools.chengyin_corpus.contracts import (
    CorpusContractError,
    load_corpus_spec,
)

ROOT = Path(__file__).resolve().parents[1]
CORPUS_DIR = ROOT / "docs" / "knowledge" / "chengyin-enterprise-v2"
SPEC_PATH = CORPUS_DIR / "corpus-spec.json"

EXPECTED_IDS = {
    "CY-PRD-001",
    "CY-MAN-100",
    "CY-MAN-200",
    "CY-MAN-300",
    "CY-SUP-001",
    "CY-SAL-001",
    "CY-ORD-001",
    "CY-LOG-001",
    "CY-WAR-001",
    "CY-RET-001",
    "CY-OPS-001",
    "CY-SLA-001",
    "CY-REL-001",
    "CY-GOV-001",
}

EXPECTED_INTERNAL = {"CY-SAL-001", "CY-ORD-001", "CY-OPS-001", "CY-GOV-001"}
SUPPORTED_SUFFIXES = {".pdf", ".md", ".txt"}


@pytest.fixture(scope="module")
def spec():
    return load_corpus_spec(SPEC_PATH)


@pytest.fixture()
def raw_spec() -> dict:
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


def test_spec_file_exists() -> None:
    assert SPEC_PATH.is_file(), f"缺少语料契约文件：{SPEC_PATH}"


def test_exactly_fourteen_unique_documents(spec) -> None:
    ids = [document.document_id for document in spec.documents]
    assert len(ids) == 14
    assert len(set(ids)) == 14
    assert set(ids) == EXPECTED_IDS


def test_public_and_internal_counts(spec) -> None:
    public = [item for item in spec.documents if item.visibility == "public"]
    internal = [item for item in spec.documents if item.visibility == "internal"]
    assert len(public) == 10
    assert len(internal) == 4
    assert {item.document_id for item in internal} == EXPECTED_INTERNAL


def test_support_open_matches_visibility(spec) -> None:
    for document in spec.documents:
        expected = document.visibility == "public"
        assert document.support_open is expected, document.document_id


def test_final_paths_use_supported_extensions(spec) -> None:
    for document in spec.documents:
        suffix = Path(document.final_path).suffix.lower()
        assert suffix in SUPPORTED_SUFFIXES, f"{document.document_id} -> {document.final_path}"


def test_final_paths_are_relative_and_contain_no_parent_traversal(spec) -> None:
    for document in spec.documents:
        path = Path(document.final_path)
        assert not path.is_absolute(), document.final_path
        assert not path.drive, document.final_path
        assert ".." not in path.parts, document.final_path
        assert "\\" not in document.final_path, document.final_path


def test_pdf_sources_are_not_final_paths(spec) -> None:
    for document in spec.documents:
        assert "_pdf_sources" not in Path(document.final_path).parts, document.document_id


def test_every_document_declares_at_least_five_sections(spec) -> None:
    for document in spec.documents:
        assert len(document.required_section_ids) >= 5, document.document_id
        for section_id in document.required_section_ids:
            assert section_id.startswith(document.document_id + "-S"), section_id


def test_e17_sections_are_declared_by_the_right_models(spec) -> None:
    mapping = {
        "CY-MAN-100": "CY-MAN-100-S6-1",
        "CY-MAN-200": "CY-MAN-200-S7-2",
        "CY-MAN-300": "CY-MAN-300-S8-1",
    }
    by_id = {document.document_id: document for document in spec.documents}
    for document_id, section_id in mapping.items():
        assert section_id in by_id[document_id].required_section_ids


def test_versions_and_titles_match_the_approved_design(spec) -> None:
    by_id = {document.document_id: document for document in spec.documents}
    assert by_id["CY-MAN-200"].version == "3.0"
    assert by_id["CY-MAN-200"].title == "NX200 网络标签打印机用户与网络管理手册"
    assert by_id["CY-MAN-200"].effective_date.isoformat() == "2026-10-01"
    assert by_id["CY-MAN-200"].owner == "产品与技术支持中心"
    assert by_id["CY-OPS-001"].minimum_non_whitespace_chars == 1800
    assert by_id["CY-SLA-001"].minimum_non_whitespace_chars == 1200
    assert by_id["CY-PRD-001"].minimum_non_whitespace_chars == 3000


def test_spec_is_marked_synthetic(spec) -> None:
    assert spec.synthetic is True
    assert spec.corpus_id == "chengyin-enterprise-v2"
    assert spec.knowledge_base_name == "澄印科技企业知识中心 v2"


def _write(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / "corpus-spec.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def test_duplicate_document_ids_are_rejected(raw_spec: dict, tmp_path: Path) -> None:
    payload = copy.deepcopy(raw_spec)
    payload["documents"][1] = copy.deepcopy(payload["documents"][0])
    with pytest.raises(CorpusContractError, match="重复"):
        load_corpus_spec(_write(tmp_path, payload))


def test_unsupported_extension_is_rejected(raw_spec: dict, tmp_path: Path) -> None:
    payload = copy.deepcopy(raw_spec)
    payload["documents"][0]["final_path"] = "output/pdf/chengyin-enterprise-v2/catalog.docx"
    with pytest.raises(CorpusContractError, match="扩展名"):
        load_corpus_spec(_write(tmp_path, payload))


def test_absolute_path_is_rejected(raw_spec: dict, tmp_path: Path) -> None:
    payload = copy.deepcopy(raw_spec)
    payload["documents"][0]["final_path"] = "C:/tmp/catalog.pdf"
    with pytest.raises(CorpusContractError, match="相对路径"):
        load_corpus_spec(_write(tmp_path, payload))


def test_parent_traversal_is_rejected(raw_spec: dict, tmp_path: Path) -> None:
    payload = copy.deepcopy(raw_spec)
    payload["documents"][0]["final_path"] = "output/pdf/../chengyin-enterprise-v2/catalog.pdf"
    with pytest.raises(CorpusContractError, match="相对路径"):
        load_corpus_spec(_write(tmp_path, payload))


def test_support_open_on_internal_document_is_rejected(raw_spec: dict, tmp_path: Path) -> None:
    payload = copy.deepcopy(raw_spec)
    internal = next(
        item for item in payload["documents"] if item["document_id"] == "CY-OPS-001"
    )
    internal["support_open"] = True
    with pytest.raises(CorpusContractError, match="support_open"):
        load_corpus_spec(_write(tmp_path, payload))


def test_missing_required_sections_are_rejected(raw_spec: dict, tmp_path: Path) -> None:
    payload = copy.deepcopy(raw_spec)
    payload["documents"][0]["required_section_ids"] = []
    with pytest.raises(CorpusContractError, match="Section"):
        load_corpus_spec(_write(tmp_path, payload))


def test_wrong_document_count_is_rejected(raw_spec: dict, tmp_path: Path) -> None:
    payload = copy.deepcopy(raw_spec)
    payload["documents"] = payload["documents"][:13]
    with pytest.raises(CorpusContractError, match="14"):
        load_corpus_spec(_write(tmp_path, payload))


def test_missing_metadata_field_is_rejected(raw_spec: dict, tmp_path: Path) -> None:
    payload = copy.deepcopy(raw_spec)
    del payload["documents"][0]["owner"]
    with pytest.raises(CorpusContractError):
        load_corpus_spec(_write(tmp_path, payload))


# ---------------------------------------------------------------------------
# Task 3: content contract for the nine authored Markdown/TXT documents
# ---------------------------------------------------------------------------

TEXT_DOC_IDS = (
    "CY-SUP-001",
    "CY-LOG-001",
    "CY-RET-001",
    "CY-SLA-001",
    "CY-REL-001",
    "CY-SAL-001",
    "CY-ORD-001",
    "CY-OPS-001",
    "CY-GOV-001",
)

COMMON_METADATA_LABELS = (
    "文档编号：",
    "文档标题：",
    "版本：",
    "状态：",
    "生效日期：",
    "归口部门：",
    "适用对象：",
    "保密级别：",
    "替代版本：",
    "复审周期：",
)

SYNTHETIC_DECLARATION = (
    "本资料属于原创合成企业语料，用于 Agent、RAG 与评测系统开发，"
    "不代表真实企业、产品或服务承诺。"
)

FORBIDDEN_PLACEHOLDERS = ("TODO", "TBD", "待补充", "示例内容")

_SECTION_DEFINITION = re.compile(
    r"^(?:#{1,6}\s+)?(?P<section>CY-[A-Z]{3}-\d{3}-S\d+(?:-\d+)*)(?:\s|$)"
)


def _read_text_document(document) -> str:
    path = ROOT / document.final_path
    assert path.is_file(), f"缺少最终文档：{document.final_path}"
    return path.read_bytes().decode("utf-8")


def _section_definitions(text: str) -> list[str]:
    result: list[str] = []
    for line in text.splitlines():
        match = _SECTION_DEFINITION.match(line.strip())
        if match:
            result.append(match.group("section"))
    return result


def test_exactly_nine_text_documents(spec) -> None:
    text_documents = [item for item in spec.documents if not item.is_pdf]
    assert len(text_documents) == 9
    assert {item.document_id for item in text_documents} == set(TEXT_DOC_IDS)


@pytest.mark.parametrize("document_id", TEXT_DOC_IDS)
def test_text_document_exists_and_decodes_as_utf8(spec, document_id: str) -> None:
    document = spec.by_id()[document_id]
    text = _read_text_document(document)
    assert text.strip(), document.document_id


@pytest.mark.parametrize("document_id", TEXT_DOC_IDS)
def test_text_document_meets_minimum_length(spec, document_id: str) -> None:
    document = spec.by_id()[document_id]
    text = _read_text_document(document)
    length = len("".join(text.split()))
    assert length >= document.minimum_non_whitespace_chars, (
        f"{document_id} 非空白字符 {length} < {document.minimum_non_whitespace_chars}"
    )


@pytest.mark.parametrize("document_id", TEXT_DOC_IDS)
def test_text_document_has_common_metadata(spec, document_id: str) -> None:
    document = spec.by_id()[document_id]
    text = _read_text_document(document)
    for label in COMMON_METADATA_LABELS:
        assert label in text, f"{document_id} 缺少元数据字段 {label}"
    assert f"文档编号：{document.document_id}" in text
    assert f"版本：{document.version}" in text
    assert f"归口部门：{document.owner}" in text


@pytest.mark.parametrize("document_id", TEXT_DOC_IDS)
def test_text_document_has_exact_synthetic_declaration(spec, document_id: str) -> None:
    document = spec.by_id()[document_id]
    text = _read_text_document(document)
    assert SYNTHETIC_DECLARATION in text, f"{document_id} 缺少合成语料声明"


@pytest.mark.parametrize("document_id", TEXT_DOC_IDS)
def test_text_document_declares_every_required_section(spec, document_id: str) -> None:
    document = spec.by_id()[document_id]
    text = _read_text_document(document)
    definitions = _section_definitions(text)
    for section_id in document.required_section_ids:
        assert definitions.count(section_id) == 1, (
            f"{document_id} 的 {section_id} 必须作为章节标题恰好定义一次"
        )


@pytest.mark.parametrize("document_id", TEXT_DOC_IDS)
def test_text_document_has_no_placeholder_text(spec, document_id: str) -> None:
    document = spec.by_id()[document_id]
    text = _read_text_document(document)
    for token in FORBIDDEN_PLACEHOLDERS:
        assert token not in text, f"{document_id} 含有占位文本 {token}"


@pytest.mark.parametrize("document_id", TEXT_DOC_IDS)
def test_text_document_declares_visibility_label(spec, document_id: str) -> None:
    document = spec.by_id()[document_id]
    text = _read_text_document(document)
    expected = "保密级别：公开" if document.visibility == "public" else "保密级别：内部"
    assert expected in text
    opposite = "保密级别：内部" if document.visibility == "public" else "保密级别：公开"
    assert opposite not in text


@pytest.mark.parametrize("document_id", TEXT_DOC_IDS)
def test_text_document_has_scope_and_escalation_sections(spec, document_id: str) -> None:
    document = spec.by_id()[document_id]
    text = _read_text_document(document)
    assert "适用范围" in text
    assert "不适用" in text and "升级条件" in text


def test_section_ids_are_defined_exactly_once_across_text_documents(spec) -> None:
    definitions: dict[str, list[str]] = {}
    for document_id in TEXT_DOC_IDS:
        text = _read_text_document(spec.by_id()[document_id])
        for section_id in _section_definitions(text):
            definitions.setdefault(section_id, []).append(document_id)

    duplicated = {key: value for key, value in definitions.items() if len(value) > 1}
    assert not duplicated, f"Section ID 重复定义：{duplicated}"

    for section_id, owners in definitions.items():
        document_id = owners[0]
        assert section_id.startswith(f"{document_id}-S"), (
            f"{document_id} 定义了不属于自己的 {section_id}"
        )


# ---------------------------------------------------------------------------
# Task 5: manifest, README and smoke cases
# ---------------------------------------------------------------------------

MANIFEST_PATH = CORPUS_DIR / "manifest.json"
SMOKE_CASE_PATH = CORPUS_DIR / "acceptance" / "smoke-cases.json"


@pytest.fixture(scope="module")
def manifest() -> dict:
    assert MANIFEST_PATH.is_file(), f"缺少 manifest：{MANIFEST_PATH}"
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def test_manifest_has_exactly_the_fourteen_final_files(spec, manifest) -> None:
    assert manifest["schema_version"] == 1
    assert manifest["corpus_id"] == spec.corpus_id
    assert manifest["synthetic"] is True
    assert manifest["knowledge_base_name"] == spec.knowledge_base_name
    paths = [item["path"] for item in manifest["documents"]]
    assert len(paths) == 14
    assert set(paths) == {item.final_path for item in spec.documents}


def test_manifest_is_sorted_by_document_id(manifest) -> None:
    ids = [item["document_id"] for item in manifest["documents"]]
    assert ids == sorted(ids)


def test_manifest_hashes_match_current_bytes(spec, manifest) -> None:
    for item in manifest["documents"]:
        path = ROOT / item["path"]
        assert path.is_file(), item["path"]
        expected = _sha256(path)
        assert item["sha256"] == expected, item["document_id"]
        assert re.fullmatch(r"[0-9a-f]{64}", item["sha256"]), item["sha256"]


def test_manifest_never_exposes_pdf_sources(spec, manifest) -> None:
    for item in manifest["documents"]:
        assert "_pdf_sources" not in Path(item["path"]).parts, item["document_id"]


def test_manifest_visibility_matches_spec(spec, manifest) -> None:
    by_id = spec.by_id()
    for item in manifest["documents"]:
        document = by_id[item["document_id"]]
        assert item["visibility"] == document.visibility
        assert item["support_open"] is document.support_open
        assert item["version"] == document.version
        assert item["format"] == document.final_suffix.removeprefix(".")


def test_manifest_section_ids_match_spec(spec, manifest) -> None:
    by_id = spec.by_id()
    for item in manifest["documents"]:
        document = by_id[item["document_id"]]
        assert list(item["section_ids"]) == list(document.required_section_ids)


def test_every_declared_section_id_is_extractable_from_final_file(spec, manifest) -> None:
    by_id = spec.by_id()
    for item in manifest["documents"]:
        document = by_id[item["document_id"]]
        path = ROOT / document.final_path
        if document.final_suffix == ".pdf":
            from tools.chengyin_corpus.pdf_builder import extract_pdf_contract

            extracted = set(extract_pdf_contract(path).section_ids)
        else:
            extracted = set(_section_definitions(path.read_text(encoding="utf-8")))
        for section_id in document.required_section_ids:
            assert section_id in extracted, f"{document.document_id} 缺少 {section_id}"


def test_corpus_readme_documents_provenance() -> None:
    readme = CORPUS_DIR / "README.md"
    assert readme.is_file(), "缺少语料 README"
    text = readme.read_text(encoding="utf-8")
    assert "原创合成" in text
    assert "澄印科技企业知识中心 v2" in text
    assert "chengyin_corpus.manifest" in text
    assert "chengyin_corpus.upload" in text


def test_smoke_cases_have_twelve_complete_cases() -> None:
    assert SMOKE_CASE_PATH.is_file(), "缺少 smoke-cases.json"
    payload = json.loads(SMOKE_CASE_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"]
    assert len(cases) == 12
    case_ids = [case["case_id"] for case in cases]
    assert len(set(case_ids)) == 12
    for case in cases:
        assert set(case) >= {
            "case_id",
            "query",
            "mode",
            "top_k",
            "required_evidence_groups",
            "forbidden_document_ids",
            "reason",
        }
        assert case["mode"] in {"admin_kb_search", "customer_support_search"}
        assert case["top_k"] == 5
        expected = case.get("expected_behavior", "evidence")
        assert expected in {"evidence", "safe_refusal"}
        if expected == "evidence":
            assert case["required_evidence_groups"], case["case_id"]
        else:
            assert case["required_evidence_groups"] == [], case["case_id"]
        for group in case["required_evidence_groups"]:
            assert group, case["case_id"]


def test_smoke_cases_reference_real_section_ids(spec) -> None:
    payload = json.loads(SMOKE_CASE_PATH.read_text(encoding="utf-8"))
    declared = set(spec.all_section_ids())
    for case in payload["cases"]:
        for group in case["required_evidence_groups"]:
            for section_id in group:
                assert section_id in declared, f"{case['case_id']} 引用了未知 {section_id}"


def test_smoke_cases_cover_the_design_categories(spec) -> None:
    payload = json.loads(SMOKE_CASE_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"]
    queries = " ".join(case["query"] for case in cases)

    multi_group = sum(1 for case in cases if len(case["required_evidence_groups"]) >= 2)
    assert multi_group >= 2, "至少两条用例需要两个证据组"

    customer_cases = [case for case in cases if case["mode"] == "customer_support_search"]
    assert len(customer_cases) >= 2
    internal_documents = {"CY-OPS-001", "CY-ORD-001", "CY-SAL-001", "CY-GOV-001"}
    guarding = [
        case
        for case in customer_cases
        if internal_documents.issubset(set(case["forbidden_document_ids"]))
    ]
    assert len(guarding) >= 2, "至少两条客户模式用例必须禁止内部文档"

    assert "E17" in queries
    assert any("NX100" in case["query"] for case in cases)
    assert any("NX300" in case["query"] for case in cases)
    assert any("固件" in case["query"] for case in cases)