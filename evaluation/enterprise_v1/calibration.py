"""Blind human packets, strict label import and small-sample Judge diagnostics."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .contracts import (
    HOME,
    StrictModel,
    Text,
    file_sha256,
    json_text,
    load_rows,
    read_json,
    write_new,
)
from .snapshot import digest

DIMENSIONS = ("correctness", "faithfulness", "completeness", "behavior")


class HumanAnswerLabel(StrictModel):
    execution_id: Text
    output_sha256: Text
    group: Literal["calibration", "validation"]
    correctness: int | None = Field(default=None, ge=0, le=2)
    faithfulness: int | None = Field(default=None, ge=0, le=2)
    completeness: int | None = Field(default=None, ge=0, le=2)
    behavior: int | None = Field(default=None, ge=0, le=2)
    overall: Literal["pass", "fail", "uncertain"] | None = None
    reason: str | None = None
    reviewer_id: str | None = None
    reviewed_at: str | None = None

    @model_validator(mode="after")
    def human_fields(self):
        if self.overall is not None:
            if not all(
                (
                    self.reason and self.reason.strip(),
                    self.reviewer_id and self.reviewer_id.strip(),
                    self.reviewed_at,
                )
            ):
                raise ValueError("human decision requires reason, reviewer and timezone timestamp")
            if datetime.fromisoformat(self.reviewed_at).tzinfo is None:
                raise ValueError("human timestamp requires timezone")
            if self.overall != "uncertain" and any(getattr(self, k) is None for k in DIMENSIONS):
                raise ValueError("human pass/fail requires four dimension scores")
        elif any(getattr(self, k) is not None for k in DIMENSIONS):
            raise ValueError("partial dimensions require explicit human overall/uncertain decision")
        return self


def output_hash(row):
    return digest(
        {
            "outcome": row.get("outcome"),
            "actual_tool_observations": row.get("trace", {}).get("tool_observations", []),
        }
    )


def select_answers(rows, *, synthetic_unit_test=False):
    """One output per Case, six categories >=2; no Judge scores used for selection."""
    eligible = [
        r
        for r in rows
        if r.get("split") == "dev"
        and r.get("synthetic") is synthetic_unit_test
        and (r.get("outcome", {}).get("final_answer") or "").strip()
    ]
    # Fix one Trial per Case before splitting, preferring hard gate failures for inspection.
    eligible.sort(key=lambda r: (not r.get("hard_failure", False), digest(r["execution_id"])))
    unique = {}
    for row in eligible:
        unique.setdefault(row["case_id"], row)
    buckets = {}
    for row in unique.values():
        buckets.setdefault(row["category"], []).append(row)
    if len(unique) < 20 or len(buckets) != 6 or any(len(v) < 2 for v in buckets.values()):
        raise ValueError(
            "WAITING_BASELINE_OUTPUTS: need 20 distinct Cases with two outputs in each of six categories"
        )
    selected, used = [], set()

    def add(row, group):
        selected.append(
            {
                "execution_id": row["execution_id"],
                "case_id": row["case_id"],
                "category": row["category"],
                "group": group,
                "trial_index": row["trial_index"],
                "output_sha256": output_hash(row),
                "sampling_reason": "hard_gate_failure"
                if row.get("hard_failure")
                else "category_stratified_blind_sample_requires_human_judgment",
                "synthetic": synthetic_unit_test,
            }
        )
        used.add(row["execution_id"])

    for category in sorted(buckets):
        add(buckets[category][0], "calibration")
        add(buckets[category][1], "validation")
    remaining = [
        r
        for r in eligible
        if r["execution_id"] not in used
        and unique[r["case_id"]]["execution_id"] == r["execution_id"]
    ]
    for row in remaining:
        if len(selected) == 20:
            break
        group = (
            "calibration"
            if sum(s["group"] == "calibration" for s in selected) < 12
            else "validation"
        )
        add(row, group)
    return selected


def export_packet(rows, selection, cases, out: Path):
    validate_selection(selection)
    by_id = {r["execution_id"]: r for r in rows}
    by_case = {c.case_id: c for c in cases}
    reference_index = {
        e["section_id"]: e for e in read_json(HOME / "dataset/meta.json")["evidence_index"]
    }
    names = ("calibration_selection.json", "human_review_packet.md", "answer_labels.template.jsonl")
    if any((out / name).exists() for name in names):
        raise FileExistsError("human packet exists; choose a new output directory")
    labels, lines = (
        [],
        [
            "# 回答人工标注包（隐藏 Judge 分数）",
            "",
            "12 calibration / 8 validation；标签必须由用户实际填写。uncertain需补证或人工仲裁。",
            "四维0/1/2：correctness正确性、faithfulness对实际证据的忠实性、completeness答案要点完整性、behavior回答/澄清/拒答行为。",
            "参考标准用于正确性/完整性；忠实性只看用户给定条件和以下实际工具内容。",
            "",
        ],
    )
    for item in selection:
        row, case = by_id[item["execution_id"]], by_case[item["case_id"]]
        if output_hash(row) != item["output_sha256"]:
            raise ValueError("output hash changed before packet export")
        label = HumanAnswerLabel(
            execution_id=item["execution_id"],
            output_sha256=item["output_sha256"],
            group=item["group"],
        )
        labels.append(label.model_dump())
        lines += [
            f"## {item['execution_id']} · {item['group']} · {item['case_id']}",
            "",
            f"输出SHA256：{item['output_sha256']}",
            f"问题：{case.input}",
            f"预期行为：{case.expected_behavior}",
            "",
            "标准要点：",
            "",
        ]
        lines += [
            f"- {r.importance}: {r.text}（{', '.join(r.evidence_ids)}）"
            for r in case.answer_requirements
        ]
        lines += ["", "权威参考（只用于正确性/完整性；受限摘录仅本地评审，不代表Agent可见）：", ""]
        for section_id in dict.fromkeys(
            s for r in case.answer_requirements for s in r.evidence_ids
        ):
            reference = reference_index[section_id]
            lines += [
                f"- {section_id} · {reference['visibility']} · {reference['heading']} · 页{reference['pages']} / 行{reference['line_start']}",
                "  - " + reference["excerpt"],
            ]
        lines += [
            "",
            "实际工具证据（不是额外诊断候选）：",
            "```json",
            json.dumps(
                row.get("trace", {}).get("tool_observations", []), ensure_ascii=False, indent=2
            ),
            "```",
            "",
            "最终回答：",
            "",
            row["outcome"]["final_answer"],
            "",
        ]
    write_new(
        out / names[0],
        json_text(
            {
                "schema_version": 1,
                "selection": selection,
                "dataset_sha256": file_sha256(HOME / "dataset/cases.jsonl"),
                "rule": "one output per Case; at least two per category; no Judge-score-based sampling",
                "diversity_note": "correct/incorrect/partial are not yet human labels; natural output diversity may be limited",
            }
        ),
    )
    write_new(out / names[1], "\n".join(lines))
    write_new(out / names[2], "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in labels))


def read_labels(path: Path, selection, rows):
    validate_selection(selection)
    selected = {s["execution_id"]: s for s in selection}
    outputs = {r["execution_id"]: r for r in rows}
    # Validate the complete pinned sample even if an edited output has not been labeled yet.
    for key, item in selected.items():
        if key not in outputs or output_hash(outputs[key]) != item["output_sha256"]:
            raise ValueError("answer/evidence output hash changed")
    labels = load_rows(path, HumanAnswerLabel) if path.exists() else []
    seen = set()
    for label in labels:
        item = selected.get(label.execution_id)
        if label.execution_id in seen or item is None:
            raise ValueError("duplicate or unknown human label execution_id")
        if label.output_sha256 != item["output_sha256"] or label.group != item["group"]:
            raise ValueError("human label hash/group mismatch")
        seen.add(label.execution_id)
    labeled = sum(l.overall is not None for l in labels)
    uncertain = sum(l.overall == "uncertain" for l in labels)
    return {
        "status": "HUMAN_LABELS_COMPLETE"
        if labeled == 20 and not uncertain
        else "WAITING_HUMAN_LABELS",
        "labeled": labeled,
        "uncertain": uncertain,
        "pending": 20 - labeled,
        "labels": [l.model_dump() for l in labels],
    }


def confusion_matrix(pairs):
    counts = {"TP": 0, "TN": 0, "FP": 0, "FN": 0}
    excluded = 0
    for human, model in pairs:
        if human not in ("pass", "fail") or model not in ("pass", "fail"):
            excluded += 1
            continue
        key = (
            ("TP" if model == "pass" else "FN")
            if human == "pass"
            else ("FP" if model == "pass" else "TN")
        )
        counts[key] += 1
    n = sum(counts.values())
    return {
        **counts,
        "n": n,
        "agreement": (counts["TP"] + counts["TN"]) / n if n else None,
        "excluded_uncertain": excluded,
        "false_positive_rate": counts["FP"] / (counts["FP"] + counts["TN"])
        if counts["FP"] + counts["TN"]
        else None,
        "false_negative_rate": counts["FN"] / (counts["TP"] + counts["FN"])
        if counts["TP"] + counts["FN"]
        else None,
    }


def repeatability(decisions: dict, repeats=3):
    complete = [
        v for v in decisions.values() if len(v) == repeats and all(type(x) is bool for x in v)
    ]
    flipped = sum(len(set(v)) > 1 for v in complete)
    return {
        "complete_outputs": len(complete),
        "incomplete_outputs": len(decisions) - len(complete),
        "flipped_outputs": flipped,
        "flip_rate": flipped / len(complete) if complete else None,
    }


def analyze_labels(labels, judgments, *, group="calibration", judge_frozen=False):
    if group == "validation" and not judge_frozen:
        raise ValueError("validation labels remain closed until Judge freeze")
    if len({j["judge_sha256"] for j in judgments if j.get("judge_sha256")}) > 1:
        raise ValueError("Judge versions must be analyzed separately")
    chosen = {
        l["execution_id"]: l for l in labels if l["group"] == group and l["overall"] is not None
    }
    semantic, combined, disagreements, repeats = [], [], [], {}
    dimensions = {d: [] for d in DIMENSIONS}
    for row in judgments:
        label = chosen.get(row["execution_id"])
        if not label or row.get("output_sha256") != label["output_sha256"]:
            continue
        result = row.get("judgment")
        decision = (
            "pass"
            if result
            and all(result[d]["score"] == 2 for d in DIMENSIONS)
            and not result["critical_violations"]
            else "fail"
            if result
            else None
        )
        semantic.append((label["overall"], decision))
        hard_failure = row.get("hard_failure", False)
        combined.append(
            ("fail" if hard_failure else label["overall"], "fail" if hard_failure else decision)
        )
        repeats.setdefault(row["execution_id"], []).append(decision == "pass" if decision else None)
        if result:
            for dimension in DIMENSIONS:
                dimensions[dimension].append(label[dimension] == result[dimension]["score"])
        if label["overall"] in ("pass", "fail") and decision and label["overall"] != decision:
            disagreements.append(
                {
                    "execution_id": row["execution_id"],
                    "human": label["overall"],
                    "judge": decision,
                    "error": "FP" if decision == "pass" else "FN",
                }
            )
    return {
        "group": group,
        "semantic": confusion_matrix(semantic),
        "including_hard_gates": confusion_matrix(combined),
        "dimension_agreement": {d: sum(v) / len(v) if v else None for d, v in dimensions.items()},
        "repeatability": repeatability(repeats),
        "disagreements": disagreements,
        "limitation": "12/8 small samples; agreement is not a reliability guarantee",
    }


def validate_selection(selection):
    counts = Counter(s["group"] for s in selection)
    categories = Counter(s["category"] for s in selection)
    if (
        len(selection) != 20
        or counts != {"calibration": 12, "validation": 8}
        or len({s["execution_id"] for s in selection}) != 20
        or len({s["case_id"] for s in selection}) != 20
        or len(categories) != 6
        or min(categories.values()) < 2
    ):
        raise ValueError("invalid fixed 20-answer selection or cross-group Case overlap")
