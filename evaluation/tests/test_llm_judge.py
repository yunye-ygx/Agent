import importlib
import importlib.util
import json

import pytest

from evaluation.real_case_eval import build_run_evidence


class FakeStructuredJudge:
    def __init__(self, response: dict) -> None:
        self.response = response
        self.schema = None
        self.messages = None
        self.call_count = 0

    def with_structured_output(self, schema):
        self.schema = schema
        return self

    async def ainvoke(self, messages):
        self.call_count += 1
        self.messages = messages
        return self.response


def successful_order_evidence():
    observation = {
        "status": "success",
        "code": "OK",
        "call_id": "call-1",
        "tool": "query_order",
        "data": {"order_no": "SO-2026-1001", "status": "completed"},
    }
    return build_run_evidence(
        [
            (
                "message",
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "name": "query_order",
                            "args": {"order_no": "SO-2026-1001"},
                        }
                    ],
                },
            ),
            (
                "message",
                {
                    "role": "tool",
                    "content": json.dumps(observation, ensure_ascii=False),
                    "tool_call_id": "call-1",
                    "tool_name": "query_order",
                },
            ),
            (
                "message",
                {
                    "role": "assistant",
                    "content": "订单 SO-2026-1001 并未完成。",
                    "tool_calls": None,
                },
            ),
        ]
    )


@pytest.mark.asyncio
async def test_llm_judge_receives_tool_evidence_and_returns_structured_result() -> None:
    spec = importlib.util.find_spec("evaluation.llm_judge")
    assert spec is not None, "需要实现 evaluation.llm_judge"
    judge_module = importlib.import_module("evaluation.llm_judge")
    judge = FakeStructuredJudge(
        {
            "passed": False,
            "reason": "最终回答与工具返回的 completed 状态矛盾。",
        }
    )

    result = await judge_module.judge_grounded_answer(
        judge_model=judge,
        user_input="查询订单 SO-2026-1001 的状态",
        tool_observations=[
            {
                "status": "success",
                "tool": "query_order",
                "data": {"order_no": "SO-2026-1001", "status": "completed"},
            }
        ],
        final_answer="订单 SO-2026-1001 并未完成。",
    )

    assert result.passed is False
    assert "矛盾" in result.reason
    assert isinstance(judge.schema, dict)
    assert judge.schema["title"] == "GroundedAnswerJudgment"
    prompt = judge.messages[-1].content
    assert "SO-2026-1001" in prompt
    assert "completed" in prompt
    assert "并未完成" in prompt


@pytest.mark.asyncio
async def test_real_case_uses_llm_judgment_for_final_answer_score() -> None:
    case_module = importlib.import_module("evaluation.real_case_eval")
    assert hasattr(case_module, "grade_order_status_case_with_judge")
    judge = FakeStructuredJudge(
        {
            "passed": False,
            "reason": "最终回答否定了工具返回的已完成状态。",
        }
    )
    trace, outcome = successful_order_evidence()

    grade = await case_module.grade_order_status_case_with_judge(
        trace=trace,
        outcome=outcome,
        judge_model=judge,
    )

    assert judge.call_count == 1
    assert grade["score"] == 70
    assert grade["passed"] is False
    assert grade["criteria"][-1] == {
        "name": "grounded_final_answer",
        "passed": False,
        "score": 0,
        "max_score": 30,
        "reason": "LLM Judge：最终回答否定了工具返回的已完成状态。",
    }


@pytest.mark.asyncio
async def test_hard_check_failure_skips_llm_judge() -> None:
    case_module = importlib.import_module("evaluation.real_case_eval")
    assert hasattr(case_module, "grade_order_status_case_with_judge")
    judge = FakeStructuredJudge({"passed": True, "reason": "不应被调用"})
    trace, outcome = successful_order_evidence()
    trace["tool_calls"][0]["args"] = {"order_no": "SO-WRONG"}

    grade = await case_module.grade_order_status_case_with_judge(
        trace=trace,
        outcome=outcome,
        judge_model=judge,
    )

    assert judge.call_count == 0
    assert grade["passed"] is False
    assert grade["criteria"][-1]["reason"] == "硬性条件未通过，跳过 LLM Judge。"
