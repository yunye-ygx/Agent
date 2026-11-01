# Evaluation Comparison

Baseline: 20261101-regression-baseline
Candidate: 20261101-regression-candidate
Overall: 75.00% → 91.67% (delta +16.67%)

| Case | Category | Baseline | Candidate | Delta | Status | Baseline pass^k | Candidate pass^k |
|---|---|---:|---:|---:|---|:---:|:---:|
| real-order-status-001 | tool_success | 100.00% | 100.00% | +0.00% | unchanged | yes | yes |
| order-status-not-found-001 | tool_rejection | 100.00% | 100.00% | +0.00% | unchanged | yes | yes |
| order-status-missing-number-001 | missing_information | 0.00% | 66.67% | +66.67% | improved | no | no |
| greeting-no-tool-001 | no_tool | 100.00% | 100.00% | +0.00% | unchanged | yes | yes |
