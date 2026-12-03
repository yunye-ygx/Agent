from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values
from langsmith import Client


@dataclass(frozen=True)
class DatasetSyncResult:
    dataset_id: str
    dataset_name: str
    dataset_created: bool
    created_examples: int
    updated_examples: int


def create_langsmith_client(
    *,
    env_file: Path = Path(".env"),
    client_factory=Client,
):
    """Build a client without importing the Agent evaluation runtime."""
    file_values = dotenv_values(env_file) if env_file.exists() else {}
    api_key = os.getenv("LANGSMITH_API_KEY") or file_values.get("LANGSMITH_API_KEY")
    api_url = os.getenv("LANGSMITH_ENDPOINT") or file_values.get("LANGSMITH_ENDPOINT")
    workspace_id = os.getenv("LANGSMITH_WORKSPACE_ID") or file_values.get(
        "LANGSMITH_WORKSPACE_ID"
    )
    if not api_key:
        raise RuntimeError(
            "未配置 LANGSMITH_API_KEY。请将它写入项目根目录已忽略的 .env 后重试。"
        )
    return client_factory(
        api_key=api_key,
        api_url=api_url or None,
        workspace_id=workspace_id or None,
    )
