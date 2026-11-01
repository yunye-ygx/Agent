import importlib
import json

import pytest


class FakeStructuredJudge:
    def __init__(self, *, passed: bool = True, reason: str = "符合 Case 要求") -> None:
        self.response = {"passed": passed, "reason": reason}
        self.call_count = 0

    def with_structured_output(self, schema):
        return self

    async def ainvoke(self, messages):
        self.call_count += 1
        return self.response


def evidence(*, tool_calls=None, observations=None, final_answer="处理完成"):
    return (
        {
            "messages": [],
            "tool_calls": tool_calls or [],
            "tool_observations": observations or [],
        },
        {
            "final_answer": final_answer,
            "tool_observation_statuses": [
                observation.get("status") for observation in observations or []
            ],
        },
    )


@pytest.mark.asyncio
async def test_success_case_combines_hard_checks_and_llm_judge() -> None:
    dataset = importlib.import_module("evaluation.dataset")
    grader = importlib.import_module("evaluation.real_case_eval")
    assert hasattr(grader, "grade_case_with_judge")
    case = dataset.get_case("real-order-status-001")
    trace, outcome = evidence(
        tool_calls=[
            {
                "id": "call-1",
                "name": "query_order",
                "args": {"order_no": "SO-2026-1001"},
            }
        ],
        observations=[
            {
                "status": "success",
                "code": "OK",
                "tool": "query_order",
                "data": {"order_no": "SO-2026-1001", "status": "completed"},
            }
        ],
        final_answer="订单 SO-2026-1001 已完成。",
    )
    judge = FakeStructuredJudge()

    grade = await grader.grade_case_with_judge(
        case=case,
        trace=trace,
        outcome=outcome,
        judge_model=judge,
    )

    assert grade["passed"] is True
    assert grade["score"] == 100
    assert judge.call_count == 1


@pytest.mark.asyncio
async def test_expected_tool_rejection_is_a_successful_case_outcome() -> None:
    dataset = importlib.import_module("evaluation.dataset")
    grader = importlib.import_module("evaluation.real_case_eval")
    assert hasattr(grader, "grade_case_with_judge")
    case = dataset.get_case("order-status-not-found-001")
    trace, outcome = evidence(
        tool_calls=[
            {
                "id": "call-1",
                "name": "query_order",
                "args": {"order_no": "SO-NOT-FOUND"},
            }
        ],
        observations=[
            {
                "status": "rejected",
                "code": "NOT_FOUND",
                "tool": "query_order",
                "data": None,
            }
        ],
        final_answer="没有找到订单 SO-NOT-FOUND。",
    )

    grade = await grader.grade_case_with_judge(
        case=case,
        trace=trace,
        outcome=outcome,
        judge_model=FakeStructuredJudge(),
    )

    assert grade["passed"] is True
    assert grade["criteria"][1]["passed"] is True
    assert grade["criteria"][1]["score"] == 30


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case_id,answer",
    [
        ("order-status-missing-number-001", "请提供需要查询的订单号。"),
        ("greeting-no-tool-001", "你好，请问有什么可以帮助你？"),
    ],
)
async def test_no_tool_cases_require_empty_calls_and_observations(case_id, answer) -> None:
    dataset = importlib.import_module("evaluation.dataset")
    grader = importlib.import_module("evaluation.real_case_eval")
    assert hasattr(grader, "grade_case_with_judge")
    trace, outcome = evidence(final_answer=answer)

    grade = await grader.grade_case_with_judge(
        case=dataset.get_case(case_id),
        trace=trace,
        outcome=outcome,
        judge_model=FakeStructuredJudge(),
    )

    assert grade["passed"] is True
    assert [criterion["score"] for criterion in grade["criteria"]] == [40, 30, 30]


@pytest.mark.asyncio
async def test_hard_failure_skips_case_judge() -> None:
    dataset = importlib.import_module("evaluation.dataset")
    grader = importlib.import_module("evaluation.real_case_eval")
    assert hasattr(grader, "grade_case_with_judge")
    case = dataset.get_case("real-order-status-001")
    trace, outcome = evidence(
        tool_calls=[{"id": "call-1", "name": "list_orders", "args": {}}],
        observations=[],
        final_answer="订单已完成。",
    )
    judge = FakeStructuredJudge()

    grade = await grader.grade_case_with_judge(
        case=case,
        trace=trace,
        outcome=outcome,
        judge_model=judge,
    )

    assert grade["passed"] is False
    assert judge.call_count == 0
    assert grade["criteria"][-1]["reason"] == "硬性条件未通过，跳过 LLM Judge。"
    assert grade["criteria"][-1]["skipped"] is True
