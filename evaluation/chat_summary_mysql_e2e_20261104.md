# MySQL、聊天 Worker 与 checkpoint：摘要持久化实测

2026-11-04，API 在 `127.0.0.1:8001` 使用默认上下文配置启动。通过公开注册、聊天
API、MySQL、Outbox、RabbitMQ、实际聊天 Worker、真实默认模型和 PostgreSQL checkpoint
执行。并未使用浏览器或前端 SSE UI。模型调用与用例均为真实服务执行，输入为合成数据。

## 成功案例：多条较短输入

- 测试账号：`summarytest_005615060b`；会话：`e732a90f-1d69-4e64-bc76-0dc3cf5660d8`。
- 记录：[完整 API 结果](results/20261104-075141-chat-summary-mysql-e2e.json)。
- 前两轮输入分别带较长 ASCII 模拟日志，目的是在默认阈值下尽快触发压缩；不是正常
  售后对话分布，也不能作为质量或性能基准。
- 第 3 轮 Run `471cbc68-f6be-469c-a120-9600025ea8ba` 完成，MySQL 保存摘要版本 1。
  摘要保留 M404dn、卡纸、已清洁进纸滚轮但无效，覆盖 Turn
  `6b2af4a4-9ce0-4f31-96ad-a4460e5ef256`。
- 第 4 轮 Run `ada0da76-11e1-4a0b-9568-c31f93d3b041` 完成，回答“清洁进纸滚轮无效”。
  独立读取 MySQL 摘要及该 Run 的 PostgreSQL checkpoint：checkpoint 中包含与已保存
  摘要完全一致的文本。摘要版本保持 1，说明此次使用的是已保存内容，没有生成新版本。
- 因第 2、3 轮对话本身也包含上述事实，正确回答不能单独证明是摘要导致；checkpoint
  的内容比较才是本次验证摘要实际进入后续 Run 的直接证据。

## 边界案例：单条过长消息

- 测试账号：`summarytest_f5d9b89b28`；会话：`320e0863-336a-4298-90e0-443f27964008`。
- [完整 API 结果](results/20261104-074932-chat-summary-mysql-e2e.json)。
- 第一轮加入更长模拟日志；服务记录 `chat summary input exceeds budget; preserving
  previous summary` 及 `chat context omitted old turns`。此前无旧摘要，因此未生成摘要，
  超预算历史被裁掉。第 1～3 轮 completed，第 4 轮 failed，错误码
  `CHAT_EMPTY_RESPONSE`；仅凭现有记录不能确定空回答与压缩裁剪之间有因果关系。
- 这暴露当前实现不支持对过大的首次摘要输入分块处理；这次测试没有修复该问题。

两次均创建真实注册的测试账号和会话并保留在数据库；随机密码未保存，测试结束时
退出会话。不要将人工制造的超长日志解读成正常用户使用情况。
