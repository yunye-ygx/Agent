"""Exercise the project executor with a live model and isolated SQLite conversations.

This intentionally overrides compression only in this process: 3 completed turns
trigger compression, and 1 recent turn remains verbatim. No production DB writes.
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
from app.chat import executor, lifecycle, store
from app.chat.agent import model_from_configuration
from app.chat.compression import build_history_context
from app.chat.contracts import RunLease
from app.chat.models import Message, Run
from app.db.mysql_models import Base, ModelConfiguration
from app.db.mysql_session import AsyncSessionFactory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from conftest import AsyncSessionAdapter


@asynccontextmanager
async def no_checkpointer():
    yield None


async def main():
    async with AsyncSessionFactory() as db:
        config = (await db.execute(select(ModelConfiguration).where(
            ModelConfiguration.is_default.is_(True)))).scalars().one()
        demo_user = (await db.execute(select(BusinessUser).where(
            BusinessUser.username == "alice", BusinessUser.status == "active"
        ))).scalars().one()
        demo_id, demo_name = demo_user.id, demo_user.display_name
        model = model_from_configuration(config)
        model_name = config.chat_model

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    BusinessBase.metadata.create_all(engine)
    result = {"model": model_name, "trigger_turns": 3, "recent_turns": 1,
              "note": "SQLite 测试会话；真实模型、项目执行器和 alice 的只读工具；无 checkpoint 服务。",
              "turns": [], "trials": []}
    with Session(engine, expire_on_commit=False) as session:
        db = AsyncSessionAdapter(session)

        @asynccontextmanager
        async def factory():
            yield db

        db.add(BusinessUser(id=demo_id, username="alice", display_name=demo_name,
                            password_hash="unused", role="customer", status="active"))
        db.add(ModelConfiguration(provider_key="openai", provider_name="Probe",
                                  display_name="Probe", base_url="http://invalid",
                                  api_key="unused", chat_model="probe", is_default=True))
        await db.commit()
        conversation = await store.create_conversation(db, demo_id)
        executor.model_from_configuration = lambda _: model
        captures = []

        async def fast_compression(rows, current_model):
            messages = await build_history_context(
                rows, current_model, trigger_turns=3, recent_turns=1
            )
            if len({row.turn_id for row in rows}) >= 3:
                first = messages[0].content
                captures.append({
                    "mode": "summary" if first.startswith("以下是之前对话的摘要")
                    else "recent_only_fallback",
                    "first_message": first,
                })
            return messages

        executor.build_history_context = fast_compression

        async def run_attempt(run_id):
            claimed = await lifecycle.claim_run(
                db, run_id, worker_id="probe-worker", dispatch_generation=0,
                lease_seconds=600,
            )
            lease = RunLease(claimed.id, claimed.turn_id, "probe-worker",
                             claimed.lease_generation)
            await executor.execute_run(lease, session_factory=factory,
                                       checkpointer_factory=no_checkpointer)
            run = await db.get(Run, run_id)
            await db.refresh(run)
            rows = list((await db.execute(select(Message).where(
                Message.run_id == run_id).order_by(Message.sequence))).scalars())
            return {"run_id": run_id, "status": run.status,
                    "error_code": run.error_code,
                    "messages": [{"role": m.role, "content": m.content,
                                  "tool_calls": m.tool_calls} for m in rows]}

        prompts = [
            "我的打印机型号是 M404dn，每次打印都会卡纸，请帮我排查。",
            "我检查过进纸托盘，没有发现异物；进纸滚轮也已经清洁过，但仍然卡纸。",
            "如果需要报修，在哪里提交工单？请只回答提交入口，不要复述此前问题。",
            "我现在下一步应该怎么做？请根据之前已经尝试过的结果给出建议。",
        ]
        for index, content in enumerate(prompts):
            submission = await store.create_turn_and_initial_run(
                db, demo_id, conversation.id, content, client_request_id=f"jam-{index}"
            )
            attempt = await run_attempt(submission.run_id)
            result["turns"].append({"user": content, **attempt})
            print(f"turn {index + 1}: {attempt['status']}", flush=True)
            if attempt["status"] != "completed":
                break
        else:
            result["trials"].append({"context": captures[-1], "run": attempt})
            for index in range(2):
                retry = await store.create_retry_run(
                    db, demo_id, submission.turn_id, trigger_reason="regenerate"
                )
                attempt = await run_attempt(retry.id)
                result["trials"].append({"context": captures[-1], "run": attempt})
                print(f"compressed trial {index + 2}: {attempt['status']}", flush=True)
                if attempt["status"] != "completed":
                    break

    path = Path("evaluation/results") / (
        datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-chat-jam-live-probe.json"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"RESULT_PATH: {path.resolve()}", flush=True)


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
