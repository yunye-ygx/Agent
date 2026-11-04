from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage


def make_rows(count, size=10):
    return [SimpleNamespace(turn_id=str(n), role=role, content=f"{n}-{role}-" + "x" * size,
                            tool_calls=None, tool_call_id=None, tool_name=None)
            for n in range(1, count + 1) for role in ("user", "assistant")]


class Model:
    def __init__(self, broken=False):
        self.broken = broken
        self.calls = 0

    async def ainvoke(self, messages):
        self.calls += 1
        if self.broken:
            raise TimeoutError("injected")
        return AIMessage(content="summary")


@asynccontextmanager
async def factory(db):
    yield db


@pytest.mark.asyncio
async def test_first_failure_falls_back_to_all_history_when_budget_fits():
    from app.chat.compression import compose_context

    rows = make_rows(5)
    result = await compose_context(rows, Model(broken=True), previous=None,
                                   budget=4000, trigger_budget=1)
    assert result.mode == "raw_fallback"
    assert [m.content for m in result.messages] == [r.content for r in rows]
    assert result.omitted_turn_ids == []


@pytest.mark.asyncio
async def test_old_summary_failure_fills_uncovered_history_in_order():
    from app.chat.compression import SummarySnapshot, compose_context

    rows = make_rows(5)
    previous = SummarySnapshot(text="old summary", covered_turn_id="2", version=1)
    result = await compose_context(rows, Model(broken=True), previous=previous,
                                   budget=1000, trigger_budget=1)
    assert result.mode == "summary_fallback"
    assert "old summary" in result.messages[0].content
    assert [m.content for m in result.messages[1:]] == [r.content for r in rows[4:]]
    assert result.omitted_turn_ids == []
    assert result.updated_summary is None


@pytest.mark.asyncio
async def test_summary_save_failure_can_rebuild_using_old_summary_without_model():
    from app.chat.compression import SummarySnapshot, compose_context

    rows = make_rows(5)
    previous = SummarySnapshot(text="persisted", covered_turn_id="2", version=1)
    result = await compose_context(rows, None, previous=previous, budget=4000,
                                   trigger_budget=1, allow_summary=False)
    assert result.mode == "summary_fallback"
    assert "persisted" in result.messages[0].content
    assert [m.content for m in result.messages[1:]] == [r.content for r in rows[4:]]
    assert result.updated_summary is None


@pytest.mark.asyncio
async def test_first_failure_with_small_budget_preserves_whole_recent_turns():
    from app.chat.compression import compose_context

    rows = make_rows(5, size=30)
    result = await compose_context(rows, Model(broken=True), previous=None,
                                   budget=350, trigger_budget=1)
    assert result.omitted_turn_ids
    assert result.selected_turn_ids[-1] == "5"
    assert [m.content for m in result.messages] == [
        r.content for r in rows if r.turn_id in result.selected_turn_ids
    ]


@pytest.mark.asyncio
async def test_success_summary_covers_only_old_turns():
    from app.chat.compression import compose_context

    rows = make_rows(5, size=30)
    result = await compose_context(rows, Model(), previous=None,
                                   budget=4000, trigger_budget=200)
    assert result.updated_summary is not None
    assert result.updated_summary.covered_turn_id in {"1", "2", "3", "4"}
    assert result.selected_turn_ids[-1] == "5"
    assert result.omitted_turn_ids == []


@pytest.mark.asyncio
async def test_summary_persisted_and_stale_version_cannot_overwrite(knowledge_db):
    from test_chat_executor import _prepare

    from app.chat.compression import SummarySnapshot, load_summary, persist_summary

    conversation, _, lease = await _prepare(knowledge_db, key="summary-persist")
    first = SummarySnapshot(text="first", covered_turn_id="old-turn", version=1)
    await persist_summary(knowledge_db, conversation.id, lease, first, expected_version=0)
    saved = await load_summary(knowledge_db, conversation.id)
    assert saved == first
    with pytest.raises(ValueError, match="version"):
        await persist_summary(knowledge_db, conversation.id, lease, first, expected_version=0)
    assert await load_summary(knowledge_db, conversation.id) == first


@pytest.mark.asyncio
async def test_lost_lease_cannot_write_summary(knowledge_db):
    from test_chat_executor import _prepare

    from app.chat.compression import SummarySnapshot, persist_summary
    from app.chat.contracts import ExecutionLost, RunLease

    conversation, _, lease = await _prepare(knowledge_db, key="summary-lease")
    lost = RunLease(lease.run_id, lease.turn_id, "other-worker", lease.lease_generation)
    with pytest.raises(ExecutionLost):
        await persist_summary(knowledge_db, conversation.id, lost,
                              SummarySnapshot("bad", "old-turn", 1), expected_version=0)
