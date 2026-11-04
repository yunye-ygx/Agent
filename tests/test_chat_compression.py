from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage


def row(n, role, content):
    return SimpleNamespace(turn_id=str(n), role=role, content=content, tool_calls=None,
                           tool_call_id=None, tool_name=None)


@pytest.mark.asyncio
async def test_compresses_older_turns_and_keeps_recent_three():
    from app.chat.compression import build_history_context

    rows = [item for n in range(1, 11) for item in
            (row(n, "user", f"question {n}"), row(n, "assistant", f"answer {n}"))]

    class Summarizer:
        async def ainvoke(self, messages):
            self.messages = messages
            return AIMessage(content="older summary")

    model = Summarizer()
    result = await build_history_context(rows, model)
    assert "older summary" in result[0].content
    assert [m.content for m in result[1:]] == [
        "question 8", "answer 8", "question 9", "answer 9", "question 10", "answer 10"
    ]
    assert "question 7" in model.messages[-1].content
    assert "question 8" not in model.messages[-1].content


@pytest.mark.asyncio
async def test_before_ten_turns_preserves_full_history():
    from app.chat.compression import build_history_context

    rows = [row(1, "user", "hello"), row(1, "assistant", "hi")]
    result = await build_history_context(rows, None)
    assert [m.content for m in result] == ["hello", "hi"]


@pytest.mark.asyncio
async def test_summary_failure_keeps_recent_complete_turns():
    from app.chat.compression import build_history_context

    rows = [item for n in range(1, 11) for item in
            (row(n, "user", f"question {n}"), row(n, "assistant", f"answer {n}"))]

    class Broken:
        async def ainvoke(self, messages):
            raise TimeoutError()

    result = await build_history_context(rows, Broken())
    assert [m.content for m in result] == [
        "question 8", "answer 8", "question 9", "answer 9", "question 10", "answer 10"
    ]
    assert isinstance(result[0], HumanMessage)
