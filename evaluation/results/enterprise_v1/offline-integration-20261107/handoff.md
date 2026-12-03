# 2026-11-07 离线贯通交接

本批状态：IMPLEMENTED_OFFLINE_INTEGRATION + WAITING_GROUND_TRUTH_REVIEW + WAITING_BASELINE_OUTPUTS。
本报告区分代码接线、真实运行、人工标签和优化效果；没有将pytest合成fixture当成正式成绩。

## 完成范围与文件

- Task 7离线入口：cli.py增加固定Query retrieve、三条固定dev live_smoke、单独stage/预算/恢复和快照检查；正式Baseline需先有相同条件下的冒烟协议完成记录。冒烟不是业务成功保证，不计入264。
- Task 8离线接口：新增calibration.py；真实输出不足20个不同Case时拒绝导出；六类至少各2条，固定12 calibration/8 validation，同一Case不跨组。盲审包含标准、权威参考、实际工具证据和回答，隐藏Judge分数。严格校验输出hash/标签/时区/身份，不代填人工标签。
- Judge重评分：cli.py读取保存的Trace，使用独立调用/预算/启动标记；不重跑Agent；最多初版+两次Rubric修订，保存各版Prompt。冻结前关闭验证组，验证开启后禁止新Rubric复用同一验证样本。混淆矩阵以pass为positive，uncertain单列，三次翻转率只使用完整重复组。
- Task 10核心报告：新增reporting.py，分别计划240新题Trial和24旧回归Trial；区分pass/fail/execution_error/grading_error/not_run及四种分母。缺Trial三次向量保留null；固定Query和实际Observation检索分开；缺Token/缓存/价格不记0。比对需Dataset/Judge/snapshot一致，改善/退化/无法比较均保留。
- Task 11安全映射：新增langsmith.py，复用已有连接工厂；Agent/检索双视图隔离inputs与references，版本hash与Case生成稳定ID，当前仅dev。内部正文不上传，结果只分数/ID；显式--langsmith且人工门禁通过才创建客户端。远端写入须实际读取确认，失败不重跑目标，不拼造Experiment URL。
- agent.py/retrieval.py：补存基于Agent实际Observation的检索指标，不使用额外候选补证。
- snapshot.py：下调预算持久化，后续恢复不会升回较高默认值；计数不重置。
- tests：新增test_calibration.py、test_reporting.py、test_langsmith.py，扩展CLI/执行测试；enterprise_v1/__init__.py区分新旧同名测试模块。
- 两层README更新命令、状态、人工步骤与指标分母。没有改生产、数据库、索引、环境、CI；没有提交、推送、worktree或删除历史结果。

## 实际验证

新模块134项通过；全部evaluation/tests为191 passed、0 failed。完整通过结果有1条已有LangSmith SDK ast.Str弃用警告。
单独的新模块运行曾有pytest-asyncio事件循环清理警告，未影响通过；没有以修改生产环境来隐藏警告。

最初全量收集失败：新旧test_reporting.py没有包命名空间，pytest发生import file mismatch。
通过新增测试包标记修复；原失败保留verification.json，修复后完整结果在full-suite-final.json，汇总在verification-final.json。
Ruff最终检查All checks passed。

真实执行的CLI验证：
- validate成功：40题、24/16、0 accepted。
- --help成功，列出run/retrieve/report/calibration/grade/langsmith。
- run --stage live_smoke --dry-run成功：固定3条各1次，formal_stage=false，真实请求0。
- report命令成功：只读现有产物；新40题计划240全部not_run，原4题计划24全部not_run；通过率null。
- calibration export返回3/WAITING_BASELINE_OUTPUTS，没有导出虚假的20条回答或人工模板。
- retrieve、live_smoke、grade、freeze返回3/WAITING_GROUND_TRUTH_REVIEW，没有加载实际模型或查询服务。
- langsmith sync未显式选择时返回2/LANGSMITH_EXPLICIT_OPT_IN_REQUIRED，未创建远端客户端。

正式真实Trial：planned264、attempted0、executed0、graded0、pass0、fail0、execution_error0、grading_error0、not_run264。
实际Agent/Embedding/Judge/DB/ES/检索/冒烟/重试/远端请求均0。Token/费用未测量，null；未加载价格表。
Ground Truth仍0/40，未冻结；回答标签0；Judge未校准；Candidate效果not_evaluated。
Dataset cases.jsonl/meta.json与第一批哈希完全一致，旧确认包未改动。

## 用当前Case读取一次真实报告

Case：CYEV1-MULTI-001，NX200 E17与打印头保修。下面是对现有文件的真实汇总，不是一次Agent运行。

1. 验证目的：没有执行证据时，报告能否诚实表示“未运行”，不编造通过或失败。
2. 关键代码：reporting.py::build_report → aggregate_statuses / case_stability；CLI report只读磁盘，不调用目标。
3. 输入：当前cases.jsonl中的Case与现有enterprise_v1结果目录。目录里只有前期离线测试/诊断记录，没有该Case的真实trials.jsonl。
4. 实际执行：扫描带experiment.json的运行目录，排除合成与非正式stage，按Case/策略/Trial补齐计划槽位；没有Agent、工具、Embedding或ES调用。
5. 证据：不存在可供业务Grader读取的真实Observation或最终回答；报告只使用“缺少该Trial记录”的文件事实。固定Query和自主检索的n均为0。
6. 当前输出：control_5通过向量[null,null,null]，trial_count=0、graded_count=0、complete=false、all_3_pass=null、any_3_pass=null。不能判PASS/FAIL；业务状态not_run。真实条目在case-walkthrough.json，完整报告在final-report/summary.json。
7. 优先排查：先看Ground Truth门禁，当前accepted=0且freeze不存在；这不是模型或检索失败。完成用户确认后，按固定检索→三条冒烟→分批Baseline顺序取证。

另一个离线计数fixture为2 pass/1 fail/1 execution_error/1 grading_error/1 not_run：
attempted=5、executed=4、graded=3，业务通过率2/3、保守完成2/6、执行错误1/5、评分覆盖3/4。
这是单元测试，只证明计算口径，不是本项目Baseline成绩。

## 产物

- final-report/report.md / summary.json：当前真实执行进度、分组、逐Case向量、指标coverage、已知限制。
- final-report/comparison.md / comparison.json：当前无可比Baseline/Candidate，保留not_comparable。
- verification.json：初次命令输出（含收集失败），保留。
- full-suite-final.json / verification-final.json：修复后191项通过与最终命令检查。
- smoke-plan/dry-run.json：三条额外冒烟的预算预演。
- pending-human-packet/command-status-*.json：真实回答不足，未创建人工标签包。
- blocked-retrieval / blocked-smoke / blocked-grade：人工门禁的实际退出记录。
- case-walkthrough.json / phase-summary.json：单题实际报告条目与本批机器进度。

## 仍待完成

人工Ground Truth确认和冻结；真实检索/冒烟/Baseline；20条自然回答与12/8实际人工标注；真实Judge重复与独立验证。
Task 9的Candidate/anchor/holdout/原4题回归编排和最终策略冻结尚未在本批实现/运行。
Task 10的按策略/split/场景细分耗时和成本展示及最终实验结论，还要随配对编排补齐；当前提供核心汇总与全局带coverage的时长/分角色费用。
LangSmith真实连接、同步、上传尚未尝试，holdout远端视图仍关闭。尚未核实实际账号/模型额度，不能将“未检查”写成“配置缺失”。

## 用户下一步的一项操作

核对../dataset-review/ground-truth-review.md，将其空白人工模板复制到evaluation/enterprise_v1/reviews/ground_truth.jsonl，实际填写accepted/needs_revision、reviewer_id、带时区reviewed_at与评论。
该人工检查点来自用户确认的设计§4.3与实施计划Task 2/Checkpoint A；“继续实施”没有被冒充逐题人工标签。
