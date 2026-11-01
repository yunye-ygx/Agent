import pytest

from evaluation.minimal_eval import run_minimal_evaluation


@pytest.mark.asyncio
async def test_minimal_evaluation_runs_agent_and_grades_trace() -> None:
    result = await run_minimal_evaluation()

    assert result["case_id"] == "order-status-001"
    assert result["passed"] is True
    assert result["actual_calls"] == [
        {
            "id": "call-order-1",
            "name": "query_order",
            "args": {"order_no": "SO-2026-1001"},
        }
    ]
    assert result["tool_observation"]["status"] == "success"
    assert result["tool_observation"]["data"]["status"] == "completed"
    assert result["final_answer"] == "订单 SO-2026-1001 当前状态：已完成。"
    assert result["executed_as_user_ids"] == ["alice"]
    assert result["message_roles"] == ["assistant", "tool", "assistant"]
