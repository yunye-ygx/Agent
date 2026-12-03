"""Synthetic storage/clock/model/tool fixtures; never formal trial results."""

import importlib
import importlib.util
import json

import pytest


def module(name):
    assert importlib.util.find_spec("evaluation.enterprise_v1." + name), name + " missing"
    return importlib.import_module("evaluation.enterprise_v1." + name)


@pytest.mark.asyncio
async def test_chat_loader_and_snapshot_ignore_independent_rerank_default(tmp_path):
    """Synthetic SQLite configuration only; never reads live credentials."""
    from contextlib import asynccontextmanager

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.db.mysql_models import ModelConfiguration

    engine = create_engine("sqlite:///:memory:")
    ModelConfiguration.__table__.create(engine)
    with Session(engine) as session:
        for provider, name in (("qwen", "SYNTHETIC_CHAT"), ("rerank", "SYNTHETIC_RERANK")):
            session.add(
                ModelConfiguration(
                    provider_key=provider,
                    provider_name=provider,
                    display_name=name,
                    base_url="https://example.test/v1",
                    api_key="SYNTHETIC_SECRET",
                    chat_model=name,
                    capabilities=[],
                    is_default=True,
                )
            )
        session.commit()

    class SyntheticAsyncSession:
        async def execute(self, statement):
            return sync_session.execute(statement)

    @asynccontextmanager
    async def factory():
        yield SyntheticAsyncSession()

    sync_session = Session(engine)
    try:
        a = module("agent")
        assert hasattr(a, "load_evaluation_chat_model"), "purpose-aware loader missing"
        built = []

        def synthetic_builder(config):
            built.append(config.chat_model)
            return "SYNTHETIC_MODEL"

        model, metadata = await a.load_evaluation_chat_model(
            session_factory=factory,
            model_builder=synthetic_builder,
        )
        identity = await module("snapshot").capture_chat_identity(factory)
        assert model == "SYNTHETIC_MODEL" and built == ["SYNTHETIC_CHAT"]
        assert metadata["chat_model"] == identity["model"] == "SYNTHETIC_CHAT"
        assert "SYNTHETIC_SECRET" not in json.dumps([metadata, identity])
    finally:
        sync_session.close()
        engine.dispose()


def test_snapshot_includes_legacy_open_documents_and_excludes_secrets():
    s = module("snapshot")
    value = s.build_snapshot(
        [
            {
                "document_id": "old",
                "filename": "legacy.md",
                "support_open": True,
                "document_status": "ACTIVE",
                "kb_status": "ACTIVE",
                "active_run_id": "r1",
                "run_document_id": "old",
                "run_status": "SUCCESS",
                "artifacts_available": True,
                "published_at": "2026-11-01",
                "version_no": 2,
                "file_hash": "oldhash",
                "embedding": {"model": "synthetic-embedding", "dimension": 3},
                "api_key": "SYNTHETIC_SECRET",
                "password": "SYNTHETIC_SECRET",
            },
        ],
        manifest={"documents": []},
        model_metadata={"model": "synthetic", "api_key": "SYNTHETIC_SECRET"},
        environment={"database": "synthetic-db", "index": "synthetic-index"},
        git={"dirty": True},
    )
    assert value["documents"][0]["customer_searchable"] is True
    assert value["documents"][0]["business_document_id"] is None
    assert "SYNTHETIC_SECRET" not in json.dumps(value)


@pytest.mark.parametrize("field,value", [("active_run_id", "changed"), ("support_open", False)])
def test_snapshot_drift_and_result_only_changes(field, value):
    s = module("snapshot")
    before = {
        "documents": [{"document_id": "d", "active_run_id": "r", "support_open": True}],
        "git": {"dirty": False},
    }
    after = json.loads(json.dumps(before))
    after["git"]["dirty"] = True
    assert s.compare_snapshots(before, after)["valid"] is True
    after["documents"][0][field] = value
    result = s.compare_snapshots(before, after)
    assert result["status"] == "INVALIDATED_BY_SNAPSHOT_DRIFT"


def test_budget_is_durable_and_consumed_before_request(tmp_path):
    s = module("snapshot")
    from evaluation.enterprise_v1.contracts import RunBudget

    clock = [1000.0]
    budget = RunBudget(max_model_requests=1)
    campaign = s.Campaign(tmp_path, {"dataset_hash": "synthetic"}, budget, clock=lambda: clock[0])
    assert campaign.claim("model", "request-1", stage="baseline")
    assert not campaign.claim("model", "request-1", stage="baseline")
    resumed = s.Campaign(
        tmp_path, {"dataset_hash": "synthetic"}, budget, resume=True, clock=lambda: clock[0]
    )
    with pytest.raises(s.BudgetStopped):
        resumed.claim("model", "request-2", stage="candidate")
    assert resumed.usage()["model"] == 1
    assert resumed.usage(stage="candidate")["model"] == 0
    with pytest.raises(ValueError, match="configuration"):
        s.Campaign(tmp_path, {"dataset_hash": "changed"}, budget, resume=True)


def test_wall_budget_survives_restart(tmp_path):
    s = module("snapshot")
    from evaluation.enterprise_v1.contracts import RunBudget

    now = [0.0]
    s.Campaign(tmp_path, {}, RunBudget(max_wall_minutes=1), clock=lambda: now[0])
    now[0] = 61.0
    resumed = s.Campaign(
        tmp_path, {}, RunBudget(max_wall_minutes=1), resume=True, clock=lambda: now[0]
    )
    with pytest.raises(s.BudgetStopped):
        resumed.claim("agent", "next", stage="baseline")


def test_journal_recovers_by_unique_key_preserving_corrupt_tail(tmp_path):
    s = module("snapshot")
    path = tmp_path / "trials.jsonl"
    journal = s.TrialJournal(path)
    row = {
        "experiment_id": "synthetic",
        "case_id": "a",
        "trial_index": 1,
        "stage": "baseline",
        "status": "execution_error",
    }
    assert journal.append(row)
    assert not journal.append(row)
    with path.open("ab") as stream:
        stream.write(b'{"broken":')
    restarted = s.TrialJournal(path)
    assert restarted.rows() == [row]
    assert restarted.recovery_warnings
    assert restarted.append(row | {"case_id": "b"})
    assert len(s.TrialJournal(path).rows()) == 2
    assert b'{"broken":' in path.read_bytes()
    assert list(tmp_path.glob("*.quarantine-*"))


def test_exit_codes_distinguish_task_failure_and_incomplete_report():
    s = module("snapshot")
    assert s.exit_code(["pass", "fail"]) == 1
    assert s.exit_code(["pass", "not_run"]) == 2
    assert s.exit_code(["grading_error"]) == 2
    assert s.exit_code(["pass"]) == 0
    assert s.exit_code([], waiting=True) == 3
    assert s.exit_code([], stopped=True) == 4


def synthetic_model(responses):
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel

    class SyntheticModel(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    return SyntheticModel(responses=responses)


def synthetic_recorder(tmp_path, **kwargs):
    a = module("agent")
    from app.business.principal import Principal

    async def resolver(spec):
        return Principal.for_user(
            user_id=spec.user_id, username="synthetic", display_name="synthetic", role="customer"
        )

    return a.TrialRecorder(
        run_id="synthetic",
        experiment_id="synthetic-control",
        case_id="synthetic",
        split="dev",
        trial_index=1,
        strategy_id="control_5",
        stage="synthetic_test",
        journal=module("snapshot").TrialJournal(tmp_path / "trials.jsonl"),
        principal_resolver=resolver,
        synthetic=True,
        **kwargs,
    )


@pytest.mark.asyncio
async def test_no_tool_trial_has_trace_and_independent_execution_ids(tmp_path):
    a = module("agent")
    from langchain_core.messages import AIMessage

    from evaluation.enterprise_v1.contracts import PrincipalSpec, StrategySpec

    principal = PrincipalSpec(profile="customer", user_id="synthetic")
    strategy = StrategySpec(strategy_id="control_5", candidate_k=5)
    results = []
    for n in range(2):
        recorder = synthetic_recorder(tmp_path / str(n), specs=[])
        results.append(
            await a.execute_agent_trial(
                "hello",
                principal,
                strategy,
                synthetic_model([AIMessage(content="synthetic hello")]),
                recorder,
            )
        )
    assert results[0]["execution_id"] != results[1]["execution_id"]
    assert results[0]["trace"]["tool_calls"] == []
    assert results[0]["trace"]["messages"][0]["content"] == "hello"
    assert results[0]["trace"]["model_calls"]
    assert results[0]["usage"]["input_tokens"] is None
    assert results[0]["synthetic"] is True


@pytest.mark.asyncio
async def test_real_toolruntime_is_used_with_synthetic_handler_and_paired_observation(tmp_path):
    a = module("agent")
    from langchain_core.messages import AIMessage

    from app.tool_runtime import ToolArguments, ToolSpec
    from evaluation.enterprise_v1.contracts import PrincipalSpec, StrategySpec

    class Args(ToolArguments):
        order_no: str

    invoked = []

    async def handler(args, context):
        invoked.append(context.user_id)
        return {"synthetic": True, "status": "completed"}

    spec = ToolSpec(
        name="query_order",
        arguments_model=Args,
        handler=handler,
        permission="orders:read",
        authorize=lambda a, c: True,
        description="synthetic read tool",
    )
    recorder = synthetic_recorder(tmp_path, specs=[spec])
    result = await a.execute_agent_trial(
        "synthetic order",
        PrincipalSpec(profile="customer", user_id="synthetic"),
        StrategySpec(strategy_id="control_5", candidate_k=5),
        synthetic_model(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {"id": "call-1", "name": "query_order", "args": {"order_no": "SYN"}}
                    ],
                ),
                AIMessage(content="synthetic answer contradicts tool: not completed"),
            ]
        ),
        recorder,
    )
    assert invoked == ["synthetic"]
    assert result["trace"]["tool_observations"][0]["call_id"] == "call-1"
    assert result["trace"]["tool_executions"][0]["effect"] == "read"
    assert result["outcome"]["final_answer"].endswith("not completed")
    # The executor preserves the contradiction; a successful tool is not a semantic pass.
    assert result["grade"] is None


@pytest.mark.asyncio
async def test_empty_answer_and_timeout_are_persisted(tmp_path):
    a = module("agent")
    from langchain_core.messages import AIMessage

    from evaluation.enterprise_v1.contracts import PrincipalSpec, StrategySpec

    p = PrincipalSpec(profile="customer", user_id="synthetic")
    st = StrategySpec(strategy_id="control_5", candidate_k=5)
    recorder = synthetic_recorder(tmp_path / "empty", specs=[])
    result = await a.execute_agent_trial(
        "hi", p, st, synthetic_model([AIMessage(content="")]), recorder
    )
    assert result["status"] == "execution_error"
    assert recorder.journal.rows()[0]["outcome"]["final_answer"] is None
    timed = synthetic_recorder(tmp_path / "timeout", specs=[], timeout_seconds=0)
    result = await a.execute_agent_trial(
        "hi", p, st, synthetic_model([AIMessage(content="hi")]), timed
    )
    assert result["status"] == "timeout"
    assert timed.journal.rows()[0]["trace"] is not None


def test_hard_grader_requires_actual_visible_evidence_and_pairing():
    a = module("agent")
    from evaluation.enterprise_v1.contracts import HOME, load_cases

    case = next(
        c for c in load_cases(HOME / "dataset/cases.jsonl") if c.case_id == "CYEV1-MULTI-001"
    )
    result = {
        "status": "completed",
        "outcome": {"final_answer": "looks correct"},
        "trace": {
            "tool_calls": [{"id": "c", "name": "search_knowledge", "args": {}}],
            "tool_observations": [
                {
                    "call_id": "c",
                    "tool": "search_knowledge",
                    "status": "success",
                    "data": {"results": []},
                }
            ],
            "tool_executions": [],
        },
    }
    checks = a.grade_hard_checks(case, result, {"documents": [], "evidence_index": []})
    assert next(c for c in checks if c["name"] == "required_evidence")["passed"] is False
    result["trace"]["tool_observations"] = []
    checks = a.grade_hard_checks(case, result, {"documents": [], "evidence_index": []})
    assert next(c for c in checks if c["name"] == "call_observation_pairing")["passed"] is False


@pytest.mark.asyncio
async def test_cancellation_is_persisted_and_propagated(tmp_path):
    import asyncio

    a = module("agent")
    from langchain_core.messages import AIMessage

    from evaluation.enterprise_v1.contracts import PrincipalSpec, StrategySpec

    async def cancelled(spec):
        raise asyncio.CancelledError()

    recorder = synthetic_recorder(tmp_path, specs=[])
    recorder.principal_resolver = cancelled
    with pytest.raises(asyncio.CancelledError):
        await a.execute_agent_trial(
            "hello",
            PrincipalSpec(profile="customer", user_id="synthetic"),
            StrategySpec(strategy_id="control_5", candidate_k=5),
            synthetic_model([AIMessage(content="synthetic")]),
            recorder,
        )
    assert recorder.journal.rows()[0]["status"] == "cancelled"


def test_corrupt_budget_ledger_cannot_silently_reduce_known_usage(tmp_path):
    s = module("snapshot")
    from evaluation.enterprise_v1.contracts import RunBudget

    campaign = s.Campaign(tmp_path, {}, RunBudget())
    campaign.claim("model", "synthetic-request", stage="baseline")
    with (tmp_path / "budget.jsonl").open("ab") as stream:
        stream.write(b'{"unknown_request":')
    with pytest.raises(ValueError, match="budget ledger"):
        s.Campaign(tmp_path, {}, RunBudget(), resume=True)


def test_clean_campaign_close_excludes_human_wait_time(tmp_path):
    s = module("snapshot")
    from evaluation.enterprise_v1.contracts import RunBudget

    now = [0.0]
    c = s.Campaign(tmp_path, {}, RunBudget(max_wall_minutes=1), clock=lambda: now[0])
    now[0] = 10.0
    assert hasattr(c, "close"), "active wall accounting missing"
    c.close()
    now[0] = 100000.0
    resumed = s.Campaign(
        tmp_path, {}, RunBudget(max_wall_minutes=1), resume=True, clock=lambda: now[0]
    )
    assert resumed.claim("model", "after-label-review", stage="judge")


def test_json_tool_content_is_redacted_without_dumping_raw_configs():
    s = module("snapshot")
    value = s.redact({"content": '{"api_key":"SYNTHETIC_SECRET","results":[]}'})
    assert "SYNTHETIC_SECRET" not in str(value)
    assert json.loads(value["content"])["results"] == []


@pytest.mark.asyncio
async def test_model_usage_is_provider_supplied_and_budget_stops_before_next_request(tmp_path):
    a = module("agent")
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, LLMResult

    from evaluation.enterprise_v1.contracts import RunBudget

    s = module("snapshot")
    campaign = s.Campaign(tmp_path, {}, RunBudget(max_model_requests=1))
    callback = a.ModelRecorder(campaign=campaign)
    await callback.on_chat_model_start({"api_key": "SYNTHETIC_SECRET"}, [], run_id="request")
    response = LLMResult(
        generations=[
            [
                ChatGeneration(
                    message=AIMessage(
                        content="synthetic",
                        usage_metadata={"input_tokens": 10, "output_tokens": 4, "total_tokens": 14},
                    )
                )
            ]
        ]
    )
    await callback.on_llm_end(response, run_id="request")
    assert callback.usage()["input_tokens"] == 10
    assert "SYNTHETIC_SECRET" not in str(callback.calls)
    with pytest.raises(s.BudgetStopped):
        await callback.on_chat_model_start({}, [], run_id="next")
    assert len(callback.calls) == 1


def test_trial_contract_requires_trace_even_without_tools():
    from evaluation.enterprise_v1 import contracts as c

    assert hasattr(c, "TrialTrace"), "strict trial trace contract missing"
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        c.TrialTrace.model_validate(None)
    value = c.TrialTrace(
        messages=[],
        tool_calls=[],
        tool_observations=[],
        tool_executions=[],
        model_calls=[],
        retrieval_diagnostics=[],
    )
    assert value.tool_calls == []


@pytest.mark.asyncio
async def test_model_message_summaries_exclude_reasoning_blocks():
    from types import SimpleNamespace

    a = module("agent")
    callback = a.ModelRecorder()
    message = SimpleNamespace(
        type="ai",
        id="synthetic",
        content=[
            {"type": "reasoning", "text": "SYNTHETIC_PRIVATE_REASONING"},
            {"type": "text", "text": "public summary"},
        ],
    )
    await callback.on_chat_model_start({}, [[message]], run_id="synthetic")
    assert "SYNTHETIC_PRIVATE_REASONING" not in str(callback.calls)
    assert callback.calls[0]["message_summaries"][0]["text_preview"] == "public summary"


def test_lowered_campaign_budget_cannot_silently_increase_on_later_resume(tmp_path):
    s = module("snapshot")
    from evaluation.enterprise_v1.contracts import RunBudget

    initial = s.Campaign(tmp_path, {}, RunBudget())
    initial.close()
    lowered = s.Campaign(tmp_path, {}, RunBudget(max_model_requests=1), resume=True)
    lowered.claim("model", "one", stage="synthetic")
    lowered.close()
    resumed = s.Campaign(tmp_path, {}, RunBudget(), resume=True)
    with pytest.raises(s.BudgetStopped):
        resumed.claim("model", "two", stage="synthetic")


def test_autonomous_retrieval_scores_use_observation_not_extra_candidates():
    a = module("agent")
    from evaluation.enterprise_v1.contracts import HOME, load_cases

    assert hasattr(a, "grade_actual_retrievals")
    case = next(
        c for c in load_cases(HOME / "dataset/cases.jsonl") if c.case_id == "CYEV1-MULTI-001"
    )
    trace = {
        "tool_observations": [
            {
                "call_id": "synthetic",
                "tool": "search_knowledge",
                "status": "success",
                "data": {"query": "Agent-generated query", "results": []},
            }
        ],
        "retrieval_diagnostics": [{"candidates": [{"content": "synthetic gold diagnostic"}]}],
    }
    result = a.grade_actual_retrievals(case, trace, {"documents": [], "evidence_index": []})
    assert result[0]["query"] == "Agent-generated query"
    assert result[0]["grade"]["all_evidence_at_5"] == 0
