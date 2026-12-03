"""Deterministic manifest generation and validation for the Chengyin corpus."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from tools.chengyin_corpus.contracts import (
    CORPUS_ID,
    CorpusSpec,
    DocumentSpec,
    load_corpus_spec,
)

ROOT = Path(__file__).resolve().parents[2]
CORPUS_DIR = ROOT / "docs" / "knowledge" / "chengyin-enterprise-v2"
SPEC_PATH = CORPUS_DIR / "corpus-spec.json"
MANIFEST_PATH = CORPUS_DIR / "manifest.json"

SCHEMA_VERSION = 1
_SECTION_LINE = re.compile(
    r"^(?:#{1,6}\s+)?(CY-[A-Z]{3}-\d{3}-S\d+(?:-\d+)*)(?:\s|$)", re.MULTILINE
)


class ManifestError(ValueError):
    """Raised when the manifest cannot be built or does not match the corpus."""


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract_section_ids(document: DocumentSpec) -> tuple[str, ...]:
    """Return the Section IDs that are actually defined in the final file."""
    path = ROOT / document.final_path
    if not path.is_file():
        raise ManifestError(f"最终文件不存在：{document.final_path}")
    if document.final_suffix == ".pdf":
        from tools.chengyin_corpus.pdf_builder import extract_pdf_contract

        return extract_pdf_contract(path).section_ids
    text = path.read_text(encoding="utf-8")
    found: list[str] = []
    for match in _SECTION_LINE.finditer(text):
        if match.group(1) not in found:
            found.append(match.group(1))
    return tuple(found)


def build_manifest(spec: CorpusSpec) -> dict:
    documents = []
    for document in sorted(spec.documents, key=lambda item: item.document_id):
        path = ROOT / document.final_path
        if not path.is_file():
            raise ManifestError(f"最终文件不存在：{document.final_path}")
        extracted = set(extract_section_ids(document))
        missing = [item for item in document.required_section_ids if item not in extracted]
        if missing:
            raise ManifestError(f"{document.document_id} 缺少声明的 Section ID：{missing}")
        documents.append(
            {
                "document_id": document.document_id,
                "path": document.final_path,
                "format": document.final_suffix.removeprefix("."),
                "version": document.version,
                "visibility": document.visibility,
                "support_open": document.support_open,
                "sha256": sha256_of(path),
                "section_ids": list(document.required_section_ids),
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "corpus_id": CORPUS_ID,
        "synthetic": True,
        "knowledge_base_name": spec.knowledge_base_name,
        "documents": documents,
    }


def write_manifest(spec: CorpusSpec, path: Path = MANIFEST_PATH) -> dict:
    manifest = build_manifest(spec)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def validate_manifest(spec: CorpusSpec, path: Path = MANIFEST_PATH) -> list[str]:
    """Read-only validation; returns a list of human-readable failures."""
    failures: list[str] = []
    if not path.is_file():
        return [f"manifest 不存在：{path}"]
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"manifest 不是合法 JSON：{exc}"]

    if payload.get("schema_version") != SCHEMA_VERSION:
        failures.append(f"schema_version 不是 {SCHEMA_VERSION}")
    if payload.get("corpus_id") != CORPUS_ID:
        failures.append(f"corpus_id 不是 {CORPUS_ID}")
    if payload.get("synthetic") is not True:
        failures.append("synthetic 不是 true")
    if payload.get("knowledge_base_name") != spec.knowledge_base_name:
        failures.append("knowledge_base_name 与契约不一致")

    entries = payload.get("documents")
    if not isinstance(entries, list):
        return [*failures, "documents 不是数组"]

    expected = {item.document_id: item for item in spec.documents}
    seen: list[str] = []
    for entry in entries:
        document_id = entry.get("document_id")
        seen.append(document_id)
        document = expected.get(document_id)
        if document is None:
            failures.append(f"manifest 含未知文档 {document_id}")
            continue
        if entry.get("path") != document.final_path:
            failures.append(f"{document_id} 路径与契约不一致")
        if "_pdf_sources" in Path(str(entry.get("path"))).parts:
            failures.append(f"{document_id} 指向 _pdf_sources")
        if entry.get("format") != document.final_suffix.removeprefix("."):
            failures.append(f"{document_id} 格式与契约不一致")
        if entry.get("version") != document.version:
            failures.append(f"{document_id} 版本与契约不一致")
        if entry.get("visibility") != document.visibility:
            failures.append(f"{document_id} 可见性不匹配")
        if entry.get("support_open") is not document.support_open:
            failures.append(f"{document_id} support_open 不匹配")
        if list(entry.get("section_ids") or []) != list(document.required_section_ids):
            failures.append(f"{document_id} section_ids 与契约不一致")
        final_path = ROOT / document.final_path
        if not final_path.is_file():
            failures.append(f"{document_id} 最终文件缺失")
            continue
        actual = sha256_of(final_path)
        if entry.get("sha256") != actual:
            failures.append(f"{document_id} SHA256 与当前文件不一致")
        if entry.get("sha256") and not re.fullmatch(r"[0-9a-f]{64}", str(entry["sha256"])):
            failures.append(f"{document_id} SHA256 不是 64 位小写十六进制")

    if len(entries) != len(spec.documents):
        failures.append(f"manifest 文档数量 {len(entries)} 不等于 {len(spec.documents)}")
    if seen != sorted(seen):
        failures.append("manifest 未按 document_id 排序")
    if set(seen) != set(expected):
        missing = set(expected) - set(seen)
        if missing:
            failures.append(f"manifest 缺少文档：{sorted(missing)}")
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chengyin corpus manifest")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("build", help="recompute hashes and write manifest.json")
    subparsers.add_parser("validate", help="read-only drift check")
    subparsers.add_parser("show", help="print the manifest")
    args = parser.parse_args(argv)

    spec = load_corpus_spec(SPEC_PATH)
    if args.command == "build":
        manifest = write_manifest(spec)
        print(f"wrote {MANIFEST_PATH.relative_to(ROOT)} with {len(manifest['documents'])} documents")
        return 0
    if args.command == "validate":
        failures = validate_manifest(spec)
        if failures:
            for failure in failures:
                print(f"FAIL {failure}", file=sys.stderr)
            return 1
        print(f"manifest valid: {len(spec.documents)} documents")
        return 0
    print(json.dumps(build_manifest(spec), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())