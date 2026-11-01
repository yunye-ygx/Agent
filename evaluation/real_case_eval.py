from __future__ import annotations

import asyncio
import json
from time import perf_counter

from langchain_core.messages import HumanMessage

from app.business.principal import Principal
from app.chat.agent import build_agent, stream_agent
from app.tools.catalog import TOOL_SPECS
from evaluation.dataset import EvaluationCase
from evaluation.llm_judge import judge_grounded_answer
from evaluation.real_model_eval import load_default_chat_model

TASK = {
    "case_id": "real-order-status-001",
    "input": "查询我的订单 SO-2026-1001 的状态",
    "principal": {"user_id": "user-alice-001", "username": "alice"},
    "expected": {
        "tool_name": "query_order",
        "arguments": {"order_no": "SO-2026-1001"},
        "order_no": "SO-2026-1001",
        "status": "completed",
    },
}

RUBRIC = {
    "tool_call": {"max_score": 40},
    "tool_result": {"max_score": 30},
    "grounded_final_answer": {"max_score": 30},
    "pass_score": 100,
}


def _contains_expected(actual, expected) -> bool:
    if isinstance(expected, dict):
        if not expected:
            return True
        return isinstance(actual, dict) and all(
            key in actual and _contains_expected(actual[key], value)
            for key, value in expected.items()
        )
    return actual == expected


def grade_case_hard_checks(*, case: EvaluationCase, trace):
    calls = trace["tool_calls"]
    expected_call = case.expected_tool
    if expected_call.call_count == 0:
        tool_call_pass = len(calls) == 0
        tool_call_success_reason = "按 Case 要求未调用工具。"
    else:
        tool_call_pass = (
            len(calls) == 1
            and calls[0].get("name") == expected_call.name
            and (calls[0].get("args") or {}) == expected_call.arguments
        )
        tool_call_success_reason = "工具名称和参数符合 Case 预期。"

    observations = trace["tool_observations"]
    expected_observation = case.expected_observation
    if expected_observation.count == 0:
        tool_result_pass = len(observations) == 0
        tool_result_success_reason = "按 Case 要求没有工具 Observation。"
    else:
        tool_result_pass = (
            len(observations) == 1
            and (
                expected_observation.status is None
                or observations[0].get("status") == expected_observation.status
            )
            and (
                expected_observation.code is None
                or observations[0].get("code") == expected_observation.code
            )
            and (
                expected_observation.tool is None
                or observations[0].get("tool") == expected_observation.tool
            )
            and _contains_expected(
                observations[0].get("data"), expected_observation.data_contains
            )
        )
        tool_result_success_reason = "工具 Observation 符合 Case 预期。"

    return [
        {
            "name": "tool_call",
            "passed": tool_call_pass,
            "score": RUBRIC["tool_call"]["max_score"] if tool_call_pass else 0,
            "max_score": RUBRIC["tool_call"]["max_score"],
            "reason": (
                tool_call_success_reason
                if tool_call_pass
                else f"工具调用不符合 Case 预期，实际调用：{calls}"
            ),
        },
        {
            "name": "tool_result",
            "passed": tool_result_pass,
            "score": RUBRIC["tool_result"]["max_score"] if tool_result_pass else 0,
            "max_score": RUBRIC["tool_result"]["max_score"],
            "reason": (
                tool_result_success_reason
                if tool_result_pass
                else f"工具 Observation 不符合 Case 预期，实际结果：{observations}"
            ),
        },
    ]


async def grade_case_with_judge(*, case, trace, outcome, judge_model):
    criteria = grade_case_hard_checks(case=case, trace=trace)
    hard_checks_passed = all(criterion["passed"] for criterion in criteria)
    if hard_checks_passed:
        judgment = await judge_grounded_answer(
            judge_model=judge_model,
            user_input=case.input,
            tool_observations=trace["tool_observations"],
            final_answer=outcome.get("final_answer") or "",
            answer_expectation=case.answer_expectation,
        )
        final_criterion = {
            "name": "final_answer",
            "passed": judgment.passed,
            "score": RUBRIC["grounded_final_answer"]["max_score"] if judgment.passed else 0,
            "max_score": RUBRIC["grounded_final_answer"]["max_score"],
            "reason": f"LLM Judge：{judgment.reason}",
        }
    else:
        final_criterion = {
            "name": "final_answer",
            "passed": False,
            "skipped": True,
            "score": 0,
            "max_score": RUBRIC["grounded_final_answer"]["max_score"],
            "reason": "硬性条件未通过，跳过 LLM Judge。",
        }
    criteria.append(final_criterion)
    score = sum(criterion["score"] for criterion in criteria)
    return {
        "passed": score >= RUBRIC["pass_score"]
        and all(criterion["passed"] for criterion in criteria),
        "score": score,
        "max_score": 100,
        "criteria": criteria,
    }


def build_run_evidence(events):
    messages = [payload for kind, payload in events if kind == "message"]
    tool_calls = [
        call
        for message in messages
        if message.get("role") == "assistant"
        for call in message.get("tool_calls") or []
    ]
    tool_observations = []
    for message in messages:
        if message.get("role") != "tool":
            continue
        try:
            observation = json.loads(message.get("content") or "{}")
        except json.JSONDecodeError:
            observation = {"status": "invalid", "raw_content": message.get("content")}
        tool_observations.append(observation)
    final_messages = [
        message
        for message in messages
        if message.get("role") == "assistant" and not message.get("tool_calls")
    ]
    trace = {
        "messages": messages,
        "tool_calls": tool_calls,
        "tool_observations": tool_observations,
    }
    outcome = {
        "final_answer": final_messages[-1].get("content") if final_messages else None,
        "tool_observation_statuses": [
            observation.get("status") for observation in tool_observations
        ],
    }
    return trace, outcome


def grade_order_status_case(*, trace, outcome):
    expected = TASK["expected"]
    calls = trace["tool_calls"]
    tool_call_pass = (
        len(calls) == 1
        and calls[0].get("name") == expected["tool_name"]
        and (calls[0].get("args") or {}) == expected["arguments"]
    )
    observations = trace["tool_observations"]
    tool_result_pass = (
        len(observations) == 1
        and observations[0].get("status") == "success"
        and observations[0].get("tool") == expected["tool_name"]
        and (observations[0].get("data") or {}).get("order_no") == expected["order_no"]
        and (observations[0].get("data") or {}).get("status") == expected["status"]
    )
    answer = outcome.get("final_answer") or ""
    normalized_answer = answer.lower()
    contradiction_markers = ("未完成", "没有完成", "not completed", "incomplete")
    answer_contradicts_tool_result = any(
        marker in normalized_answer for marker in contradiction_markers
    )
    answer_pass = (
        tool_result_pass
        and not answer_contradicts_tool_result
        and expected["order_no"].lower() in normalized_answer
        and ("已完成" in answer or expected["status"].lower() in normalized_answer)
    )
    criteria = [
        {
            "name": "tool_call",
            "passed": tool_call_pass,
            "score": RUBRIC["tool_call"]["max_score"] if tool_call_pass else 0,
            "max_score": RUBRIC["tool_call"]["max_score"],
            "reason": (
                "正确选择 query_order 并传入目标订单号。"
                if tool_call_pass
                else f"工具调用不符合预期，实际调用：{calls}"
            ),
        },
        {
            "name": "tool_result",
            "passed": tool_result_pass,
            "score": RUBRIC["tool_result"]["max_score"] if tool_result_pass else 0,
            "max_score": RUBRIC["tool_result"]["max_score"],
            "reason": (
                "真实工具成功返回目标订单的 completed 状态。"
                if tool_result_pass
                else f"工具结果不符合预期，实际结果：{observations}"
            ),
        },
        {
            "name": "grounded_final_answer",
            "passed": answer_pass,
            "score": (
                RUBRIC["grounded_final_answer"]["max_score"] if answer_pass else 0
            ),
            "max_score": RUBRIC["grounded_final_answer"]["max_score"],
            "reason": (
                "最终回答包含订单号和工具返回的已完成状态。"
                if answer_pass
                else f"最终回答未被真实工具结果充分支持：{answer!r}"
            ),
        },
    ]
    score = sum(criterion["score"] for criterion in criteria)
    return {
        "passed": score >= RUBRIC["pass_score"] and all(
            criterion["passed"] for criterion in criteria
        ),
        "score": score,
        "max_score": 100,
        "criteria": criteria,
    }


async def grade_order_status_case_with_judge(*, trace, outcome, judge_model):
    grade = grade_order_status_case(trace=trace, outcome=outcome)
    criteria = grade["criteria"]
    hard_checks_passed = all(criterion["passed"] for criterion in criteria[:2])

    if not hard_checks_passed:
        criteria[-1] = {
            "name": "grounded_final_answer",
            "passed": False,
            "skipped": True,
            "score": 0,
            "max_score": RUBRIC["grounded_final_answer"]["max_score"],
            "reason": "硬性条件未通过，跳过 LLM Judge。",
        }
    else:
        judgment = await judge_grounded_answer(
            judge_model=judge_model,
            user_input=TASK["input"],
            tool_observations=trace["tool_observations"],
            final_answer=outcome.get("final_answer") or "",
        )
        criteria[-1] = {
            "name": "grounded_final_answer",
            "passed": judgment.passed,
            "score": (
                RUBRIC["grounded_final_answer"]["max_score"]
                if judgment.passed
                else 0
            ),
            "max_score": RUBRIC["grounded_final_answer"]["max_score"],
            "reason": f"LLM Judge：{judgment.reason}",
        }

    score = sum(criterion["score"] for criterion in criteria)
    return {
        "passed": score >= RUBRIC["pass_score"]
        and all(criterion["passed"] for criterion in criteria),
        "score": score,
        "max_score": 100,
        "criteria": criteria,
    }


async def run_real_order_case(*, model_loader=load_default_chat_model):
    model, model_metadata = await model_loader()
    principal = Principal.for_user(
        user_id=TASK["principal"]["user_id"],
        username=TASK["principal"]["username"],
        display_name="Alice",
        role="customer",
    )
    agent = build_agent(model, principal, specs=TOOL_SPECS)
    started = perf_counter()
    events = [
        event
        async for event in stream_agent(
            agent,
            [HumanMessage(content=TASK["input"])],
        )
    ]
    trace, outcome = build_run_evidence(events)
    grade = await grade_order_status_case_with_judge(
        trace=trace,
        outcome=outcome,
        judge_model=model,
    )
    return {
        "task": TASK,
        "trace": trace,
        "outcome": outcome,
        "rubric": RUBRIC,
        "grade": grade,
        "model": model_metadata,
        "judge": {"type": "llm_as_judge", "model": "same_as_agent"},
        "latency_ms": round((perf_counter() - started) * 1000, 2),
        "persistence": "memory_only",
    }


def main() -> int:
    try:
        result = asyncio.run(run_real_order_case())
    except Exception as exc:
        result = {
            "grade": {"passed": False},
            "error": {
                "type": type(exc).__name__,
                "code": getattr(exc, "code", "REAL_CASE_EVAL_FAILED"),
                "message": getattr(
                    exc,
                    "message",
                    "真实 Case 评测执行失败，请检查模型、数据库和工具服务。",
                ),
            },
            "persistence": "memory_only",
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["grade"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
