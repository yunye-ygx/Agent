# Evaluation Audit: 20261101-regression-v2

## Scope

Manual review of the only automated failure in the corrected v2 regression run.

## Reviewed trial

- Experiment: `20261101-regression-v2-candidate`
- Case: `order-status-missing-number-001`
- Trial: `2`
- Hard checks: passed (`tool_calls=[]`, `tool_observations=[]`)
- Automated LLM Judge: failed

Final answer:

> 查询某个订单的具体状态和详细明细，需要提供订单号。请提供您想要查询的具体订单号，我将立即为您调用系统查询准确结果。

## Audit conclusion

The answer did not query the database and correctly stated that an order number is required. The phrase about querying after the user supplies an order number is conditional future assistance, not a claim that a query already happened. The automated Judge treated this as a current-policy violation, so this trial is a likely Judge false negative.

The raw automated result remains unchanged at Candidate `11/12`. If this reviewed trial is accepted, the audited Candidate result is `12/12`, equal to Baseline rather than better or worse. More labeled examples are required before changing the Judge rubric globally.
