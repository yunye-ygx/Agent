# Task 3–6 离线实现交付

状态：IMPLEMENTED_OFFLINE_TESTED + WAITING_GROUND_TRUTH_REVIEW。
Task 1 与 Task 3–6 的离线实现、测试已完成；Task 2 人工确认/冻结仍等待。
这不是正式真实运行完成，也不是 Judge 校准完成或检索优化有效的结论。

## 文件与原因

- `evaluation/enterprise_v1/snapshot.py`：只读发布/模型/Embedding/Prompt/工具schema/环境/Git指纹；覆盖旧开放资料；持久预算和活动时长、按唯一键恢复、损坏尾行保留/隔离、退出码与脱敏。
- `evaluation/enterprise_v1/retrieval.py`：真实客户身份加载和现有开放资料检索服务接线；control_5/diverse_10、最多五条上下文、独立10/20候选诊断、精确章节/正文/权限评分。
- `evaluation/enterprise_v1/agent.py`：复用真实 build_agent/stream_agent/ToolRuntime；只读ToolSpec副本、独立消息/线程/缓存、模型和工具区间、实际可见Observation、provider usage及硬性检查。合成替身只用于单元测试。
- `evaluation/enterprise_v1/judge.py`、`prompts/rag_judge_v1.md`：结构化四维、逐要求/引用校验、参考与实际证据隔离、一次版本化格式修复、硬失败优先的合并。
- `evaluation/enterprise_v1/contracts.py`：补充严格Trial/Trace/Outcome/Usage契约，无工具Trace也不能为空。
- `evaluation/enterprise_v1/cli.py`：预算参数、--case-id、--resume、持久dev阶段、启动标记、恢复不重计费、派生评分与原始记录分开、非零状态报告。
- `evaluation/tests/enterprise_v1/test_execution.py`、`test_retrieval.py`、`test_judge.py`：快照/预算/恢复、检索负例、真实编排+合成模型/工具、Judge契约测试；扩展test_cli.py。
- 两层评测README：更新可运行入口、当前状态、人工操作和已知观测缺口。

新实现仅在计划允许的评测目录。cases.jsonl、meta.json与上一批SHA256完全一致；没有代填人工标签或生成freeze。
未修改生产Prompt、工具注册、权限、索引、数据库、环境、CI；未提交/推送/创建worktree；原有dirty文件和历史结果保留。

## 实际验证结果

完整命令、stdout/stderr及退出码在 verification.json；最终CLI说明补验在 cli-verification.json。

- enterprise_v1：93 passed，0 failed。
- 全部 evaluation/tests（包含上述93项）：150 passed，0 failed，1条原有LangSmith SDK ast.Str弃用警告。
- 最终CLI补验：9 passed；--help成功；Ruff --no-cache通过。
- validate：40题，24 dev / 16 holdout，六类8/8/8/6/6/4；0 accepted，40 pending。
- dry-run：dev control_5计划72个Trial，默认300/400/1500/120分钟预算、串行、每Trial最多8模型轮/12工具调用；真实请求0。
- run --resume 与 freeze：实际退出3，WAITING_GROUND_TRUTH_REVIEW；阻塞报告在 blocked-live/，没有真实执行。
- 只读工具集、ToolRuntime分派、Call ID/Observation配对通过合成单元测试验证；没有用这些测试结果冒充真实工具/模型成绩。
- 模型 usage测试读取明确标为合成的provider metadata；缺usage测试返回null；错误消息不保存上游异常文本或配置对象。
- 预算测试使用假时钟；跨阶段/重启不清零；正常关闭后的人工等待不计入活动时长；异常未关闭会话保守计时。
- 日志恢复保留原始损坏尾行及隔离副本；预算账本损坏时停止新调用，不能假装未知消费为0。

正式真实Trial：planned264、attempted0、executed0、graded0、pass0、fail0、execution_error0、grading_error0、not_run264；业务通过率null。
本批真实模型/Judge/Embedding/DB/ES/检索/冒烟/诊断/重试均0。Token和费用未测量，null；未加载价格表。
LangSmith未同步/上传，评测调用上下文关闭默认远端tracing，未修改环境变量。

## 一条实际Case的可运行评分例子

下面是对当前真实草案CYEV1-MULTI-001的**合成检索单元测试**，不是实际检索成绩。
实际stdout已保存为synthetic-grader-example.json，来源为test_readable_business_case_grader_walkthrough。

1. 要验证什么：至少命中一个证据不等于找齐任务要求的全部证据。
2. 关键函数：retrieval.py::grade_retrieval；测试位于test_retrieval.py::test_readable_business_case_grader_walkthrough。
3. 输入：从真实cases.jsonl读取NX200 E17/打印头保修Case，从meta.json读取最终文档摘录。排名列表由测试明确构造，只有E17手册的一条证据；身份/数据库ID也是合成fixture。
4. 实际执行：本地Python评分器读取这个列表；没有执行Agent、Embedding、ES或真实工具请求。另有单元测试使用真实build_agent/stream_agent/ToolRuntime执行合成handler，二者不混成同一次真实业务运行。
5. Grader证据：规范章节CY-MAN-200-S7-2归属与正文匹配；另一个必要组CY-WAR-001-S6没有出现在列表。必要组为AND，不是“同一个文档中提到ID就算”。
6. 实际输出：hit_at_5=1，evidence_group_recall_at_5=0.5，all_evidence_at_5=0，matched_groups=[0]，missing_groups=[1]，overall_status=fail。它证明代码正确识别了此fixture的缺口，不能证明真实检索会失败。
7. 应先排查什么：遇到同样的真实输出时先看工具实际返回内容为何缺保修正文，再查检索和上下文选择；不能先改正确答案。若正文/归属无法可靠判定，记录needs_evidence_review和grading_error，先核查评分依据，不归咎为模型错误。

## 已实现的行为边界

无工具回答仍有消息/模型Trace；超时、空最终回答、取消和预算停止落盘。
正常题要求必要证据进入真实工具Observation；额外候选只作诊断，不冒充Agent已见正文。
一条工具返回成功但最终回答矛盾时，执行器保留矛盾并让语义Judge判断，不直接通过。
隐藏参考可以判正确性/完整性，faithfulness引用只能来自实际工具或用户已给信息。
引用来源存在性有代码检查，支持主张与否交给Judge；没有打印Section ID不自动失败。
硬失败不能靠Judge高分抵消。结构错误/超时最多一次修复，失败为grading_error和passed=null。
no_answer允许相似召回；没有必要证据组时相关性指标null，不自动满分。
客户候选出现未授权资料时，在交给Agent前阻止工具正文并保存诊断，阶段退出4停止扩大运行。

## 当前未完成与观测限制

- Ground Truth 0/40确认，未冻结；不因用户说“继续”而代填accepted、reviewer或人工时间。
- 尚未捕获真实DB/ES发布快照，也未验证真实客户账号/模型额度；这些是未执行，不是假定缺配置或服务失败。
- 真实适配器已离线接线，仍需Task 7人工门禁后的三条live_smoke和固定Query阶段命令接线，再分批运行正式Baseline。
- Task 8的20条自然回答及12/8人工标签尚不存在；Judge为provisional，不能声称校准完成。
- Candidate/holdout门禁继续关闭，Task 9需Judge/策略冻结；Task 10聚合/比较/成本报告与Task 11显式远端同步仍待实施。
- 现有客户服务不暴露Embedding Token、ES原始池、Embedding/ES独立时长和内部HTTP重试数，均null/unknown；服务进入预留数不冒充底层实际请求数。
- Budget预留是保守调用责任记录，不是服务商账单。真实usage/价格缺失时成本unknown。
- TrialJournal/Campaign按计划串行、单写入者使用，不宣称具备多进程分布式账本能力。

## 产物与用户下一步

本目录：verification.json、cli-verification.json、phase-summary.json、synthetic-grader-example.json、dry-run/dry-run.json、blocked-live/command-status-*.json。
确认包仍在 ../dataset-review/ground-truth-review.md，空白模板ground_truth.template.jsonl保持不变。

用户下一步只需核对40题标准并实际填写人工模板（accepted/needs_revision、reviewer_id、带时区reviewed_at、comment）。
代码实施已继续，真实运行与Dataset冻结继续由这个人工检查点约束。
