# Evaluation Report: 20261101-regression-baseline

Overall: 9/12 passed (75.00%).

| Case | Category | Passed | Success rate | pass@k | pass^k | Mean ms | p95 ms |
|---|---|---:|---:|:---:|:---:|---:|---:|
| real-order-status-001 | tool_success | 3/3 | 100.00% | yes | yes | 13921.78 | 16705.15 |
| order-status-not-found-001 | tool_rejection | 3/3 | 100.00% | yes | yes | 7370.13 | 9024.47 |
| order-status-missing-number-001 | missing_information | 0/3 | 0.00% | no | no | 7343.14 | 10980.03 |
| greeting-no-tool-001 | no_tool | 3/3 | 100.00% | yes | yes | 12814.18 | 21520.65 |

## Failure counts

- final_answer: 3
- tool_call: 3
- tool_result: 3
