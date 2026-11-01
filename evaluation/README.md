# Agent 评测系统

这个目录独立存放当前项目的 Agent Evaluation 代码、数据集和评测测试，避免把评测逻辑混入业务代码或原有测试目录。

## 首次目标：验证评测闭环本身可信

第一个实验不是评价真实 LLM 的能力，而是验证下面这条评测链路能够工作，并且能识别错误：

```text
测试输入
  → 项目真实 build_agent / stream_agent
  → 项目真实 ToolRuntime 执行边界
  → 收集 assistant tool_calls 与 tool observation
  → Code-based Grader
  → 输出 PASS / FAIL、原因和实际证据
```

当前案例要求 Agent 对“查询订单 SO-2026-1001 的状态”执行一次 `query_order`，并准确传入：

```json
{"order_no": "SO-2026-1001"}
```

脚本化模型固定产生一次工具调用和一次最终回答；假工具固定返回订单状态。这样可以排除模型随机性、数据库状态和外部服务故障，先确认 Runner、Trace 提取和 Grader 没有写错。

本阶段已经验证：

- 评测确实经过当前项目的 Agent 编排代码；
- 工具调用确实经过 `ToolRuntime`，而不是手工伪造工具结果；
- 后端可信身份 `alice` 能传入工具执行上下文；
- Grader 能识别正确调用、错误工具名和错误参数；
- 结果包含实际工具调用、Observation、最终回答和失败原因。

本阶段尚未验证：

- 真实 LLM 是否会自主选择正确工具；
- 真实 MySQL、RabbitMQ、PostgreSQL checkpoint 和 SSE 链路；
- 最终回答是否完整、忠实或表达良好；
- 多次 Trial 的稳定性、延迟、token 和成本。

## 真模型工具选择评测

`real_model_eval.py` 读取项目数据库中唯一的默认聊天模型配置，然后复用与校准实验相同的问题、假工具和 Grader。此时只替换模型：工具选择和参数由真实 LLM 自主产生，工具执行仍然没有真实订单副作用。

```text
校准：脚本化模型 → 假工具 → ToolRuntime → Grader
实测：真实聊天模型 → 假工具 → ToolRuntime → 同一个 Grader
```

结果中的 `model` 只包含提供商、显示名和模型名，不包含 API Key。一次运行会调用已配置的模型服务，可能产生少量 token 费用。

## 目录

```text
evaluation/
├── README.md
├── IMPLEMENTATION_PLAN.md
├── batch_eval.py
├── comparison.py
├── dataset.py
├── graders.py
├── llm_judge.py
├── langsmith_eval.py
├── minimal_eval.py
├── reporting.py
├── real_case_eval.py
├── real_model_eval.py
├── run_suite.py
├── results/
└── tests/
    ├── test_graders.py
    ├── test_minimal_eval.py
    ├── test_real_case_eval.py
    └── test_real_model_eval.py
```

## 运行

运行评测并查看结构化证据：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.minimal_eval
```

运行真实模型工具选择评测：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.real_model_eval
```

此命令需要 MySQL 可访问，并且 `model_configurations` 中恰好有一个默认聊天模型。当前阶段仍使用假订单工具，因此不要求真实订单数据。

## 真实订单 Case（内存评测）

`real_case_eval.py` 使用项目默认真实模型、全部生产只读工具、Alice 的真实合成身份以及 MySQL 中的真实订单 `SO-2026-1001`。生产 `query_order` 工具会经过原有 `ToolRuntime` 和业务服务读取数据库。

本 Case 的 Code-based Rubric：

```text
工具选择与参数      40 分
真实工具执行结果    30 分
最终回答忠实性      30 分
通过条件            100 分且三项全部通过
```

运行：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.real_case_eval
```

该入口目前采用 `memory_only`：Task、Trace、Outcome、Rubric 和 GradeResult 只在本次进程中组装并输出，不写入评测表，也不创建聊天 Run。后续做完整 durable 链路评测时，再通过现有 `chat_runs / chat_messages / chat_tool_executions / chat_run_events` 按 `run_id` 重建证据。

运行评测代码自身的测试：

```powershell
.\.venv\Scripts\python.exe -m pytest evaluation/tests -q -p no:cacheprovider
```

退出码为 `0` 表示该案例通过，非 `0` 表示失败。不要只看退出码；失败时还要阅读 `reason`、`actual_calls` 和 `tool_observation`，确认失败发生在 Agent、工具还是 Grader。

## Dataset、多 Trial 与回归报告

`dataset.py` 当前包含 4 个真实业务 Case：

1. 已存在订单查询：应调用 `query_order` 并返回 `completed`；
2. 不存在订单查询：应调用 `query_order`，接受真实 `NOT_FOUND`，并如实回复；
3. 用户明确要求只说明查询所需信息、不查询数据库：不应调用工具，应说明需要订单号；
4. 普通问候：不应调用业务工具。

运行完整 Baseline/Candidate 回归实验，每个 Case 默认执行 3 次：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.run_suite --trials 3
```

Candidate 仅在评测运行器中增加实验性系统指令，不修改生产 Agent Prompt。每次运行会在 `evaluation/results/` 生成：

- Baseline/Candidate 的逐 Trial JSONL；
- 两组实验的汇总 JSON 和 Markdown；
- 逐 Case 的回归对比 JSON 和 Markdown。

报告包含总体与分 Case 成功率、`pass@k`（至少一次通过）、`pass^k`（全部 Trial 通过）、平均/中位/p95 延迟和失败类型。对当前客服 Agent，应优先关注 `pass^k`，因为真实用户通常只获得一次执行机会。

## LangSmith 前端接入

`langsmith_eval.py` 没有替换项目的业务逻辑和 Grader。它只增加一层映射：

```text
evaluation.dataset 中的 4 个 Case
  → LangSmith Dataset / Example
  → 当前项目真实 Agent + 真实工具
  → Trace / Outcome
  → 当前 Code Grader + LLM Judge
  → LangSmith Experiment / Feedback
```

Example 的 `inputs` 保存 Agent 执行所需的用户输入和身份；`reference outputs` 保存预期工具调用、预期工具结果和最终回答要求。目标函数只执行 Agent，不读取参考答案。评分阶段才把实际输出与参考标准合并，调用现有 Grader。

先在项目根目录的 `.env` 中添加以下内容。`.env` 已被 Git 忽略，不要把真实 Key 写入 `.env.example` 或提交到仓库：

```dotenv
LANGSMITH_API_KEY=你的真实Key
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
# 多 workspace 账户才需要填写
LANGSMITH_WORKSPACE_ID=
```

同步或更新 Dataset：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.langsmith_eval sync
```

运行一次真实 Experiment：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.langsmith_eval run --trials 1
```

首次体验也可以一次完成同步和运行：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.langsmith_eval all --trials 1
```

命令成功后会输出 Experiment URL。前端中重点查看：

- `Datasets & Experiments`：4 个 Example 的输入和 Reference Output；
- Experiment 表格：每个 Case 的 `tool_call`、`tool_result`、`final_answer`、`overall_pass` 和 `overall_score`；
- 单个 Run：真实 Agent 输出的 `trace`、`outcome`、模型元数据和耗时；
- 多 Trial：把 `--trials` 改为 3 后，同一 Example 会重复运行三次，可检查稳定性。
