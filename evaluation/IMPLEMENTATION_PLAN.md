# Agent Evaluation Suite Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the handwritten evaluation MVP with a reusable dataset, multi-trial execution, persisted reports, and baseline/candidate regression comparison.

**Architecture:** Keep all new evaluation code under `evaluation/`. A validated case model describes expected tool behavior, observation evidence, and final-answer rubric. A sequential runner reuses the production Agent/ToolRuntime, writes one JSONL record per trial, produces aggregate JSON/Markdown reports, and compares two experiment summaries.

**Tech Stack:** Python 3.11, Pydantic, LangChain/LangGraph production agent, pytest, JSONL/JSON/Markdown.

---

### Task 1: Dataset and generic case grading

**Files:**
- Create: `evaluation/dataset.py`
- Modify: `evaluation/llm_judge.py`
- Modify: `evaluation/real_case_eval.py`
- Create: `evaluation/tests/test_dataset.py`
- Create: `evaluation/tests/test_case_grading.py`

- [x] Write failing tests proving the dataset contains four unique cases: successful order lookup, missing order, missing order number, and greeting.
- [x] Write failing tests for exact-tool, expected-rejection, and no-tool hard checks.
- [x] Run the focused tests and confirm they fail because the dataset and generic grader do not exist.
- [x] Implement validated case models, recursive expected-data matching, and case-aware LLM Judge evidence.
- [x] Run focused tests and the existing evaluation regression suite.

### Task 2: Multi-case, multi-trial runner and JSONL evidence

**Files:**
- Create: `evaluation/batch_eval.py`
- Create: `evaluation/tests/test_batch_eval.py`

- [x] Write failing tests proving every case runs exactly `k` times, trial indexes are stable, failures are isolated, and records are written as JSONL.
- [x] Run the focused test and confirm the runner API is missing.
- [x] Implement sequential trial execution with an injectable executor and a real production-agent executor.
- [x] Run focused and full evaluation tests.

### Task 3: Metrics and human-readable report

**Files:**
- Create: `evaluation/reporting.py`
- Create: `evaluation/tests/test_reporting.py`

- [x] Write failing tests for overall/per-case pass rates, all-pass (`pass^k`), any-pass (`pass@k`), latency, and failure-reason counts.
- [x] Implement JSON summary and Markdown rendering without adding UI or database tables.
- [x] Run focused and full evaluation tests.

### Task 4: Regression comparison

**Files:**
- Create: `evaluation/comparison.py`
- Create: `evaluation/tests/test_comparison.py`

- [x] Write failing tests for improved, regressed, and unchanged cases plus overall delta.
- [x] Implement comparison JSON and Markdown rendering.
- [x] Run focused and full evaluation tests.

### Task 5: End-to-end CLI, documentation, and real experiments

**Files:**
- Create: `evaluation/run_suite.py`
- Modify: `evaluation/README.md`

- [x] Add a CLI that runs baseline and an evaluation-only candidate system instruction with three trials per case.
- [x] Persist trial JSONL, summary JSON/Markdown, and comparison JSON/Markdown under `evaluation/results/`.
- [x] Run the complete automated test suite.
- [x] Run the real baseline experiment (`4 cases × 3 trials`).
- [x] Run the real candidate experiment (`4 cases × 3 trials`).
- [x] Generate and inspect the comparison report, then report exact results and example failures.
