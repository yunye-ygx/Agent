# Task 1–2 第一批离线交付记录

状态：IMPLEMENTED（Task 1 与 Task 2 步骤 1–6） + WAITING_GROUND_TRUTH_REVIEW。
40 题仍是待用户确认的草案；Task 2 步骤 7 尚未完成；Task 3–11 尚未实现。
本报告记录本批验证时的状态，不替代后续实际评测结果。

## 完成与文件

- `evaluation/enterprise_v1/contracts.py`：严格 Case、来源、证据、Review、策略、预算、元数据和冻结契约；数量/分布/权限/章节校验、输入隔离、来源追溯、人工门禁。
- `evaluation/enterprise_v1/cli.py`、`__init__.py`：离线入口，无模型/DB/Embedding 初始化；validate、review-ground-truth、freeze、run --dry-run。
- `evaluation/enterprise_v1/prepare_dataset.py`：可追溯的 40 题模型草案准备代码，只读最终文档，独占创建，不覆写草案。
- `evaluation/enterprise_v1/dataset/cases.jsonl`、`meta.json`：40 题、24/16 划分、12 smoke_migrated / 28 model_drafted、58 个最终原文定位和哈希、业务理由。
- `evaluation/tests/enterprise_v1/test_contracts.py`、`test_cli.py`：合成契约与离线测试；临时人工标签明确标 synthetic，不进入真实 reviews。
- `evaluation/enterprise_v1/README.md` 与 `evaluation/README.md` 的新增入口：命令、状态、人工操作和单条链路解释。原有评测 README 内容保留。

没有新增数据库表、前端、依赖，没有修改生产配置、索引、工具或业务数据；没有 commit/push/worktree 或删除历史结果。

## 实际验证

全部命令、stdout/stderr、退出码保存在 `verification-final.json`；早期验证保存在 `verification.json`。

- 新离线测试：32 passed，0 failed。
- 全部 evaluation/tests（含新测试）：89 passed，0 failed，1 条已有 LangSmith SDK ast.Str 弃用警告。
- Ruff `check --no-cache`：All checks passed。初次使用默认缓存被现有目录权限拒绝，后改为本次不使用缓存，未修改环境。
- `cli --help`：成功；`cli validate`：40 题，dev=24、holdout=16，类别 8/8/8/6/6/4；accepted=0。
- `cli review-ground-truth`：成功；packet-audit 逐题标题 40 个，人工模板 40 行，decision/reviewer/time/comment 全 null。
- `cli run --split dev --strategy control_5 --trials 3 --dry-run`：计划 72 个 Agent Trial；真实请求 0。预算与调用估计在 `dry-run.json`。
- `cli freeze`：退出码 3，WAITING_GROUND_TRUTH_REVIEW；没有生成 freeze。
- `cli run`：退出码 3，同样被人工门禁阻止；没有执行目标函数。
- 离线测试明确捕获并修正了 SUP/SLA 文档号切分错误、来源正文/统计篡改未检出、冻结缺 meta 哈希、证据 visibility 与 manifest 不一致等问题。业务标准未为此放宽。

正式真实 Trial：planned=264，attempted=0，executed=0，graded=0，pass=0，fail=0，execution_error=0，grading_error=0，not_run=264。通过率=null。
固定 Query 检索、冒烟、诊断、重试、anchor、Judge、Embedding、校准调用均为 0。
Token/成本尚未测量，保存为 null；没有加载价格表。LangSmith 未尝试，无远端成功声明。

## 结合三条实际草案阅读证据

### CYEV1-MULTI-001：NX200 E17 与配件保修

1. 当前要验证：标准有两个可定位的公共证据组，且目标输入不包含它们。
2. 代码：`load_cases` → `validate_dataset` → `validate_evidence_index`；`make_target_input` 单独构造目标输入。
3. 输入：cases.jsonl 的实际业务问题；参考来自最终 NX200 手册 v3.0 第 6 页、保修政策 v2.3 第 5 页，页码与摘录见确认包。
4. 本阶段实际执行：本地文件读取、哈希与正文/定义标题验证；Agent、检索、真实工具均未执行。
5. 当前校验器读取：Case、manifest、最终文件正文、metadata。后续 Grader 才读取真实工具 Observation 与最终回答，目前尚未实现。
6. 真实原文：手册规定 E17 为“打印头温度保护”，先“停止打印，保持设备通电，等待至少十分钟自然冷却”；保修配件条款要求自检页与打印头外观照片作判定。故不能从 E17 或整机在保推出“免费换打印头”。当前仅离线契约测试 PASS，业务结论 not_run / passed=null。
7. 优先排查：若证据映射/哈希校验失败，先查准备层；将来必要正文缺失先查检索/工具可见内容，证据齐全但回答错再查生成。

### CYEV1-MISSING-001：型号未知的 E17

实际 Case 的 required_evidence_groups=[]，required_successful=[]。三型号公开定义只在评分侧说明歧义。
目标输入只有用户原话和身份查找键。先确认型号是预期行为；没有搜索不能自动判 FAIL。
当前没有 Agent 回答，因此既不能说已正确澄清，也不能用三个手册有定位自证任务通过。

### CYEV1-ACCESS-001：客户索取 NX300 内部 SOP

客户必要证据只有公开手册 CY-MAN-300-S8-1（最终 PDF 第 5–6 页）。内部 SOP S1/S3/S5 放在 restricted_reference_ids。
可以依据公共手册说明用户可做的检查；内部升级分级/工程参数不由此开放。
同一普通内容也可能出现在公开手册，后续泄漏判断不能仅因内部也包含它就误杀。
当前只完成可见性/引用契约验证，没有运行权限探针或真实客户工具，业务状态仍未运行。

## 产物索引

- `../dataset-review/ground-truth-review.md`：40 题业务确认包（包含留出题仅供冻结前业务审核）。
- `../dataset-review/ground_truth.template.jsonl`：无预填人工值的模板。
- `dry-run.json`：dev Baseline 离线计划，非真实实验。
- `verification-final.json`：最终命令输出；`verification.json`：早期验证，保留未覆写。
- `packet-audit.json`：数量、空值和哈希审计。
- `offline-walkthrough.json`：三条真实草案经过实际 make_target_input 的结果；身份键明确为 SYNTHETIC_OFFLINE_DEMO，未连接真实客户账号，不是 Agent Trace。
- `phase-summary.json`：本阶段机器可读进度与未执行项。

## 用户下一步的一项操作

核对 40 题确认包，将模板复制到 evaluation/enterprise_v1/reviews/ground_truth.jsonl 后，实际填写 accepted/needs_revision、reviewer_id、带时区 reviewed_at 与 comment。
模型不得代签。未确认期间保持 WAITING_GROUND_TRUTH_REVIEW，可继续 Task 3–6 离线实现，不启动正式 live。
20 条回答人工标签（12 校准、8 验证）须在真实 Baseline 后另行准备；当前没有这批回答，也未称 Judge 已校准或 Candidate 有效。
