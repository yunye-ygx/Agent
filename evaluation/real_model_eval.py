from __future__ import annotations

import asyncio
import json
from time import perf_counter
from typing import Any

from sqlalchemy import select

from app.business.errors import Unavailable
from app.chat.agent import model_from_configuration
from app.db.mysql_models import ModelConfiguration
from app.db.mysql_session import AsyncSessionFactory
from evaluation.minimal_eval import run_order_status_evaluation


async def load_default_chat_model(*, session_factory=None):
    factory = session_factory or AsyncSessionFactory
    async with factory() as session:
        configs = list(
            (
                await session.execute(
                    select(ModelConfiguration).where(
                        ModelConfiguration.is_default.is_(True)
                    )
                )
            ).scalars()
        )
    if len(configs) != 1:
        raise Unavailable(
            "请管理员设置且只设置一个默认聊天模型",
            code="CHAT_MODEL_MISSING",
        )

    config = configs[0]
    model = model_from_configuration(config)
    metadata = {
        "source": "project_default",
        "provider_key": config.provider_key,
        "display_name": config.display_name,
        "chat_model": config.chat_model,
    }
    return model, metadata


async def run_real_model_evaluation(*, model_loader=load_default_chat_model) -> dict[str, Any]:
    model, metadata = await model_loader()
    started = perf_counter()
    result = await run_order_status_evaluation(model)
    result["model"] = metadata
    result["latency_ms"] = round((perf_counter() - started) * 1000, 2)
    return result


def main() -> int:
    try:
        result = asyncio.run(run_real_model_evaluation())
    except Exception as exc:
        result = {
            "passed": False,
            "error": {
                "type": type(exc).__name__,
                "code": getattr(exc, "code", "REAL_MODEL_EVAL_FAILED"),
                "message": getattr(
                    exc,
                    "message",
                    "真实模型评测执行失败，请检查默认模型和依赖服务。",
                ),
            },
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
