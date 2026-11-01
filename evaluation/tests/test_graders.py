from evaluation.graders import grade_expected_tool


def assistant_tool_event(name: str, arguments: dict) -> tuple[str, dict]:
    return (
        "message",
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "call-1", "name": name, "args": arguments}],
        },
    )


def test_expected_tool_and_arguments_pass() -> None:
    events = [
        assistant_tool_event(
            "query_order",
            {"order_no": "SO-2026-1001"},
        )
    ]

    result = grade_expected_tool(
        events,
        expected_name="query_order",
        expected_arguments={"order_no": "SO-2026-1001"},
    )

    assert result.passed is True
    assert result.reason == "工具调用符合预期。"
    assert result.actual_calls == [
        {"id": "call-1", "name": "query_order", "args": {"order_no": "SO-2026-1001"}}
    ]


def test_wrong_tool_name_fails_with_evidence() -> None:
    events = [
        assistant_tool_event(
            "list_orders",
            {"page": 1},
        )
    ]

    result = grade_expected_tool(
        events,
        expected_name="query_order",
        expected_arguments={"order_no": "SO-2026-1001"},
    )

    assert result.passed is False
    assert "期望工具 query_order，实际为 list_orders" in result.reason
    assert result.actual_calls[0]["args"] == {"page": 1}


def test_wrong_arguments_fail_with_evidence() -> None:
    events = [
        assistant_tool_event(
            "query_order",
            {"order_no": "SO-2026-1002"},
        )
    ]

    result = grade_expected_tool(
        events,
        expected_name="query_order",
        expected_arguments={"order_no": "SO-2026-1001"},
    )

    assert result.passed is False
    assert "工具参数不符合预期" in result.reason
    assert "SO-2026-1002" in result.reason
