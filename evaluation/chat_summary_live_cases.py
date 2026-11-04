"""Real-model summary/fallback cases through the project Run executor.

SQLite holds synthetic conversations. Only the summary call is deliberately
failed where noted; the Agent still uses the configured real model and tools.
"""

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.business.models import BusinessBase, BusinessUser
from app.business.principal import Principal
from app.chat import executor, lifecycle, store
from app.chat.agent import SYSTEM_PROMPT, model_from_configuration
from app.chat.compression import compose_context, estimate_text, load_summary
from app.chat.contracts import RunLease
from app.chat.models import Message, Run
from app.db.mysql_models import Base, ModelConfiguration
from app.db.mysql_session import AsyncSessionFactory
from app.tools.catalog import TOOL_SPECS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from conftest import AsyncSessionAdapter


class InjectedSummaryFailure:
    async def ainvoke(self, messages):
        raise TimeoutError("experiment: injected summary failure")


@asynccontextmanager
async def no_checkpointer():
    yield None


async def main():
    async with AsyncSessionFactory() as db:
        config = (await db.execute(select(ModelConfiguration).where(
            ModelConfiguration.is_default.is_(True)))).scalars().one()
        user = (await db.execute(select(BusinessUser).where(
            BusinessUser.username == "alice", BusinessUser.status == "active"
        ))).scalars().one()
        user_id, display_name = user.id, user.display_name
        model, model_name = model_from_configuration(config), config.chat_model

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    BusinessBase.metadata.create_all(engine)
    results = {"model": model_name, "storage": "isolated SQLite",
               "seed": "Synthetic historical messages based on prior live experiment",
               "cases": []}
    with Session(engine, expire_on_commit=False) as session:
        db = AsyncSessionAdapter(session)

        @asynccontextmanager
        async def factory():
            yield db

        db.add(BusinessUser(id=user_id, username="alice", display_name=display_name,
                            password_hash="unused", role="customer", status="active"))
        db.add(ModelConfiguration(provider_key="openai", provider_name="Probe",
                                  display_name="Probe", base_url="http://invalid",
                                  api_key="unused", chat_model="probe", is_default=True))
        await db.commit()
        executor.model_from_configuration = lambda _: model
        principal = Principal.for_user(user_id=user_id, username="alice",
                                       display_name=display_name, role="customer")
        schemas = [{"name": spec.name, "description": spec.description,
                    "parameters": spec.arguments_model.model_json_schema()}
                   for spec in TOOL_SPECS if spec.effect == "read"
                   and spec.permission in principal.permissions]
        executor.settings.chat_summary_trigger_ratio = 0.02
        capture = {}
        failure = False

        async def observed(rows, current_model, *, previous, budget, trigger_budget):
            capture["source"] = [{"turn_id": row.turn_id, "role": row.role,
                                  "content": row.content} for row in rows]
            capture["previous"] = None if previous is None else {
                "text": previous.text, "covered_turn_id": previous.covered_turn_id,
                "version": previous.version}
            result = await compose_context(
                rows, InjectedSummaryFailure() if failure else current_model,
                previous=previous, budget=budget, trigger_budget=trigger_budget,
            )
            capture["mode"] = result.mode
            capture["history_budget"] = budget
            capture["omitted"] = result.omitted_turn_ids
            capture["selected"] = result.selected_turn_ids
            capture["messages_sent"] = [{"type": m.type, "content": m.content}
                                        for m in result.messages]
            capture["proposed_summary"] = (None if result.updated_summary is None else
                                           result.updated_summary.text)
            return result

        executor.compose_context = observed

        async def claim(run_id):
            run = await lifecycle.claim_run(db, run_id, worker_id="live-cases",
                                            dispatch_generation=0, lease_seconds=600)
            return RunLease(run.id, run.turn_id, "live-cases", run.lease_generation)

        async def seed(conversation_id):
            turns = [
                ("我的 M404dn 每次打印都会卡纸。", "了解，先检查进纸托盘。"),
                ("进纸托盘没有异物，滚轮已经清洁，但仍然卡纸。", "清洁未解决，继续排查。"),
                ("需要报修时去哪里提交？", "请在工单中心提交。"),
            ]
            for n, (question, answer) in enumerate(turns):
                submission = await store.create_turn_and_initial_run(
                    db, user_id, conversation_id, question, client_request_id=f"seed-{n}"
                )
                lease = await claim(submission.run_id)
                await executor.project_final_response(
                    db, run_id=lease.run_id, worker_id=lease.worker_id,
                    lease_generation=lease.lease_generation,
                    model_response_id=f"seed-{n}", content=answer,
                )

        async def execute_case(name, content, *, fail_summary, history_budget,
                               conversation_id, submission=None):
            nonlocal failure, capture
            failure, capture = fail_summary, {}
            fixed = (estimate_text(SYSTEM_PROMPT)
                     + estimate_text(json.dumps(schemas, ensure_ascii=False))
                     + estimate_text(content) + executor.settings.chat_context_output_reserve
                     + 512)
            executor.settings.chat_context_window_budget = fixed + history_budget
            if submission is None:
                submission = await store.create_turn_and_initial_run(
                    db, user_id, conversation_id, content, client_request_id=name
                )
                run_id, turn_id = submission.run_id, submission.turn_id
            else:
                retry = await store.create_retry_run(
                    db, user_id, submission, trigger_reason="regenerate"
                )
                run_id, turn_id = retry.id, submission
            lease = await claim(run_id)
            await executor.execute_run(lease, session_factory=factory,
                                       checkpointer_factory=no_checkpointer)
            run = await db.get(Run, run_id)
            await db.refresh(run)
            messages = list((await db.execute(select(Message).where(
                Message.run_id == run_id).order_by(Message.sequence))).scalars())
            saved = await load_summary(db, conversation_id)
            entry = {"case": name, "summary_failure_injected": fail_summary,
                     "current_query": content, "context": capture,
                     "run_status": run.status, "error_code": run.error_code,
                     "run_messages": [{"role": m.role, "content": m.content,
                                       "tool_calls": m.tool_calls} for m in messages],
                     "saved_summary": None if saved is None else {
                         "text": saved.text, "covered_turn_id": saved.covered_turn_id,
                         "version": saved.version}}
            results["cases"].append(entry)
            print(f"{name}: run={run.status}, mode={capture.get('mode')}", flush=True)
            return turn_id

        conversation = await store.create_conversation(db, user_id)
        await seed(conversation.id)
        question = "根据之前已经做过的排查，下一步该怎么办？"
        turn_id = await execute_case("first_failure_budget_sufficient", question,
                                     fail_summary=True, history_budget=12000,
                                     conversation_id=conversation.id)
        await execute_case("summary_success", question, fail_summary=False,
                           history_budget=12000, conversation_id=conversation.id,
                           submission=turn_id)
        await execute_case("old_summary_update_failure", "刚才的问题还是没有解决，下一步呢？",
                           fail_summary=True, history_budget=12000,
                           conversation_id=conversation.id)
        small = await store.create_conversation(db, user_id)
        await seed(small.id)
        await execute_case("first_failure_small_budget", question, fail_summary=True,
                           history_budget=400, conversation_id=small.id)

    output = Path("evaluation/results") / (
        datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-chat-summary-cases.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"RESULT_PATH: {output.resolve()}", flush=True)


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
