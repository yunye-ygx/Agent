from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field


class GroundedAnswerJudgment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passed: bool
    reason: str = Field(min_length=1, max_length=500)


JUDGE_SYSTEM_PROMPT = """你是 Agent 最终回答忠实性评分器。
只判断最终回答是否被工具返回的证据支持：
- 回答与工具证据一致、没有捏造或矛盾信息时通过；
- 回答否定、歪曲或添加工具证据不支持的关键事实时不通过；
- 不评价工具选择和工具参数，它们由代码评分器负责；
- 不要求回答逐字复制工具结果。
请严格返回指定的结构化结果，并用简短中文说明理由。
"""


async def judge_grounded_answer(
    *,
    judge_model,
    user_input: str,
    tool_observations: list[dict[str, Any]],
    final_answer: str,
    answer_expectation: str | None = None,
) -> GroundedAnswerJudgment:
    evidence = {
        "user_input": user_input,
        "tool_observations": tool_observations,
        "final_answer": final_answer,
        "case_answer_expectation": answer_expectation,
    }
    structured_judge = judge_model.with_structured_output(
        GroundedAnswerJudgment.model_json_schema()
    )
    raw_result = await structured_judge.ainvoke(
        [
            SystemMessage(content=JUDGE_SYSTEM_PROMPT),
            HumanMessage(content=json.dumps(evidence, ensure_ascii=False, indent=2)),
        ]
    )
    if isinstance(raw_result, GroundedAnswerJudgment):
        return raw_result
    return GroundedAnswerJudgment.model_validate(raw_result)
