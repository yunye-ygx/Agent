from __future__ import annotations

from types import SimpleNamespace

import pytest

from evaluation.dataset import EVALUATION_CASES


def test_case_maps_to_langsmith_inputs_reference_outputs_and_metadata() -> None:
    from evaluation.langsmith_eval import case_to_langsmith_example

    example = case_to_langsmith_example(EVALUATION_CASES[0])

    assert example["inputs"] == {
        "case_id": "real-order-status-001",
        "category": "tool_success",
        "user_input": "查询我的订单 SO-2026-1001 的状态",
        "principal": {
            "user_id": "user-alice-001",
            "username": "alice",
            "display_name": "Alice",
            "role": "customer",
        },
    }
    assert example["outputs"]["expected_tool"] == {
        "call_count": 1,
        "name": "query_order",
        "arguments": {"order_no": "SO-2026-1001"},
    }
    assert example["outputs"]["expected_observation"]["data_contains"] == {
        "order_no": "SO-2026-1001",
        "status": "completed",
    }
    assert example["metadata"] == {
        "case_id": "real-order-status-001",
        "category": "tool_success",
        "schema_version": 1,
    }


def test_langsmith_payload_can_rebuild_the_project_evaluation_case() -> None:
    from evaluation.langsmith_eval import (
        case_from_langsmith_payload,
        case_to_langsmith_example,
    )

    expected = EVALUATION_CASES[1]
    example = case_to_langsmith_example(expected)

    rebuilt = case_from_langsmith_payload(example["inputs"], example["outputs"])

    assert rebuilt == expected


def test_grade_maps_to_separate_langsmith_feedback_metrics() -> None:
    from evaluation.langsmith_eval import grade_to_feedback

    grade = {
        "passed": False,
        "score": 70,
        "max_score": 100,
        "criteria": [
            {
                "name": "tool_call",
                "passed": True,
                "score": 40,
                "max_score": 40,
                "reason": "工具调用正确",
            },
            {
                "name": "tool_result",
                "passed": True,
                "score": 30,
                "max_score": 30,
                "reason": "工具结果正确",
            },
            {
                "name": "final_answer",
                "passed": False,
                "score": 0,
                "max_score": 30,
                "reason": "最终回答与工具结果矛盾",
            },
        ],
    }

    feedback = grade_to_feedback(grade)

    assert feedback == [
        {"key": "tool_call", "score": 1, "comment": "工具调用正确"},
        {"key": "tool_result", "score": 1, "comment": "工具结果正确"},
        {
            "key": "final_answer",
            "score": 0,
            "comment": "最终回答与工具结果矛盾",
        },
        {"key": "overall_pass", "score": 0, "comment": "总分 70/100"},
        {"key": "overall_score", "score": 0.7, "comment": "总分 70/100"},
    ]


@pytest.mark.asyncio
async def test_target_executes_agent_from_dataset_inputs_without_reference_answer() -> None:
    from evaluation.langsmith_eval import make_langsmith_target

    example_inputs = {
        "case_id": "greeting-no-tool-001",
        "category": "no_tool",
        "user_input": "你好",
        "principal": EVALUATION_CASES[3].principal.model_dump(mode="json"),
    }
    captured = {}
    expected_output = {
        "trace": {"messages": [], "tool_calls": [], "tool_observations": []},
        "outcome": {"final_answer": "你好！"},
        "latency_ms": 12.5,
    }

    async def fake_executor(**kwargs):
        captured.update(kwargs)
        return expected_output

    model = object()
    target = make_langsmith_target(
        model=model,
        model_metadata={"chat_model": "test-model"},
        prompt_variant="baseline",
        agent_executor=fake_executor,
    )

    output = await target(example_inputs)

    assert output == expected_output
    assert captured["model"] is model
    assert captured["user_input"] == "你好"
    assert captured["principal_spec"] == EVALUATION_CASES[3].principal
    assert captured["prompt_variant"] == "baseline"


@pytest.mark.asyncio
async def test_project_evaluator_rebuilds_case_and_returns_all_feedback() -> None:
    from evaluation.langsmith_eval import (
        case_to_langsmith_example,
        make_project_evaluator,
    )

    example = case_to_langsmith_example(EVALUATION_CASES[0])
    captured = {}

    async def fake_grade(**kwargs):
        captured.update(kwargs)
        return {
            "passed": True,
            "score": 100,
            "max_score": 100,
            "criteria": [
                {
                    "name": "tool_call",
                    "passed": True,
                    "score": 40,
                    "max_score": 40,
                    "reason": "ok",
                },
                {
                    "name": "tool_result",
                    "passed": True,
                    "score": 30,
                    "max_score": 30,
                    "reason": "ok",
                },
                {
                    "name": "final_answer",
                    "passed": True,
                    "score": 30,
                    "max_score": 30,
                    "reason": "ok",
                },
            ],
        }

    evaluator = make_project_evaluator(
        judge_model=object(),
        grade_func=fake_grade,
    )
    outputs = {
        "trace": {"tool_calls": [], "tool_observations": []},
        "outcome": {"final_answer": "已完成"},
    }

    feedback = await evaluator(
        inputs=example["inputs"],
        outputs=outputs,
        reference_outputs=example["outputs"],
    )

    assert captured["case"] == EVALUATION_CASES[0]
    assert captured["trace"] is outputs["trace"]
    assert captured["outcome"] is outputs["outcome"]
    assert [item["key"] for item in feedback] == [
        "tool_call",
        "tool_result",
        "final_answer",
        "overall_pass",
        "overall_score",
    ]


class FakeLangSmithClient:
    def __init__(self) -> None:
        self.dataset = None
        self.examples = []
        self.created_batches = []
        self.updated = []

    def list_datasets(self, **kwargs):
        return iter([] if self.dataset is None else [self.dataset])

    def create_dataset(self, dataset_name, **kwargs):
        self.dataset = SimpleNamespace(id="dataset-1", name=dataset_name)
        return self.dataset

    def list_examples(self, **kwargs):
        return iter(self.examples)

    def create_examples(self, **kwargs):
        self.created_batches.append(kwargs)

    def update_example(self, example_id, **kwargs):
        self.updated.append((example_id, kwargs))


def test_sync_dataset_creates_dataset_and_uploads_cases_once() -> None:
    from evaluation.langsmith_eval import sync_dataset

    client = FakeLangSmithClient()

    result = sync_dataset(
        client=client,
        dataset_name="printer-agent-eval-v1",
        cases=EVALUATION_CASES[:2],
    )

    assert result.dataset_id == "dataset-1"
    assert result.dataset_created is True
    assert result.created_examples == 2
    assert result.updated_examples == 0
    assert len(client.created_batches) == 1
    assert client.created_batches[0]["dataset_id"] == "dataset-1"
    assert len(client.created_batches[0]["examples"]) == 2


def test_sync_dataset_updates_matching_case_instead_of_duplicating_it() -> None:
    from evaluation.langsmith_eval import sync_dataset

    client = FakeLangSmithClient()
    client.dataset = SimpleNamespace(id="dataset-1", name="printer-agent-eval-v1")
    client.examples = [
        SimpleNamespace(
            id="example-1",
            metadata={"case_id": EVALUATION_CASES[0].case_id},
        )
    ]

    result = sync_dataset(
        client=client,
        dataset_name="printer-agent-eval-v1",
        cases=EVALUATION_CASES[:2],
    )

    assert result.dataset_created is False
    assert result.created_examples == 1
    assert result.updated_examples == 1
    assert client.updated[0][0] == "example-1"
    assert client.updated[0][1]["inputs"]["case_id"] == EVALUATION_CASES[0].case_id
    assert len(client.created_batches[0]["examples"]) == 1


def test_create_client_reads_secret_from_ignored_dotenv_without_exporting_it(
    tmp_path, monkeypatch
) -> None:
    from evaluation.langsmith_eval import create_langsmith_client

    env_file = tmp_path / ".env"
    env_file.write_text(
        "LANGSMITH_API_KEY=test-only-key\n"
        "LANGSMITH_ENDPOINT=https://api.smith.langchain.com\n"
        "LANGSMITH_WORKSPACE_ID=workspace-1\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    captured = {}

    def fake_client_factory(**kwargs):
        captured.update(kwargs)
        return object()

    create_langsmith_client(
        env_file=env_file,
        client_factory=fake_client_factory,
    )

    assert captured == {
        "api_key": "test-only-key",
        "api_url": "https://api.smith.langchain.com",
        "workspace_id": "workspace-1",
    }


@pytest.mark.asyncio
async def test_run_langsmith_experiment_uses_real_target_graders_and_repetitions() -> None:
    from evaluation.langsmith_eval import run_langsmith_experiment

    captured = {}
    sentinel_results = object()

    async def fake_model_loader():
        return object(), {"chat_model": "test-model"}

    async def fake_aevaluate(target, **kwargs):
        captured["target"] = target
        captured.update(kwargs)
        return sentinel_results

    result = await run_langsmith_experiment(
        client=object(),
        dataset_name="printer-agent-eval-v1",
        experiment_prefix="printer-agent-baseline",
        trials=3,
        model_loader=fake_model_loader,
        aevaluate_fn=fake_aevaluate,
    )

    assert result is sentinel_results
    assert callable(captured["target"])
    assert captured["data"] == "printer-agent-eval-v1"
    assert captured["experiment_prefix"] == "printer-agent-baseline"
    assert captured["num_repetitions"] == 3
    assert captured["max_concurrency"] == 1
    assert len(captured["evaluators"]) == 1
    assert captured["metadata"]["evaluation_system"] == "project-native-graders"
