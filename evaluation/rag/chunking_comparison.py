from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

from app.core.config import settings
from app.rag.embedding import OpenAICompatibleEmbeddingClient
from app.rag.markdown_parser import MarkdownDocumentParser
from app.rag.structured_chunker import StructuredChunker
from app.rag.task_processor import chunk_source_payloads
from app.storage.elasticsearch_chunks import ChunkStore


@dataclass(frozen=True)
class CandidateConfig:
    name: str
    chunk_size: int
    overlap: int
    index_name: str
    embedding_model: str = "text-embedding-v4"
    embedding_dimension: int = 2048
    top_k: int = 5


CANDIDATE_CONFIGS: tuple[CandidateConfig, CandidateConfig] = (
    CandidateConfig(
        name="structured-v2-500-80",
        chunk_size=500,
        overlap=80,
        index_name="rag_demo_eval_structured_v2_500_80",
    ),
    CandidateConfig(
        name="structured-v2-300-50",
        chunk_size=300,
        overlap=50,
        index_name="rag_demo_eval_structured_v2_300_50",
    ),
)


@dataclass(frozen=True)
class PreparedCandidateDocument:
    document_id: str
    filename: str
    title: str
    content_sha256: str
    blocks: list[Any]
    chunks: list[Any]
    strategy_version: str


@dataclass(frozen=True)
class CandidateBuild:
    config: CandidateConfig
    index_name: str
    run_id: str
    document_ids: tuple[str, ...]
    document_titles: dict[str, str]
    document_count: int
    chunk_count: int
    chunk_corpus_fingerprint: str = ""
    max_chunk_tokens: int = 0


def prepare_candidate_corpus(
    *, config: CandidateConfig, project_root: Path
) -> list[PreparedCandidateDocument]:
    manifest_path = (
        project_root
        / "docs"
        / "samples"
        / "after-sales-business-v1"
        / "knowledge-manifest.json"
    )
    corpus_dir = (
        project_root
        / "docs"
        / "samples"
        / "rag-eval-after-sales-v1"
        / "corpus"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    parser = MarkdownDocumentParser()
    chunker = StructuredChunker(
        chunk_size=config.chunk_size,
        overlap=config.overlap,
    )
    documents: list[PreparedCandidateDocument] = []
    for item in manifest["documents"]:
        path = corpus_dir / item["source"]
        content = path.read_bytes()
        parsed = parser.parse(path.name, content)
        chunks = chunker.split(parsed.blocks)
        digest = hashlib.sha256(content).hexdigest()
        documents.append(
            PreparedCandidateDocument(
                document_id=f"eval-doc-{digest[:16]}",
                filename=path.name,
                title=item["title"],
                content_sha256=digest,
                blocks=parsed.blocks,
                chunks=chunks,
                strategy_version=chunker.strategy_version,
            )
        )
    return documents


def _build_fingerprint(
    config: CandidateConfig, documents: list[PreparedCandidateDocument]
) -> str:
    material = {
        "config": {
            "name": config.name,
            "chunk_size": config.chunk_size,
            "overlap": config.overlap,
            "embedding_model": config.embedding_model,
            "embedding_dimension": config.embedding_dimension,
        },
        "documents": [
            {
                "sha256": document.content_sha256,
                "chunks": [chunk.text for chunk in document.chunks],
            }
            for document in documents
        ],
    }
    encoded = json.dumps(material, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:12]


def _chunk_corpus_fingerprint(
    documents: list[PreparedCandidateDocument],
) -> str:
    material = [
        {
            "document_id": document.document_id,
            "chunks": [chunk.text for chunk in document.chunks],
        }
        for document in documents
    ]
    encoded = json.dumps(material, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


async def build_candidate_index(
    *,
    config: CandidateConfig,
    documents: list[PreparedCandidateDocument],
    embedding_client=None,
    store=None,
) -> CandidateBuild:
    runtime_config = settings.model_copy(
        update={
            "elasticsearch_index": config.index_name,
            "embedding_model": config.embedding_model,
            "embedding_dimension": config.embedding_dimension,
        }
    )
    owns_store = store is None
    store = store or ChunkStore(runtime_config)
    embedding_client = embedding_client or OpenAICompatibleEmbeddingClient(runtime_config)
    run_id = f"eval-{config.name}-{_build_fingerprint(config, documents)}"
    all_chunks = [chunk for document in documents for chunk in document.chunks]
    vectors = await embedding_client.embed_texts([chunk.text for chunk in all_chunks])
    if len(vectors) != len(all_chunks):
        raise ValueError("Embedding 数量必须与候选 Chunk 数量一致")

    payloads: list[tuple[str, dict[str, Any]]] = []
    vector_offset = 0
    for document in documents:
        next_offset = vector_offset + len(document.chunks)
        payloads.extend(
            chunk_source_payloads(
                document.blocks,
                document_id=document.document_id,
                task_id=f"{run_id}-{document.document_id}",
                generation_id=run_id,
                parse_fingerprint=document.content_sha256,
                embedding=vectors[vector_offset:next_offset],
                chunks=document.chunks,
                kb_id="rag-eval",
            )
        )
        vector_offset = next_offset

    try:
        await store.ensure_index()
        await store.write_chunks(payloads)
    finally:
        if owns_store:
            await store.close()

    return CandidateBuild(
        config=config,
        index_name=store.index,
        run_id=run_id,
        document_ids=tuple(document.document_id for document in documents),
        document_titles={
            document.document_id: document.filename for document in documents
        },
        document_count=len(documents),
        chunk_count=len(all_chunks),
        chunk_corpus_fingerprint=_chunk_corpus_fingerprint(documents),
        max_chunk_tokens=max((chunk.token_count for chunk in all_chunks), default=0),
    )


def compare_candidate_summaries(
    baseline: dict[str, Any], candidate: dict[str, Any]
) -> dict[str, Any]:
    baseline_cases = {item["case_id"]: item for item in baseline["cases"]}
    candidate_cases = {item["case_id"]: item for item in candidate["cases"]}
    improved: list[str] = []
    regressed: list[str] = []
    failed_to_passed: list[str] = []
    passed_to_failed: list[str] = []

    for case_id in baseline_cases.keys() & candidate_cases.keys():
        before = baseline_cases[case_id]
        after = candidate_cases[case_id]
        before_passed = bool(before["passed"])
        after_passed = bool(after["passed"])
        if not before_passed and after_passed:
            failed_to_passed.append(case_id)
            improved.append(case_id)
            continue
        if before_passed and not after_passed:
            passed_to_failed.append(case_id)
            regressed.append(case_id)
            continue
        before_rank = before.get("first_relevant_rank")
        after_rank = after.get("first_relevant_rank")
        if after_rank is not None and (before_rank is None or after_rank < before_rank):
            improved.append(case_id)
        elif before_rank is not None and (after_rank is None or after_rank > before_rank):
            regressed.append(case_id)

    baseline_fingerprint = baseline.get("chunk_corpus_fingerprint")
    candidate_fingerprint = candidate.get("chunk_corpus_fingerprint")
    effective_chunk_change = (
        baseline_fingerprint != candidate_fingerprint
        if baseline_fingerprint and candidate_fingerprint
        else None
    )
    comparison = {
        "baseline": baseline["name"],
        "candidate": candidate["name"],
        "pass_rate_delta": round(
            candidate["metrics"]["pass_rate"] - baseline["metrics"]["pass_rate"], 6
        ),
        "mrr_delta": round(
            candidate["metrics"]["mrr"] - baseline["metrics"]["mrr"], 6
        ),
        "improved_cases": sorted(improved),
        "regressed_cases": sorted(regressed),
        "pass_transitions": {
            "failed_to_passed": sorted(failed_to_passed),
            "passed_to_failed": sorted(passed_to_failed),
        },
        "effective_chunk_change": effective_chunk_change,
    }
    if effective_chunk_change is False:
        comparison["warning"] = (
            "两组参数生成了完全相同的 Chunk，本次实验没有实际改变检索语料。"
        )
    return comparison


def make_candidate_search(build: CandidateBuild):
    async def search(*, query, top_k, principal_spec):
        from evaluation.rag.target import search_candidate_index

        return await search_candidate_index(
            build=build,
            query=query,
            top_k=top_k,
            principal_spec=principal_spec,
        )

    return search


async def evaluate_candidate(
    *,
    build: CandidateBuild,
    cases,
    search_func=None,
) -> dict[str, Any]:
    from evaluation.rag.graders import grade_retrieval

    search_func = search_func or make_candidate_search(build)
    case_results: list[dict[str, Any]] = []
    for case in cases:
        started = perf_counter()
        output = await search_func(
            query=case.retrieval_query,
            top_k=case.top_k,
            principal_spec=case.principal,
        )
        latency_ms = round((perf_counter() - started) * 1000, 2)
        grade = grade_retrieval(case=case, results=output["results"])
        case_results.append(
            {
                "case_id": case.case_id,
                "category": case.category,
                "priority": case.priority,
                **grade,
                "latency_ms": latency_ms,
                "results": [
                    {
                        "rank": rank,
                        "chunk_id": result.get("chunk_id"),
                        "document_title": result.get("document_title"),
                        "section": result.get("section"),
                        "score": result.get("score"),
                    }
                    for rank, result in enumerate(output["results"], 1)
                ],
            }
        )

    count = len(case_results)
    if count == 0:
        raise ValueError("候选评测至少需要一个 Case")
    return {
        "name": build.config.name,
        "retrieval_config": {
            "chunker": {
                "version": "structured-v2",
                "size": build.config.chunk_size,
                "overlap": build.config.overlap,
            },
            "embedding_model": build.config.embedding_model,
            "embedding_dimension": build.config.embedding_dimension,
            "top_k": build.config.top_k,
        },
        "index_name": build.index_name,
        "run_id": build.run_id,
        "document_count": build.document_count,
        "chunk_count": build.chunk_count,
        "chunk_corpus_fingerprint": build.chunk_corpus_fingerprint,
        "max_chunk_tokens": build.max_chunk_tokens,
        "metrics": {
            "case_count": count,
            "passed": sum(1 for item in case_results if item["passed"]),
            "pass_rate": round(
                sum(1 for item in case_results if item["passed"]) / count, 6
            ),
            "hit_at_5": round(
                sum(float(item["hit_at_k"]) for item in case_results) / count, 6
            ),
            "evidence_group_recall": round(
                sum(float(item["evidence_group_recall"]) for item in case_results)
                / count,
                6,
            ),
            "mrr": round(
                sum(float(item["reciprocal_rank"]) for item in case_results) / count,
                6,
            ),
            "mean_latency_ms": round(
                sum(float(item["latency_ms"]) for item in case_results) / count, 2
            ),
        },
        "cases": case_results,
    }


async def build_candidate_indexes(
    *,
    project_root: Path,
    configs=CANDIDATE_CONFIGS,
) -> list[CandidateBuild]:
    builds = []
    for config in configs:
        documents = prepare_candidate_corpus(
            config=config,
            project_root=project_root,
        )
        builds.append(
            await build_candidate_index(config=config, documents=documents)
        )
    return builds


async def evaluate_candidate_builds(
    *,
    builds: list[CandidateBuild],
    cases,
    evaluate_func=evaluate_candidate,
) -> dict[str, Any]:
    if len(builds) != 2:
        raise ValueError("切块对比必须恰好提供两个候选构建")
    summaries = [
        await evaluate_func(build=build, cases=cases)
        for build in builds
    ]
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "controlled_variables": {
            "corpus": "support-knowledge-v1/open-documents",
            "embedding_model": builds[0].config.embedding_model,
            "embedding_dimension": builds[0].config.embedding_dimension,
            "top_k": builds[0].config.top_k,
            "case_ids": [getattr(case, "case_id", str(case)) for case in cases],
        },
        "candidates": summaries,
        "comparison": compare_candidate_summaries(summaries[0], summaries[1]),
    }


async def run_candidate_langsmith_experiments(
    *,
    builds: list[CandidateBuild],
    client,
    dataset_name: str,
    trials: int,
) -> list[dict[str, Any]]:
    from evaluation.rag.dataset import RAG_RETRIEVAL_CASES
    from evaluation.rag.langsmith_eval import (
        run_rag_langsmith_experiment,
        sync_rag_dataset,
    )

    sync_rag_dataset(
        client=client,
        dataset_name=dataset_name,
        cases=RAG_RETRIEVAL_CASES,
    )
    experiments = []
    for build in builds:
        retrieval_config = {
            "chunker": {
                "version": "structured-v2",
                "size": build.config.chunk_size,
                "overlap": build.config.overlap,
            },
            "embedding_model": build.config.embedding_model,
            "embedding_dimension": build.config.embedding_dimension,
            "index_name": build.index_name,
            "run_id": build.run_id,
        }
        result = await run_rag_langsmith_experiment(
            client=client,
            dataset_name=dataset_name,
            experiment_prefix=f"printer-rag-{build.config.name}",
            trials=trials,
            retrieval_config=retrieval_config,
            search_func=make_candidate_search(build),
        )
        experiments.append(
            {
                "candidate": build.config.name,
                "id": str(result.experiment_id),
                "name": result.experiment_name,
                "url": result.url,
            }
        )
    return experiments


def write_comparison_report(report: dict[str, Any], output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return output


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="对比 structured-v2 的两组切块参数"
    )
    parser.add_argument(
        "--langsmith",
        action="store_true",
        help="同时将两个候选实验写入 LangSmith",
    )
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--dataset", default="printer-rag-retrieval-v1")
    parser.add_argument("--output", type=Path)
    return parser


async def _run_cli(args: argparse.Namespace) -> dict[str, Any]:
    from evaluation.rag.dataset import RAG_RETRIEVAL_CASES

    if args.trials < 1:
        raise ValueError("trials 必须大于等于 1")
    project_root = Path(__file__).parents[2]
    builds = await build_candidate_indexes(project_root=project_root)
    report = await evaluate_candidate_builds(
        builds=builds,
        cases=RAG_RETRIEVAL_CASES,
    )
    if args.langsmith:
        from evaluation.langsmith_common import create_langsmith_client

        report["langsmith_experiments"] = await run_candidate_langsmith_experiments(
            builds=builds,
            client=create_langsmith_client(),
            dataset_name=args.dataset,
            trials=args.trials,
        )
    output = args.output or (
        project_root
        / "evaluation"
        / "results"
        / f"{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}-rag-chunking-comparison.json"
    )
    write_comparison_report(report, output)
    return {
        "report": str(output.resolve()),
        "metrics": {
            item["name"]: item["metrics"] for item in report["candidates"]
        },
        "comparison": report["comparison"],
        "langsmith_experiments": report.get("langsmith_experiments", []),
    }


def main() -> int:
    args = _build_parser().parse_args()
    try:
        result = asyncio.run(_run_cli(args))
    except Exception as exc:
        print(
            json.dumps(
                {"ok": False, "error": {"type": type(exc).__name__, "message": str(exc)}},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2
    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
