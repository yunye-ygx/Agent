"""Exercise the running local API and worker with a new synthetic account.

Creates one customer and one conversation; credentials and session cookies are
never printed or stored. Test data remains in MySQL for inspection.
"""

import asyncio
import json
import secrets
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlalchemy import select

from app.chat.models import ConversationSummary
from app.db.mysql_session import AsyncSessionFactory


async def read_summary(conversation_id):
    # Each call creates a separate DB session/connection checkout.
    async with AsyncSessionFactory() as db:
        row = (await db.execute(select(ConversationSummary).where(
            ConversationSummary.conversation_id == conversation_id
        ))).scalar_one_or_none()
        return None if row is None else {
            "text": row.summary_text, "covered_turn_id": row.covered_turn_id,
            "version": row.version,
        }


async def main():
    username = "summarytest_" + uuid.uuid4().hex[:10]
    password = secrets.token_urlsafe(24)
    result = {"username": username, "turns": []}
    base = "http://127.0.0.1:8001"
    async with httpx.AsyncClient(base_url=base, timeout=30,
                                 headers={"Origin": base}) as client:
        response = await client.post("/api/v1/auth/register", json={
            "username": username, "display_name": "摘要验证测试", "password": password,
        })
        response.raise_for_status()
        csrf = client.cookies.get("business_csrf")
        headers = {"x-csrf-token": csrf}
        response = await client.post("/api/v1/chat/conversations", headers=headers)
        response.raise_for_status()
        conversation_id = response.json()["id"]
        result["conversation_id"] = conversation_id
        print(f"test user={username} conversation={conversation_id}", flush=True)
        # Long synthetic ASCII ticket deliberately exercises the normal budget
        # threshold; this is not a realistic support conversation or benchmark.
        prompts = [
            "我的 M404dn 打印机每次打印都会卡纸，进纸滚轮已经清洁但仍卡纸。"
            "请记录故障，先不要给出很长的处理方案。以下是模拟日志：\n"
            + ("jam-log-1234567890;" * 175),
            "我已检查进纸托盘，没有异物。请简短确认。附模拟记录：\n"
            + ("tray-log-123456789;" * 160),
            "请回顾设备型号和我已经尝试的操作及结果。",
            "我刚才说清洁进纸滚轮之后结果怎么样？请简短回答。",
        ]
        for index, question in enumerate(prompts, 1):
            response = await client.post(
                f"/api/v1/chat/conversations/{conversation_id}/messages",
                json={"content": question},
                headers={**headers, "Idempotency-Key": f"summary-e2e-{index}"},
            )
            response.raise_for_status()
            submission = response.json()
            run_id = submission["run_id"]
            for _ in range(150):
                await asyncio.sleep(2)
                status_response = await client.get(f"/api/v1/chat/runs/{run_id}")
                status_response.raise_for_status()
                status = status_response.json()
                if status["status"] in ("completed", "failed", "cancelled", "requires_attention"):
                    break
            else:
                raise TimeoutError(f"run {run_id} did not settle")
            rows_response = await client.get(
                f"/api/v1/chat/conversations/{conversation_id}/messages"
            )
            rows_response.raise_for_status()
            rows = rows_response.json()["items"]
            summary = await read_summary(conversation_id)
            entry = {"turn": index, "run_id": run_id, "status": status,
                     "summary": summary,
                     "last_messages": rows[-5:]}
            result["turns"].append(entry)
            print(f"turn={index} status={status['status']} "
                  f"summary_version={summary['version'] if summary else None}", flush=True)
            if status["status"] != "completed":
                break
        await client.post("/api/v1/auth/logout", headers=headers)

    output = Path("evaluation/results") / (
        datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-chat-summary-mysql-e2e.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"RESULT_PATH: {output.resolve()}", flush=True)


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
