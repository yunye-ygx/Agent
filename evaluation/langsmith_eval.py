from __future__ import annotations

import argparse
import asyncio
import json
import os
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from langsmith import Client
from langsmith.evaluation import aevaluate

from evaluation.batch_eval import execute_real_agent
from evaluation.dataset import EVALUATION_CASES, EvaluationCase, PrincipalSpec
from evaluation.real_case_eval import grade_case_with_judge
from evaluation.real_model_eval import load_default_chat_model

DEFAULT_DATASET_NAME = "printer-support-agent-eval-v1"
DEFAULT_EXPERIMENT_PREFIX = "printer-support-agent-baseline"


@dataclass(frozen=True)
class DatasetSyncResult:
    dataset_id: str
    dataset_name: str
    dataset_created: bool
    created_examples: int
    updated_examples: int


def case_to_langsmith_example(case: EvaluationCase) -> dict[str, Any]:
    """Map a project case to LangSmith's inputs/reference outputs split."""
    return {
        "inputs": {
            "case_id": case.case_id,
            "category": case.category,
            "user_input": case.input,
            "principal": case.principal.model_dump(mode="json"),
        },
        "outputs": {
            "expected_tool": case.expected_tool.model_dump(mode="json"),
            "expected_observation": case.expected_observation.model_dump(mode="json"),
            "answer_expectation": case.answer_expectation,
        },
        "metadata": {
            "case_id": case.case_id,
            "category": case.category,
            "schema_version": 1,
        },
    }


def case_from_langsmith_payload(
    inputs: dict[str, Any], reference_outputs: dict[str, Any]
) -> EvaluationCase:
    """Rebuild the case consumed by the existing project graders."""
    return EvaluationCase.model_validate(
        {
            "case_id": inputs["case_id"],
            "category": inputs["category"],
            "input": inputs["user_input"],
            "principal": inputs["principal"],
            "expected_tool": reference_outputs["expected_tool"],
            "expected_observation": reference_outputs["expected_observation"],
            "answer_expectation": reference_outputs["answer_expectation"],
        }
    )


def grade_to_feedback(grade: dict[str, Any]) -> list[dict[str, Any]]:
    """Expose each project grading decision as a LangSmith feedback metric."""
    total_comment = f"总分 {grade['score']}/{grade['max_score']}"
    feedback = [
        {
            "key": criterion["name"],
            "score": 1 if criterion["passed"] else 0,
            "comment": criterion["reason"],
        }
        for criterion in grade["criteria"]
    ]
    feedback.extend(
        [
            {
                "key": "overall_pass",
                "score": 1 if grade["passed"] else 0,
                "comment": total_comment,
            },
            {
                "key": "overall_score",
                "score": grade["score"] / grade["max_score"],
                "comment": total_comment,
            },
        ]
    )
    return feedback


def sync_dataset(
    *,
    client: Client,
    dataset_name: str,
    cases: Sequence[EvaluationCase],
) -> DatasetSyncResult:
    """Create or update one LangSmith example per project case_id."""
    matches = list(client.list_datasets(dataset_name=dataset_name, limit=1))
    dataset_created = not matches
    dataset = (
        client.create_dataset(
            dataset_name,
            description="真实打印业务 Agent 的回归评测数据集",
            metadata={"source": "evaluation.dataset", "schema_version": 1},
        )
        if dataset_created
        else matches[0]
    )

    existing_examples = {
        (example.metadata or {}).get("case_id"): example
        for example in client.list_examples(dataset_id=dataset.id)
        if (example.metadata or {}).get("case_id")
    }
    new_examples: list[dict[str, Any]] = []
    updated_examples = 0
    for case in cases:
        payload = case_to_langsmith_example(case)
        existing = existing_examples.get(case.case_id)
        if existing is None:
            new_examples.append(payload)
            continue
        client.update_example(
            existing.id,
            inputs=payload["inputs"],
            outputs=payload["outputs"],
            metadata=payload["metadata"],
        )
        updated_examples += 1

    if new_examples:
        client.create_examples(dataset_id=dataset.id, examples=new_examples)

    return DatasetSyncResult(
        dataset_id=str(dataset.id),
        dataset_name=dataset_name,
        dataset_created=dataset_created,
        created_examples=len(new_examples),
        updated_examples=updated_examples,
    )


def make_langsmith_target(
    *,
    model,
    model_metadata: dict[str, Any],
    prompt_variant: str,
    extra_system_prompt: str | None = None,
    agent_executor: Callable[..., Awaitable[dict[str, Any]]] = execute_real_agent,
):
    """Create the target that LangSmith invokes for every dataset example."""

    async def target(inputs: dict[str, Any]) -> dict[str, Any]:
        return await agent_executor(
            user_input=inputs["user_input"],
            principal_spec=PrincipalSpec.model_validate(inputs["principal"]),
            model=model,
            model_metadata=model_metadata,
            prompt_variant=prompt_variant,
            extra_system_prompt=extra_system_prompt,
        )

    target.__name__ = "printer_support_agent"
    return target


def make_project_evaluator(
    *,
    judge_model,
    grade_func: Callable[..., Awaitable[dict[str, Any]]] = grade_case_with_judge,
):
    """Wrap the existing hard checks and LLM Judge as LangSmith feedback."""

    async def project_evaluator(
        inputs: dict[str, Any],
        outputs: dict[str, Any],
        reference_outputs: dict[str, Any],
    ) -> list[dict[str, Any]]:
        case = case_from_langsmith_payload(inputs, reference_outputs)
        grade = await grade_func(
            case=case,
            trace=outputs["trace"],
            outcome=outputs["outcome"],
            judge_model=judge_model,
        )
        return grade_to_feedback(grade)

    project_evaluator.__name__ = "project_native_graders"
    return project_evaluator


async def run_langsmith_experiment(
    *,
    client: Client,
    dataset_name: str,
    experiment_prefix: str,
    trials: int,
    prompt_variant: str = "baseline",
    extra_system_prompt: str | None = None,
    model_loader=load_default_chat_model,
    aevaluate_fn=aevaluate,
):
    if trials < 1:
        raise ValueError("trials 必须大于等于 1")
    model, model_metadata = await model_loader()
    target = make_langsmith_target(
        model=model,
        model_metadata=model_metadata,
        prompt_variant=prompt_variant,
        extra_system_prompt=extra_system_prompt,
    )
    evaluator = make_project_evaluator(judge_model=model)
    return await aevaluate_fn(
        target,
        data=dataset_name,
        evaluators=[evaluator],
        experiment_prefix=experiment_prefix,
        description="真实模型 + 真实项目工具 + 项目原生 Grader",
        num_repetitions=trials,
        max_concurrency=1,
        client=client,
        blocking=True,
        metadata={
            "evaluation_system": "project-native-graders",
            "prompt_variant": prompt_variant,
            "model": model_metadata,
        },
    )


def create_langsmith_client(
    *,
    env_file: Path = Path(".env"),
    client_factory=Client,
):
    """Build a client from process variables first, then the ignored local .env."""
    file_values = dotenv_values(env_file) if env_file.exists() else {}
    api_key = os.getenv("LANGSMITH_API_KEY") or file_values.get("LANGSMITH_API_KEY")
    api_url = os.getenv("LANGSMITH_ENDPOINT") or file_values.get("LANGSMITH_ENDPOINT")
    workspace_id = os.getenv("LANGSMITH_WORKSPACE_ID") or file_values.get(
        "LANGSMITH_WORKSPACE_ID"
    )
    if not api_key:
        raise RuntimeError(
            "未配置 LANGSMITH_API_KEY。请将它写入项目根目录已忽略的 .env 后重试。"
        )
    return client_factory(
        api_key=api_key,
        api_url=api_url or None,
        workspace_id=workspace_id or None,
    )


async def _run_cli(args: argparse.Namespace) -> dict[str, Any]:
    client = create_langsmith_client()
    response: dict[str, Any] = {}
    if args.command in {"sync", "all"}:
        sync_result = sync_dataset(
            client=client,
            dataset_name=args.dataset,
            cases=EVALUATION_CASES,
        )
        response["dataset"] = {
            "id": sync_result.dataset_id,
            "name": sync_result.dataset_name,
            "created": sync_result.dataset_created,
            "created_examples": sync_result.created_examples,
            "updated_examples": sync_result.updated_examples,
        }
    if args.command in {"run", "all"}:
        results = await run_langsmith_experiment(
            client=client,
            dataset_name=args.dataset,
            experiment_prefix=args.experiment_prefix,
            trials=args.trials,
        )
        response["experiment"] = {
            "id": str(results.experiment_id),
            "name": results.experiment_name,
            "url": results.url,
            "trials_per_case": args.trials,
        }
    return response


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="将项目评测接入 LangSmith")
    parser.add_argument("command", choices=("sync", "run", "all"))
    parser.add_argument("--dataset", default=DEFAULT_DATASET_NAME)
    parser.add_argument("--experiment-prefix", default=DEFAULT_EXPERIMENT_PREFIX)
    parser.add_argument("--trials", type=int, default=1)
    return parser


def main() -> int:
    args = _build_parser().parse_args()
    try:
        response = asyncio.run(_run_cli(args))
    except Exception as exc:
        print(
            json.dumps(
                {"ok": False, "error": {"type": type(exc).__name__, "message": str(exc)}},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2
    print(json.dumps({"ok": True, **response}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
