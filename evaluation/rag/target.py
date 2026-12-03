from __future__ import annotations

from collections.abc import Awaitable, Callable
from time import perf_counter
from typing import Any

from app.business import knowledge as knowledge_service
from app.business.principal import Principal
from app.core.config import settings
from app.db.mysql_session import AsyncSessionFactory
from app.rag.embedding import OpenAICompatibleEmbeddingClient
from app.storage.elasticsearch_chunks import ChunkStore
from evaluation.dataset import PrincipalSpec
from evaluation.rag.chunking_comparison import CandidateBuild
from evaluation.rag.dataset import RagRetrievalCase

SearchFunction = Callable[..., Awaitable[dict[str, Any]]]


async def search_project_knowledge(
    *, query: str, top_k: int, principal_spec: PrincipalSpec
) -> dict[str, Any]:
    principal = Principal.for_user(**principal_spec.model_dump())
    async with AsyncSessionFactory() as session:
        return await knowledge_service.search_support_knowledge(
            session,
            principal,
            query=query,
            top_k=top_k,
        )


async def run_retrieval_case(
    *,
    case: RagRetrievalCase,
    search_func: SearchFunction = search_project_knowledge,
) -> dict[str, Any]:
    started = perf_counter()
    result = await search_func(
        query=case.retrieval_query,
        top_k=case.top_k,
        principal_spec=case.principal,
    )
    return {
        **result,
        "retrieval_query": case.retrieval_query,
        "latency_ms": round((perf_counter() - started) * 1000, 2),
    }


async def search_candidate_index(
    *,
    build: CandidateBuild,
    query: str,
    top_k: int,
    principal_spec: PrincipalSpec,
    embedding_client=None,
    store=None,
) -> dict[str, Any]:
    del principal_spec  # 与真实 Target 保持相同签名；候选语料已在评测环境中固定。
    runtime_config = settings.model_copy(
        update={
            "elasticsearch_index": build.index_name,
            "embedding_model": build.config.embedding_model,
            "embedding_dimension": build.config.embedding_dimension,
        }
    )
    embedding_client = embedding_client or OpenAICompatibleEmbeddingClient(runtime_config)
    owns_store = store is None
    store = store or ChunkStore(runtime_config)
    try:
        vectors = await embedding_client.embed_texts([query])
        if len(vectors) != 1:
            raise ValueError("查询 Embedding 数量必须为 1")
        hits = await store.search(
            vectors[0],
            run_ids=[build.run_id],
            document_ids=list(build.document_ids),
            limit=top_k,
        )
    finally:
        if owns_store:
            await store.close()

    results = []
    for hit in hits:
        metadata = hit.get("metadata") or {}
        section = metadata.get("section_path", "")
        if isinstance(section, list):
            section = " / ".join(str(part) for part in section)
        document_id = hit.get("doc_id") or hit.get("document_id")
        results.append(
            {
                "chunk_id": hit["chunk_id"],
                "document_id": document_id,
                "document_title": build.document_titles.get(str(document_id), ""),
                "content": str(hit.get("content", ""))[:2000],
                "section": str(section or ""),
                "page_start": hit.get("page_start"),
                "page_end": hit.get("page_end"),
                "score": float(hit.get("score") or 0.0),
            }
        )
    return {
        "query": query,
        "results": results,
        "eligible_documents": build.document_count,
        "excluded_documents": 0,
    }
