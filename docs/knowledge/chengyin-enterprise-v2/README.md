# 澄印科技企业知识中心 v2

本目录是「澄印科技企业知识中心 v2」语料的唯一来源，包含 14 份最终文档、生成 PDF 的 Markdown 源文件、机器可读契约、哈希清单与建库验收 Smoke Case。

## 1. 合成语料声明

本语料是原创合成企业语料，虚构品牌为“澄印科技”，虚构产品线为 NX100、NX200、NX300。内容依据真实打印机企业的产品、交易、物流、售后、合规与知识治理流程编写，但不来自真实客户、真实公司或生产环境，也不代表任何真实企业、产品或服务承诺。

对外说明时必须保留这一层身份：语料是合成的，但上传、解析、切块、Embedding、检索与评测结果是项目真实执行链路产生的。不得把合成语料描述为真实企业内部资料。

## 2. 目录结构

```text
docs/knowledge/chengyin-enterprise-v2/
├── README.md                 本文件
├── corpus-spec.json          14 份文档的机器可读契约（唯一来源）
├── manifest.json             最终文件路径、SHA256、可见性与 Section ID 清单
├── public/                   5 份公开 MD/TXT 最终文档
├── internal/                 4 份内部 MD/TXT 最终文档
├── _pdf_sources/             5 份 PDF 源文件（不参与上传）
└── acceptance/
    └── smoke-cases.json      12 条建库验收 Smoke Case

output/pdf/chengyin-enterprise-v2/
├── CY-PRD-001_产品目录与选型指南_v2.0.pdf
├── CY-MAN-100_NX100用户与维护手册_v2.1.pdf
├── CY-MAN-200_NX200用户与网络管理手册_v3.0.pdf
├── CY-MAN-300_NX300部署与安全手册_v1.2.pdf
└── CY-WAR-001_保修与延长服务政策_v2.3.pdf
```

`_pdf_sources/` 只用于生成 PDF，绝不出现在上传清单与 manifest 中。上传的 14 个文件路径全部来自 `corpus-spec.json` 的 `final_path`。

## 3. 文档清单

| 文档编号 | 标题 | 版本 | 可见性 | 最终格式 |
|---|---|---|---|---|
| CY-PRD-001 | 产品目录与选型指南 | 2.0 | public | PDF |
| CY-MAN-100 | NX100 用户与维护手册 | 2.1 | public | PDF |
| CY-MAN-200 | NX200 网络标签打印机用户与网络管理手册 | 3.0 | public | PDF |
| CY-MAN-300 | NX300 部署与安全手册 | 1.2 | public | PDF |
| CY-SUP-001 | 耗材与配件兼容矩阵 | 2.2 | public | MD |
| CY-SAL-001 | 报价促销与渠道规则 | 1.4 | internal | MD |
| CY-ORD-001 | 订单支付发票与退款规则 | 2.0 | internal | MD |
| CY-LOG-001 | 配送安装培训与验收规范 | 1.6 | public | MD |
| CY-WAR-001 | 保修与延长服务政策 | 2.3 | public | PDF |
| CY-RET-001 | 退换货 DOA 与运输损坏规则 | 1.8 | public | MD |
| CY-OPS-001 | 故障诊断维修升级与备件 SOP | 3.1 | internal | MD |
| CY-SLA-001 | 客服与上门服务等级 | 1.5 | public | TXT |
| CY-REL-001 | 固件版本与已知问题公告 | 2.5 | public | MD |
| CY-GOV-001 | 数据安全设备报废与知识治理 | 1.3 | internal | TXT |

公开文档 10 份，内部文档 4 份。

## 4. public / internal 行为

- 公开文档（public）在成功发布后设置 `support_open=true`，客户侧检索可以召回。
- 内部文档（internal）始终保持 `support_open=false`，客户侧检索不得召回。
- 管理员的知识库检索实验可以检索同一知识库的全部已发布文档，不受 `support_open` 限制。
- 可见性由 `corpus-spec.json` 与 `manifest.json` 双重声明，上传工具只对公开文档发起开放请求，不对内部文档发起任何开放请求。

公开边界是业务边界的一部分：例如内部维修 SOP（CY-OPS-001）中的分型号处置步骤不对外提供，客户只能获得对应型号的公开手册说明。

## 5. 构建与校验命令

```powershell
# 重新计算哈希并写入 manifest.json
python -X utf8 -m tools.chengyin_corpus.manifest build

# 只读校验：文件漂移、可见性、Section ID 与 SHA256
python -X utf8 -m tools.chengyin_corpus.manifest validate

# 生成 5 份最终 PDF（写入 output/pdf/chengyin-enterprise-v2）
python -X utf8 -m tools.chengyin_corpus.pdf_builder build-all

# 校验 5 份 PDF 的元数据、声明与 Section ID 可提取性
python -X utf8 -m tools.chengyin_corpus.pdf_builder verify

# 契约、内容、manifest 与 Smoke Case 的自动测试
python -m pytest tests/test_chengyin_corpus_contract.py -q -p no:cacheprovider
```

修改任何最终文档后必须重新执行 `manifest build`，否则 `manifest validate` 会因哈希漂移失败。

## 6. 上传命令

上传通过真实 HTTP API 执行，绝不直接写 MySQL、MinIO 或 Elasticsearch。

```powershell
# 只读预检：校验语料与 manifest，并检查 API 是否就绪，不登录、不写入
python -X utf8 -m tools.chengyin_corpus.upload dry-run

# 真实建库：登录、创建或复用同名知识库、上传 14 份文档、触发解析、轮询发布、开放 10 份公开文档
python -X utf8 -m tools.chengyin_corpus.upload apply --wait --open-public
```

凭据只通过环境变量或交互输入提供：

```text
CHENGYIN_API_BASE_URL=http://127.0.0.1:8001
CHENGYIN_ADMIN_USERNAME
CHENGYIN_ADMIN_PASSWORD
```

管理员密码不得写入源码、日志、manifest 或报告。上传工具使用 Cookie Session、同源 `Origin` 与 `X-CSRF-Token`，并对非幂等写入设置超时与有限重试策略。

## 7. Section ID 规范

- 格式：`文档编号-S数字`，子章节追加 `-数字`，例如 `CY-MAN-200-S7-2`。
- 每个 ID 在 14 份文档中只能被定义一次，交叉引用使用“参见 ID”而不复制定义。
- 修改措辞不更换 ID；业务含义变化时新建 ID 或提升文档版本。
- 可用 `python -m tools.chengyin_corpus.manifest validate` 校验 manifest 声明的 ID 是否都能从最终文件提取。

## 8. 已知限制

- 语料为原创合成内容，业务数值（价格、时限、参数）不是真实企业数据，不得作为真实采购或服务承诺依据。
- 12 条 Smoke Case 只验收建库链路是否健康，不构成正式业务 Benchmark，也不用于比较模型能力。
- PDF 由 ReportLab 生成，混合中英文行的右边界可能出现轻微悬挂，属于排版换行行为，不影响文本提取与检索。
- 检索结果的可见性依赖上游 `support_open` 配置；本语料只声明期望值，实际值以上传报告与只读审计为准。
- 为通过 Smoke Case 而修改 Ground Truth 是被禁止的；若检索失败，应定位语料、切块或索引问题，而不是改写期望证据。