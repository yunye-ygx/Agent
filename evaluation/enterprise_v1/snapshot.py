"""Read-only publication snapshots and append-only campaign accounting."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from .contracts import MANIFEST, ROOT, RunBudget, file_sha256, json_text, read_json, write_new


def digest(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def endpoint_fingerprint(url):
    parsed = urlsplit(url or "")
    return digest(
        {"scheme": parsed.scheme, "host": parsed.hostname, "port": parsed.port, "path": parsed.path}
    )


def build_snapshot(documents, *, manifest, model_metadata, environment, git) -> dict:
    by_hash = {d["sha256"]: d for d in manifest["documents"]}
    rows = []
    fields = (
        "document_id",
        "filename",
        "file_hash",
        "document_status",
        "kb_status",
        "support_open",
        "active_run_id",
        "version_no",
        "published_at",
        "artifacts_available",
        "run_document_id",
        "run_status",
    )
    for raw in documents:
        row = {k: raw.get(k) for k in fields}
        entry = by_hash.get(row["file_hash"])
        row["business_document_id"] = entry["document_id"] if entry else None
        row["visibility"] = entry["visibility"] if entry else "legacy"
        row["corpus_version"] = entry["version"] if entry else None
        row["embedding"] = {k: (raw.get("embedding") or {}).get(k) for k in ("model", "dimension")}
        row["embedding"]["endpoint_sha256"] = endpoint_fingerprint(
            (raw.get("embedding") or {}).get("base_url")
        )
        row["customer_searchable"] = bool(
            row["support_open"]
            and row["document_status"] == "ACTIVE"
            and row["kb_status"] == "ACTIVE"
            and row["active_run_id"]
            and row["run_document_id"] == row["document_id"]
            and row["run_status"] == "SUCCESS"
            and row["artifacts_available"]
            and row["published_at"]
        )
        rows.append(row)
    return {
        "schema_version": 1,
        "documents": sorted(rows, key=lambda r: r["document_id"]),
        "model": {
            k: model_metadata.get(k)
            for k in (
                "model",
                "provider",
                "endpoint_sha256",
                "temperature",
                "max_tokens",
                "max_retries",
            )
        },
        "environment": {k: environment.get(k) for k in ("database", "index")},
        "git": {k: git.get(k) for k in ("commit", "dirty")},
    }


def chat_defaults_statement(*columns):
    """Match the application's independent Chat / Rerank default groups."""
    from sqlalchemy import select

    from app.db.mysql_models import ModelConfiguration

    return select(*columns).where(
        ModelConfiguration.is_default.is_(True), ModelConfiguration.provider_key != "rerank"
    )


async def capture_chat_identity(session_factory) -> dict:
    """Project non-secret fields only; never serialize a connection configuration."""
    from app.db.mysql_models import ModelConfiguration

    async with session_factory() as session:
        configs = list(
            (
                await session.execute(
                    chat_defaults_statement(
                        ModelConfiguration.chat_model,
                        ModelConfiguration.provider_key,
                        ModelConfiguration.base_url,
                    )
                )
            ).all()
        )
    if len(configs) != 1:
        raise ValueError("default chat model missing or ambiguous")
    return {
        "model": configs[0][0],
        "provider": configs[0][1],
        "endpoint_sha256": endpoint_fingerprint(configs[0][2]),
        "max_tokens": 4096,
        "max_retries": 0,
    }


async def capture_snapshot(*, model_metadata=None, session_factory=None) -> dict:
    """Select only required DB columns. No model config objects/credentials are logged."""
    from sqlalchemy import select

    from app.chat.agent import SYSTEM_PROMPT
    from app.core.config import settings
    from app.db.mysql_models import Document, Generation, KnowledgeBase
    from app.db.mysql_session import AsyncSessionFactory
    from app.tools.catalog import TOOL_SPECS

    factory = session_factory or AsyncSessionFactory
    async with factory() as session:
        statement = (
            select(
                Document.id.label("document_id"),
                Document.filename,
                Document.file_hash,
                Document.status.label("document_status"),
                Document.support_open,
                Document.active_run_id,
                KnowledgeBase.status.label("kb_status"),
                Generation.document_id.label("run_document_id"),
                Generation.version_no,
                Generation.status.label("run_status"),
                Generation.published_at,
                Generation.artifacts_available,
                Generation.config_snapshot,
            )
            .join(KnowledgeBase, KnowledgeBase.id == Document.knowledge_base_id)
            .outerjoin(Generation, Generation.id == Document.active_run_id)
        )
        raw = [dict(row) for row in (await session.execute(statement)).mappings()]
    if model_metadata is None:
        model_metadata = await capture_chat_identity(factory)
    for row in raw:
        config = row.pop("config_snapshot") or {}
        row["embedding"] = config.get("embedding", {})
        for key in ("document_status", "kb_status", "run_status"):
            row[key] = getattr(row[key], "value", row[key])
        if row["published_at"] is not None:
            row["published_at"] = row["published_at"].isoformat()
    git = {}
    for name, args in (("commit", ["rev-parse", "HEAD"]), ("dirty", ["status", "--porcelain"])):
        result = await asyncio.to_thread(
            subprocess.run, ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
        )
        git[name] = bool(result.stdout.strip()) if name == "dirty" else result.stdout.strip()
    snapshot = build_snapshot(
        raw,
        manifest=read_json(MANIFEST),
        model_metadata=model_metadata,
        environment={
            "database": digest([settings.mysql_host, settings.mysql_port, settings.mysql_database]),
            "index": settings.elasticsearch_index
            + ":"
            + endpoint_fingerprint(settings.elasticsearch_url),
        },
        git=git,
    )
    snapshot.update(
        manifest_sha256=file_sha256(MANIFEST),
        prompt_sha256=hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        tool_schema_sha256=digest(
            [
                {
                    "name": s.name,
                    "effect": s.effect,
                    "permission": s.permission,
                    "schema": s.arguments_model.model_json_schema(),
                    "description": s.description,
                }
                for s in TOOL_SPECS
                if s.effect == "read"
            ]
        ),
    )
    return snapshot


def compare_snapshots(before: dict, after: dict) -> dict:
    fields = (
        "documents",
        "model",
        "environment",
        "manifest_sha256",
        "prompt_sha256",
        "tool_schema_sha256",
    )
    changed = [k for k in fields if before.get(k) != after.get(k)]
    return {
        "valid": not changed,
        "changed_fields": changed,
        "status": "INVALIDATED_BY_SNAPSHOT_DRIFT" if changed else "SNAPSHOT_STABLE",
    }


class BudgetStopped(RuntimeError):
    pass


class AlreadyClaimed(RuntimeError):
    """Request may already have incurred cost; never silently replay it."""


class TrialJournal:
    """Append and fsync. Preserve damaged tails in place and in a quarantine copy."""

    def __init__(self, path: Path):
        self.path = path
        self.recovery_warnings = []
        self._rows = []
        self._keys = set()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = path.read_bytes() if path.exists() else b""
        offset = 0
        lines = data.splitlines(keepends=True)
        for number, line in enumerate(lines):
            tag = hashlib.sha256(line.rstrip(b"\r\n")).hexdigest()
            quarantine = path.with_name(path.name + f".quarantine-{offset}-{tag}")
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise TypeError("journal row not object")
            except (ValueError, TypeError, UnicodeDecodeError):
                if not quarantine.exists():
                    if number != len(lines) - 1:
                        raise ValueError(
                            "journal corrupt non-tail row; manual inspection required"
                        ) from None
                    with quarantine.open("xb") as stream:
                        stream.write(line.rstrip(b"\r\n"))
                self.recovery_warnings.append({"offset": offset, "sha256": tag})
            else:
                key = self.key(row)
                if key in self._keys:
                    raise ValueError("duplicate journal key")
                self._keys.add(key)
                self._rows.append(row)
            offset += len(line)

    @staticmethod
    def key(row):
        if "event_id" in row:
            return (row["event_id"],)
        return tuple(row[k] for k in ("experiment_id", "case_id", "trial_index", "stage"))

    def rows(self):
        return json.loads(json.dumps(self._rows))

    def append(self, row: dict) -> bool:
        key = self.key(row)
        if key in self._keys:
            return False
        encoded = (json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n").encode()
        with self.path.open("ab+") as stream:
            if stream.tell():
                stream.seek(-1, os.SEEK_END)
                if stream.read(1) != b"\n":
                    stream.write(b"\n")
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        self._keys.add(key)
        self._rows.append(json.loads(json.dumps(row)))
        return True


class Campaign:
    """Single-writer durable budget, shared across all campaign stages/strategies."""

    def __init__(
        self, root: Path, configuration: dict, budget: RunBudget, *, resume=False, clock=time.time
    ):
        self.clock, self.budget = clock, budget
        path = root / "campaign.json"
        if path.exists():
            if not resume:
                raise FileExistsError("campaign exists; use --resume")
            saved = read_json(path)
            if saved["configuration_sha256"] != digest(configuration):
                raise ValueError("campaign configuration mismatch")
            initial = RunBudget.model_validate(saved["budget"])
            if any(
                getattr(budget, k) > getattr(initial, k)
                for k in (
                    "max_agent_trials",
                    "max_judge_requests",
                    "max_model_requests",
                    "max_wall_minutes",
                )
            ):
                raise ValueError("campaign budget cannot be increased on resume")
            self.started_at = saved["started_at"]
        else:
            if resume:
                raise ValueError("cannot resume missing campaign")
            self.started_at = clock()
            write_new(
                path,
                json_text(
                    {
                        "configuration_sha256": digest(configuration),
                        "started_at": self.started_at,
                        "budget": budget.model_dump(),
                    }
                ),
            )
        self.journal = TrialJournal(root / "budget.jsonl")
        if self.journal.recovery_warnings:
            raise ValueError(
                "budget ledger damaged; request liability unknown, manual inspection required"
            )
        limits = TrialJournal(root / "budget-limits.jsonl")
        if limits.recovery_warnings:
            raise ValueError("budget limits ledger damaged")
        effective = budget.model_dump()
        for previous_limits in limits.rows():
            for name, previous_value in previous_limits["limits"].items():
                effective[name] = min(effective[name], previous_value)
        self.budget = RunBudget.model_validate(effective)
        if not limits.rows() or limits.rows()[-1]["limits"] != effective:
            limits.append({"event_id": str(uuid4()), "limits": effective})
        self.wall = TrialJournal(root / "wall.jsonl")
        if self.wall.recovery_warnings:
            raise ValueError("budget ledger wall accounting damaged")
        previous = self.wall.rows()[-1] if self.wall.rows() else None
        self.elapsed = previous["total_seconds"] if previous else 0
        self.session_started = (
            previous["started_at"]
            if previous and previous["status"] == "open"
            else clock()
            if previous
            else self.started_at
        )
        self.wall.append(
            {
                "event_id": str(uuid4()),
                "status": "open",
                "total_seconds": self.elapsed,
                "started_at": self.session_started,
            }
        )
        self.closed = False

    def close(self):
        if not self.closed:
            self.wall.append(
                {
                    "event_id": str(uuid4()),
                    "status": "closed",
                    "total_seconds": self.elapsed + max(0, self.clock() - self.session_started),
                }
            )
            self.closed = True

    def usage(self, *, stage=None):
        rows = [r for r in self.journal.rows() if stage is None or r["stage"] == stage]
        return {
            kind: sum(r["kind"] == kind for r in rows)
            for kind in ("agent", "model", "judge", "embedding")
        }

    def claim(self, kind, request_id, *, stage):
        if self.closed:
            raise ValueError("campaign session closed")
        if kind not in ("agent", "model", "judge", "embedding"):
            raise ValueError("unknown budget kind")
        if (request_id,) in self.journal._keys:
            return False
        usage = self.usage()
        if (
            self.elapsed + max(0, self.clock() - self.session_started)
            >= self.budget.max_wall_minutes * 60
        ):
            raise BudgetStopped("wall time budget reached")
        limits = {
            "agent": self.budget.max_agent_trials,
            "model": self.budget.max_model_requests,
            "judge": self.budget.max_judge_requests,
        }
        if kind in limits and usage[kind] >= limits[kind]:
            raise BudgetStopped(kind + " budget reached")
        return self.journal.append(
            {
                "event_id": request_id,
                "kind": kind,
                "stage": stage,
                "reserved_at": self.clock(),
                "status": "reserved_before_request",
            }
        )


def exit_code(statuses, *, waiting=False, stopped=False):
    if waiting:
        return 3
    if stopped:
        return 4
    if not statuses or any(s not in ("pass", "fail") for s in statuses):
        return 2
    return 1 if "fail" in statuses else 0


def safe_error(exc):
    return {
        "type": type(exc).__name__,
        "message": "execution unavailable; inspect sanitized evidence",
    }


def redact(value):
    """Credential fields and URL auth/query are removed before observable records are saved."""
    if isinstance(value, dict):
        return {
            k: redact(v)
            for k, v in value.items()
            if not re.search(
                r"api.?key|cookie|password|authorization|secret|access.?token", k, re.IGNORECASE
            )
        }
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if isinstance(value, str):
        if value.lstrip().startswith(("{", "[")):
            try:
                parsed = json.loads(value)
            except ValueError:
                pass
            else:
                return json.dumps(redact(parsed), ensure_ascii=False)
        value = re.sub(r"https?://[^\s\"<>]+", "[URL_REDACTED]", value)
        return re.sub(
            r"(?i)(?:api[_-]?key|password|cookie|authorization)\s*[:=]\s*\S+",
            "[CREDENTIAL_REDACTED]",
            value,
        )
    return value
