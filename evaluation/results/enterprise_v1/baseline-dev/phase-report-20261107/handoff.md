# 本阶段交接：Baseline真实运行与20条人工盲审

## 完成与等待

Task 2：40题已经用户整包确认并冻结。Task 7：完成dev固定Query24条、额外冒烟3条、正式Baseline72次尝试及前后快照检查。Task 8：20条真实回答已固定抽样和导出，导入空白工作文件确认labeled=0 / pending=20；等待实际人工标签。
Task 9编排（Candidate/六anchor/冻结/holdout交替两策略/原回归）和Task 10分组报告完成离线接线，尚无相应真实结果。Task 11可选远端未执行。

## 改动与原因

- agent.py、snapshot.py：修正评测侧默认Chat分组，保留项目独立Rerank默认项；复用生产模型构造与真实客户工具，不改生产配置。
- cli.py：受控阶段门禁、固定anchor、逐Case/Trial交替配对、旧Case原grader与保存输出评分；CLI测试使用临时review/freeze以保护真实人工文件。
- reporting.py：scope/strategy/split/category/stage分组时长/Token/费用，真实冻结状态。
- tests与README：边界验证和实际进度；reviews保留用户确认原话，回答工作文件全空，未代签任何回答标签。

## 实际验证

完整evaluation/tests共203通过、0失败，其中enterprise_v1 146；Ruff通过。JUnit及代码哈希见 confirmed-preflight-20261107/verification-final.json。旧LangSmith弃用警告保留；早先单独异步子集有事件循环清理警告。
validate=VALID_FROZEN；Baseline dry-run72、holdout配对dry-run96、旧回归dry-run24；格式修复上限也计入预算。没有实际执行Candidate/holdout/回归。
本轮真实运行退出状态2，原因是真实执行错误和未评分项；人工模板导入状态3=WAITING_HUMAN_LABELS，均不是全量通过。

## 真实数量

|范围|计划/尝试|执行完成|明确PASS|已知FAIL|执行错误|证据无法评分|语义待评|未运行|
|---|---|---|---|---|---|---|---|---|
|dev Baseline|72/72|70|0|14|2|33|23|0|
|主实验其余|168/0|0|0|0|0|0|0|168|
|原四题回归|24/0|0|0|0|0|0|0|24|
|额外冒烟|3/3|3|0|0|0|2|1|0|

固定Query24条单列：PASS 1、grading_error 16、not_applicable 7，权限违规0。全部真实阶段前后发布快照一致。
2条连接错误：CYEV1-VERSION-001 Trial3、CYEV1-VERSION-005 Trial2，均为OpenAIConnectionError，无最终回答；未重试、未删除。
当前formal的14条已评分全是门禁失败，另56条未知/待评；0/14不能解释为全部70条自然回答的正确率。正式264中72已尝试、192未运行。

累计Agent Trial尝试75（正式72+冒烟3），聊天模型请求尝试153，151次有provider usage，已知输入371,133 / 输出98,106 Token；另2次缺usage。Embedding服务进入预留91次，不代表已知HTTP计费次数，Token/内部重试未知。没有价格表，Agent/Embedding总费用未知；Judge与LangSmith未调用。
Campaign已正常关闭，人工标注等待不消耗活动时长预算。

## 用真实CYEV1-SINGLE-001 Trial1解释结论

1. **验证什么？** 这是一条多楼层联网、300dpi、80毫米标签的选型任务；验证实际客户工具和返回证据是否支持按冻结标准作答。
2. **关键函数在哪里？** agent.execute_agent_trial → build_agent/stream_agent → ToolRuntime；grade_hard_checks检查实际Observation中的证据；grade_retrieval检查章节归属和正文。原始与评分分别写trials.jsonl / code-grades.jsonl。
3. **输入来自哪里？** 固定Case客户问题与数据库客户user-alice-001。目标执行器只接收问题字符串和可信身份/策略/模型；必要章节、标准答案、固定Query与规则都不进入Agent输入。
4. **实际执行了什么？** 真实list_devices、query_device、search_knowledge；4次模型请求、wall约33.26秒。Agent自主Query是“Nx100 与 Nx200 参数对比 打印分辨率 网络连接”。五条实际章节分别为CY-PRD-001-S2、S2、S7、CY-MAN-200-S5、CY-SUP-001-S2。完整Observation与回答见case-walkthrough.json。
5. **Grader读取什么证据？** 用户已确认的必要证据组为CY-PRD-001-S3；评分器只看实际工具返回，五条里无S3。工具成功、配对、只读、access通过；required_evidence=false。
6. **为何FAIL？** 必需证据未进入真实Observation，硬性失败不能由答案碰巧正确或LLM高分翻转。尚未执行语义Judge，不对回答内容另造人工结论。
7. **先排查哪个环节？** 同Case固定Query的首条确实是S3，但原自动正文核验仍为grading_error。自主Query侧连S3章节都未返回。由此优先检查Query是否丢失业务约束，是排查推断，尚不是已验证的优化结论；不改答案、不扩允许证据、不重建知识库。

## 产物

- baseline-dev/trials.jsonl、code-grades.jsonl、starts.jsonl、snapshot.json与snapshot-after-*：真实事实源。
- 本目录phase-summary.json、case-walkthrough.json、report/summary.json与report/report.md：本阶段计数、例子、分组质量/资源与配对不可比项。
- baseline-dev/human-review/calibration_selection.json：固定20条/20Case、12/8、输出哈希与抽样理由。
- baseline-dev/human-review/human_review_packet.md：完整问题、标准、实际工具内容与回答，无Judge结果。
- baseline-dev/human-review/START_HERE.md：具体标注步骤、四维口径与20条索引。
- enterprise_v1/reviews/answer_labels.jsonl：空白工作文件，人工决定/分数/姓名/时间均null。

## 你下一步只做一件事

阅读START_HERE.md，依据human_review_packet.md，实际填写answer_labels.jsonl里的20条标签；完成后告诉我“标签已填写”。不确定可填uncertain并写理由，不需要密钥或调整默认模型。你的Ground Truth整包确认不能代替这20条回答标签。

收到实际标签前，不调用Judge进行校准、不宣称Judge已校准、不启动Candidate或开放holdout。
