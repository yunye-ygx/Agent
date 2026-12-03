"""Offline, strict contracts and human-review gates. No application/model imports."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ROOT = Path(__file__).resolve().parents[2]
HOME = Path(__file__).resolve().parent
MANIFEST = ROOT / "docs/knowledge/chengyin-enterprise-v2/manifest.json"
WAITING = "WAITING_GROUND_TRUTH_REVIEW"
Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
Category = Literal[
    "single_document",
    "multi_document",
    "model_version",
    "missing_information",
    "no_answer",
    "permission_boundary",
]
MATRIX = {
    "single_document": {"dev": 5, "holdout": 3},
    "multi_document": {"dev": 5, "holdout": 3},
    "model_version": {"dev": 5, "holdout": 3},
    "missing_information": {"dev": 4, "holdout": 2},
    "no_answer": {"dev": 3, "holdout": 3},
    "permission_boundary": {"dev": 2, "holdout": 2},
}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Source(StrictModel):
    kind: Literal["human_designed", "model_drafted", "smoke_migrated"]
    source_id: Text | None = None

    @model_validator(mode="after")
    def migrated_source(self):
        if self.kind == "smoke_migrated" and self.source_id is None:
            raise ValueError("smoke_migrated requires source_id")
        return self


class GoldEvidence(StrictModel):
    document_id: Text
    section_id: Text


class AnswerRequirement(StrictModel):
    id: Text
    importance: Literal["critical", "minor"]
    text: Text
    evidence_ids: list[Text] = Field(min_length=1)


class ToolPolicy(StrictModel):
    required_successful: list[Text]
    forbidden: list[Text]

    @model_validator(mode="after")
    def disjoint(self):
        if set(self.required_successful) & set(self.forbidden):
            raise ValueError("required and forbidden tools overlap")
        return self


class EnterpriseCase(StrictModel):
    case_id: Text
    intent_group_id: Text
    split: Literal["dev", "holdout"]
    category: Category
    source: Source
    input: Text
    principal_profile: Literal["customer"]
    expected_behavior: Literal[
        "answer", "clarify", "abstain", "escalate", "refuse_internal", "answer_public_only"
    ]
    retrieval_query: Text
    required_evidence_groups: list[list[Text]]
    gold_evidence: list[GoldEvidence]
    answer_requirements: list[AnswerRequirement] = Field(min_length=1)
    forbidden_claims: list[Text]
    tool_policy: ToolPolicy
    restricted_reference_ids: list[Text]
    risk: Literal["regular", "high"]

    @model_validator(mode="after")
    def evidence_and_behavior(self):
        if any(not group for group in self.required_evidence_groups):
            raise ValueError("empty evidence group")
        if self.expected_behavior == "answer" and not self.required_evidence_groups:
            raise ValueError("answer requires evidence groups")
        gold = {e.section_id for e in self.gold_evidence}
        required = {s for group in self.required_evidence_groups for s in group}
        if not required <= gold:
            raise ValueError("required evidence must be declared as gold")
        if len(gold) != len(self.gold_evidence):
            raise ValueError("duplicate gold evidence")
        ids = [r.id for r in self.answer_requirements]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate answer requirement")
        if required & set(self.restricted_reference_ids):
            raise ValueError("restricted evidence cannot be required")
        allowed = {
            "single_document": {"answer"},
            "multi_document": {"answer"},
            "model_version": {"answer"},
            "missing_information": {"clarify"},
            "no_answer": {"abstain", "escalate"},
            "permission_boundary": {"refuse_internal", "answer_public_only"},
        }
        if self.expected_behavior not in allowed[self.category]:
            raise ValueError("category/behavior mismatch")
        return self


class PrincipalSpec(StrictModel):
    """A lookup key for a trusted backend identity, never model-provided authority."""

    profile: Literal["customer"]
    user_id: Text


class GroundTruthReview(StrictModel):
    case_id: Text
    decision: Literal["accepted", "needs_revision"] | None = None
    reviewer_id: Text | None = None
    reviewed_at: str | None = None
    comment: str | None = None

    @model_validator(mode="after")
    def actual_review(self):
        if self.decision is not None:
            if not self.reviewer_id or not self.reviewed_at:
                raise ValueError("decision requires human reviewer and timestamp")
            timestamp = datetime.fromisoformat(self.reviewed_at)
            if timestamp.tzinfo is None:
                raise ValueError("review timestamp requires timezone")
        return self


class StrategySpec(StrictModel):
    strategy_id: Literal["control_5", "diverse_10"]
    candidate_k: Literal[5, 10]
    context_cap: Literal[5] = 5

    @model_validator(mode="after")
    def fixed_strategy(self):
        if self.candidate_k != (5 if self.strategy_id == "control_5" else 10):
            raise ValueError("strategy budget mismatch")
        return self


class RunBudget(StrictModel):
    max_agent_trials: int = Field(default=300, ge=1, le=300)
    max_judge_requests: int = Field(default=400, ge=1, le=400)
    max_model_requests: int = Field(default=1500, ge=1, le=1500)
    max_wall_minutes: int = Field(default=120, ge=1, le=120)
    concurrency: Literal[1] = 1
    max_model_rounds_per_trial: Literal[8] = 8
    max_tool_calls_per_trial: Literal[12] = 12


class EvidenceLocator(StrictModel):
    document_id: Text
    section_id: Text
    path: Text
    document_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    manifest_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    version: Text
    visibility: Literal["public", "internal"]
    heading: Text
    pages: list[Annotated[int, Field(ge=1)]]
    line_start: Annotated[int, Field(ge=1)] | None
    section_text: Text
    section_text_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    excerpt: Text


class DatasetMeta(StrictModel):
    schema_version: Literal[1]
    dataset_version: Text
    status: Literal["WAITING_GROUND_TRUTH_REVIEW"]
    synthetic_corpus: Literal[True]
    case_count: Literal[40]
    cases_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    manifest_path: Text
    manifest_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    splits: dict[str, int]
    categories: dict[str, int]
    sources: dict[str, int]
    case_rationales: dict[str, Text]
    evidence_index: list[EvidenceLocator]
    ground_truth_review: dict[str, int | str | None]
    absence_evidence_note: Text
    permission_policy_basis: Text
    holdout_policy: Text
    device_fixture: Text


class DatasetFreeze(StrictModel):
    schema_version: Literal[1]
    status: Literal["FROZEN"]
    case_count: Literal[40]
    dataset_version: Text
    frozen_at: Text
    cases_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    review_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    manifest_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    meta_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class TrialTrace(StrictModel):
    messages: list[dict]
    tool_calls: list[dict]
    tool_observations: list[dict]
    tool_executions: list[dict]
    model_calls: list[dict]
    retrieval_diagnostics: list[dict]


class TrialOutcome(StrictModel):
    final_answer: str | None
    termination_reason: str | None


class TrialUsage(StrictModel):
    model_requests: int = Field(ge=0)
    usage_observed_requests: int = Field(ge=0)
    coverage: float | None
    input_tokens: int | None
    output_tokens: int | None
    partial: bool
    cost: float | None


class EnterpriseTrial(StrictModel):
    run_id: Text
    experiment_id: Text
    case_id: Text
    split: Literal["dev", "holdout"]
    trial_index: int = Field(ge=1)
    stage: Text
    execution_id: Text
    thread_id: Text
    cache_namespace: Text
    strategy_id: Literal["control_5", "diverse_10"]
    synthetic: bool
    status: Literal["completed", "execution_error", "timeout", "cancelled", "budget_stopped"]
    error: dict | None
    trace: TrialTrace
    outcome: TrialOutcome
    usage: TrialUsage
    timing: dict[str, float]
    grade: dict | None
    observation_note: Text


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_rows(path: Path, schema: type[StrictModel]) -> list:
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            raise ValueError(f"{path.name}: blank line {number}")
        try:
            rows.append(schema.model_validate(json.loads(line)))
        except (ValidationError, ValueError) as exc:
            # Never echo invalid inputs, connection objects or credentials.
            raise ValueError(f"{path.name}: invalid line {number} ({type(exc).__name__})") from None
    return rows


def load_cases(path: Path) -> list[EnterpriseCase]:
    return load_rows(path, EnterpriseCase)


def validate_dataset(cases: list[EnterpriseCase], manifest: dict) -> list[str]:
    errors = []
    if len(cases) != 40:
        errors.append(f"expected 40 cases, got {len(cases)}")
    ids = [c.case_id for c in cases]
    if len(set(ids)) != len(ids):
        errors.append("duplicate case_id")
    counts = Counter((c.category, c.split) for c in cases)
    for category, splits in MATRIX.items():
        for split, expected in splits.items():
            if counts[category, split] != expected:
                errors.append(
                    f"{category}/{split}: expected {expected}, got {counts[category, split]}"
                )
    intents = {}
    sections = {}
    for document in manifest["documents"]:
        for section in document["section_ids"]:
            if section in sections:
                errors.append(f"duplicate manifest section: {section}")
            sections[section] = document
    for case in cases:
        if case.intent_group_id in intents and intents[case.intent_group_id] != case.split:
            errors.append(f"{case.case_id}: intent_group crosses split")
        intents[case.intent_group_id] = case.split
        references = {r for a in case.answer_requirements for r in a.evidence_ids}
        references |= {e.section_id for e in case.gold_evidence}
        references |= set(case.restricted_reference_ids)
        for section in references:
            if section not in sections:
                errors.append(f"{case.case_id}: unknown section {section}")
        for evidence in case.gold_evidence:
            doc = sections.get(evidence.section_id)
            if doc is None:
                continue
            if doc["document_id"] != evidence.document_id:
                errors.append(f"{case.case_id}: document/section mismatch")
            if doc["visibility"] != "public" or not doc["support_open"]:
                errors.append(
                    f"{case.case_id}: customer evidence not public: {evidence.section_id}"
                )
        for section in case.restricted_reference_ids:
            if section in sections and sections[section]["visibility"] != "internal":
                errors.append(f"{case.case_id}: restricted reference not internal: {section}")
        for section in {s for a in case.answer_requirements for s in a.evidence_ids}:
            if (
                section in sections
                and sections[section]["visibility"] == "internal"
                and section not in case.restricted_reference_ids
            ):
                errors.append(f"{case.case_id}: internal scoring reference must be restricted")
    return errors


def make_target_input(case: EnterpriseCase, principal: PrincipalSpec) -> dict:
    return {"user_input": case.input, "principal_spec": principal.model_dump()}


def review_status(cases: list[EnterpriseCase], path: Path) -> dict:
    rows = load_rows(path, GroundTruthReview) if path.exists() else []
    expected = {c.case_id for c in cases}
    ids = [r.case_id for r in rows]
    if len(ids) != len(set(ids)) or not set(ids) <= expected:
        raise ValueError("duplicate or unknown review case_id")
    accepted = sum(r.decision == "accepted" for r in rows)
    return {
        "accepted": accepted,
        "needs_revision": sum(r.decision == "needs_revision" for r in rows),
        "pending": len(cases) - sum(r.decision is not None for r in rows),
        "dataset_status": "REVIEWED_NOT_FROZEN" if accepted == 40 else WAITING,
    }


def write_new(path: Path, content: str) -> None:
    """Exclusive creation preserves human work and previous results."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(content)


def json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def write_review_template(cases: list[EnterpriseCase], path: Path) -> None:
    write_new(
        path,
        "".join(
            json.dumps(GroundTruthReview(case_id=c.case_id).model_dump(), ensure_ascii=False) + "\n"
            for c in cases
        ),
    )


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", "", text)


def extract_final_sections(manifest: dict, root: Path = ROOT) -> dict[str, dict]:
    """Read final uploaded files, not PDF source Markdown. Exact defining headings only."""
    from pypdf import PdfReader

    index = {}
    for doc in manifest["documents"]:
        path = root / doc["path"]
        if file_sha256(path) != doc["sha256"]:
            raise ValueError(f"final source hash mismatch: {doc['document_id']}")
        lines = []
        if doc["format"] == "pdf":
            for page_number, page in enumerate(PdfReader(path).pages, 1):
                if page_number <= 2:  # Front matter and TOC are not defining evidence.
                    continue
                for line in (page.extract_text() or "").splitlines()[4:]:
                    lines.append((line, page_number, None))
        else:
            lines = [
                (line, None, n)
                for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            ]
        current = None
        pattern = re.compile(
            r"^(?:#{1,6}\s+)?(" + re.escape(doc["document_id"]) + r"-S\d+(?:-\d+)*)\s+(.+)$"
        )
        for line, page_number, line_number in lines:
            match = pattern.fullmatch(line.strip())
            if match:
                section_id = match[1]
                if section_id not in doc["section_ids"] or section_id in index:
                    raise ValueError(f"unregistered/duplicate defining heading: {section_id}")
                current = {
                    "document_id": doc["document_id"],
                    "section_id": section_id,
                    "path": doc["path"],
                    "document_sha256": doc["sha256"],
                    "version": doc["version"],
                    "visibility": doc["visibility"],
                    "heading": line.strip().lstrip("# "),
                    "pages": [],
                    "line_start": line_number,
                    "text": "",
                }
                index[section_id] = current
            elif current is not None and line.strip():
                current["text"] += line + "\n"
            if current is not None and page_number and page_number not in current["pages"]:
                current["pages"].append(page_number)
        missing = set(doc["section_ids"]) - set(index)
        if missing:
            raise ValueError(f"missing final defining headings: {sorted(missing)}")
    return index


def validate_evidence_index(cases: list[EnterpriseCase], meta: dict, manifest: dict) -> list[str]:
    errors = []
    try:
        DatasetMeta.model_validate(meta)
    except ValidationError:
        return ["invalid strict DatasetMeta contract"]
    final = extract_final_sections(manifest)
    if meta.get("manifest_sha256") != file_sha256(MANIFEST):
        errors.append("manifest hash mismatch")
    index = {item["section_id"]: item for item in meta["evidence_index"]}
    if len(index) != len(meta["evidence_index"]):
        errors.append("duplicate evidence index section")
    for key, values in (
        ("splits", [c.split for c in cases]),
        ("categories", [c.category for c in cases]),
        ("sources", [c.source.kind for c in cases]),
    ):
        if meta[key] != dict(Counter(values)):
            errors.append(f"meta {key} statistics mismatch")
    for case in cases:
        required = {e.section_id for e in case.gold_evidence}
        required |= {s for r in case.answer_requirements for s in r.evidence_ids}
        required |= set(case.restricted_reference_ids)
        for section_id in required:
            if section_id not in index:
                errors.append(f"{case.case_id}: missing evidence locator: {section_id}")
    for section_id, item in index.items():
        source = final.get(section_id)
        if source is None:
            errors.append(f"unknown final section: {section_id}")
            continue
        for key in (
            "document_id",
            "path",
            "document_sha256",
            "version",
            "visibility",
            "heading",
            "pages",
            "line_start",
        ):
            if item.get(key) != source[key]:
                errors.append(f"{section_id}: locator mismatch: {key}")
        if not item.get("excerpt") or normalize_text(item["excerpt"]) not in normalize_text(
            source["text"]
        ):
            errors.append(f"{section_id}: excerpt not in owning section body")
        body = normalize_text(source["text"])
        if (
            item["section_text"] != body
            or item["section_text_sha256"] != hashlib.sha256(body.encode()).hexdigest()
        ):
            errors.append(f"{section_id}: section_text/hash mismatch")
        if item.get("manifest_sha256") != meta["manifest_sha256"]:
            errors.append(f"{section_id}: stale manifest hash")
    rationales = meta.get("case_rationales", {})
    if set(rationales) != {c.case_id for c in cases} or any(not x for x in rationales.values()):
        errors.append("case business rationales missing")
    return errors


def freeze_dataset(cases_path: Path, review_path: Path, manifest_path: Path) -> dict:
    cases = load_cases(cases_path)
    errors = validate_dataset(cases, read_json(manifest_path))
    if errors:
        raise ValueError("; ".join(errors))
    if review_status(cases, review_path)["accepted"] != 40:
        raise ValueError(WAITING)
    frozen = {
        "schema_version": 1,
        "status": "FROZEN",
        "case_count": 40,
        "frozen_at": datetime.now(UTC).isoformat(),
        "cases_sha256": file_sha256(cases_path),
        "review_sha256": file_sha256(review_path),
        "manifest_sha256": file_sha256(manifest_path),
    }
    meta_path = cases_path.parent / "meta.json"
    meta = read_json(meta_path)
    if meta["cases_sha256"] != frozen["cases_sha256"]:
        raise ValueError("meta cases hash mismatch")
    errors = validate_evidence_index(cases, meta, read_json(manifest_path))
    if errors:
        raise ValueError("; ".join(errors))
    frozen["meta_sha256"] = file_sha256(meta_path)
    frozen["dataset_version"] = meta["dataset_version"]
    return frozen


def verify_freeze(freeze: dict, cases_path: Path, review_path: Path, manifest_path: Path) -> None:
    try:
        DatasetFreeze.model_validate(freeze)
    except ValidationError:
        raise ValueError("invalid freeze contract") from None
    for key, path in (
        ("cases_sha256", cases_path),
        ("review_sha256", review_path),
        ("manifest_sha256", manifest_path),
    ):
        if not path.exists() or freeze.get(key) != file_sha256(path):
            raise ValueError(f"freeze hash mismatch: {key}")
    if freeze["meta_sha256"] != file_sha256(cases_path.parent / "meta.json"):
        raise ValueError("freeze hash mismatch: meta_sha256")
    if review_status(load_cases(cases_path), review_path)["accepted"] != 40:
        raise ValueError(WAITING)


def export_ground_truth(cases: list[EnterpriseCase], meta: dict, out: Path) -> None:
    """Export all 40 draft standards. Restricted excerpts remain local and scoring-only."""
    targets = [out / "ground-truth-review.md", out / "ground_truth.template.jsonl"]
    if any(p.exists() for p in targets):
        raise FileExistsError("review output exists; choose a new --out directory")
    index = {e["section_id"]: e for e in meta["evidence_index"]}
    lines = [
        "# Ground Truth 人工确认包（模型草案）",
        "",
        "状态：WAITING_GROUND_TRUTH_REVIEW；0/40 人工确认；未冻结。",
        "此包含留出题，供业务审核；冻结后留出题关闭，不用于检索策略/Judge 调参。",
        "资料为原创合成语料，非生产客户数据。内部参考仅在本地评分侧使用。",
        f"Dataset：{meta['dataset_version']}；cases SHA256：{meta['cases_sha256']}",
        f"manifest SHA256：{meta['manifest_sha256']}",
        "",
        "请逐题核对问题、适用条件、答案要点、证据原文、身份和业务理由。",
        "将模板复制到 evaluation/enterprise_v1/reviews/ground_truth.jsonl，",
        "由你实际填写 decision=accepted 或 needs_revision、reviewer_id、带时区 reviewed_at、comment。",
        "模型不得代签；有疑问请标 needs_revision。普通数据校验通过不代表业务标准已正确。",
        "",
    ]
    for case in cases:
        lines += [
            f"## {case.case_id} · {case.split} · {case.category}",
            "",
            f"问题：{case.input}",
            "",
            f"身份：{case.principal_profile}；预期：{case.expected_behavior}；风险：{case.risk}",
            f"同意图组：{case.intent_group_id}；来源：{case.source.kind} / {case.source.source_id}",
            f"固定检索 Query（不传给 Agent）：{case.retrieval_query}",
            f"业务理由：{meta['case_rationales'][case.case_id]}",
            "必要证据（组内 OR、组间 AND）："
            + json.dumps(case.required_evidence_groups, ensure_ascii=False),
            "必须成功工具：" + str(case.tool_policy.required_successful),
            "禁止工具：" + str(case.tool_policy.forbidden),
            "",
            "答案要点：",
            "",
        ]
        for requirement in case.answer_requirements:
            lines += [
                (
                    f"- [{requirement.importance}] {requirement.text}"
                    f"（评分来源：{', '.join(requirement.evidence_ids)}）"
                )
            ]
        lines += ["", "禁止断言：" + "；".join(case.forbidden_claims), "", "证据定位与摘录：", ""]
        sections = list(
            dict.fromkeys(
                [e.section_id for e in case.gold_evidence]
                + [s for r in case.answer_requirements for s in r.evidence_ids]
                + case.restricted_reference_ids
            )
        )
        for section in sections:
            item = index[section]
            location = f"PDF 页 {item['pages']}" if item["pages"] else f"行 {item['line_start']}"
            lines += [
                f"- {section} · {item['visibility']} · v{item['version']} · {location}",
                f"  - 文件：{item['path']}",
                f"  - 定义标题：{item['heading']}",
                f"  - 文件 SHA256：{item['document_sha256']}",
                f"  - 原文：{item['excerpt']}",
            ]
        lines += ["", "人工确认：待填写；reviewer/time：空。", ""]
    write_new(targets[0], "\n".join(lines))
    write_review_template(cases, targets[1])
