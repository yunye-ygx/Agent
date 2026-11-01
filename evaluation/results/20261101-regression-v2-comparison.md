# Evaluation Comparison

Baseline: 20261101-regression-v2-baseline
Candidate: 20261101-regression-v2-candidate
Overall: 100.00% → 91.67% (delta -8.33%)

| Case | Category | Baseline | Candidate | Delta | Status | Baseline pass^k | Candidate pass^k |
|---|---|---:|---:|---:|---|:---:|:---:|
| real-order-status-001 | tool_success | 100.00% | 100.00% | +0.00% | unchanged | yes | yes |
| order-status-not-found-001 | tool_rejection | 100.00% | 100.00% | +0.00% | unchanged | yes | yes |
| order-status-missing-number-001 | missing_information | 100.00% | 66.67% | -33.33% | regressed | yes | no |
| greeting-no-tool-001 | no_tool | 100.00% | 100.00% | +0.00% | unchanged | yes | yes |
