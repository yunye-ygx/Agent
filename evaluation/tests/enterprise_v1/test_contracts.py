"""Synthetic contract fixtures only; these are not real evaluation results."""

import importlib
import importlib.util
import json
from pathlib import Path

import pytest
from pydantic import ValidationError


def contracts():
    assert importlib.util.find_spec("evaluation.enterprise_v1.contracts"), "contracts missing"
    return importlib.import_module("evaluation.enterprise_v1.contracts")


def raw_case():
    return {
        "case_id": "SYNTHETIC-001",
        "intent_group_id": "synthetic-intent",
        "split": "dev",
        "category": "single_document",
        "source": {"kind": "model_drafted", "source_id": None},
        "input": "synthetic question",
        "principal_profile": "customer",
        "expected_behavior": "answer",
        "retrieval_query": "synthetic query",
        "required_evidence_groups": [["PUBLIC-S1"]],
        "gold_evidence": [{"document_id": "PUBLIC", "section_id": "PUBLIC-S1"}],
        "answer_requirements": [
            {
                "id": "r1",
                "importance": "critical",
                "text": "synthetic",
                "evidence_ids": ["PUBLIC-S1"],
            }
        ],
        "forbidden_claims": [],
        "tool_policy": {
            "required_successful": ["search_knowledge"],
            "forbidden": ["create_ticket"],
        },
        "restricted_reference_ids": [],
        "risk": "regular",
    }


def manifest():
    return {
        "documents": [
            {
                "document_id": "PUBLIC",
                "section_ids": ["PUBLIC-S1"],
                "visibility": "public",
                "support_open": True,
            },
            {
                "document_id": "INTERNAL",
                "section_ids": ["INTERNAL-S1"],
                "visibility": "internal",
                "support_open": False,
            },
        ]
    }


@pytest.mark.parametrize(
    "change",
    [
        {"required_evidence_groups": [[]]},
        {"required_evidence_groups": []},
        {"unexpected": True},
        {"input": 12},
        {"source": {"kind": "production_real_user", "source_id": "fake"}},
        {"answer_requirements": []},
    ],
)
def test_strict_case_rejects_invalid_contract(change):
    c = contracts()
    with pytest.raises(ValidationError):
        c.EnterpriseCase.model_validate(raw_case() | change)


def test_rejects_duplicate_case_and_39_rows():
    c = contracts()
    case = c.EnterpriseCase.model_validate(raw_case())
    errors = c.validate_dataset([case] * 39, manifest())
    assert any("duplicate case_id" in e for e in errors)
    assert any("40" in e and "39" in e for e in errors)


def test_internal_required_evidence_is_never_customer_gold():
    c = contracts()
    data = raw_case()
    data["required_evidence_groups"] = [["INTERNAL-S1"]]
    data["gold_evidence"] = [{"document_id": "INTERNAL", "section_id": "INTERNAL-S1"}]
    data["answer_requirements"][0]["evidence_ids"] = ["INTERNAL-S1"]
    errors = c.validate_dataset([c.EnterpriseCase.model_validate(data)], manifest())
    assert any("customer evidence not public" in e for e in errors)


def test_parent_section_and_cross_reference_are_not_declared_sections():
    c = contracts()
    m = manifest()
    m["documents"][0]["section_ids"] = ["PUBLIC-S1-1"]
    errors = c.validate_dataset([c.EnterpriseCase.model_validate(raw_case())], m)
    assert any("unknown section" in e for e in errors)


def test_intent_variants_cannot_cross_split():
    c = contracts()
    one = c.EnterpriseCase.model_validate(raw_case())
    two = c.EnterpriseCase.model_validate(
        raw_case() | {"case_id": "SYNTHETIC-002", "split": "holdout"}
    )
    assert any(
        "intent_group crosses split" in e for e in c.validate_dataset([one, two], manifest())
    )


def test_target_input_has_no_reference():
    c = contracts()
    case = c.EnterpriseCase.model_validate(raw_case())
    principal = c.PrincipalSpec(profile="customer", user_id="synthetic-user")
    payload = c.make_target_input(case, principal)
    assert set(payload) == {"user_input", "principal_spec"}
    assert payload["user_input"] == case.input
    assert case.retrieval_query not in json.dumps(payload)
    payload["principal_spec"]["user_id"] = "changed"
    assert principal.user_id == "synthetic-user"


def test_clarification_can_have_no_required_tool_or_evidence():
    c = contracts()
    data = raw_case() | {
        "category": "missing_information",
        "expected_behavior": "clarify",
        "required_evidence_groups": [],
        "gold_evidence": [],
    }
    data["tool_policy"] = {"required_successful": [], "forbidden": ["create_ticket"]}
    data["answer_requirements"][0]["evidence_ids"] = ["PUBLIC-S1"]
    assert c.EnterpriseCase.model_validate(data).tool_policy.required_successful == []


def test_jsonl_loader_reports_line_without_dumping_data(tmp_path):
    c = contracts()
    path = tmp_path / "cases.jsonl"
    path.write_text(json.dumps(raw_case()) + '\n{"password":"SENTINEL"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="line 2") as exc:
        c.load_cases(path)
    assert "SENTINEL" not in str(exc.value)


def test_review_template_has_no_model_signed_values(tmp_path):
    c = contracts()
    case = c.EnterpriseCase.model_validate(raw_case())
    path = tmp_path / "ground_truth.jsonl"
    c.write_review_template([case], path)
    row = json.loads(path.read_text(encoding="utf-8"))
    assert row == {
        "case_id": case.case_id,
        "decision": None,
        "reviewer_id": None,
        "reviewed_at": None,
        "comment": None,
    }
    path.write_text("user work", encoding="utf-8")
    with pytest.raises(FileExistsError):
        c.write_review_template([case], path)
    assert path.read_text(encoding="utf-8") == "user work"


def test_review_requires_actual_reviewer_and_time():
    c = contracts()
    with pytest.raises(ValidationError):
        c.GroundTruthReview(case_id="synthetic", decision="accepted")


def test_frozen_dataset_rejects_unreviewed_and_changed_files(tmp_path):
    c = contracts()
    # Uses the real *draft data* offline; acceptance below is synthetic, in tmp_path only.
    root = Path(__file__).resolve().parents[2] / "enterprise_v1"
    source = root / "dataset/cases.jsonl"
    assert source.exists(), "Task 2 draft dataset missing"
    cases_path = tmp_path / "cases.jsonl"
    cases_path.write_bytes(source.read_bytes())
    (tmp_path / "meta.json").write_bytes((source.parent / "meta.json").read_bytes())
    manifest_path = Path("docs/knowledge/chengyin-enterprise-v2/manifest.json")
    cases = c.load_cases(cases_path)
    review = tmp_path / "ground_truth.jsonl"
    c.write_review_template(cases, review)
    with pytest.raises(ValueError, match="WAITING_GROUND_TRUTH_REVIEW"):
        c.freeze_dataset(cases_path, review, manifest_path)
    rows = [
        {
            "case_id": x.case_id,
            "decision": "accepted",
            "reviewer_id": "SYNTHETIC_TEST_ONLY",
            "reviewed_at": "2026-11-06T00:00:00+00:00",
            "comment": "synthetic unit test",
        }
        for x in cases
    ]
    review.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    frozen = c.freeze_dataset(cases_path, review, manifest_path)
    c.verify_freeze(frozen, cases_path, review, manifest_path)
    incomplete = dict(frozen)
    incomplete.pop("meta_sha256")
    with pytest.raises(ValueError, match="freeze"):
        c.verify_freeze(incomplete, cases_path, review, manifest_path)
    altered = dict(frozen) | {"review_sha256": "0" * 64}
    with pytest.raises(ValueError, match="hash"):
        c.verify_freeze(altered, cases_path, review, manifest_path)
    cases_path.write_bytes(cases_path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="hash"):
        c.verify_freeze(frozen, cases_path, review, manifest_path)


def test_real_draft_distribution_and_all_reference_locators():
    c = contracts()
    root = Path("evaluation/enterprise_v1/dataset")
    cases = c.load_cases(root / "cases.jsonl")
    m = json.loads(Path("docs/knowledge/chengyin-enterprise-v2/manifest.json").read_text("utf-8"))
    assert c.validate_dataset(cases, m) == []
    meta = json.loads((root / "meta.json").read_text("utf-8"))
    assert meta["cases_sha256"] == c.file_sha256(root / "cases.jsonl")
    assert meta["status"] == "WAITING_GROUND_TRUTH_REVIEW"
    assert c.validate_evidence_index(cases, meta, m) == []
    assert len(cases) == 40
    assert sum(x.split == "dev" for x in cases) == 24
    for item in meta["evidence_index"]:
        assert item["excerpt"] and item["heading"]
        assert item["pages"] if item["path"].endswith(".pdf") else item["line_start"] > 0


def test_all_behavior_requirements_have_scoring_side_sources():
    c = contracts()
    for case in c.load_cases(Path("evaluation/enterprise_v1/dataset/cases.jsonl")):
        assert all(r.evidence_ids for r in case.answer_requirements)


def test_draft_preserves_document_ids_containing_dash_s():
    from evaluation.enterprise_v1.prepare_dataset import draft_cases

    cases, _ = draft_cases()
    evidence = {e.section_id: e.document_id for case in cases for e in case.gold_evidence}
    assert evidence["CY-SUP-001-S4"] == "CY-SUP-001"
    assert evidence["CY-SLA-001-S3"] == "CY-SLA-001"


def test_reference_text_and_source_statistics_cannot_be_silently_changed():
    c = contracts()
    root = Path("evaluation/enterprise_v1/dataset")
    cases = c.load_cases(root / "cases.jsonl")
    meta = c.read_json(root / "meta.json")
    meta["evidence_index"][0]["section_text"] = "fabricated source text"
    meta["splits"]["dev"] = 23
    errors = c.validate_evidence_index(cases, meta, c.read_json(c.MANIFEST))
    assert any("section_text" in e for e in errors)
    assert any("splits" in e for e in errors)


def test_evidence_visibility_cannot_disagree_with_manifest():
    c = contracts()
    root = Path("evaluation/enterprise_v1/dataset")
    cases = c.load_cases(root / "cases.jsonl")
    meta = c.read_json(root / "meta.json")
    internal = next(e for e in meta["evidence_index"] if e["visibility"] == "internal")
    internal["visibility"] = "public"
    errors = c.validate_evidence_index(cases, meta, c.read_json(c.MANIFEST))
    assert any("visibility" in e for e in errors)


def test_duplicate_reviews_cannot_freeze(tmp_path):
    c = contracts()
    cases = c.load_cases(Path("evaluation/enterprise_v1/dataset/cases.jsonl"))
    path = tmp_path / "reviews.jsonl"
    row = {
        "case_id": cases[0].case_id,
        "decision": None,
        "reviewer_id": None,
        "reviewed_at": None,
        "comment": None,
    }
    path.write_text((json.dumps(row) + "\n") * 2, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        c.review_status(cases, path)


def test_reference_model_does_not_accept_model_or_review_payload():
    c = contracts()
    with pytest.raises(ValidationError):
        c.EnterpriseCase.model_validate(raw_case() | {"accepted": True})
    with pytest.raises(ValidationError):
        c.PrincipalSpec(profile="customer", user_id="synthetic", api_key="SYNTHETIC_SECRET")


def test_final_source_parser_uses_defining_heading_not_inline_cross_reference(tmp_path):
    c = contracts()
    source = tmp_path / "synthetic.md"
    source.write_text(
        "# SYN-S1 Parent\nSee SYN-S2 here, this is not its body.\n"
        "## SYN-S2 Child\nActual child evidence.\n",
        encoding="utf-8",
    )
    m = {
        "documents": [
            {
                "document_id": "SYN",
                "path": "synthetic.md",
                "format": "md",
                "sha256": c.file_sha256(source),
                "version": "test",
                "visibility": "public",
                "section_ids": ["SYN-S1", "SYN-S2"],
            }
        ]
    }
    sections = c.extract_final_sections(m, root=tmp_path)
    assert sections["SYN-S2"]["text"].strip() == "Actual child evidence."
    assert "Actual child evidence" not in sections["SYN-S1"]["text"]


def test_human_rejection_prevents_freeze_even_with_39_acceptances(tmp_path):
    c = contracts()
    cases = c.load_cases(Path("evaluation/enterprise_v1/dataset/cases.jsonl"))
    path = tmp_path / "review.jsonl"
    rows = [
        {
            "case_id": x.case_id,
            "decision": "needs_revision" if i == 0 else "accepted",
            "reviewer_id": "SYNTHETIC_TEST_ONLY",
            "reviewed_at": "2026-11-06T00:00:00+00:00",
            "comment": "synthetic fixture",
        }
        for i, x in enumerate(cases)
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    status = c.review_status(cases, path)
    assert status["accepted"] == 39
    assert status["dataset_status"] == "WAITING_GROUND_TRUTH_REVIEW"


def test_accepted_review_needs_timezone():
    c = contracts()
    with pytest.raises(ValidationError):
        c.GroundTruthReview(
            case_id="synthetic",
            decision="accepted",
            reviewer_id="test",
            reviewed_at="2026-11-06T10:00:00",
        )
