from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Sequence
from time import perf_counter
from typing import Any

from langsmith import Client
from langsmith.evaluation import aevaluate

from evaluation.dataset import PrincipalSpec
from evaluation.langsmith_common import DatasetSyncResult, create_langsmith_client
from evaluation.rag.dataset import RAG_RETRIEVAL_CASES, RagRetrievalCase
from evaluation.rag.graders import grade_retrieval
from evaluation.rag.target import search_project_knowledge

DEFAULT_DATASET_NAME = "printer-rag-retrieval-v1"
DEFAULT_EXPERIMENT_PREFIX = "printer-rag-baseline-500-80"
DEFAULT_RETRIEVAL_CONFIG = {
    "chunker": {"version": "structured-v1", "size": 500, "overlap": 80},
    "embedding_model": "text-embedding-v4",
}


def case_to_langsmith_example(case: RagRetrievalCase) -> dict[str, Any]:
    return {
        "inputs": {
            "case_id": case.case_id,
            "category": case.category,
            "priority": case.priority,
            "question": case.question,
            "retrieval_query": case.retrieval_query,
            "principal": case.principal.model_dump(mode="json"),
            "top_k": case.top_k,
        },
        "outputs": {
            "required_evidence_groups": [
                list(group) for group in case.required_evidence_groups
            ]
        },
        "metadata": {
            "case_id": case.case_id,
            "category": case.category,
            "priority": case.priority,
            "schema_version": 1,
        },
    }


def case_from_langsmith_payload(
    inputs: dict[str, Any], reference_outputs: dict[str, Any]
) -> RagRetrievalCase:
    return RagRetrievalCase.model_validate(
        {
            **inputs,
            "required_evidence_groups": reference_outputs["required_evidence_groups"],
        }
    )


def sync_rag_dataset(
    *, client: Client, dataset_name: str, cases: Sequence[RagRetrievalCase]
) -> DatasetSyncResult:
    matches = list(client.list_datasets(dataset_name=dataset_name, limit=1))
    dataset_created = not matches
    dataset = (
        client.create_dataset(
            dataset_name,
            description="打印机售后知识库的检索质量评测数据集",
            metadata={"source": "evaluation.rag.dataset", "schema_version": 1},
        )
        if dataset_created
        else matches[0]
    )
    existing = {
        (example.metadata or {}).get("case_id"): example
        for example in client.list_examples(dataset_id=dataset.id)
        if (example.metadata or {}).get("case_id")
    }
    new_examples = []
    updated_examples = 0
    for case in cases:
        payload = case_to_langsmith_example(case)
        current = existing.get(case.case_id)
        if current is None:
            new_examples.append(payload)
            continue
        client.update_example(
            current.id,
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


def make_rag_target(*, search_func=search_project_knowledge):
    async def target(inputs: dict[str, Any]) -> dict[str, Any]:
        started = perf_counter()
        result = await search_func(
            query=inputs["retrieval_query"],
            top_k=inputs["top_k"],
            principal_spec=PrincipalSpec.model_validate(inputs["principal"]),
        )
        return {
            **result,
            "retrieval_query": inputs["retrieval_query"],
            "latency_ms": round((perf_counter() - started) * 1000, 2),
        }

    target.__name__ = "printer_knowledge_retrieval"
    return target


async def rag_retrieval_evaluator(
    inputs: dict[str, Any],
    outputs: dict[str, Any],
    reference_outputs: dict[str, Any],
) -> list[dict[str, Any]]:
    case = case_from_langsmith_payload(inputs, reference_outputs)
    grade = grade_retrieval(case=case, results=outputs["results"])
    total_groups = len(case.required_evidence_groups)
    matched_groups = len(grade["matched_evidence_groups"])
    rank = grade["first_relevant_rank"]
    rank_comment = (
        f"首个正确证据排名 {rank}。" if rank is not None else "Top-K 中没有正确证据。"
    )
    return [
        {
            "key": "retrieval_pass",
            "score": 1 if grade["passed"] else 0,
            "comment": f"已覆盖 {matched_groups}/{total_groups} 个必要证据组；{rank_comment}",
        },
        {
            "key": f"hit_at_{case.top_k}",
            "score": grade["hit_at_k"],
            "comment": rank_comment,
        },
        {
            "key": "evidence_group_recall",
            "score": grade["evidence_group_recall"],
            "comment": f"已覆盖 {matched_groups}/{total_groups} 个证据组。",
        },
        {
            "key": "reciprocal_rank",
            "score": grade["reciprocal_rank"],
            "comment": rank_comment,
        },
    ]


async def run_rag_langsmith_experiment(
    *,
    client: Client,
    dataset_name: str,
    experiment_prefix: str,
    trials: int,
    retrieval_config: dict[str, Any],
    search_func=search_project_knowledge,
    aevaluate_fn=aevaluate,
):
    if trials < 1:
        raise ValueError("trials 必须大于等于 1")
    return await aevaluate_fn(
        make_rag_target(search_func=search_func),
        data=dataset_name,
        evaluators=[rag_retrieval_evaluator],
        experiment_prefix=experiment_prefix,
        description="固定 Query → Top-K Chunks → 证据覆盖与排名评分",
        num_repetitions=trials,
        max_concurrency=1,
        client=client,
        blocking=True,
        metadata={
            "evaluation_system": "rag-retrieval",
            "retrieval_config": retrieval_config,
        },
    )


async def _run_cli(args: argparse.Namespace) -> dict[str, Any]:
    client = create_langsmith_client()
    response: dict[str, Any] = {}
    if args.command in {"sync", "all"}:
        synced = sync_rag_dataset(
            client=client,
            dataset_name=args.dataset,
            cases=RAG_RETRIEVAL_CASES,
        )
        response["dataset"] = {
            "id": synced.dataset_id,
            "name": synced.dataset_name,
            "created": synced.dataset_created,
            "created_examples": synced.created_examples,
            "updated_examples": synced.updated_examples,
        }
    if args.command in {"run", "all"}:
        results = await run_rag_langsmith_experiment(
            client=client,
            dataset_name=args.dataset,
            experiment_prefix=args.experiment_prefix,
            trials=args.trials,
            retrieval_config=DEFAULT_RETRIEVAL_CONFIG,
        )
        response["experiment"] = {
            "id": str(results.experiment_id),
            "name": results.experiment_name,
            "url": results.url,
            "trials_per_case": args.trials,
        }
    return response


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="将项目 RAG 检索评测接入 LangSmith")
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
