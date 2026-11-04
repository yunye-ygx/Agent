"""Manual live-model comparison; uses synthetic data and does not write to MySQL."""

import asyncio
import sys
from types import SimpleNamespace

from langchain_core.messages import HumanMessage
from sqlalchemy import select

from app.business.principal import Principal
from app.chat.agent import build_agent, model_from_configuration, restore_messages
from app.chat.compression import build_history_context
from app.db.mysql_models import ModelConfiguration
from app.db.mysql_session import AsyncSessionFactory


async def main():
    async with AsyncSessionFactory() as db:
        config = (await db.execute(
            select(ModelConfiguration).where(ModelConfiguration.is_default.is_(True))
        )).scalars().one()
        model_name = config.chat_model
        model = model_from_configuration(config)
    principal = Principal.for_user(
        user_id="probe", username="probe", display_name="Probe", role="customer"
    )
    agent = build_agent(model, principal, specs=[])
    turns = [
        ("我的 NX200 无法连接网络，我没有公司路由器管理员权限，不能登录路由器后台。",
         "了解，我们优先尝试不需要路由器管理员权限的方法。"),
        ("我已经重启过打印机，还是连不上。", "重启无效，我们继续排查。"),
        ("屏幕显示网络连接失败。", "请确认无线网络名称。"),
        ("网络名称是 Office-Guest。", "请确认设备离无线信号源的距离。"),
        ("打印机就在办公室里。", "可以检查无线信号强度。"),
        ("信号显示三格。", "信号看起来存在，继续检查。"),
        ("手机可以连上这个网络。", "说明手机能连接该网络。"),
        ("打印机上显示连接失败。", "请确认密码输入无误。"),
        ("密码我检查过了。", "了解，密码已经检查。"),
        ("我也重启过打印机两次了。", "重启两次后问题仍存在。"),
    ]
    rows = []
    for number, (question, answer) in enumerate(turns, 1):
        for role, content in (("user", question), ("assistant", answer)):
            rows.append(SimpleNamespace(turn_id=str(number), role=role, content=content,
                                        tool_calls=None, tool_call_id=None, tool_name=None))
    query = "下一步我应该怎么做？请给我具体步骤。"
    compressed = await build_history_context(rows, model)
    print(f"MODEL: {model_name}\nSUMMARY:\n{compressed[0].content}", flush=True)
    for label, history in (("FULL", restore_messages(rows)), ("COMPRESSED", compressed)):
        result = await agent.ainvoke({"messages": [*history, HumanMessage(content=query)]})
        print(f"\n{label} ANSWER:\n{result['messages'][-1].content}", flush=True)


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
