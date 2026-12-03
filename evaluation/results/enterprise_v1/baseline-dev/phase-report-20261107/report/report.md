# 企业评测结果（离线读取）

报告状态：REPORT_GENERATED
Ground Truth：FROZEN；accepted=40/40。
Judge：WAITING_HUMAN_LABELS_AND_VALIDATION。

## 计数与分母

|范围|planned|attempted|executed|graded|pass|fail|execution_error|grading_error|not_run|
|---|---|---|---|---|---|---|---|---|---|
|新40题|240|72|70|14|0|14|2|56|168|
|原4题回归|24|0|0|0|0|0|0|0|24|

业务通过率=pass/(pass+fail)，执行错误率=execution_error/attempted，评分覆盖率=graded/executed；分母0为null。

优化结论：not_comparable。没有可比数据不能判断dev/holdout是否改善、退化或值得扩大实验。

## 分类、逐题、检索、时长与成本

完整数据及每条证据路径见 summary.json；不完整向量不会填 all_3_pass=true。
固定Query检索与Agent自主检索分开保存；边界空证据相关性指标为null。
时长/Token/成本均带n/coverage，缺失值不是0；工具/检索/选择耗时嵌套，不能相加。

```json
{
  "timing": {
    "wall": {
      "n": 72,
      "expected": 72,
      "coverage": 1.0,
      "p50": 15657.543599954806,
      "p95": 30723.493665049322,
      "method": "linear interpolation; descriptive small-sample percentiles"
    },
    "judge_wall": {
      "n": 0,
      "expected": 0,
      "coverage": null,
      "p50": null,
      "p95": null,
      "method": "linear interpolation; descriptive small-sample percentiles"
    },
    "judge_model": {
      "n": 0,
      "expected": 0,
      "coverage": null,
      "p50": null,
      "p95": null,
      "method": "linear interpolation; descriptive small-sample percentiles"
    },
    "model": {
      "n": 145,
      "expected": 145,
      "coverage": 1.0,
      "p50": 7186.80869997479,
      "p95": 18552.274560043585,
      "method": "linear interpolation; descriptive small-sample percentiles"
    },
    "tool": {
      "n": 77,
      "expected": 77,
      "coverage": 1.0,
      "p50": 546.6922998894006,
      "p95": 922.5529399700464,
      "method": "linear interpolation; descriptive small-sample percentiles"
    },
    "retrieval": {
      "n": 62,
      "expected": 62,
      "coverage": 1.0,
      "p50": 555.3947000298649,
      "p95": 865.0290948571635,
      "method": "linear interpolation; descriptive small-sample percentiles"
    },
    "selection": {
      "n": 62,
      "expected": 62,
      "coverage": 1.0,
      "p50": 0.004049972631037235,
      "p95": 0.007689942140132188,
      "method": "linear interpolation; descriptive small-sample percentiles"
    },
    "note": "tool/retrieval/selection are nested in target wall; do not sum nested intervals"
  },
  "cost": {
    "agent": {
      "requests_observed": 153,
      "usage_observed_requests": 151,
      "usage_coverage": 0.9869281045751634,
      "cost_coverage": 0.0,
      "input_tokens_known": 371133,
      "output_tokens_known": 98106,
      "known_subtotal": null,
      "cost": null,
      "status": "unknown",
      "currency": null
    },
    "judge": {
      "requests_observed": 0,
      "usage_observed_requests": 0,
      "usage_coverage": null,
      "cost_coverage": null,
      "input_tokens_known": null,
      "output_tokens_known": null,
      "known_subtotal": null,
      "cost": null,
      "status": "unknown",
      "currency": null
    },
    "embedding": {
      "requests_observed": 89,
      "usage_observed_requests": 0,
      "usage_coverage": 0.0,
      "cost_coverage": 0.0,
      "input_tokens_known": null,
      "output_tokens_known": null,
      "known_subtotal": null,
      "cost": null,
      "status": "unknown",
      "currency": null
    },
    "price_source": null
  }
}
```

分策略/划分/场景与额外调用的资源明细见 summary.json 的 performance_groups；冒烟不混入正式时长分布。

## 改善、退化与无法比较

见comparison.json / comparison.md，失败记录和不可比项均保留。

## 限制

- 40 synthetic business tasks, three trials: descriptive small experiment, not production SLA
- missing Judge grades are grading_error/pending, never task pass or business fail
- unknown prices/usage/internal embedding retries remain unknown; no local character-count billing
- no browser/HTTP-SSE/MQ/write-operation evaluation
- Candidate changes candidate budget plus section selection together; cannot attribute separately
