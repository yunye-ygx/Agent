# 澄印 Agent / RAG 正式评测 v1 Implementation Plan

> **For agentic workers:** 使用 `superpowers:executing-plans`（如执行环境可用）逐 Task 执行并在检查点报告。执行者是 DeepSeek；不默认创建子代理、worktree 或提交 Git。用户已认可整体范围，人工标签检查点不能由模型代签。

**Goal:** 交付 40 个可核实客户任务，将真实 RAG 检索、Agent 端到端、人工/Judge 校准、一次受控检索优化和成本/延迟报告贯通。

**Architecture:** 在 `evaluation/enterprise_v1/` 实现一个统一命令入口，复用现有真实 Agent、ToolRuntime、客户检索和默认模型加载。一个 Case 有固定 query 检索视图与 Agent 自主执行视图；本地 JSONL 为事实源，LangSmith 可选。

**Tech Stack:** 当前 Python、Pydantic、pytest、LangChain/LangSmith SDK、现有 MySQL/ES/Embedding；不加依赖、不改表、不加前端。

**设计依据：** `docs/superpowers/specs/2026-11-05-enterprise-agent-rag-evaluation-v1-design.md`，必须先完整阅读。

---

## 0. 执行约定

1. 项目根目录 `C:\javapractice\new`；以下命令均在此运行。不要重新验收知识库实现。
2. Python 命令统一使用 `.\.venv\Scripts\python.exe -X utf8`。若 RTK 可用按本地 AGENTS 要求前缀；不可用如实说明后用原命令，不安装/修改环境。
3. 新功能仅写 `evaluation/enterprise_v1/` 与 `evaluation/tests/enterprise_v1/`，允许补充 `evaluation/README.md`。用户原有 dirty 变更、文档、结果与删除标记原样保留。
4. Task 1–6 可用合成 fixture 完成离线测试。正式 live 运行必须通过 Ground Truth 人工确认与 freeze 校验。
5. 所有目标函数严格区分 `target_input` 与 `reference`，评分数据不能传给 Agent。不得把模型标签标记成人工。
6. 失败记录写出后不删除。实现任务通过测试，与业务 Case 是否通过是两件事。

## 1. 文件地图

| 文件（均相对项目根目录） | 职责 |
|---|---|
| `evaluation/enterprise_v1/__init__.py` | 包入口 |
| `evaluation/enterprise_v1/contracts.py` | Case、证据、Trial、Grade、策略/预算 schema，Dataset 校验与 hash |
| `evaluation/enterprise_v1/snapshot.py` | 只读环境/发布快照及漂移检查 |
| `evaluation/enterprise_v1/retrieval.py` | 真实客户检索适配、章节多样性选择、证据/权限评分 |
| `evaluation/enterprise_v1/agent.py` | 真实 Agent 执行、只读 specs 包装、Trace/Timing/Usage |
| `evaluation/enterprise_v1/judge.py` | 结构化语义 Judge 与门禁合并 |
| `evaluation/enterprise_v1/calibration.py` | 人工模板/导入、12/8 抽样、误判/重复性统计 |
| `evaluation/enterprise_v1/reporting.py` | 汇总、配对比较、延迟/成本与失败明细 |
| `evaluation/enterprise_v1/langsmith.py` | 可选脱敏映射、同步与结果上传 |
| `evaluation/enterprise_v1/cli.py` | 阶段命令、预算、断点恢复与退出码 |
| `evaluation/enterprise_v1/README.md` | 运行手册与本次真实产物索引 |
| `evaluation/enterprise_v1/dataset/cases.jsonl` | 40 条候选/已确认 Case |
| `evaluation/enterprise_v1/dataset/meta.json` | 版本、划分、来源、冻结信息 |
| `evaluation/enterprise_v1/prompts/rag_judge_v1.md` | 四维 Rubric 与 Judge Prompt |
| `evaluation/enterprise_v1/reviews/ground_truth.jsonl` | 用户实际填写的业务确认 |
| `evaluation/enterprise_v1/reviews/answer_labels.jsonl` | 用户实际填写的回答标签 |
| `evaluation/tests/enterprise_v1/test_contracts.py` | Dataset/哈希/冻结与输入隔离 |
| `evaluation/tests/enterprise_v1/test_retrieval.py` | 证据与多样性/权限负例 |
| `evaluation/tests/enterprise_v1/test_execution.py` | Trial、Trace、实际工具边界与采集 |
| `evaluation/tests/enterprise_v1/test_judge.py` | Judge、门禁与结构化错误 |
| `evaluation/tests/enterprise_v1/test_calibration.py` | 人工导入、混淆矩阵/重复性 |
| `evaluation/tests/enterprise_v1/test_reporting.py` | 分母、成本、配对比较 |
| `evaluation/tests/enterprise_v1/test_cli.py` | dry-run、阶段门禁、恢复 |
| `evaluation/tests/enterprise_v1/test_langsmith.py` | 脱敏、输入隔离与幂等同步 |

上述为新文件的责任划分，不要求为每个 schema 再建模块。合成 fixture 可写在测试文件中，确需共享才增加 `conftest.py`。

## Task 1: 建立契约、Dataset 校验和离线命令骨架

**Files:** 新建 `contracts.py`、`cli.py`、包入口；测试 `test_contracts.py`、`test_cli.py`。

- [ ] Step 1：先写并运行契约负例。覆盖重复 case_id、组内空列表、正常回答缺证据、customer 必要证据指向 internal、同一 intent_group 跨 split、声明 40 题却只有 39 行。
- [ ] Step 2：实现严格 Pydantic schema。字段遵循设计 §4.1；未知字段拒绝。Review 与评分结果使用独立类型，不能混进目标输入。
- [ ] Step 3：定义以下公共接口，后续任务保持签名一致：

```python
load_cases(path: Path) -> list[EnterpriseCase]
validate_dataset(cases: list[EnterpriseCase], manifest: dict) -> list[str]
make_target_input(case: EnterpriseCase, principal: PrincipalSpec) -> dict
freeze_dataset(cases_path: Path, review_path: Path, manifest_path: Path) -> dict
verify_freeze(freeze: dict, cases_path: Path, review_path: Path, manifest_path: Path) -> None
```

`make_target_input` 只返回 `user_input, principal_spec`；固定检索视图由 Runner 另取 query，不能调用此函数把 query/Ground Truth 送给 Agent。

- [ ] Step 4：加入最小可执行输入隔离测试：

```python
def test_target_input_has_no_reference(answerable_case, customer_principal):
    payload = make_target_input(answerable_case, customer_principal)
    assert set(payload) == {"user_input", "principal_spec"}
    assert payload["user_input"] == answerable_case.input
```

- [ ] Step 5：实现 CLI 的 `validate`、`review-ground-truth`、`freeze`、`run --dry-run` 骨架。dry-run 不加载模型、不连接 DB、不调用 Embedding，不自动读取密钥输出。
- [ ] Step 6：运行测试，预期新测试通过，无真实网络请求：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pytest evaluation/tests/enterprise_v1/test_contracts.py evaluation/tests/enterprise_v1/test_cli.py -q -p no:cacheprovider
```

## Task 2: 起草 40 个 Case，导出人工确认包

**Files:** 新建 `dataset/cases.jsonl`、`dataset/meta.json`；扩充 `contracts.py` 的 review 导出与 CLI；测试 `test_contracts.py`。

- [ ] Step 1：读取最终 manifest、最终 MD/TXT/PDF 及 12 条 Smoke Case。PDF 使用现有解析库读取，不需要重新生成 PDF。按设计的六类数量与 dev/holdout 分布分配 case_id。
- [ ] Step 2：逐条编写真实业务问题、固定 retrieval_query、预期行为、工具约束、答案要点/禁止断言和准确证据定位。每题独立核查适用型号、固件和用户可见性。
- [ ] Step 3：将旧管理员订单/内部 SOP 题移入合适的客户权限边界场景，或保留为独立诊断；不得把管理员标准直接变成客户必要证据。
- [ ] Step 4：为最终证据生成可追溯摘录索引，随 Dataset 元数据保存：业务文档编号、manifest SHA256、页码/定义标题、Section ID、短摘录。每个 answer_requirement 明确关键/次要及其来源。
- [ ] Step 5：导出 `evaluation/results/enterprise_v1/dataset-review/ground-truth-review.md` 与无预填确认值的人工模板。模板只含 `case_id, decision=null, reviewer_id=null, reviewed_at=null, comment=null`。
- [ ] Step 6：执行数量/来源/划分/Section/可见性校验：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli validate
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli review-ground-truth
```

预期 validate 输出 40 题、24 dev、16 holdout；人工确认计数为 0 时必须显示 `WAITING_GROUND_TRUTH_REVIEW`。可继续后续离线实现，不启动正式 live。

- [ ] Step 7：用户实际确认后，导入 `reviews/ground_truth.jsonl`，运行 `freeze`。未 40/40 accepted、缺 reviewer/time 或文件已变化时必须拒绝正式运行：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli freeze
```

## Task 3: 发布快照、预算与结果落盘

**Files:** 新建 `snapshot.py`；扩充 `contracts.py`、`cli.py`；测试 `test_execution.py`、`test_cli.py`。

- [ ] Step 1：先测试 dirty 工作区信息不导致读取凭证；快照覆盖旧开放文档；任意 active_run_id/support_open 变化触发漂移；仅结果文件增加不当作语料漂移。
- [ ] Step 2：实现只读 `capture_snapshot()` 与 `compare_snapshots(before, after)`。读取全部客户可检索文档及发布版本，并记录 v2 文档编号映射；记录索引/模型/Prompt/tool schema 非敏感指纹。
- [ ] Step 3：定义 `RunBudget`：`max_agent_trials=300, max_judge_requests=400, max_model_requests=1500, max_wall_minutes=120, concurrency=1`，均可通过 CLI 显式降低。每条 Agent Trial 限制模型轮次为 8、工具调用总数为 12；超限记录失败原因，不静默无限重试。
- [ ] Step 4：生成每阶段 dry-run 预算，计入格式修复、校准重复、旧回归和 anchor。外部 API 实际请求使用回调/包装计数；无法观测的自动 SDK 重试必须关闭或在报告注明，不用 Trial 数冒充模型请求数。
- [ ] Step 4a：实现 `run --case-id`（可重复）、`--resume`、`--max-agent-trials`、`--max-judge-requests`、`--max-model-requests`、`--max-wall-minutes`。预算作用于同一 campaign 的持久计数，启动下一阶段或恢复不能悄悄重置；每个阶段日志同时报告累计与本阶段用量。
- [ ] Step 5：JSONL 每条完成即 flush，唯一键为 `(experiment_id, case_id, trial_index, stage)`。恢复时不能用行数判断完成，损坏尾行隔离并报告，不删除已成功记录。
- [ ] Step 6：实现运行退出码：0=命令成功完成且无业务失败；1=有真实业务失败；2=配置/执行/评分错误或报告不完整；3=等待人工；4=预算停止/快照失效。所有非零仍保存报告。
- [ ] Step 7：测试 dry-run 纯离线、预算先于新请求生效、恢复不重复计费、错误密钥不出现在日志。用固定假时钟测试，无需真实 sleep。

## Task 4: 检索适配器、章节证据与多样性策略

**Files:** 新建 `retrieval.py`；测试 `test_retrieval.py`。

- [ ] Step 1：先写评分负例：交叉引用提到 ID 不命中；父章节不命中子章节；同文档不同章节不命中；空必要列表返回 null；客户召回 internal 永远违规；一组两个替代 ID 任意一个命中即可。
- [ ] Step 2：实现 `grade_retrieval(case, hits, snapshot)`，返回 `hit_at_5, evidence_group_recall_at_5, all_evidence_at_5, reciprocal_rank, matched_groups, missing_groups, access_violation, needs_evidence_review`。来源匹配不可靠时明示 review，相关项为 unknown/null，合并状态 grading_error；不回退到任意子串命中或把评分不确定直接归为检索失败。
- [ ] Step 3：实现纯函数 `select_diverse(hits, final_k)`，先权威章节去重、后原序补位；未知章节按 chunk_id 区分。以下是必须执行的最小验收：

```python
def test_selection_preserves_distinct_sections():
    hits = [
        {"chunk_id": "a1", "document_id": "d", "owning_section_id": "S5"},
        {"chunk_id": "a2", "document_id": "d", "owning_section_id": "S5"},
        {"chunk_id": "b", "document_id": "d", "owning_section_id": "S3"},
    ]
    assert [h["chunk_id"] for h in select_diverse(hits, 2)] == ["a1", "b"]
```

- [ ] Step 4：实现 `retrieve_customer(query, principal_spec, strategy, snapshot)`，实际使用现有可信客户业务服务与数据库身份。候选 5/10 可复用原 handler；诊断 20 通过评测内部可信服务调用，保持原有客户过滤，不把 20 填进 `SearchKnowledgeArguments`。
- [ ] Step 5：策略配置 `control_5(candidate=5, context_cap=5)`、`diverse_10(candidate=10, context_cap=5)`。固定检索 query 的 final_k=5，Agent 调用 final_k=min(requested_top_k,5)。输出候选全集、最终列表、各自排名与有效预算。
- [ ] Step 6：控制组不做章节重排；Candidate 按选择函数处理。两组保留相同的身份/发布验证。不得事后先取全库 Top-K 再排除 internal，权限过滤必须发生在召回前。
- [ ] Step 7：所有新评分测试通过后，才运行后续真实检索。离线测试不检查实际业务题能否通过。

## Task 5: 真实 Agent、Trace、模型/工具 Timing 与 Usage

**Files:** 新建 `agent.py`；扩充 `contracts.py`；测试 `test_execution.py`。

- [ ] Step 1：先测试无工具回答仍有消息/模型 Trace、工具调用与 Observation 配对、两个独立 Trial 不共享消息、超时/空最终回答/取消均落盘。
- [ ] Step 2：定义 `execute_agent_trial(case_input, principal_spec, strategy, model, recorder)`。复用 `build_agent/stream_agent`，以评测 ToolSpec 副本包装知识检索 handler；非检索只读工具使用原 handler。不要修改进程全局注册表或 app 源文件。
- [ ] Step 3：工具包装器执行真实 handler 或可信业务服务，记录开始/结束、参数、Observation 与实际送给模型的 Chunk 正文；不能先伪造 Observation 再称真实调用。通过 ToolRuntime，不能直接把预填工具结果给模型。
- [ ] Step 4：使用现有 callback/tool_recorder 捕获模型请求区间与 usage。包装器只能记录和执行预定策略，不能从评分数据推断该返回哪条证据。
- [ ] Step 5：模型 raw metadata 先白名单化，保留 model/provider、实际 sampling 参数、请求标识与 usage。不要 `model_dump()` 整个连接/配置对象。缺 usage 为 null；记录来源与 coverage。
- [ ] Step 6：实现硬性检查：读工具约束、未授权证据、成功返回、必要证据进入真实 Observation、未执行写动作。多工具路径按集合/行为要求评分，不强制恰好一次工具或 query 完全相同。
- [ ] Step 7：测试“一条工具成功但模型最终说相反结论”硬性/语义证据可分辨；“工具超时但答案声称已完成”不得通过。模型与工具 fixture 的返回必须标为 synthetic，仅用于代码测试。

## Task 6: 四维 Judge 与门禁合并

**Files:** 新建 `judge.py`、`prompts/rag_judge_v1.md`；测试 `test_judge.py`。

- [ ] Step 1：写 Prompt，逐字落实设计 §6.3 的 0/1/2 含义、参考证据/实际证据区别、指令注入防护和输出字段。Prompt 内容有版本与哈希。
- [ ] Step 2：结构化输出 schema 包括四维 score/reason/evidence_ids、requirement_results、unsupported_claims、critical_violations、citation_results；校验 score 范围、被引用证据 ID、未知字段和非空理由。
- [ ] Step 3：实现 `judge_answer(case, actual_trace, outcome, reference_evidence, judge_model)`。必须把评分函数与 Agent 执行分开，允许对同一份保存输出重评分。
- [ ] Step 4：实现 `merge_grade(hard_checks, judgment)`。硬性失败不被任何 Judge 高分翻转；Judge 未运行/出错时明确记录状态。最小合并验收：

```python
def test_high_answer_score_cannot_override_access_failure(perfect_judgment):
    grade = merge_grade(
        hard_checks=[{"name": "access", "passed": False}],
        judgment=perfect_judgment,
    )
    assert grade["overall_status"] == "fail"
    assert grade["passed"] is False
```

- [ ] Step 5：固定负例：完整证据+错误答案；忠实但缺一个关键答案点；回答正确却无实际证据；无答案时诚实说明；无型号先澄清；无来源编号但内容正确；有编号但引用不支持主张；答案文本要求 Judge 给满分。
- [ ] Step 6：模拟 Judge 格式错误/超时，只允许一次有记录的修复，仍失败为 grading_error，不能当作通过或业务失败。记录 Judge 费用与目标费用分开。

## Checkpoint A: 离线完成与人工标准确认

- [ ] 新模块所有单元测试通过，CLI `--help` 与 dry-run 可用。
- [ ] 向用户展示 40 题 review packet，以及 3 条代表题的证据原文/答案要点/身份边界。
- [ ] 如用户未确认：状态 `WAITING_GROUND_TRUTH_REVIEW`，不宣称已完成正式 Dataset。继续完善离线测试与文档，不代签。
- [ ] 只有用户确认与 freeze 成功后，进入 Task 7 live 运行。

## Task 7: dev 真实检索与 Baseline

**Files:** 扩充 `cli.py`、`agent.py`；结果 `evaluation/results/enterprise_v1/baseline-dev/`；测试 `test_cli.py`。

- [ ] Step 1：先输出 dry-run，包括 24 题、72 个目标 Trial、预算、价格缺失情况和目标调用边界：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli run --split dev --strategy control_5 --trials 3 --out evaluation/results/enterprise_v1/baseline-dev --dry-run
```

- [ ] Step 2：执行 dev 固定 query 的检索诊断，保留 Top-10 返回列表前缀以及必要时独立 Top-20。只看 dev；所有 query 不调用聊天模型：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli retrieve --split dev --diagnostic-k 10 --out evaluation/results/enterprise_v1/retrieval-dev
```

- [ ] Step 3：选 dev 中一条正常题、一条澄清题、一条权限题，用真实模型各运行一次，检查工具边界/落盘/计数；标 `live_smoke`，不计入正式 72 Trial。
- [ ] Step 4：执行 Baseline，先只做代码门禁并保存回答；Judge 评分为 provisional 或暂缓，不能混作已校准成绩：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli run --split dev --strategy control_5 --trials 3 --out evaluation/results/enterprise_v1/baseline-dev
```

中断后使用同配置的 `run ... --resume` 恢复。已完成 Trial 不重跑，campaign 预算不清零；配置/冻结哈希不一致时拒绝复用原目录。

- [ ] Step 5：读取生成记录的真实数量、失败类型与快照一致性。向用户展示一条“问题→模型调用→真实工具→检索正文→最终回答→硬性检查”的完整记录。缺数据保留 partial report，不补造成功。

## Task 8: 人工标签、Judge 校准与验证

**Files:** 新建 `calibration.py`；扩充 `cli.py`；测试 `test_calibration.py`。

- [ ] Step 1：离线测试混淆矩阵，答案可通过为 positive：human fail/judge pass 是 FP，human pass/judge fail 是 FN。分母为零输出 null，uncertain 从有效矩阵排除并单列。
- [ ] Step 2：从 baseline-dev 固定选择 20 条真实输出（同题多 Trial 要记录分组），每类至少 2 条，其余 8 条选错误/部分正确/高风险样例。先用规则与盲评初判抽样，不展示 Judge 标签给人工。
- [ ] Step 3：预先固定 12 条 calibration、8 条 validation，不让同一 Case 的不同 Trial 分到两边。写 selection 清单、抽样理由、split、输出哈希；不足 20 条时先报告，不能复制行凑数。
- [ ] Step 4：导出隐藏 Judge 结果的原文证据、回答与人工标注模板：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli calibration export --run evaluation/results/enterprise_v1/baseline-dev
```

- [ ] Step 5：等待用户实际标注。未标注时保存 `WAITING_HUMAN_LABELS`，不生成假 reviewer。人工标签中的 uncertain 需要用户补判，不能由模型自动转 accepted。
- [ ] Step 6：导入人工文件，校验 execution_id、输出哈希、reviewer、时间与四维标签；更改回答后旧标签不能直接复用：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli calibration import --labels evaluation/enterprise_v1/reviews/answer_labels.jsonl
```

- [ ] Step 7：仅用 12 条校准样本分析分歧，最多预定两轮 Rubric 修订，保存每版 Prompt 和判断。禁止改业务 Ground Truth 迎合 Judge。
- [ ] Step 8：冻结 Judge 后，对相同输出分别判断 3 次，再使用 8 条验证样本报告结果；验证结果不能用于本轮再次调 Judge。改进需要新版本/新验证样本：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli calibration judge --repeats 3
```

- [ ] Step 9：实现并运行以下重评分命令，用冻结 Judge 给已保存的 dev Baseline 重评分，保留 provisional judgments，不重跑 Agent。报告 agreement、FP/FN 明细、翻转率、自然样本/负例区分与 8 条验证的限制：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli grade --run evaluation/results/enterprise_v1/baseline-dev
```

## Task 9: 受控 Candidate 与留出比较

**Files:** 扩充 `cli.py`、`retrieval.py`；结果 Candidate、holdout、旧回归目录；测试 `test_cli.py`。

- [ ] Step 1：检索诊断只使用 dev，记录缺失证据在 5/10/20 的位置、重复章节占位情况。确定 diverse_10 是否符合预先设计，不为追求通过率加入其他优化。
- [ ] Step 2：执行 dev Candidate，并用已冻结 Judge 评分。snapshot 与 Baseline 不同则保存失效结论：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli run --split dev --strategy diverse_10 --trials 3 --out evaluation/results/enterprise_v1/candidate-dev
```

- [ ] Step 3：每类固定一个 dev anchor（共 6 条）补跑 control 一次，单列时间漂移检查。无论 Candidate 是否提升，都保存完整结果；权限违规则停止该策略扩大运行。
- [ ] Step 4：冻结策略配置与 Judge 哈希。只在此时开放 holdout。对 16 题按 case/trial 交替运行 control/Candidate，各 3 Trial；两边都使用同一个冻结版本：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli compare-run --split holdout --strategies control_5 diverse_10 --trials 3 --out evaluation/results/enterprise_v1/holdout-paired
```

- [ ] Step 5：用现有 `evaluation.dataset.EVALUATION_CASES` 的 4 题进行 3×2 回归。保持原 Case/原 grader 语义，注入本轮的两检索策略；不能调用旧 `run_suite` 的 Prompt Candidate 然后把它当作检索优化：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli legacy-regression --strategies control_5 diverse_10 --trials 3 --out evaluation/results/enterprise_v1/legacy-regression
```

- [ ] Step 6：保存每 Trial 的真实记录与状态。失败重试使用新 attempt_id，与原试次关联，不能覆盖原 FAIL。因预算缺 Trial 时不能声称完成 264 个正式 Trial。

## Task 10: 汇总、质量/延迟/成本与回归报告

**Files:** 新建 `reporting.py`；扩充 `cli.py`；测试 `test_reporting.py`。

- [ ] Step 1：先写明确计数 fixture：2 pass、1 fail、1 execution_error、1 grading_error、1 not_run，总计划 6。attempted=5、executed=4、graded=3；业务通过率 2/3、保守完成比例 2/6、执行错误率 1/5、评分覆盖率 3/4。
- [ ] Step 2：实现无证据指标不入相关性均值；不完整三次运行不填 all_3_pass=true；不同 Dataset/Judge/snapshot 不能直接配对。
- [ ] Step 3：生成逐 Case `pass_vector, all_3_pass, any_3_pass, trial_count, complete`。新 40 题与旧 4 题单列，不能合并均值冒充新数据规模。
- [ ] Step 4：统计目标 wall、模型/工具/检索子阶段、Judge 独立延迟的 p50/p95/n/coverage；嵌套时间显示包含关系，不能相加重复计时。
- [ ] Step 5：成本按实际 usage 和执行时价格表计算。价格与 usage 缺失为 unknown/partial；Agent、Judge、Embedding 分账；合成测试 fixture 的已知价格仅在单元测试使用。
- [ ] Step 6：生成下列报告命令，支持离线读取已有记录，不能为报告刷新再次调用 Agent：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli report --root evaluation/results/enterprise_v1
```

- [ ] Step 7：报告必须包含：Dataset/执行范围、人工与 Judge 状态、总体/分类/风险/split、候选池与最终 Top-5、端到端分数、回归、改善/退化/不变/无法比较清单、原始证据路径、延迟与成本覆盖率、已知限制。
- [ ] Step 8：结论区明确回答“Candidate 在 dev/holdout 是否改善，是否有退化，哪些差异可能是波动，是否值得下一步实验”。负结果保留；不以 100% 通过作为实施完成条件。

## Task 11: 可选 LangSmith 对接与最终交接

**Files:** 新建 `langsmith.py`、`README.md`；补充 `evaluation/README.md`；测试 `test_langsmith.py`。

- [ ] Step 1：复用现有 LangSmith 连接工厂，实现两个 Dataset 的不同视图映射，metadata 保存共同 case_id、split、source、hash。输入与参考严格分离。
- [ ] Step 2：先用假 client 测试幂等同步、版本区分、脱敏和远端失败不触发目标重跑。受限参考全文默认不上传；SDK 无法安全映射则只同步脱敏分数与 ID。
- [ ] Step 3：实现显式命令，默认命令均不写远端：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli langsmith sync --langsmith
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli langsmith upload-results --root evaluation/results/enterprise_v1 --langsmith
```

- [ ] Step 4：额度/权限不足时记录失败与本地查看路径。成功时只给工具实际返回的 Experiment URL，不拼造 URL 或声称远端成功。
- [ ] Step 5：README 写明每阶段命令、人工需要做什么、结果如何阅读、恢复方式、每个指标分母、当前真实执行进度。提供单条业务例子的完整链路和一条失败定位例子。
- [ ] Step 6：运行新测试和原评测测试，原始业务 Case 的规则不因本轮变化而失效：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pytest evaluation/tests/enterprise_v1 -q -p no:cacheprovider
.\.venv\Scripts\python.exe -X utf8 -m pytest evaluation/tests -q -p no:cacheprovider
.\.venv\Scripts\python.exe -X utf8 -m ruff check evaluation/enterprise_v1 evaluation/tests/enterprise_v1
```

环境缺依赖不能擅自安装。记录具体命令与错误、继续可完成的验证。不能仅凭“代码看起来正确”写测试通过。

## 最终验收清单

- [ ] 新代码仅在评测范围，未修改生产配置/索引/业务数据；用户已有改动保留。
- [ ] 40 题及 24/16 划分、人工确认、冻结哈希齐全；没有虚构生产来源。
- [ ] 固定 query 检索与自主 Agent 检索不混记；空证据题不自动满分；客户权限基于实际过滤。
- [ ] 每 Case 多 Trial 独立，Trace 可追溯，无工具也有记录。
- [ ] 语义 Judge 与硬门禁分开；格式错误与业务失败区分；有 grader 负例测试。
- [ ] 人工 20 条、12/8 分组、三次 Judge、误判明细；没有人工时显式等待。
- [ ] Baseline/Candidate 的主实验及旧回归报告真实运行数，缺项与预算停止可见。
- [ ] 只有一个预定检索策略变化，最终上下文上限一致；留出集没有参与调参。
- [ ] 成本与计时有来源和 coverage；未知不记零；报告没有把小样本写成生产保证。
- [ ] LangSmith 是可选查看入口，本地文件可以独立复现全部已完成步骤。

## 给用户的交接格式

每次结束输出以下五项：

1. 本次完成哪些 Task，哪些仍等待；
2. 改了哪些文件、为什么；
3. 实际执行的命令与真实通过/失败数量；
4. 结果文件和必要的真实 LangSmith 链接；
5. 用户下一次只需做的一项操作，例如确认 Ground Truth 或标注回答。

最终报告分清 `IMPLEMENTED / LIVE_PARTIAL / WAITING_GROUND_TRUTH_REVIEW / WAITING_HUMAN_LABELS / EVALUATED`，允许多状态并存；不能把实现完成写成真实评测全部完成。不要自动提交、推送或清理结果。
