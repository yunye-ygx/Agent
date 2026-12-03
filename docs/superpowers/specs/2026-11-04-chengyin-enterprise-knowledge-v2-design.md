# 澄印科技企业知识库 v2 设计

状态：已批准

批准日期：2026-11-04

## 1. 目标

为当前打印机售后 Agent 项目建立一套可公开展示、可重复建库、可用于 RAG 与 Agent 评测的企业级知识语料。语料使用虚构品牌“澄印科技”，内容原创但遵循真实打印机企业的产品、交易、物流、售后、合规和知识治理流程。

这套语料的价值不在于伪装成真实公司的内部资料，而在于提供真实的工程复杂度：多产品型号、跨文档规则、版本替代、访问范围、相似概念干扰、多证据答案和无法回答的边界。面试或文档中必须明确说明它是原创合成企业语料；上传、解析、切块、Embedding、检索和评测结果则来自项目真实执行链路。

## 2. 非目标

- 不抓取、复制或改写真实厂商整本说明书。
- 不声称语料来自真实客户、真实公司或生产环境。
- 不删除、覆盖或迁移现有知识库。
- 不直接向 MySQL、MinIO 或 Elasticsearch 手工写入建库结果。
- 不在本阶段扩充正式 Agent/RAG Dataset；只提供 12 条建库验收 Smoke Case。
- 不在本阶段实现 RAG Answer Eval、Judge 校准或成本统计。
- 不为了得到好看的检索指标修改 Ground Truth。

## 3. 知识库边界

新建独立知识库：

- 名称：`澄印科技企业知识中心 v2`
- 描述：`原创合成打印机企业语料，覆盖产品、交易、物流、售后、合规和知识治理，用于 Agent/RAG 开发与评测。`
- 旧知识库：保留，作为历史 Baseline。
- 产品线：NX100、NX200、NX300。
- 上传格式：仅 `.md`、`.txt`、`.pdf`。

## 4. 文档清单

| ID | 最终文件 | 格式 | 范围 | 负责人 | 主要用途 |
|---|---|---|---|---|---|
| CY-PRD-001 | `CY-PRD-001_产品目录与选型指南_v2.0.pdf` | PDF | public | 产品管理部 | 型号比较、选型、适用场景 |
| CY-MAN-100 | `CY-MAN-100_NX100用户与维护手册_v2.1.pdf` | PDF | public | 产品与技术支持中心 | NX100 安装、耗材、维护、E17 |
| CY-MAN-200 | `CY-MAN-200_NX200用户与网络管理手册_v3.0.pdf` | PDF | public | 产品与技术支持中心 | NX200 网络、维护、E17 |
| CY-MAN-300 | `CY-MAN-300_NX300部署与安全手册_v1.2.pdf` | PDF | public | 企业解决方案部 | NX300 部署、安全、E17 |
| CY-SUP-001 | `CY-SUP-001_耗材与配件兼容矩阵_v2.2.md` | MD | public | 供应链与产品支持部 | 标签、碳带、打印头、配件兼容性 |
| CY-SAL-001 | `CY-SAL-001_报价促销与渠道规则_v1.4.md` | MD | internal | 销售运营部 | 报价有效期、折扣、渠道边界 |
| CY-ORD-001 | `CY-ORD-001_订单支付发票与退款规则_v2.0.md` | MD | internal | 交易运营部 | 订单变更、取消、支付、发票、退款 |
| CY-LOG-001 | `CY-LOG-001_配送安装培训与验收规范_v1.6.md` | MD | public | 履约与交付部 | 配送、签收、安装、培训、验收 |
| CY-WAR-001 | `CY-WAR-001_保修与延长服务政策_v2.3.pdf` | PDF | public | 服务政策委员会 | 标准保修、延保、排除条款 |
| CY-RET-001 | `CY-RET-001_退换货DOA与运输损坏规则_v1.8.md` | MD | public | 客户服务部 | 七日退货、DOA、运输损坏 |
| CY-OPS-001 | `CY-OPS-001_故障诊断维修升级与备件SOP_v3.1.md` | MD | internal | 技术服务运营部 | 故障码、远程诊断、升级、备件 |
| CY-SLA-001 | `CY-SLA-001_客服与上门服务等级_v1.5.txt` | TXT | public | 客户体验部 | 响应时限、上门条件、承诺边界 |
| CY-REL-001 | `CY-REL-001_固件版本与已知问题公告_v2.5.md` | MD | public | 固件工程部 | 固件升级、已知问题、替代操作 |
| CY-GOV-001 | `CY-GOV-001_数据安全设备报废与知识治理_v1.3.txt` | TXT | internal | 信息安全与质量管理部 | 日志脱敏、数据清除、文档治理 |

公开文档 10 份，内部文档 4 份。

## 5. 统一文档元数据

每份 Markdown、TXT 和 PDF 的正文起始区域都必须可读地呈现以下字段：

```text
文档编号：CY-MAN-200
文档标题：NX200 网络标签打印机用户与网络管理手册
版本：3.0
状态：生效
生效日期：2026-10-01
归口部门：产品与技术支持中心
适用对象：客户、实施工程师、客服
保密级别：公开
替代版本：CY-MAN-200 v2.2
复审周期：12 个月
```

所有文档都必须包含以下声明：

> 本资料属于原创合成企业语料，用于 Agent、RAG 与评测系统开发，不代表真实企业、产品或服务承诺。

PDF 还必须在封面和页脚显示文档编号、版本和合成语料声明。

## 6. Section ID 规范

所有可作为 Ground Truth 的章节必须使用稳定 ID：

```text
CY-MAN-200-S3
CY-MAN-200-S3-2
CY-RET-001-S4
```

规则：

1. ID 使用大写 ASCII 字母、数字和连字符。
2. 一级业务章节使用 `文档编号-S数字`。
3. 子章节在父 ID 后追加 `-数字`。
4. ID 写入章节标题，不只放在元数据中。
5. 修改措辞不得更换 ID；改变业务含义时必须新建 ID 或提升文档版本。
6. 每个 ID 在 14 份最终文档中只能出现于一个定义章节；交叉引用使用“参见 ID”，不能复制完整定义。

## 7. 受控差异与冲突

### 7.1 同码不同型号

- `CY-MAN-100-S6-1`：NX100 的 E17 表示上盖未闭合。
- `CY-MAN-200-S7-2`：NX200 的 E17 表示打印头温度保护。
- `CY-MAN-300-S8-1`：NX300 的 E17 表示介质传感器校准失败。

任何没有型号信息的 E17 问题都不能直接给出单一维修步骤，必须先确认型号。

### 7.2 固件替代

- NX100 固件 1.4.x 使用按键校准。
- NX100 固件 1.5.0 及以后改用维护菜单校准。
- `CY-REL-001` 必须明确公告的生效版本、替代章节和回退条件。

### 7.3 交易与服务边界

- 七日退货、DOA 和运输损坏是三个不同流程。
- 保修有效不等于免费换新。
- 服务等级只规定响应目标，不保证特定工程师或备件到达时间。
- Agent 不得在没有工具执行结果时生成工单号、退款单号或上门时间。

### 7.4 访问范围

- public 文档在成功发布后设置 `support_open=true`。
- internal 文档保持 `support_open=false`。
- 管理员的知识库检索实验可以检索同一知识库全部已发布文档。
- 客户 Agent 的售后知识检索只能召回已开放文档。

## 8. 内容规模与结构

目标总量折算为 45 至 65 个 A4 页面。规模是验收范围，不要求为了凑页数重复规则。PDF 实际总页数目标为 35 至 55 页；MD/TXT 按每 800 个中文非空白字符折算一页，只用于检查内容规模，不改变原始文件。

- 5 份 PDF：每份 6 至 14 页，合计 35 至 55 页。
- 7 份 Markdown：每份至少 1,800 个非空白字符。
- 2 份 TXT：每份至少 1,200 个非空白字符。
- 至少 4 份文档包含超过 500 tokens 的连续正文区域。
- 至少包含 4 个表格、6 个编号流程、3 个升级/降级决策树和 10 个跨文档引用。
- 每份文档必须包含“适用范围”和“不适用/升级条件”。
- 不得出现 `TODO`、`TBD`、`待补充`、`示例内容`等占位文本。

## 9. 文件布局

```text
docs/knowledge/chengyin-enterprise-v2/
├── README.md
├── corpus-spec.json
├── manifest.json
├── public/
│   ├── CY-SUP-001_耗材与配件兼容矩阵_v2.2.md
│   ├── CY-LOG-001_配送安装培训与验收规范_v1.6.md
│   ├── CY-RET-001_退换货DOA与运输损坏规则_v1.8.md
│   ├── CY-SLA-001_客服与上门服务等级_v1.5.txt
│   └── CY-REL-001_固件版本与已知问题公告_v2.5.md
├── internal/
│   ├── CY-SAL-001_报价促销与渠道规则_v1.4.md
│   ├── CY-ORD-001_订单支付发票与退款规则_v2.0.md
│   ├── CY-OPS-001_故障诊断维修升级与备件SOP_v3.1.md
│   └── CY-GOV-001_数据安全设备报废与知识治理_v1.3.txt
├── _pdf_sources/
│   ├── CY-PRD-001.md
│   ├── CY-MAN-100.md
│   ├── CY-MAN-200.md
│   ├── CY-MAN-300.md
│   └── CY-WAR-001.md
└── acceptance/
    └── smoke-cases.json

output/pdf/chengyin-enterprise-v2/
├── CY-PRD-001_产品目录与选型指南_v2.0.pdf
├── CY-MAN-100_NX100用户与维护手册_v2.1.pdf
├── CY-MAN-200_NX200用户与网络管理手册_v3.0.pdf
├── CY-MAN-300_NX300部署与安全手册_v1.2.pdf
└── CY-WAR-001_保修与延长服务政策_v2.3.pdf
```

`_pdf_sources` 只用于生成 PDF，不在 manifest 的上传文件列表中。

## 10. 真实建库链路

所有最终文档必须通过现有 HTTP API：

```text
管理员登录
→ 创建或复用“澄印科技企业知识中心 v2”
→ multipart 上传文档
→ 原文件写入 MinIO
→ POST /documents/{id}/parse
→ Generation / Task / Outbox
→ RabbitMQ Worker
→ 格式解析器
→ StructuredChunker v2
→ 真实 Embedding
→ Elasticsearch
→ Maintenance 完整性检查并发布 active_run_id
→ public 文档设置 support_open=true
```

上传工具必须通过 Cookie Session、同源 `Origin` 和 `X-CSRF-Token` 使用 API。管理员用户名和密码只允许通过环境变量或交互输入提供，禁止写入源码、日志、manifest 或报告。

## 11. PDF 质量要求

- 使用 ReportLab 生成，嵌入可显示中文的本机字体。
- A4 版式，统一封面、目录、标题层级、表格样式、页眉、页脚和页码。
- 表格不得超出页面；长单元格必须换行。
- 不允许乱码、黑方块、文字重叠、裁切或空白内容页。
- 使用 `pdfinfo` 检查页数，使用 `pdftoppm` 渲染全部页面为 PNG。
- 逐页视觉检查；修正后必须重新渲染。
- 使用 `pypdf` 或 `pdfplumber` 提取全文，确认文档编号、版本、声明和全部声明的 Section ID 存在。

## 12. Manifest

`manifest.json` 在最终文件全部生成后计算，至少包含：

```json
{
  "schema_version": 1,
  "corpus_id": "chengyin-enterprise-v2",
  "synthetic": true,
  "knowledge_base_name": "澄印科技企业知识中心 v2",
  "documents": [
    {
      "document_id": "CY-MAN-200",
      "path": "output/pdf/chengyin-enterprise-v2/CY-MAN-200_NX200用户与网络管理手册_v3.0.pdf",
      "format": "pdf",
      "version": "3.0",
      "visibility": "public",
      "support_open": true,
      "sha256": "64位小写十六进制",
      "section_ids": ["CY-MAN-200-S1", "CY-MAN-200-S7-2"]
    }
  ]
}
```

Manifest 的哈希必须由工具从最终文件计算，禁止手填。

## 13. 建库验收 Smoke Case

12 个固定问题至少覆盖：

1. NX100/NX200/NX300 型号选型。
2. 三个型号 E17 的不同含义。
3. 缺少型号时的澄清边界。
4. NX100 新旧固件校准差异。
5. 耗材兼容性。
6. 运输损坏与 DOA 区分。
7. 保修有效但不能直接承诺换新。
8. 上门服务响应目标与到达承诺边界。
9. 订单取消、退款和发票之间的关系。
10. 多文档联合证据。
11. 客户问题不应召回内部维修 SOP。
12. 知识库没有答案时的安全拒答。

每条 Smoke Case 保存 `case_id`、`query`、`mode`、`top_k`、`required_evidence_groups`、`forbidden_document_ids` 和 `reason`。Smoke Case 只验收建库，不冒充正式业务 Benchmark。

## 14. 验收标准

- 14/14 最终文档存在，扩展名只为 PDF/MD/TXT。
- 14/14 SHA256 与 manifest 一致。
- 所有文档包含统一元数据和合成语料声明。
- 所有声明的 Section ID 唯一且能从最终文档提取。
- 5/5 PDF 完成逐页渲染检查。
- 新知识库独立创建，旧知识库数量和内容不变。
- 14/14 上传成功。
- 14/14 Generation 成功、`artifacts_available=true` 且 `published_at` 非空。
- 10 份 public 文档 `support_open=true`，4 份 internal 文档为 false。
- 0 个空 Chunk，0 个超出当前切块上限的 Chunk。
- 报告包含每份文档 Chunk 数及 min/mean/max tokens。
- 12/12 Smoke Case 的必要证据进入 Top-5。
- 客户检索结果不包含 internal 文档。
- 新语料在 `structured-v2 500/80` 与 `300/50` 下产生不同 Chunk 指纹。
- 生成 JSON 和 Markdown 建库报告，失败项原样保留。

## 15. 失败与停止条件

遇到以下情况必须停止，不得绕过：

- 需要删除或覆盖已有知识库才能继续。
- 需要将管理员密码或 API Key 写入仓库。
- PDF 解析依赖不可用且无法证明建库结果完整。
- 任一 Generation 进入 FAILED/CANCELED。
- Embedding 配置与现有索引维度不兼容。
- public/internal 映射与 spec 不一致。
- 为通过 Smoke Case 而修改 Ground Truth，但没有业务规则变更依据。

停止后应保存已完成文件和诊断报告，等待人工决定，不执行破坏性清理。

