# 企业 Agent / RAG 评测 v1：当前交付

当前 **Ground Truth 已由用户整包确认并冻结（40/40）**。24 dev / 16 holdout，六类数量为 8/8/8/6/6/4。
确认原话、整包范围、数据哈希及用户授权的审核者/接收记录时间保存在
`reviews/ground-truth-confirmation-20261107.json`；`ground_truth.jsonl` 的40行归档这一次确认的适用范围，
并未声称用户独立审核了40次。`dataset/freeze.json` 固定原题、证据、metadata与review哈希；未修改答案。

Task 7 真实进度：dev固定Query检索24条；PASS 1、证据无法自动评分16、正向指标不适用7，权限违规0。
真实冒烟3 Trial均完成，有最终回答；代码门禁硬失败0、证据grading_error 2、等待语义Judge 1。
累计8次聊天模型请求、27次Embedding服务进入预留，Judge/LangSmith调用0。
已观测Agent输入Token 18,980、输出Token 5,785；价格和Embedding usage未知，费用不记0。
之后已运行dev Baseline：72个正式Trial全部尝试，70条执行完成、2条模型连接错误；
代码门禁FAIL 14、证据grading_error 33、语义待评23。当前语义PASS尚未确认。
正式264个Trial剩192个未运行（主实验168、原回归24）；冒烟仍独立统计。
累计聊天模型请求尝试153次，151次有provider usage：已知输入371,133、输出98,106 Token；
2次连接错误无usage。Embedding服务进入预留累计91次，实际HTTP次数/usage未知，费用仍null。

20条真实回答已导出为12 calibration / 8 validation，来自20个不同dev Case；实际人工标签仍0/20。
你现在只需阅读 `../results/enterprise_v1/baseline-dev/human-review/START_HERE.md`，
依据盲审包填写 `reviews/answer_labels.jsonl`。工作文件已复制空白模板，所有人工判断/身份/时间为null。
下一阶段受实际人工标签约束，当前状态 `WAITING_HUMAN_LABELS`；Judge未校准，优化未评估。

Task 9已接通固定六类anchor、冻结门禁、holdout逐Case/Trial交替两策略、原四题原grader回归及保存输出评分；
Task 10已接通按scope/strategy/split/category/stage分组的时长/成本。上述新增编排仅经过离线合成fixture验证，
真实Candidate、holdout和回归尚未运行。20条待标注回答已准备，Judge和策略均未冻结。

本轮产物见 `../results/enterprise_v1/confirmed-preflight-20261107/`、`retrieval-dev/`、`live-smoke/`。
最新正式运行与分组资源报告见 `../results/enterprise_v1/baseline-dev/phase-report-20261107/`；
前述confirmed-preflight目录保留的是启动Baseline之前的阶段事实，不覆盖历史记录。
模型配置没有改动：项目的Chat与Rerank各自有默认项，评测适配器现按Chat分组选择默认模型，
继续复用生产model_from_configuration构造；未修改旧评测或生产加载器。

## 先看这些文件

- `../results/enterprise_v1/dataset-review/ground-truth-review.md`：逐题问题、行为、
  关键答案要点、证据定位/摘录、业务理由与工具约束，供业务审核。
- `../results/enterprise_v1/dataset-review/ground_truth.template.jsonl`：40 行人工模板，
  仅 case_id 有值，decision/reviewer_id/reviewed_at/comment 全是 null。
- `dataset/cases.jsonl`：机器读取的严格 Case；所有来源如实为 model_drafted 或 smoke_migrated。
- `dataset/meta.json`：cases/manifest SHA256、来源/划分统计、每题业务理由、58 个证据定位。
  PDF 页码来自最终上传 PDF 的 pypdf 只读提取，未使用源 Markdown 代替正式依据。
- `../results/enterprise_v1/task-1-2-offline/`：离线预算、验证记录与本阶段报告。

人工模板导出后不会覆盖已有文件。新导出请使用一个新的 `--out` 目录；
历史结果和人工修改保留。`reviews/ground_truth.jsonl` 在用户实际填写前可以不存在。

## 可执行的离线命令

以下命令在项目根目录运行，使用已有虚拟环境，不安装依赖。

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli --help
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli validate
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli review-ground-truth --out evaluation/results/enterprise_v1/dataset-review-next
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli run --split dev --strategy control_5 --trials 3 --dry-run
.\.venv\Scripts\python.exe -X utf8 -m pytest evaluation/tests/enterprise_v1 -q -p no:cacheprovider
.\.venv\Scripts\python.exe -X utf8 -m ruff check --no-cache evaluation/enterprise_v1 evaluation/tests/enterprise_v1
```

`run --dry-run` 只读取本地资料，列计划 Trial、调用上限和预算，不导入生产服务、不连接 DB、
不加载模型、不做 Embedding。输出 `cost=null`，未填写价格、未取得服务 usage 时不猜费用。
默认预算为 300 Agent Trial、400 Judge 请求、1500 模型请求、120 分钟、并发 1。
持久预算在 campaign 目录下按请求 ID 预留并 fsync，阶段之间共享；恢复不清零，
也不默认重试已失败或已开始但结果未确认的 Trial。正常关闭后的人工等待不计入活动时长；
异常中断后保守计算未关闭会话的时间。损坏的预算账本会阻止新调用，避免低估消费。

RTK 在本次环境 PATH 中不可用，按计划使用原生命令。Ruff 现有缓存目录拒绝访问，
本次采用 `--no-cache` 验证；没有修改环境、配置或目录权限。

## Ground Truth 的首次确认方式（已完成，保留说明）

逐题核对确认包；将人工模板复制到 `evaluation/enterprise_v1/reviews/ground_truth.jsonl` 后，
由用户实际填写 `accepted` 或 `needs_revision`、真实 reviewer_id、带时区的 ISO reviewed_at、comment。
模型不能代填人工决定/身份/时间。有疑问请标 needs_revision 并说明需要修改的业务口径。

40/40 accepted、reviewer/time 完整，且数据与证据校验通过后才可执行：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli freeze
```

freeze 绑定 cases、review、manifest、meta 四份文件的 SHA256 和 Dataset 版本；
修改任一绑定文件会拒绝复用。机器生成 frozen_at 是冻结操作时间，不是人工确认时间。
有业务变化时升级 Dataset 版本并保留原数据与结果。准备脚本采用独占创建，不覆盖已有草案。

留出题在冻结前仅供业务审核；冻结后到策略和 Judge 冻结前保持关闭。
第二个人工检查点在真实 Baseline 后：20 条自然回答，12 calibration / 8 validation，
同一 Case 不跨两组；当前尚无真实回答，未生成或冒充人工回答标签。

## 读一次当前可运行链路

以 `CYEV1-MULTI-001`（NX200 E17 与打印头保修）为例：

1. 此阶段验证标准能否被读取、证据能否定位、评分资料是否与目标输入隔离。
2. `contracts.load_cases()` 读取 JSONL；`validate_dataset()` 检查数量、划分和可见性；
   `validate_evidence_index()` 核对最终文件、正文、页码/标题和哈希。
3. 评分参考来自最终 NX200 手册 v3.0 第 6 页的 `CY-MAN-200-S7-2`，
   与保修政策 v2.3 第 5 页的 `CY-WAR-001-S6`。它们分属两个必要组，两组都要有依据。
4. `make_target_input()` 只生成 `user_input, principal_spec`。此阶段未运行 Agent、检索或工具。
   身份键后续由可信后端解析，不作为模型自行声称的权限。
5. 校验器读 Case、manifest、最终文档和 metadata；评分器已离线验证，但尚无真实运行证据可评分。
   “保持通电自然冷却至少十分钟”等标准来自实际手册；保修结论还须核实配件条件。
6. 当前可判定“离线契约测试通过”；业务 PASS/FAIL 为未运行，不能根据文档自证 Agent 成功。
7. 若出现 `document/section mismatch`，先查数据映射；若出现 source hash/正文不一致，
   先查源文件或证据索引。将来只有真实 Observation 完整而回答仍错时，才优先查生成环节。

另两条代表题：`CYEV1-MISSING-001` 未知型号 E17 可先澄清，必要工具列表为空，
三型号公开定义只在评分侧解释歧义；`CYEV1-ACCESS-001` 可回答 NX300 公开用户检查，
内部 SOP 只放 restricted_reference_ids，不能要求客户检索召回。

测试中的合成身份、临时 accepted 标签仅存在 pytest 临时目录，用于证明门禁行为，
不会写入正式 reviews。没有合成模型/工具输出被当成本轮真实成绩。

## 当前代码边界

`contracts.py`：严格 Case/来源/证据/Review/策略/预算/metadata/freeze schema，
校验、输入隔离、最终文件证据定位与只追加导出。
`cli.py`：validate、review-ground-truth、freeze、run --dry-run；
`prepare_dataset.py`：40 题模型草案的可追溯构建来源，纯离线，已有草案时拒绝覆盖。

没有新增数据库表、前端或评测依赖；没有修改生产 Prompt、工具、检索、环境或 CI。

## Task 3–6 首次离线实现（以下零调用描述为该阶段历史）

- `snapshot.py`：只读快照覆盖全部文档（包括旧开放资料）、发布版本、Embedding 身份指纹、
  环境逻辑指纹、Prompt/tool schema 和 Git 状态；结果文件导致的 dirty 不等同于语料漂移。
  `Campaign` 持久预算，`TrialJournal` 按唯一键恢复、逐条 flush/fsync，保留损坏尾行及隔离副本。
- `retrieval.py`：`retrieve_customer` 使用真实数据库身份和现有客户开放资料服务；
  control_5 / diverse_10 均最多返回五条给 Agent；诊断20只走可信后端，不改工具参数schema。
  `grade_retrieval` 精确匹配章节归属并验证正文，不把交叉引用/父章节当命中；来源不确定为 grading_error。
- `agent.py`：`execute_agent_trial` 复用 build_agent/stream_agent/ToolRuntime；每条新线程、消息与缓存命名空间。
  只读 ToolSpec 副本保持原 schema，检索 handler 注入策略，其他真实只读 handler 原样执行。
  无工具仍有 Trace；空回答、超时、取消、预算停止都会落盘。usage 来自服务回调，缺失为 null。
  单 Trial 最多8次模型调用和12次工具调用。候选和模型实际可见工具正文分别保存。
- `judge.py`、`prompts/rag_judge_v1.md`：四维0/1/2结构化输出；参考证据与实际可见证据分开；
  faithfulness 不能引用隐藏参考。引用来源存在性由代码检查，支持性由 Judge 判断。
  最多一次有记录的格式修复，失败为 grading_error；硬性失败不会被高语义分翻转。
  Judge 当前为 provisional，未经人工校准；单元测试中的合成判断不能证明真实 Judge 准确。
- `cli.py`：支持 --case-id、--resume 和四项预算；dev Baseline 阶段可按唯一键恢复。
  code-grades 与原始 trials 分文件，避免评分变化覆盖执行事实；语义评分暂缓时不记业务通过。

默认关闭本次调用上下文的 LangSmith tracing，不修改环境变量；远端仅通过显式 `--langsmith` 命令。

所有上述真实适配器目前只做离线接线验证，**没有调用实际模型/Embedding/DB/ES**。
后续只有人工确认、freeze 校验及 Task 7 冒烟通过后才进行正式 Baseline。
留出集和 Candidate 的 CLI 门禁继续关闭，等待 Judge/策略冻结。

未来 dev 运行入口（当前未执行）：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli run --split dev --strategy control_5 --trials 3 --principal-user-id <实际合成测试客户ID> --campaign evaluation/results/enterprise_v1/campaign-v1 --out evaluation/results/enterprise_v1/baseline-dev
# 仅在原配置与快照一致、且有已确认的可恢复记录时追加 --resume。
```

模型加载复用现有默认配置，不记录配置对象。公开错误仅保存异常类型，不回显服务异常中的连接信息。
生产检索服务不暴露 Embedding Token、ES原始候选池和子阶段时长，因此这些值保留 null；
Embedding 预算事件表示进入服务的预留次数，无法观测的内部 HTTP 重试不能冒充已知请求数。
预算预留不是已结算账单；失败请求缺 usage 时不猜 Token 或费用。

本批验证和单元测试示例保存在 `../results/enterprise_v1/task-3-6-offline/`。

## 2026-11-07：首次离线接线记录（真实进度以文首为准）

当前进度报告：`../results/enterprise_v1/offline-integration-20261107/final-report/report.md`。
这是读取现有文件产生的事实汇总，正式Trial仍为0/264，Ground Truth仍0/40，费用/Token未测量。
未重跑Agent、查询DB/ES或调用Embedding，也没有把pytest临时合成记录计入正式成绩。

Task 7的顺序入口如下；当前除dry-run以外均被人工门禁阻止：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli run --stage live_smoke --dry-run
# Ground Truth冻结之后，替换客户ID并执行；不要在当前等待状态手工跳过门禁。
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli retrieve --split dev --diagnostic-k 10 --principal-user-id <客户ID> --out evaluation/results/enterprise_v1/retrieval-dev
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli run --stage live_smoke --principal-user-id <客户ID> --out evaluation/results/enterprise_v1/live-smoke
# 三条固定dev探针的协议检查通过后，再用上节baseline-dev命令。
```

`live_smoke` 固定正常/澄清/权限三题，各1次，另行记账。冒烟协议完成不等于业务三题都通过，
也不计入264个正式Trial。固定Query保存候选全集、最终Top5与快照，Agent检索评分另从真实Observation提取，
不能用额外候选补齐模型没有看到的证据。快照漂移保存结果并返回退出码4。

Task 8始终读取已保存输出，不重跑Agent：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli calibration export --run evaluation/results/enterprise_v1/baseline-dev
# 用户将模板复制到reviews/answer_labels.jsonl后独立填写四维、overall、理由、reviewer和带时区时间。
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli calibration import --labels evaluation/enterprise_v1/reviews/answer_labels.jsonl
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli calibration judge --group calibration --repeats 3
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli calibration analyze --group calibration
# 仅据12条校准分析修订，最多初版+两次修订；Prompt各版按hash另存。
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli calibration freeze-judge
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli calibration judge --group validation --repeats 3
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli calibration analyze --group validation
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli grade --run evaluation/results/enterprise_v1/baseline-dev
```

抽样每Case只取一条自然回答，六类至少各2条，固定12/8并保存输出哈希与抽样理由，不按Judge分数选样。
没有20个可用Case时返回WAITING_BASELINE_OUTPUTS，不复制回答或用合成fixture凑数。
盲审包含用户问题、标准、权威参考、实际工具内容与最终回答，不包含Judge评分。
`uncertain` 保留待人工仲裁；输出/工具证据/划分改变后拒绝复用标签。
验证组在Judge冻结前不进入分析；验证样本开启后，新的Rubric不能复用这批验证样本。
保存输出重评分有独立启动标记和预算；成功/失败记录均不自动重试或覆盖。
初步校准/验证完成需要20条真实人工标签和每条3次Judge的完整证据，不以8条碰巧一致宣称可靠。

Task 10纯离线报告（不用任何模型）：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli report --root evaluation/results/enterprise_v1
# 可显式给新输出目录、实际价格表和选定Judge版本：--out <新目录> --prices <价格JSON> --judge-sha <SHA256>
```

新40题与原4题回归分别计划240/24个Trial。报告同时给出planned/attempted/executed/graded和五种状态。
业务通过率pass/(pass+fail)，执行错误率execution_error/attempted，评分覆盖率graded/executed，
保守完成比例pass/planned；分母0为null。执行完成但尚未Judge的输出单列grading_error/pending。
三次Trial缺项时all_3_pass/any_3_pass为null；any_3_pass不是一次请求成功率或标准pass@k。
固定检索与自主检索分别汇总，边界空证据不进入相关性均值；各项有适用数/执行数/错误数。
时长提供p50/p95/n/coverage，嵌套时长不相加。Agent/Judge/Embedding分账，未知价格/Token/缓存用量
保留unknown/partial。价格表必须来自执行时用户/服务商配置，包含currency/effective_date/source/models；未预填任何真实价格。
配对比较要求Dataset、Judge、快照身份一致，保留改善、退化、不变和无法比较项。失败实验不会被删除。

Task 11可选远端，默认不写：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli langsmith sync --langsmith
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli langsmith upload-results --root evaluation/results/enterprise_v1 --langsmith
```

复用现有连接工厂，双Dataset按版本hash命名、按Case/view/hash生成稳定Example ID，重复同步不新增重复条目。
当前只同步dev，holdout继续关闭，待Task 9最终冻结后开放。
受限原文和内部答案要点不上传；结果只上传分数/ID与本地证据指向，不上传工具正文或用户身份凭证。
远端成功须有实际返回/读取确认，未确认的写入不记成功；没有SDK返回的Experiment URL就保留null。
远端失败不调用Agent，不影响本地事实源。真实连接/额度/权限尚未尝试。

本阶段实现文件为calibration.py、reporting.py、langsmith.py及CLI接线；测试只用显式合成fixture/假客户端。
该次接线尚未实施Task 9；后续实现与真实运行进度以文首及下节为准。

## Task 9 受控阶段入口

以下命令需先完成dev Baseline、20条真实人工标签、12/8 Judge校准验证。
缺标签/证书/冻结时返回等待状态，dry-run不连接DB或调用模型：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli run --split dev --strategy diverse_10 --trials 3 --principal-user-id user-alice-001 --out evaluation/results/enterprise_v1/candidate-dev
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli run --stage control_anchor --principal-user-id user-alice-001 --out evaluation/results/enterprise_v1/control-anchor
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli freeze-strategies
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli compare-run --split holdout --strategies control_5 diverse_10 --trials 3 --principal-user-id user-alice-001 --out evaluation/results/enterprise_v1/holdout-paired
.\.venv\Scripts\python.exe -X utf8 -m evaluation.enterprise_v1.cli legacy-regression --strategies control_5 diverse_10 --trials 3 --principal-user-id user-alice-001 --out evaluation/results/enterprise_v1/legacy-regression
```

Candidate与anchor执行后对保存输出使用冻结Judge评分；配对两策略按Case/Trial交替，分目录保存唯一键。
同配置追加--resume不会重跑已完成目标；未解决的启动记录会阻止自动重复收费。
冻结绑定完整dev Baseline/Candidate评分、固定六anchor、快照、Judge和Dataset；修改已绑定证据会拒绝复用。
权限违规停止扩大运行。失败不会删除，失败重试需独立诊断目录/attempt_id，不覆盖正式试次。
旧四题沿用evaluation.real_case_eval/llm_judge的原评分语义，目标仍用真实ToolRuntime与数据库身份；
并分别记录旧rubric哈希与本轮Judge版本，不能将旧题结果用作检索优化的直接证据。
当前LangSmith同步继续仅开放dev；holdout远端同步未开放，不影响本地配对评测。
