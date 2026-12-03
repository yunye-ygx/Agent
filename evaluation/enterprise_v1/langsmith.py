"""Explicit, optional remote views. Agent targets and restricted text are never uploaded."""

from __future__ import annotations

from uuid import NAMESPACE_URL, uuid5

from .snapshot import digest


def create_remote_client():
    from functools import partial

    from langsmith import Client

    from evaluation.langsmith_common import create_langsmith_client

    return create_langsmith_client(client_factory=partial(Client, auto_batch_tracing=False))


def map_example(case, meta, view):
    if view not in ("agent", "retrieval"):
        raise ValueError("unknown remote view")
    public = {e["section_id"]: e for e in meta["evidence_index"] if e["visibility"] == "public"}
    evidence = [
        {k: public[s][k] for k in ("document_id", "section_id", "heading", "excerpt")}
        for s in dict.fromkeys(e.section_id for e in case.gold_evidence)
        if s in public
    ]
    requirements = [
        r.model_dump() for r in case.answer_requirements if set(r.evidence_ids) <= set(public)
    ]
    version = meta["cases_sha256"]
    inputs = (
        {"user_input": case.input}
        if view == "agent"
        else {"retrieval_query": case.retrieval_query, "top_k": 5}
    )
    return {
        "example_id": str(uuid5(NAMESPACE_URL, f"chengyin:{version}:{view}:{case.case_id}")),
        "inputs": inputs,
        "outputs": {
            "expected_behavior": case.expected_behavior,
            "required_evidence_groups": case.required_evidence_groups,
            "reference_evidence": evidence,
            "answer_requirements": requirements,
        },
        "metadata": {
            "case_id": case.case_id,
            "split": case.split,
            "source": case.source.model_dump(),
            "dataset_sha256": version,
            "dataset_version": meta["dataset_version"],
            "view": view,
            "principal_profile": "customer",
            "restricted_text_uploaded": False,
        },
    }


def sync_datasets(client, cases, meta):
    created, datasets = 0, []
    for view in ("retrieval", "agent"):
        name = f"chengyin-customer-{view}-v1-{meta['cases_sha256'][:16]}"
        dataset = (
            client.read_dataset(dataset_name=name)
            if client.has_dataset(dataset_name=name)
            else (
                client.create_dataset(
                    dataset_name=name, description="Enterprise eval v1: versioned public-only view"
                )
            )
        )
        existing = {str(e.id) for e in client.list_examples(dataset_id=dataset.id)}
        for case in cases:
            payload = map_example(case, meta, view)
            if payload["example_id"] not in existing:
                client.create_example(dataset_id=dataset.id, **payload)
                existing.add(payload["example_id"])
                created += 1
        datasets.append({"id": str(dataset.id), "name": name, "view": view})
    return {
        "created_examples": created,
        "datasets": datasets,
        "note": "inputs/references isolated; no actual Agent run or Experiment created by sync",
    }


def score_payload(row):
    grade = row.get("grade") or {}
    return {
        "execution_id": row["execution_id"],
        "case_id": row["case_id"],
        "overall_status": grade.get("overall_status"),
        "passed": grade.get("passed"),
        "strategy_id": row.get("strategy_id"),
        "trial_index": row.get("trial_index"),
        "dataset_sha256": row.get("dataset_sha256"),
        "judge_sha256": row.get("judge_sha256"),
        "local_evidence_only": True,
    }


def upload_scores(client, rows, journal):
    """No replay of targets. SDK run outputs contain scores/IDs only, never tool/reference text."""
    from datetime import UTC, datetime

    uploaded = 0
    for row in rows:
        payload = score_payload(row)
        event_id = digest(payload)
        if (event_id,) in journal._keys:
            continue
        remote_id = uuid5(NAMESPACE_URL, "chengyin-result:" + event_id)
        # Local grade export is a completed chain marker, not a fabricated LLM execution.
        client.create_run(
            id=remote_id,
            name="enterprise-v1-local-grade-export",
            run_type="chain",
            inputs={"case_id": payload["case_id"]},
            outputs=payload,
            start_time=datetime.now(UTC),
            end_time=datetime.now(UTC),
            project_name="chengyin-enterprise-v1-local-grade-exports",
            extra={"metadata": {"export_only": True, "target_reexecuted": False}},
        )
        # create_run can queue writes. A returned None is not evidence of remote success.
        remote = client.read_run(remote_id)
        if str(remote.id) != str(remote_id):
            raise RuntimeError("remote upload not confirmed")
        journal.append(
            {
                "event_id": event_id,
                "remote_run_id": str(remote_id),
                "status": "uploaded_scores_only",
            }
        )
        uploaded += 1
    return {
        "uploaded": uploaded,
        "experiment_url": None,
        "note": "SDK returned no Experiment URL; none is invented; local evidence remains authoritative",
    }
