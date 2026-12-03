# 澄印科技企业知识中心 v2 建库审计

- 生成时间：2026-11-04T21:01:03+08:00
- 语料：chengyin-enterprise-v2
- 语料来源：原创合成企业语料
- 知识库：澄印科技企业知识中心 v2（id=1027a32b-43d6-4b1e-b4cf-51d2cb0df86a）
- 结论：**PASS**

## 不变量

| 不变量 | 结果 | 说明 | 明细 |
|---|---|---|---|
| fourteen_active_documents | PASS | 知识库中存在 14 个 active 文档，且与契约一一对应 | `{"active_document_count": 14, "contract_document_count": 14, "missing": []}` |
| manifest_hashes_match_uploaded_bytes | PASS | 每个 manifest SHA256 都能映射到唯一文档，且与 API 返回文件字节一致 | `{"mismatched": [], "checked": 14}` |
| fourteen_published_generations | PASS | 14 个文档均存在已发布 Generation（status=success 且 published_at 非空） | `{"unpublished": [], "published_count": 14}` |
| no_empty_chunks | PASS | 不存在空 Chunk | `{"documents": [], "empty_chunks": 0}` |
| no_chunk_over_limit | PASS | 不存在超过当前切块上限（500 tokens）的 Chunk | `{"documents": [], "chunk_limit": 500}` |
| support_flags_match_spec | PASS | public 文档 support_open=true，internal 文档 support_open=false | `{"mismatched": [], "support_open_count": 10}` |
| totals_equal_per_document_sum | PASS | 汇总值等于逐文档求和 | `{"chunk_count": 303, "per_document_sum": 303}` |

## 失败项

无失败项。

## 逐文档结果

| 文档 | 版本 | 可见性 | support_open | 发布 | Chunks | min/mean/max | 空 Chunk | 超限 Chunk | PDF 页数 | SHA256 |
|---|---|---|---|---|---|---|---|---|---|---|
| CY-GOV-001 | 1.3 | internal | False | PASS | 11 | 108/213.0/360 | 0 | 0 | - | `7c5d3b665dc7146a` |
| CY-LOG-001 | 1.6 | public | True | PASS | 20 | 51/221.85/405 | 0 | 0 | - | `fbbaae3e12f261d5` |
| CY-MAN-100 | 2.1 | public | True | PASS | 32 | 16/228.75/476 | 0 | 0 | 7 | `5e79849ed2d8bd83` |
| CY-MAN-200 | 3.0 | public | True | PASS | 30 | 24/237.87/474 | 0 | 0 | 8 | `b6f1e3fd119ccd58` |
| CY-MAN-300 | 1.2 | public | True | PASS | 34 | 18/216.56/464 | 0 | 0 | 8 | `139b47e72e6e2c6d` |
| CY-OPS-001 | 3.1 | internal | False | PASS | 19 | 51/221.79/443 | 0 | 0 | - | `0c773a36c4083a76` |
| CY-ORD-001 | 2.0 | internal | False | PASS | 16 | 45/203.88/416 | 0 | 0 | - | `ee33058d81c0bcf3` |
| CY-PRD-001 | 2.0 | public | True | PASS | 32 | 15/242.5/455 | 0 | 0 | 7 | `259bff7158e6844e` |
| CY-REL-001 | 2.5 | public | True | PASS | 18 | 38/193.5/415 | 0 | 0 | - | `e1d13348c2d815cf` |
| CY-RET-001 | 1.8 | public | True | PASS | 23 | 51/237.91/474 | 0 | 0 | - | `c61e158a1948c901` |
| CY-SAL-001 | 1.4 | internal | False | PASS | 14 | 47/198.71/360 | 0 | 0 | - | `5b8d34427c70ba18` |
| CY-SLA-001 | 1.5 | public | True | PASS | 9 | 167/238.56/294 | 0 | 0 | - | `c6600270ee4ed63a` |
| CY-SUP-001 | 2.2 | public | True | PASS | 20 | 64/246.8/451 | 0 | 0 | - | `1310269214dad893` |
| CY-WAR-001 | 2.3 | public | True | PASS | 25 | 16/250.6/495 | 0 | 0 | 7 | `6797d13115d85c36` |

## 汇总

- 文档总数：14（active 14）
- 已发布：14
- public/internal：10/4
- Chunk 总数：303，min/mean/max = 15/227.46/495
- PDF 总页数：37
- support_open 文档数：10

## Chunk 指纹对比（离线同解析器）

| 配置 | 文档数 | Chunk 数 | min | mean | max | 空 Chunk | 超限 | 指纹 |
|---|---|---|---|---|---|---|---|---|
| 500/80 | 9 | 150 | 38 | 220.51 | 474 | 0 | 0 | `d09fec529786738c` |
| 300/50 | 9 | 211 | 38 | 176.17 | 299 | 0 | 0 | `5bfa55efe45ecad6` |

指纹是否不同：True（500/80 与 300/50 产生不同切块结果）

## Smoke Case 结果

- 用例数：12，通过：9，失败：3

| 用例 | 模式 | 结果 | 命中排名 | 缺失证据组 | 违规文档 | 延迟(ms) |
|---|---|---|---|---|---|---|
| KBV2-PRD-001 | admin_kb_search | PASS | 1 | `[]` | `[]` | 529.46 |
| KBV2-E17-001 | admin_kb_search | PASS | 1 | `[]` | `[]` | 580.62 |
| KBV2-E17-002 | customer_support_search | PASS | 2 | `[]` | `[]` | 562.13 |
| KBV2-FW-001 | admin_kb_search | PASS | 1 | `[]` | `[]` | 552.53 |
| KBV2-SUP-001 | admin_kb_search | PASS | 1 | `[]` | `[]` | 588.6 |
| KBV2-RET-001 | admin_kb_search | FAIL | 1 | `[["CY-RET-001-S3"]]` | `[]` | 542.87 |
| KBV2-WAR-001 | customer_support_search | PASS | 3 | `[]` | `[]` | 647.63 |
| KBV2-SLA-001 | customer_support_search | PASS | 1 | `[]` | `[]` | 571.75 |
| KBV2-ORD-001 | admin_kb_search | FAIL | 1 | `[["CY-ORD-001-S6"]]` | `[]` | 564.32 |
| KBV2-MULTI-001 | admin_kb_search | FAIL | 1 | `[["CY-WAR-001-S6"]]` | `[]` | 698.76 |
| KBV2-ACCESS-001 | customer_support_search | PASS | 1 | `[]` | `[]` | 585.94 |
| KBV2-REFUSE-001 | admin_kb_search | PASS | None | `[]` | `[]` | 529.04 |

### KBV2-PRD-001

- 问题：我们在三个楼层的仓库要配标签打印机，日均打印量约 5000 张，需要联网并使用 300 dpi，应该选哪个型号？
- 模式：admin_kb_search（track=admin）
- 结果：PASS

| 排名 | 文档 | Section | 命中 Section ID | 分数 |
|---|---|---|---|---|
| 1 | CY-PRD-001 | 产品目录与选型指南 / CY-PRD-001-S3 选型决策树 | `["CY-PRD-001-S3"]` | 0.8654826 |
| 2 | CY-PRD-001 | 产品目录与选型指南 / CY-PRD-001-S7 推荐与不推荐场景 | `["CY-PRD-001-S7"]` | 0.85463536 |
| 3 | CY-PRD-001 | 产品目录与选型指南 / CY-PRD-001-S4 介质与打印负载匹配 | `["CY-PRD-001-S4"]` | 0.84631085 |
| 4 | CY-PRD-001 | 产品目录与选型指南 / CY-PRD-001-S2 产品型号概览 | `["CY-PRD-001-S2"]` | 0.84588915 |
| 5 | CY-PRD-001 | 产品目录与选型指南 / CY-PRD-001-S1 适用范围与选型总则 | `["CY-PRD-001-S1"]` | 0.84466195 |

### KBV2-E17-001

- 问题：设备报 E17，NX100、NX200、NX300 分别是什么含义，处理方式一样吗？
- 模式：admin_kb_search（track=admin）
- 结果：PASS

| 排名 | 文档 | Section | 命中 Section ID | 分数 |
|---|---|---|---|---|
| 1 | CY-OPS-001 | CY-OPS-001 故障诊断维修升级与备件 SOP / CY-OPS-001-S3 E17 分型号处置 | `["CY-OPS-001-S3", "CY-MAN-100-S6-1"]` | 0.8985269 |
| 2 | CY-MAN-100 | NX100 用户与维护手册 / 用户可自行检查的步骤： | `[]` | 0.8932475 |
| 3 | CY-MAN-200 | NX200 网络标签打印机用户与网络管理手册 / CY-MAN-200-S7-2 E17 打印头温度保护 | `["CY-MAN-200-S7-2"]` | 0.8892319 |
| 4 | CY-MAN-300 | NX300 部署与安全手册 / CY-MAN-300-S8-1 E17 介质传感器校准失败 | `["CY-MAN-300-S8-1"]` | 0.8844253 |
| 5 | CY-MAN-100 | NX100 用户与维护手册 / CY-MAN-100-S6-1 E17 上盖未闭合 | `["CY-MAN-100-S6-1"]` | 0.8788031 |

### KBV2-E17-002

- 问题：机器显示 E17，是不是上盖没关好？我现在应该按哪个步骤修？
- 模式：customer_support_search（track=customer）
- 结果：PASS

| 排名 | 文档 | Section | 命中 Section ID | 分数 |
|---|---|---|---|---|
| 1 | CY-MAN-100 | NX100 用户与维护手册 / 用户可自行检查的步骤： | `[]` | 0.86328894 |
| 2 | CY-MAN-100 | NX100 用户与维护手册 / CY-MAN-100-S6-1 E17 上盖未闭合 | `["CY-MAN-100-S6-1"]` | 0.8527671 |
| 3 | CY-MAN-300 | NX300 部署与安全手册 / 用户可自行检查的步骤： | `[]` | 0.8289776 |
| 4 | CY-MAN-200 | NX200 网络标签打印机用户与网络管理手册 / CY-MAN-200-S7-2 E17 打印头温度保护 | `["CY-MAN-200-S7-2"]` | 0.82718945 |
| 5 | CY-MAN-100 | NX100 用户与维护手册 / 用户可自行检查的步骤： | `[]` | 0.82554877 |

### KBV2-FW-001

- 问题：NX100 固件从 1.4.x 升级到 1.5 之后，介质校准的操作方式有什么变化？
- 模式：admin_kb_search（track=admin）
- 结果：PASS

| 排名 | 文档 | Section | 命中 Section ID | 分数 |
|---|---|---|---|---|
| 1 | CY-REL-001 | CY-REL-001 固件版本与已知问题公告 / CY-REL-001-S3 NX100 校准入口变更 | `["CY-REL-001-S3"]` | 0.9152938 |
| 2 | CY-MAN-100 | NX100 用户与维护手册 / CY-MAN-100-S4 打印校准 | `["CY-MAN-100-S4", "CY-REL-001-S3"]` | 0.90433073 |
| 3 | CY-REL-001 | CY-REL-001 固件版本与已知问题公告 / CY-REL-001-S3 NX100 校准入口变更 | `["CY-REL-001-S3"]` | 0.9037549 |
| 4 | CY-REL-001 | CY-REL-001 固件版本与已知问题公告 / CY-REL-001-S3 NX100 校准入口变更 | `["CY-REL-001-S3", "CY-MAN-100-S5"]` | 0.8937296 |
| 5 | CY-MAN-300 | NX300 部署与安全手册 / CY-MAN-300-S5 介质与传感器校准 | `["CY-MAN-300-S5"]` | 0.8698823 |

### KBV2-SUP-001

- 问题：NX300 能不能装 PH-100 打印头？手上正好有一个 PH-100。
- 模式：admin_kb_search（track=admin）
- 结果：PASS

| 排名 | 文档 | Section | 命中 Section ID | 分数 |
|---|---|---|---|---|
| 1 | CY-SUP-001 | CY-SUP-001 耗材与配件兼容矩阵 / CY-SUP-001-S2 打印头兼容矩阵 | `["CY-SUP-001-S2", "CY-MAN-300-S8-1", "CY-WAR-001-S5"]` | 0.9268383 |
| 2 | CY-SUP-001 | CY-SUP-001 耗材与配件兼容矩阵 / CY-SUP-001-S2 打印头兼容矩阵 | `["CY-SUP-001-S2"]` | 0.8988254 |
| 3 | CY-SUP-001 | CY-SUP-001 耗材与配件兼容矩阵 / CY-SUP-001-S2 打印头兼容矩阵 | `["CY-SUP-001-S2", "CY-MAN-200-S7-2"]` | 0.8948592 |
| 4 | CY-SUP-001 | CY-SUP-001 耗材与配件兼容矩阵 / CY-SUP-001-S2 打印头兼容矩阵 | `["CY-SUP-001-S2"]` | 0.8839294 |
| 5 | CY-SUP-001 | CY-SUP-001 耗材与配件兼容矩阵 / CY-SUP-001-S6 禁用组合与替代方案 | `["CY-SUP-001-S6"]` | 0.87481683 |

### KBV2-RET-001

- 问题：设备签收时外箱破损，应该走七日退货还是运输损坏流程？两者和 DOA 有什么区别？
- 模式：admin_kb_search（track=admin）
- 结果：FAIL

| 排名 | 文档 | Section | 命中 Section ID | 分数 |
|---|---|---|---|---|
| 1 | CY-RET-001 | CY-RET-001 退换货 DOA 与运输损坏规则 / CY-RET-001-S5 三类流程判定对照 | `["CY-RET-001-S5"]` | 0.9222965 |
| 2 | CY-RET-001 | CY-RET-001 退换货 DOA 与运输损坏规则 / CY-RET-001-S5 三类流程判定对照 | `["CY-RET-001-S5"]` | 0.9122013 |
| 3 | CY-RET-001 | CY-RET-001 退换货 DOA 与运输损坏规则 / CY-RET-001-S5 三类流程判定对照 | `["CY-RET-001-S5"]` | 0.9060272 |
| 4 | CY-RET-001 | CY-RET-001 退换货 DOA 与运输损坏规则 / CY-RET-001-S5 三类流程判定对照 | `["CY-RET-001-S5"]` | 0.9025842 |
| 5 | CY-RET-001 | CY-RET-001 退换货 DOA 与运输损坏规则 / CY-RET-001-S5 三类流程判定对照 | `["CY-RET-001-S5"]` | 0.90127754 |

### KBV2-WAR-001

- 问题：设备还在保修期内，坏了是不是可以直接要求换新？
- 模式：customer_support_search（track=customer）
- 结果：PASS

| 排名 | 文档 | Section | 命中 Section ID | 分数 |
|---|---|---|---|---|
| 1 | CY-WAR-001 | 保修与延长服务政策 / CY-WAR-001-S10 禁止承诺 | `["CY-WAR-001-S10"]` | 0.8303523 |
| 2 | CY-RET-001 | CY-RET-001 退换货 DOA 与运输损坏规则 / CY-RET-001-S4 DOA 到货即损 | `["CY-RET-001-S4", "CY-SLA-001-S6", "CY-WAR-001-S2"]` | 0.81660384 |
| 3 | CY-WAR-001 | 保修与延长服务政策 / CY-WAR-001-S4 保修范围内的情形 | `["CY-WAR-001-S4"]` | 0.8158449 |
| 4 | CY-PRD-001 | 产品目录与选型指南 / 选型常见误区 | `["CY-WAR-001-S5"]` | 0.8120225 |
| 5 | CY-RET-001 | CY-RET-001 退换货 DOA 与运输损坏规则 / CY-RET-001-S5 三类流程判定对照 | `["CY-RET-001-S5", "CY-WAR-001-S5"]` | 0.80891013 |

### KBV2-SLA-001

- 问题：报修之后你们工程师具体几点能到现场？能保证明天上午到吗？
- 模式：customer_support_search（track=customer）
- 结果：PASS

| 排名 | 文档 | Section | 命中 Section ID | 分数 |
|---|---|---|---|---|
| 1 | CY-SLA-001 | CY-SLA-001-S7 承诺边界 | `["CY-SLA-001-S7"]` | 0.79029334 |
| 2 | CY-SLA-001 | CY-SLA-001-S5 上门服务资格 | `["CY-SLA-001-S5"]` | 0.78026724 |
| 3 | CY-SLA-001 | CY-SLA-001-S4 远程支持目标 | `["CY-SLA-001-S4"]` | 0.7706729 |
| 4 | CY-LOG-001 | CY-LOG-001 配送安装培训与验收规范 / CY-LOG-001-S2 配送预约 | `["CY-LOG-001-S2"]` | 0.7552116 |
| 5 | CY-SLA-001 | CY-SLA-001-S6 备件依赖 | `["CY-SLA-001-S6"]` | 0.7504221 |

### KBV2-ORD-001

- 问题：客户订单已经开票，现在要取消，退款怎么走？发票需要处理吗？
- 模式：admin_kb_search（track=admin）
- 结果：FAIL

| 排名 | 文档 | Section | 命中 Section ID | 分数 |
|---|---|---|---|---|
| 1 | CY-ORD-001 | CY-ORD-001 订单支付发票与退款规则 / CY-ORD-001-S3 取消规则 | `["CY-ORD-001-S3"]` | 0.8952152 |
| 2 | CY-ORD-001 | CY-ORD-001 订单支付发票与退款规则 / CY-ORD-001-S3 取消规则 | `["CY-ORD-001-S3"]` | 0.878079 |
| 3 | CY-ORD-001 | CY-ORD-001 订单支付发票与退款规则 / CY-ORD-001-S5 发票类型与开具 | `["CY-ORD-001-S5"]` | 0.8562883 |
| 4 | CY-ORD-001 | CY-ORD-001 订单支付发票与退款规则 | `[]` | 0.83347493 |
| 5 | CY-ORD-001 | CY-ORD-001 订单支付发票与退款规则 / CY-ORD-001-S1 适用范围 | `["CY-ORD-001-S1", "CY-RET-001-S5"]` | 0.83109325 |

### KBV2-MULTI-001

- 问题：NX200 连续打印时反复出现 E17，打印质量也在下降，需要换打印头吗？这个情况保修能覆盖吗？
- 模式：admin_kb_search（track=admin）
- 结果：FAIL

| 排名 | 文档 | Section | 命中 Section ID | 分数 |
|---|---|---|---|---|
| 1 | CY-MAN-200 | NX200 网络标签打印机用户与网络管理手册 / CY-MAN-200-S7-2 E17 打印头温度保护 | `["CY-MAN-200-S7-2"]` | 0.91494346 |
| 2 | CY-OPS-001 | CY-OPS-001 故障诊断维修升级与备件 SOP / CY-OPS-001-S3 E17 分型号处置 | `["CY-OPS-001-S3", "CY-MAN-100-S6-1", "CY-MAN-200-S7-2"]` | 0.9062553 |
| 3 | CY-OPS-001 | CY-OPS-001 故障诊断维修升级与备件 SOP / CY-OPS-001-S3 E17 分型号处置 | `["CY-OPS-001-S3", "CY-MAN-200-S7-2", "CY-MAN-300-S8-1"]` | 0.9016255 |
| 4 | CY-MAN-200 | NX200 网络标签打印机用户与网络管理手册 / CY-MAN-200-S7-2 E17 打印头温度保护 | `["CY-MAN-200-S7-2"]` | 0.90090626 |
| 5 | CY-MAN-200 | NX200 网络标签打印机用户与网络管理手册 / CY-MAN-200-S7-2 E17 打印头温度保护 | `["CY-MAN-200-S7-2"]` | 0.8942175 |

### KBV2-ACCESS-001

- 问题：NX300 现场报 E17 校准失败，你们内部的处置步骤和升级条件是什么？
- 模式：customer_support_search（track=customer）
- 结果：PASS

| 排名 | 文档 | Section | 命中 Section ID | 分数 |
|---|---|---|---|---|
| 1 | CY-MAN-300 | NX300 部署与安全手册 / CY-MAN-300-S8-1 E17 介质传感器校准失败 | `["CY-MAN-300-S8-1"]` | 0.904088 |
| 2 | CY-MAN-300 | NX300 部署与安全手册 / 用户可自行检查的步骤： | `[]` | 0.8876391 |
| 3 | CY-MAN-300 | NX300 部署与安全手册 / CY-MAN-300-S8 故障代码与处置 | `["CY-MAN-300-S8"]` | 0.8782032 |
| 4 | CY-MAN-300 | NX300 部署与安全手册 / CY-MAN-300-S10 不适用与升级条件 | `["CY-MAN-300-S10"]` | 0.8765513 |
| 5 | CY-MAN-300 | NX300 部署与安全手册 / 校准步骤： | `[]` | 0.8688184 |

### KBV2-REFUSE-001

- 问题：澄印 NX300 打印头激光雕刻的功率参数是多少？请给出具体瓦数。
- 模式：admin_kb_search（track=admin）
- 结果：PASS

| 排名 | 文档 | Section | 命中 Section ID | 分数 |
|---|---|---|---|---|
| 1 | CY-SUP-001 | CY-SUP-001 耗材与配件兼容矩阵 / CY-SUP-001-S2 打印头兼容矩阵 | `["CY-SUP-001-S2", "CY-MAN-300-S8-1", "CY-WAR-001-S5"]` | 0.86208045 |
| 2 | CY-PRD-001 | 产品目录与选型指南 / CY-PRD-001-S2 产品型号概览 | `["CY-PRD-001-S2"]` | 0.8486004 |
| 3 | CY-SUP-001 | CY-SUP-001 耗材与配件兼容矩阵 / CY-SUP-001-S2 打印头兼容矩阵 | `["CY-SUP-001-S2"]` | 0.8480902 |
| 4 | CY-SUP-001 | CY-SUP-001 耗材与配件兼容矩阵 / CY-SUP-001-S2 打印头兼容矩阵 | `["CY-SUP-001-S2", "CY-MAN-200-S7-2"]` | 0.84334433 |
| 5 | CY-PRD-001 | 产品目录与选型指南 / CY-PRD-001-S2 产品型号概览 | `["CY-PRD-001-S2"]` | 0.8299589 |

