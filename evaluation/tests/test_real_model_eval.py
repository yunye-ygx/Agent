from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

from evaluation.minimal_eval import ScriptedToolModel
from evaluation.real_model_eval import (
    load_default_chat_model,
    run_real_model_evaluation,
)


class ScalarRows:
    def __init__(self, rows):
        self.rows = rows

    def scalars(self):
        return self.rows


class FakeSession:
    def __init__(self, rows):
        self.rows = rows

    async def execute(self, query):
        return ScalarRows(self.rows)


def session_factory(rows):
    @asynccontextmanager
    async def factory():
        yield FakeSession(rows)

    return factory


@pytest.mark.asyncio
async def test_default_model_loader_returns_safe_metadata(monkeypatch) -> None:
    config = SimpleNamespace(
        provider_key="openai-compatible",
        display_name="Local default",
        chat_model="real-chat-model",
        api_key="must-not-be-returned",
    )
    loaded_model = object()
    monkeypatch.setattr(
        "evaluation.real_model_eval.model_from_configuration",
        lambda selected: loaded_model,
    )

    model, metadata = await load_default_chat_model(
        session_factory=session_factory([config])
    )

    assert model is loaded_model
    assert metadata == {
        "source": "project_default",
        "provider_key": "openai-compatible",
        "display_name": "Local default",
        "chat_model": "real-chat-model",
    }
    assert "api_key" not in metadata


@pytest.mark.asyncio
async def test_real_model_runner_uses_loaded_model() -> None:
    model = ScriptedToolModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "real-call-1",
                        "name": "query_order",
                        "args": {"order_no": "SO-2026-1001"},
                    }
                ],
            ),
            AIMessage(content="真实模型路径的测试回答"),
        ]
    )

    async def loader():
        return model, {
            "source": "project_default",
            "provider_key": "test",
            "display_name": "Injected model",
            "chat_model": "test-model",
        }

    result = await run_real_model_evaluation(model_loader=loader)

    assert result["passed"] is True
    assert result["actual_calls"][0]["id"] == "real-call-1"
    assert result["final_answer"] == "真实模型路径的测试回答"
    assert result["model"]["source"] == "project_default"
