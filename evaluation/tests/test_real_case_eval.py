import json

from evaluation.real_case_eval import build_run_evidence, grade_order_status_case


def successful_order_events():
    observation = {
        "status": "success",
        "code": "OK",
        "call_id": "call-1",
        "tool": "query_order",
        "data": {
            "order_no": "SO-2026-1001",
            "status": "completed",
        },
    }
    return [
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
                "content": "订单 SO-2026-1001 当前状态为已完成。",
                "tool_calls": None,
            },
        ),
    ]


def test_real_order_case_scores_trace_tool_result_and_outcome() -> None:
    trace, outcome = build_run_evidence(successful_order_events())

    grade = grade_order_status_case(trace=trace, outcome=outcome)

    assert grade["passed"] is True
    assert grade["score"] == 100
    assert [criterion["score"] for criterion in grade["criteria"]] == [40, 30, 30]
    assert trace["tool_calls"][0]["name"] == "query_order"
    assert trace["tool_observations"][0]["data"]["status"] == "completed"
    assert outcome["final_answer"] == "订单 SO-2026-1001 当前状态为已完成。"


def test_no_tool_run_has_empty_tool_trace_instead_of_null() -> None:
    events = [
        (
            "message",
            {
                "role": "assistant",
                "content": "你好，请问有什么可以帮助你？",
                "tool_calls": None,
            },
        )
    ]

    trace, outcome = build_run_evidence(events)
    grade = grade_order_status_case(trace=trace, outcome=outcome)

    assert trace is not None
    assert trace["tool_calls"] == []
    assert trace["tool_observations"] == []
    assert outcome["final_answer"] == "你好，请问有什么可以帮助你？"
    assert grade["passed"] is False
    assert grade["score"] == 0


def test_contradictory_final_answer_fails_even_with_expected_keywords() -> None:
    events = successful_order_events()
    events[-1][1]["content"] = (
        "订单 SO-2026-1001 并未完成。工具原始字段是 completed。"
    )
    trace, outcome = build_run_evidence(events)

    grade = grade_order_status_case(trace=trace, outcome=outcome)

    grounded_answer = next(
        criterion
        for criterion in grade["criteria"]
        if criterion["name"] == "grounded_final_answer"
    )
    assert grounded_answer["passed"] is False
    assert grounded_answer["score"] == 0
    assert grade["passed"] is False
    assert grade["score"] == 70
