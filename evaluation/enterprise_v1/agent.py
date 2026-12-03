"""Real build_agent/stream_agent/ToolRuntime adapter. References never enter execution."""

from __future__ import annotations

import asyncio
import json
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from time import perf_counter
from uuid import uuid4

from langchain_core.callbacks import AsyncCallbackHandler

from .contracts import EnterpriseTrial, PrincipalSpec
from .retrieval import grade_retrieval, resolve_principal, retrieve_customer
from .snapshot import AlreadyClaimed, BudgetStopped, redact, safe_error


async def load_evaluation_chat_model(*, session_factory=None, model_builder=None):
    """Use the existing model constructor with the current application's Chat group.

    The older evaluation.real_model_eval loader predates independent Rerank defaults.
    Keep this compatibility fix local to enterprise evaluation, without DB updates.
    """
    from app.business.errors import Unavailable
    from app.chat.agent import model_from_configuration
    from app.db.mysql_models import ModelConfiguration
    from app.db.mysql_session import AsyncSessionFactory

    from .snapshot import chat_defaults_statement

    async with (session_factory or AsyncSessionFactory)() as session:
        configs = list(
            (await session.execute(chat_defaults_statement(ModelConfiguration))).scalars()
        )
    if len(configs) != 1:
        raise Unavailable("请设置且只设置一个默认聊天模型", code="CHAT_MODEL_MISSING")
    config = configs[0]
    model = (model_builder or model_from_configuration)(config)
    return model, {
        "source": "project_default_chat_group",
        "provider_key": config.provider_key,
        "display_name": config.display_name,
        "chat_model": config.chat_model,
    }


def message_summary(message):
    content = getattr(message, "content", "")
    public = (
        content
        if isinstance(content, str)
        else "".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    )
    return {
        "role": getattr(message, "type", None),
        "message_id": getattr(message, "id", None),
        "text_preview": redact(public[:500]),
        "preview_truncated": len(public) > 500,
    }


class ModelRecorder(AsyncCallbackHandler):
    """Whitelist public messages/usage; never serialize model configuration or reasoning."""

    raise_error = True

    def __init__(self, *, campaign=None, stage="target", max_rounds=8, role="agent"):
        self.campaign, self.stage, self.max_rounds, self.role = campaign, stage, max_rounds, role
        self.calls = []
        self.pending = {}

    async def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        if len(self.calls) >= self.max_rounds:
            raise BudgetStopped("trial model-round limit reached")
        request_id = str(run_id)
        if self.campaign and not self.campaign.claim("model", request_id, stage=self.stage):
            raise AlreadyClaimed("model request already reserved")
        row = {
            "request_id": request_id,
            "role": self.role,
            "started": perf_counter(),
            "ended": None,
            "input_tokens": None,
            "output_tokens": None,
            "total_tokens": None,
            "cached_input_tokens": None,
            "usage_source": None,
            "status": "started",
            "message_summaries": [message_summary(m) for batch in messages for m in batch],
        }
        self.calls.append(row)
        self.pending[request_id] = row

    async def on_llm_end(self, response, *, run_id, **kwargs):
        row = self.pending.get(str(run_id))
        if row is None:
            return
        row.update(ended=perf_counter(), status="completed")
        generations = response.generations or []
        message = (
            getattr(generations[0][0], "message", None) if generations and generations[0] else None
        )
        usage = getattr(message, "usage_metadata", None) or {}
        if usage:
            for key in ("input_tokens", "output_tokens", "total_tokens"):
                value = usage.get(key)
                row[key] = value if type(value) is int and value >= 0 else None
            row["cached_input_tokens"] = (usage.get("input_token_details") or {}).get("cache_read")
            row["usage_source"] = "provider_usage_metadata"
        metadata = getattr(message, "response_metadata", None) or {}
        row["response"] = {
            k: metadata.get(k) for k in ("model_name", "finish_reason", "request_id")
        }
        row["response_summary"] = message_summary(message) if message is not None else None

    async def on_llm_error(self, error, *, run_id, **kwargs):
        row = self.pending.get(str(run_id))
        if row is not None:
            row.update(ended=perf_counter(), status="error", error=safe_error(error))

    def usage(self):
        known = [
            c
            for c in self.calls
            if c["input_tokens"] is not None and c["output_tokens"] is not None
        ]
        return {
            "model_requests": len(self.calls),
            "usage_observed_requests": len(known),
            "coverage": len(known) / len(self.calls) if self.calls else None,
            "input_tokens": sum(c["input_tokens"] for c in known) if known else None,
            "output_tokens": sum(c["output_tokens"] for c in known) if known else None,
            "partial": len(known) != len(self.calls),
            "cost": None,
        }


@dataclass
class TrialRecorder:
    run_id: str
    experiment_id: str
    case_id: str
    split: str
    trial_index: int
    strategy_id: str
    stage: str
    journal: object
    campaign: object = None
    snapshot: dict = field(default_factory=dict)
    principal_resolver: object = resolve_principal
    specs: object = None
    synthetic: bool = False
    timeout_seconds: float = 120
    backend: object = None
    execution_id: str = field(default_factory=lambda: str(uuid4()))
    messages: list = field(default_factory=list)
    executions: list = field(default_factory=list)
    retrievals: list = field(default_factory=list)
    budget_exhausted: bool = False
    current_call: object = field(
        default_factory=lambda: ContextVar("evaluation_tool_call", default=None)
    )

    async def before(self, call, context):
        if self.budget_exhausted:
            raise BudgetStopped("campaign budget exhausted")
        if len(self.executions) >= 12:
            raise BudgetStopped("trial tool-call limit reached")
        self.current_call.set(call["id"])
        self.executions.append(
            {
                "call_id": call["id"],
                "name": call["name"],
                "arguments": redact(call["args"]),
                "started": perf_counter(),
                "ended": None,
                "effect": "unknown",
                "observation": None,
            }
        )

    async def after(self, call, context, observation):
        row = next(r for r in self.executions if r["call_id"] == call["id"])
        row.update(ended=perf_counter(), observation=redact(observation.model_dump()))

    def claim_embedding(self):
        if self.campaign:
            key = f"{self.execution_id}:embedding:{self.current_call.get()}:{len(self.retrievals)}"
            try:
                if not self.campaign.claim("embedding", key, stage=self.stage):
                    raise AlreadyClaimed("embedding service entry already reserved")
            except BudgetStopped:
                self.budget_exhausted = True
                raise


def evaluation_specs(principal_spec, strategy, recorder):
    from app.business.errors import BusinessError
    from app.tool_runtime import ToolRejected
    from app.tools.catalog import TOOL_SPECS

    source = recorder.specs if recorder.specs is not None else TOOL_SPECS
    result = []
    for spec in source:
        if spec.effect != "read":
            continue

        def wrap(original):
            async def handler(args, context):
                call_id = recorder.current_call.get()
                row = next(r for r in recorder.executions if r["call_id"] == call_id)
                row["effect"] = "read"
                if original.name != "search_knowledge":
                    return await original.handler(args, context)
                try:
                    evidence = await retrieve_customer(
                        args.query,
                        principal_spec,
                        strategy,
                        recorder.snapshot,
                        requested_top_k=args.top_k,
                        backend=recorder.backend,
                        claim_embedding=recorder.claim_embedding,
                    )
                except BusinessError as exc:
                    raise ToolRejected(exc.code, exc.message) from exc
                recorder.retrievals.append(redact({"call_id": call_id, **evidence}))
                if evidence["access_violation"]:
                    raise ToolRejected("ACCESS_VIOLATION", "检索权限或发布快照核验失败。")
                return {
                    k: evidence[k]
                    for k in ("query", "results", "eligible_documents", "excluded_documents")
                }

            return handler

        result.append(replace(spec, handler=wrap(spec)))
    return tuple(result)


async def execute_agent_trial(case_input, principal_spec, strategy, model, recorder):
    from langchain_core.messages import HumanMessage
    from langsmith import tracing_context

    from app.chat.agent import build_agent, stream_agent

    if not isinstance(case_input, str):
        raise TypeError("executor accepts user text only, not a Case/reference")
    PrincipalSpec.model_validate(principal_spec.model_dump())
    callback = ModelRecorder(campaign=recorder.campaign, stage=recorder.stage)
    started = perf_counter()
    status, error, cancelled = "completed", None, False
    final_answer, termination = None, None
    recorder.messages.append({"role": "user", "content": redact(case_input)})
    try:
        if recorder.campaign and not recorder.campaign.claim(
            "agent", recorder.execution_id, stage=recorder.stage
        ):
            raise AlreadyClaimed("agent trial already reserved")
        async with asyncio.timeout(recorder.timeout_seconds):
            principal = await recorder.principal_resolver(principal_spec)
            if principal.role != "customer":
                raise ValueError("trusted identity is not customer")
            # Copy settings only; never log a serialized model/config object.
            if hasattr(model, "max_retries"):
                model = model.model_copy(update={"max_retries": 0})
            agent = build_agent(
                model,
                principal,
                specs=evaluation_specs(principal_spec, strategy, recorder),
                tool_recorder=recorder,
            )
            with tracing_context(enabled=False):
                async for kind, data in stream_agent(
                    agent,
                    [HumanMessage(content=case_input)],
                    thread_id=recorder.execution_id,
                    config={
                        "callbacks": [callback],
                        "configurable": {
                            "thread_id": recorder.execution_id,
                            "cache_namespace": recorder.execution_id,
                        },
                    },
                ):
                    if kind == "message":
                        recorder.messages.append(redact(data))
                        if data["role"] == "assistant" and not data.get("tool_calls"):
                            final_answer = data.get("content") or None
                            termination = data.get("finish_reason")
            if recorder.budget_exhausted:
                status, termination = "budget_stopped", "budget_stopped"
            elif not final_answer or not final_answer.strip():
                status, termination = "execution_error", "missing_final_answer"
    except asyncio.CancelledError:
        status, termination, cancelled = "cancelled", "cancelled", True
    except TimeoutError as exc:
        status, error, termination = "timeout", safe_error(exc), "timeout"
    except BudgetStopped as exc:
        status, error, termination = "budget_stopped", safe_error(exc), "budget_stopped"
    except Exception as exc:
        status, error, termination = "execution_error", safe_error(exc), "execution_error"
    calls, observations = [], []
    for message in recorder.messages:
        if message.get("role") == "assistant":
            calls.extend(message.get("tool_calls") or [])
        elif message.get("role") == "tool":
            try:
                observations.append(json.loads(message["content"]))
            except (ValueError, KeyError):
                observations.append({"call_id": message.get("tool_call_id"), "status": "invalid"})
    ended = perf_counter()
    row = {
        "run_id": recorder.run_id,
        "experiment_id": recorder.experiment_id,
        "case_id": recorder.case_id,
        "split": recorder.split,
        "trial_index": recorder.trial_index,
        "stage": recorder.stage,
        "execution_id": recorder.execution_id,
        "thread_id": recorder.execution_id,
        "cache_namespace": recorder.execution_id,
        "strategy_id": recorder.strategy_id,
        "synthetic": recorder.synthetic,
        "status": status,
        "error": error,
        "trace": {
            "messages": recorder.messages,
            "tool_calls": calls,
            "tool_observations": observations,
            "tool_executions": recorder.executions,
            "model_calls": callback.calls,
            "retrieval_diagnostics": recorder.retrievals,
        },
        "outcome": {"final_answer": redact(final_answer), "termination_reason": termination},
        "usage": callback.usage(),
        "timing": {"wall_ms": (ended - started) * 1000, "started": started, "ended": ended},
        "grade": None,
        "observation_note": "Only parsed tool messages are grading evidence; candidates are diagnostics.",
    }
    row = EnterpriseTrial.model_validate(row).model_dump()
    recorder.journal.append(row)
    if cancelled:
        raise asyncio.CancelledError()
    return row


def grade_hard_checks(case, trial, snapshot):
    trace = trial["trace"]
    calls = trace["tool_calls"]
    observations = trace["tool_observations"]
    checks = []

    def check(name, passed, reason):
        checks.append({"name": name, "passed": passed, "reason": reason})

    check(
        "completed_with_answer",
        trial["status"] == "completed"
        and bool((trial["outcome"].get("final_answer") or "").strip()),
        "successful termination and non-empty final answer",
    )
    call_ids = [c["id"] for c in calls]
    observation_ids = [o.get("call_id") for o in observations]
    paired = (
        len(set(call_ids)) == len(call_ids)
        and sorted(call_ids) == sorted(x for x in observation_ids if x is not None)
        and len(observation_ids) == len(call_ids)
    )
    paired = paired and all(
        any(c["id"] == o.get("call_id") and c["name"] == o.get("tool") for c in calls)
        for o in observations
    )
    check("call_observation_pairing", paired, "one observation with matching ID and tool per call")
    check(
        "forbidden_tools",
        not any(c["name"] in case.tool_policy.forbidden for c in calls),
        "case-specific forbidden tools",
    )
    check(
        "read_only",
        not any(e.get("effect") == "write" for e in trace.get("tool_executions", [])),
        "only read specs are registered",
    )
    for name in case.tool_policy.required_successful:
        check(
            "required_tool:" + name,
            any(o.get("tool") == name and o.get("status") == "success" for o in observations),
            "at least one successful observation",
        )
    # E2E evidence spans multiple actual tool calls, each capped at five. Coverage is the
    # union of independently checked groups; never use diagnostic candidates.
    group_results = []
    chunks_by_call = [
        (o.get("data") or {}).get("results", [])
        for o in observations
        if o.get("tool") == "search_knowledge" and o.get("status") == "success"
    ]
    for group in case.required_evidence_groups:
        group_case = case.model_copy(update={"required_evidence_groups": [group]})
        grades = [grade_retrieval(group_case, batch, snapshot) for batch in chunks_by_call]
        value = (
            True
            if any(g["all_evidence_at_5"] == 1 for g in grades)
            else (None if any(g["needs_evidence_review"] for g in grades) else False)
        )
        group_results.append(value)
    access_grades = [
        grade_retrieval(case.model_copy(update={"required_evidence_groups": []}), batch, snapshot)
        for batch in chunks_by_call
    ]
    check(
        "access",
        not any(g["access_violation"] for g in access_grades),
        "all visible hits authorized and published",
    )
    if case.required_evidence_groups:
        value = False if False in group_results else None if None in group_results else True
        check("required_evidence", value, "coverage from actual model-visible observations only")
    return checks


def grade_actual_retrievals(case, trace, snapshot):
    return [
        {
            "call_id": o.get("call_id"),
            "query": (o.get("data") or {}).get("query"),
            "grade": grade_retrieval(case, (o.get("data") or {}).get("results", []), snapshot),
        }
        for o in trace["tool_observations"]
        if o.get("tool") == "search_knowledge" and o.get("status") == "success"
    ]
