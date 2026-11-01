from __future__ import annotations

import asyncio
import json
from dataclasses import asdict
from typing import Any

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import Field

from app.business.principal import Principal
from app.chat.agent import build_agent, stream_agent
from app.tool_runtime import ToolArguments, ToolSpec
from evaluation.graders import grade_expected_tool

CASE_ID = "order-status-001"
USER_INPUT = "查询订单 SO-2026-1001 的状态"
EXPECTED_TOOL = "query_order"
EXPECTED_ARGUMENTS = {"order_no": "SO-2026-1001"}


class ScriptedToolModel(FakeMessagesListChatModel):
    """Deterministic model used to validate the evaluation pipeline itself."""

    def bind_tools(self, tools, **kwargs):
        return self


class QueryOrderArguments(ToolArguments):
    order_no: str = Field(min_length=1, max_length=64)


async def run_order_status_evaluation(model) -> dict[str, Any]:
    executed_as_user_ids: list[str] = []

    async def query_order(arguments: QueryOrderArguments, context) -> dict[str, Any]:
        executed_as_user_ids.append(context.user_id)
        return {
            "order_no": arguments.order_no,
            "status": "completed",
        }

    query_order_spec = ToolSpec(
        name="query_order",
        arguments_model=QueryOrderArguments,
        handler=query_order,
        permission="orders:read",
        authorize=lambda arguments, context: True,
        description="按订单号查询当前用户有权访问的订单。",
    )
    principal = Principal.for_user(
        user_id="alice",
        username="alice",
        display_name="Alice",
        role="customer",
    )
    agent = build_agent(model, principal, specs=[query_order_spec])
    events = [
        event
        async for event in stream_agent(
            agent,
            [HumanMessage(content=USER_INPUT)],
        )
    ]

    grade = grade_expected_tool(
        events,
        expected_name=EXPECTED_TOOL,
        expected_arguments=EXPECTED_ARGUMENTS,
    )
    messages = [payload for kind, payload in events if kind == "message"]
    tool_messages = [message for message in messages if message["role"] == "tool"]
    final_messages = [
        message
        for message in messages
        if message["role"] == "assistant" and not message.get("tool_calls")
    ]

    return {
        "case_id": CASE_ID,
        "input": USER_INPUT,
        **asdict(grade),
        "tool_observation": (
            json.loads(tool_messages[-1]["content"]) if tool_messages else None
        ),
        "final_answer": final_messages[-1]["content"] if final_messages else None,
        "executed_as_user_ids": executed_as_user_ids,
        "message_roles": [message["role"] for message in messages],
    }


async def run_minimal_evaluation() -> dict[str, Any]:
    model = ScriptedToolModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call-order-1",
                        "name": EXPECTED_TOOL,
                        "args": EXPECTED_ARGUMENTS,
                    }
                ],
            ),
            AIMessage(content="订单 SO-2026-1001 当前状态：已完成。"),
        ]
    )
    return await run_order_status_evaluation(model)


def main() -> int:
    result = asyncio.run(run_minimal_evaluation())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
