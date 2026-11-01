from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolCallGrade:
    passed: bool
    reason: str
    actual_calls: list[dict[str, Any]]


def grade_expected_tool(
    events: list[tuple[str, dict[str, Any]]],
    *,
    expected_name: str,
    expected_arguments: dict[str, Any],
) -> ToolCallGrade:
    actual_calls: list[dict[str, Any]] = []
    for kind, payload in events:
        if kind != "message" or payload.get("role") != "assistant":
            continue
        for call in payload.get("tool_calls") or []:
            actual_calls.append(
                {
                    "id": call.get("id"),
                    "name": call.get("name"),
                    "args": call.get("args") or {},
                }
            )

    if len(actual_calls) != 1:
        return ToolCallGrade(
            passed=False,
            reason=f"期望恰好 1 次工具调用，实际为 {len(actual_calls)} 次。",
            actual_calls=actual_calls,
        )

    actual = actual_calls[0]
    if actual["name"] != expected_name:
        return ToolCallGrade(
            passed=False,
            reason=f"期望工具 {expected_name}，实际为 {actual['name']}。",
            actual_calls=actual_calls,
        )

    if actual["args"] != expected_arguments:
        expected_json = json.dumps(expected_arguments, ensure_ascii=False, sort_keys=True)
        actual_json = json.dumps(actual["args"], ensure_ascii=False, sort_keys=True)
        return ToolCallGrade(
            passed=False,
            reason=f"工具参数不符合预期：期望 {expected_json}，实际 {actual_json}。",
            actual_calls=actual_calls,
        )

    return ToolCallGrade(
        passed=True,
        reason="工具调用符合预期。",
        actual_calls=actual_calls,
    )
