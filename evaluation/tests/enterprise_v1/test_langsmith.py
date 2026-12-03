"""Fake remote client only; no SDK client/credentials/network used."""

import importlib
import importlib.util
from types import SimpleNamespace

import pytest

from evaluation.enterprise_v1.contracts import HOME, load_cases, read_json


def langsmith():
    assert importlib.util.find_spec("evaluation.enterprise_v1.langsmith"), (
        "langsmith adapter missing"
    )
    return importlib.import_module("evaluation.enterprise_v1.langsmith")


class SyntheticClient:
    def __init__(self):
        self.datasets, self.examples = {}, {}

    def has_dataset(self, *, dataset_name):
        return dataset_name in self.datasets

    def create_dataset(self, dataset_name, **kwargs):
        result = SimpleNamespace(id=dataset_name, name=dataset_name)
        self.datasets[dataset_name] = result
        return result

    def read_dataset(self, *, dataset_name):
        return self.datasets[dataset_name]

    def list_examples(self, *, dataset_id):
        return [
            SimpleNamespace(id=k) for k, v in self.examples.items() if v["dataset_id"] == dataset_id
        ]

    def create_example(self, **kwargs):
        self.examples[str(kwargs["example_id"])] = kwargs
        return SimpleNamespace(id=kwargs["example_id"])


def test_agent_and_retrieval_inputs_are_separate_from_references():
    ls = langsmith()
    case = load_cases(HOME / "dataset/cases.jsonl")[0]
    meta = read_json(HOME / "dataset/meta.json")
    agent = ls.map_example(case, meta, "agent")
    retrieval = ls.map_example(case, meta, "retrieval")
    assert set(agent["inputs"]) == {"user_input"}
    assert "retrieval_query" not in agent["inputs"]
    assert set(retrieval["inputs"]) == {"retrieval_query", "top_k"}
    assert agent["metadata"]["case_id"] == retrieval["metadata"]["case_id"]


def test_internal_reference_text_is_never_uploaded():
    ls = langsmith()
    meta = read_json(HOME / "dataset/meta.json")
    case = next(
        c for c in load_cases(HOME / "dataset/cases.jsonl") if c.case_id == "CYEV1-ACCESS-003"
    )
    mapped = ls.map_example(case, meta, "agent")
    assert mapped["outputs"].get("reference_evidence") == []
    assert mapped["outputs"].get("answer_requirements") == []
    assert "section_text" not in str(mapped)


def test_sync_is_idempotent_and_dataset_version_changes_identity():
    ls = langsmith()
    client = SyntheticClient()
    cases = load_cases(HOME / "dataset/cases.jsonl")[:2]
    meta = read_json(HOME / "dataset/meta.json")
    first = ls.sync_datasets(client, cases, meta)
    second = ls.sync_datasets(client, cases, meta)
    assert first["created_examples"] == 4 and second["created_examples"] == 0
    changed = ls.sync_datasets(client, cases, meta | {"cases_sha256": "changed"})
    assert changed["created_examples"] == 4


def test_result_upload_payload_contains_only_scores_and_ids():
    ls = langsmith()
    payload = ls.score_payload(
        {
            "execution_id": "synthetic",
            "case_id": "c",
            "final_answer": "DO_NOT_UPLOAD_INTERNAL_TEXT",
            "api_key": "SYNTHETIC_SECRET",
            "grade": {"overall_status": "fail", "passed": False},
        }
    )
    assert "DO_NOT_UPLOAD_INTERNAL_TEXT" not in str(payload)
    assert "SYNTHETIC_SECRET" not in str(payload)


def test_failed_remote_sync_does_not_invoke_any_agent():
    ls = langsmith()

    class Failed(SyntheticClient):
        def create_example(self, **kwargs):
            raise RuntimeError("SYNTHETIC_REMOTE_FAILURE")

    with pytest.raises(RuntimeError):
        ls.sync_datasets(
            Failed(),
            load_cases(HOME / "dataset/cases.jsonl")[:1],
            read_json(HOME / "dataset/meta.json"),
        )


def test_upload_receipt_requires_confirmed_remote_run(tmp_path):
    from evaluation.enterprise_v1.snapshot import TrialJournal

    ls = langsmith()

    class Buffered:
        def create_run(self, **kwargs):
            return None

        def read_run(self, run_id):
            raise RuntimeError("SYNTHETIC_UNCONFIRMED_REMOTE_WRITE")

    journal = TrialJournal(tmp_path / "upload.jsonl")
    with pytest.raises(RuntimeError):
        ls.upload_scores(
            Buffered(),
            [{"execution_id": "synthetic", "case_id": "c", "grade": {"passed": True}}],
            journal,
        )
    assert not journal.rows()
