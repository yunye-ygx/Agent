# 澄印科技企业知识中心 v2 建库停止报告

- 生成时间：2026-11-04T17:36:57+08:00
- 状态：**STOPPED**
- 停止依据：docs/superpowers/specs/2026-11-04-chengyin-enterprise-knowledge-v2-design.md 第 15 节：PDF 解析依赖不可用且无法证明建库结果完整

## 结论

首个 PDF 文档的 PARSE 任务卡在 RUNNING，MinerU 子进程树无法结束，14 份文档的建库无法完成。

## 时间线

- 17:20:36 启动建库驱动脚本 tmp/run_ingestion.py（内存内随机口令创建 kbv2_runner / kbv2_customer 账号）
- 17:20:39 创建知识库「澄印科技企业知识中心 v2」，上传第 1 份文档 CY-PRD-001（7 页 PDF）
- 17:21:02 MinerU fast_api 子进程启动（--host 127.0.0.1 --port 58403）
- 17:22:31 MinerU multiprocessing worker 启动
- 17:26 至 17:35 多次只读探测：documents=1，generation RUNNING，task PARSE RUNNING，attempts=1/4，chunks=0，published_at=None
- 17:33 MinerU 主进程 CPU 403.06s；25 秒后仍为 403.09s（无进展）
- 17:35 判定停止条件成立，停止建库驱动进程，未删除任何知识库或数据

## 根因

MinerUParser.parse_pdf 使用 subprocess.run(..., timeout=120, capture_output=True) 调用 mineru CLI；该 CLI 会拉起常驻的 fast_api 服务。超时后 subprocess.run 只 kill 直接子进程，孙进程仍持有管道，communicate() 永久阻塞，因此任务既不失败也不结束。

- 分类：environment/ingestion dependency hang, not a corpus defect
- 是否修改应用代码：False

## 数据库现场（只读快照）

| 知识库 | ID | 文档数 | 创建时间 |
|---|---|---|---|
| e2e-retrieval-20261022 | abc96704-dca9-4f13-97be-2d7ccabe328d | 2 | 2026-10-22 07:38:28 |
| 售后开放资料 | beb441df-ccc2-4e24-9555-9a2265526d80 | 6 | 2026-10-26 10:37:21 |
| 澄印科技企业知识中心 v2 | 1027a32b-43d6-4b1e-b4cf-51d2cb0df86a | 1 | 2026-11-04 09:20:39 |

| 文档 | 状态 | 页数 | Generation | Task | attempts | published_at |
|---|---|---|---|---|---|---|
| CY-PRD-001_产品目录与选型指南_v2.0.pdf | ACTIVE | 7 | RUNNING | RUNNING (PARSE) | 1/4 | None |

## 已采取的动作

- 保留已生成的全部语料、PDF、manifest、报告与测试
- 未删除、未覆盖、未改名任何知识库或文档
- 未取消任何 Generation（避免掩盖卡死现场）
- 未修改 .env、数据库结构、Git 历史或应用代码
- 停止建库驱动进程与后台作业，保留数据库卡死记录作为证据

## 未验证的验收项

- 14/14 文档上传与 14/14 Generation 发布
- 10 份 public support_open=true / 4 份 internal=false 的真实 API 状态
- 真实 Chunk 数与 min/mean/max token
- 12/12 Smoke Case 证据进入 Top-5
- 客户检索不返回 internal 文档
- MySQL/ES 侧的真实文档与 Chunk 计数

## 人工下一步

修复或替换 PDF 解析依赖（MinerU CLI 常驻服务导致超时阻塞），或改用可证明完整的 PDF 解析方案后重跑 Task 8。重跑前不要删除已有知识库；如需清空本次半成品，应由人工决定。
