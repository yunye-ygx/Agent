from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.db import mysql_repository as repo
from app.retrieval.schemas import ExperimentRequest
from app.retrieval.scope import resolve_clients


async def create(db, provider, name, default=False):
    return await repo.create_model_configuration(
        db, provider_key=provider, provider_name=provider, display_name=name,
        base_url="https://example.test/v1", api_key="key", chat_model=name,
        embedding_model=None, embedding_dimension=None,
        capabilities=["Rerank"] if provider == "rerank" else ["Chat"],
        is_default=default,
    )


@pytest.mark.asyncio
async def test_chat_and_rerank_defaults_are_independent(knowledge_db):
    chat = await create(knowledge_db, "qwen", "chat")
    first = await create(knowledge_db, "rerank", "first")
    second = await create(knowledge_db, "rerank", "second", True)
    await knowledge_db.refresh(chat)
    await knowledge_db.refresh(first)
    assert chat.is_default and second.is_default and not first.is_default
    await repo.delete_model_configuration(knowledge_db, second)
    await knowledge_db.flush()
    await knowledge_db.refresh(first)
    await knowledge_db.refresh(chat)
    assert first.is_default and chat.is_default


@pytest.mark.asyncio
async def test_automatic_rerank_selects_default_and_explicit_choice_wins(monkeypatch):
    from app.retrieval import scope as module
    embedding = SimpleNamespace(embedding_model="embed", embedding_dimension=2,
                                base_url="https://example.test/v1", api_key="key", capabilities=[])
    old = SimpleNamespace(id="old", capabilities=["Rerank"], is_default=False,
                          base_url="https://old.test", api_key="key", chat_model="old")
    default = SimpleNamespace(id="new", capabilities=["Rerank"], is_default=True,
                              base_url="https://new.test", api_key="key", chat_model="new")
    for ranker in (old, default):
        ranker.embedding_model = None
        ranker.embedding_dimension = None
    monkeypatch.setattr(module.repository, "list_model_configurations", AsyncMock(return_value=[old, default, embedding]))
    sc = {"embedding": {"model": "embed", "dimension": 2, "base_url": "https://example.test/v1"}}
    request = ExperimentRequest(query="q", knowledge_base_id="kb")
    _, _, selected = await resolve_clients(None, request, sc)
    assert selected["configuration_id"] == "new"
    request.rerank_config_id = "old"
    _, _, selected = await resolve_clients(None, request, sc)
    assert selected["configuration_id"] == "old"
