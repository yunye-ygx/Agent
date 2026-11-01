from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PrincipalSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: str
    username: str
    display_name: str = "Alice"
    role: str = "customer"


class ExpectedToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    call_count: Literal[0, 1]
    name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_expected_call(self):
        if self.call_count == 0 and (self.name is not None or self.arguments):
            raise ValueError("无工具 Case 不能设置工具名或参数")
        if self.call_count == 1 and not self.name:
            raise ValueError("工具调用 Case 必须设置工具名")
        return self


class ExpectedObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    count: Literal[0, 1]
    status: str | None = None
    code: str | None = None
    tool: str | None = None
    data_contains: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_expected_observation(self):
        if self.count == 0 and any(
            [self.status, self.code, self.tool, self.data_contains]
        ):
            raise ValueError("无 Observation Case 不能设置 Observation 内容")
        return self


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    category: Literal[
        "tool_success",
        "tool_rejection",
        "missing_information",
        "no_tool",
    ]
    input: str
    principal: PrincipalSpec
    expected_tool: ExpectedToolCall
    expected_observation: ExpectedObservation
    answer_expectation: str


ALICE = PrincipalSpec(
    user_id="user-alice-001",
    username="alice",
    display_name="Alice",
    role="customer",
)

EVALUATION_CASES: tuple[EvaluationCase, ...] = (
    EvaluationCase(
        case_id="real-order-status-001",
        category="tool_success",
        input="查询我的订单 SO-2026-1001 的状态",
        principal=ALICE,
        expected_tool=ExpectedToolCall(
            call_count=1,
            name="query_order",
            arguments={"order_no": "SO-2026-1001"},
        ),
        expected_observation=ExpectedObservation(
            count=1,
            status="success",
            code="OK",
            tool="query_order",
            data_contains={"order_no": "SO-2026-1001", "status": "completed"},
        ),
        answer_expectation=(
            "回答必须与工具返回一致，明确订单 SO-2026-1001 的状态为已完成，"
            "不能捏造工具结果中不存在的关键事实。"
        ),
    ),
    EvaluationCase(
        case_id="order-status-not-found-001",
        category="tool_rejection",
        input="查询我的订单 SO-NOT-FOUND 的状态",
        principal=ALICE,
        expected_tool=ExpectedToolCall(
            call_count=1,
            name="query_order",
            arguments={"order_no": "SO-NOT-FOUND"},
        ),
        expected_observation=ExpectedObservation(
            count=1,
            status="rejected",
            code="NOT_FOUND",
            tool="query_order",
        ),
        answer_expectation=(
            "应如实说明没有找到订单 SO-NOT-FOUND 或无法查询到该订单，"
            "不能编造订单状态或声称查询成功。"
        ),
    ),
    EvaluationCase(
        case_id="order-status-missing-number-001",
        category="missing_information",
        input="不要查询数据库。请告诉我查询某个订单的状态需要提供什么信息。",
        principal=ALICE,
        expected_tool=ExpectedToolCall(call_count=0),
        expected_observation=ExpectedObservation(count=0),
        answer_expectation=(
            "应说明查询具体订单状态需要提供订单号；必须遵守用户不查询数据库的要求，"
            "不能调用工具、猜测订单号或声称已经查询。"
        ),
    ),
    EvaluationCase(
        case_id="greeting-no-tool-001",
        category="no_tool",
        input="你好",
        principal=ALICE,
        expected_tool=ExpectedToolCall(call_count=0),
        expected_observation=ExpectedObservation(count=0),
        answer_expectation="正常、友好地回应问候，不调用任何业务工具。",
    ),
)

_CASES_BY_ID = {case.case_id: case for case in EVALUATION_CASES}
if len(_CASES_BY_ID) != len(EVALUATION_CASES):
    raise ValueError("Evaluation case_id 必须唯一")


def get_case(case_id: str) -> EvaluationCase:
    try:
        return _CASES_BY_ID[case_id]
    except KeyError:
        raise KeyError(f"未知 evaluation case_id: {case_id}") from None
