# 本阶段交接：确认归档、真实检索与三条冒烟

- Task 2：用户整包确认40题；按用户授权记录“本对话用户”与确认接收时间，已冻结原始数据哈希；没有改题、证据或答案。
- Task 7：完成dev固定Query检索24条、额外真实Agent冒烟3条；正式Baseline尚未执行。
- Task 9：已接通Candidate/固定六anchor/策略冻结/holdout交替配对/旧四题原grader，只有离线合成fixture验证，真实结果尚无。
- Task 10：按scope/strategy/split/category/stage分组时长、Token与成本；Task 8仍等真实Baseline与20条人工回答标签。

## 文件与原因

contracts的业务口径未改。agent.py与snapshot.py修正评测侧Chat/Rerank默认分组，复用生产模型构造，没有改默认配置；cli.py增加受控阶段、快照/人工冻结门禁与保存输出评分；reporting.py区分正式与额外资源组并显示真实冻结状态。
相应测试验证恢复不重跑、权限违规停止、冻结后证据变化拒绝、旧grader语义保留及分组不混计。CLI测试改用临时review/freeze默认路径，避免用户实际确认后测试误读或写入正式review。
README说明更新；未提交、推送、建worktree、删除历史结果、写数据库或修改环境/生产配置。

## 实际执行结果

完整evaluation/tests：203条通过、0失败（enterprise子集146条包含其中）；Ruff通过。旧LangSmith弃用警告保留；离线子集曾有pytest_asyncio清理警告。
24条真实固定Query：PASS 1、grading_error 16、not_applicable 7、FAIL 0，权限违规0；16条缺正文/章节归属确认，不能计入PASS或业务FAIL。
真实冒烟3条：执行完成3、执行错误0、硬失败0、证据grading_error 2、语义尚未评分1，业务PASS 0、业务FAIL 0（未知不表示成功）。
共8次聊天模型请求，输入18,980 Token、输出5,785 Token，8/8请求有provider usage。27次Embedding服务进入预留，内部HTTP重试与Embedding usage未知。没有真实Judge/LangSmith调用；价格缺失，费用null。
正式240+24=264条全部not_run，既未校准Judge，也未验证优化有效。
最初预检错误已保留：2个默认项实际上分别为Chat和Rerank；评测查询条件修正后通过，不需要用户配置。

## 用真实 CYEV1-SINGLE-001 读一遍

1. **验证什么？** NX200选型问题能否走真实客户身份、只读工具、实际资料与最终回答，并区分执行成功和任务成功。
2. **关键函数？** agent.execute_agent_trial → app.chat.agent.build_agent/stream_agent → ToolRuntime；agent.grade_hard_checks → retrieval.grade_retrieval。cli.run_stage将原始trials与code-grades分别追加保存。
3. **输入哪里来？** dataset/cases.jsonl的客户问题与可信客户user-alice-001查找键。执行器只收问题字符串；标准、retrieval_query、Section ID与评分规则不进入Agent目标输入。冻结标准仅在评分侧使用。
4. **实际执行什么？** 该次真实调用list_devices、query_device、search_knowledge，共4次模型请求，wall约51.25秒，最终推荐NX200并给出理由与补充问题。工具与Observation内容及回答全文见case-walkthrough.json；不是预填工具返回。
5. **Grader读什么？** 实际tool_calls、已交给模型的tool_observations、只读执行记录、发布快照与冻结证据。required_tool:search_knowledge、调用配对、只读、access均为true；required_evidence为null。
6. **为什么无法评分？** 候选中有CY-PRD-001-S3章节，真实片段却没有完整匹配冻结的权威短摘录，触发body_requires_review。代码保留grading_error；没有用同文档或隐藏候选补齐证据，也没有调用Judge替它打PASS。回答是否存在无依据断言也尚未作人工/语义结论。
7. **先排查哪里？** 先对照evidence-review.md中的冻结摘录与真实Top-5，定位分块正文/章节元数据是否足以支持指定证据。若人工修正，另存依据与审核记录并保留自动原判；不要先改正确答案或放宽文档命中。

## 产物与下一步

- ground-truth-confirmation-20261107.json / ground_truth.jsonl / dataset/freeze.json：真实确认归档与冻结。
- retrieval-dev/retrieval.jsonl：24条真实候选、Top-5、权限与自动证据判定。
- live-smoke/trials.jsonl、code-grades.jsonl：3条真实Trace与独立代码评分。
- 本目录report/summary.json、report/report.md：只读汇总，performance_groups分离额外与正式资源。
- evidence-review.md / evidence-review-queue.json：16条待核查证据，人工字段全空，不是20条人工回答标注包。
- case-walkthrough.json、phase-summary.json、verification.json、tests-final.xml：本例、数量、验证证据。

下一阶段按计划运行dev Baseline，先保存自然回答与代码评分；其后准备20条盲审（12校准/8验证）。你现在无需提供密钥或调整模型配置；人工回答标签仍需你在真实包导出后实际填写。证据待核查项将继续单列，不能因此宣称评测通过。
