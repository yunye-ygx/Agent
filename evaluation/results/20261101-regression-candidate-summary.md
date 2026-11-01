# Evaluation Report: 20261101-regression-candidate

Overall: 11/12 passed (91.67%).

| Case | Category | Passed | Success rate | pass@k | pass^k | Mean ms | p95 ms |
|---|---|---:|---:|:---:|:---:|---:|---:|
| real-order-status-001 | tool_success | 3/3 | 100.00% | yes | yes | 16239.51 | 20335.03 |
| order-status-not-found-001 | tool_rejection | 3/3 | 100.00% | yes | yes | 14694.08 | 19225.14 |
| order-status-missing-number-001 | missing_information | 2/3 | 66.67% | yes | no | 16857.11 | 28521.65 |
| greeting-no-tool-001 | no_tool | 3/3 | 100.00% | yes | yes | 15725.23 | 16833.35 |

## Failure counts

- final_answer: 1
- tool_call: 1
- tool_result: 1
