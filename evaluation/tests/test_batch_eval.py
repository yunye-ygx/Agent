import importlib
import json

import pytest

from evaluation.dataset import EVALUATION_CASES


@pytest.mark.asyncio
async def test_batch_runner_executes_every_case_for_each_trial_and_writes_jsonl(
    tmp_path,
) -> None:
    batch = importlib.import_module("evaluation.batch_eval")
    calls = []

    async def trial_executor(case, trial_index):
        calls.append((case.case_id, trial_index))
        return {
            "grade": {"passed": True, "score": 100, "criteria": []},
            "latency_ms": float(trial_index * 10),
        }

    output_path = tmp_path / "trials.jsonl"
    records = await batch.run_experiment(
        cases=EVALUATION_CASES[:2],
        trials_per_case=3,
        experiment_name="test-baseline",
        trial_executor=trial_executor,
        output_path=output_path,
    )

    assert calls == [
        (EVALUATION_CASES[0].case_id, 1),
        (EVALUATION_CASES[0].case_id, 2),
        (EVALUATION_CASES[0].case_id, 3),
        (EVALUATION_CASES[1].case_id, 1),
        (EVALUATION_CASES[1].case_id, 2),
        (EVALUATION_CASES[1].case_id, 3),
    ]
    assert len(records) == 6
    assert records[0]["experiment_name"] == "test-baseline"
    assert records[0]["case_id"] == EVALUATION_CASES[0].case_id
    assert records[0]["trial_index"] == 1
    persisted = [json.loads(line) for line in output_path.read_text("utf-8").splitlines()]
    assert persisted == records


@pytest.mark.asyncio
async def test_batch_runner_isolates_one_trial_failure_and_continues(tmp_path) -> None:
    batch = importlib.import_module("evaluation.batch_eval")

    async def trial_executor(case, trial_index):
        if trial_index == 2:
            raise RuntimeError("temporary model failure")
        return {
            "grade": {"passed": True, "score": 100, "criteria": []},
            "latency_ms": 5.0,
        }

    records = await batch.run_experiment(
        cases=EVALUATION_CASES[:1],
        trials_per_case=3,
        experiment_name="failure-isolation",
        trial_executor=trial_executor,
        output_path=tmp_path / "trials.jsonl",
    )

    assert len(records) == 3
    assert [record["grade"]["passed"] for record in records] == [True, False, True]
    assert records[1]["error"] == {
        "type": "RuntimeError",
        "message": "temporary model failure",
    }
