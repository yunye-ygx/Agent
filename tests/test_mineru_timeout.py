"""Regression tests for the MinerU subprocess supervision contract.

The 2026-11-04 ingestion hang happened because ``subprocess.run`` killed only the
direct child while a grandchild kept the captured pipes open. These tests pin the
replacement contract: file-based capture plus whole-tree kill on timeout.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.rag.mineru_parser import (
    MinerUExecutionError,
    _effective_timeout,
    _run_with_tree_kill,
)

GRANDCHILD_SLEEP_SECONDS = 120


def _process_exists(pid: int) -> bool:
    if os.name == "nt":
        completed = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        )
        return str(pid) in (completed.stdout or "")
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _wait_until_dead(pid: int, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _process_exists(pid):
            return True
        time.sleep(0.2)
    return not _process_exists(pid)


def test_timeout_kills_grandchild_and_raises_within_budget(tmp_path: Path) -> None:
    pid_file = tmp_path / "grandchild.pid"
    script = (
        "import subprocess, sys, time\n"
        f"child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep({GRANDCHILD_SLEEP_SECONDS})'])\n"
        f"open({str(pid_file)!r}, 'w').write(str(child.pid))\n"
        "print('grandchild started', flush=True)\n"
        f"time.sleep({GRANDCHILD_SLEEP_SECONDS})\n"
    )

    started = time.monotonic()
    with pytest.raises(MinerUExecutionError, match="超时"):
        _run_with_tree_kill(
            [sys.executable, "-c", script],
            environment=os.environ.copy(),
            timeout_seconds=2.0,
        )
    elapsed = time.monotonic() - started

    assert elapsed < 20, f"超时处理耗时 {elapsed:.1f}s，说明仍在阻塞读管道"
    assert pid_file.is_file(), "假命令没有写出孙子进程 PID"
    grandchild_pid = int(pid_file.read_text().strip())
    assert _wait_until_dead(grandchild_pid), "超时后孙子进程仍然存活（进程树未被清理）"


def test_captures_output_to_files_without_pipes() -> None:
    script = "import sys; print('hello-stdout'); print('hello-stderr', file=sys.stderr)"

    returncode, stdout_text, stderr_text = _run_with_tree_kill(
        [sys.executable, "-c", script],
        environment=os.environ.copy(),
        timeout_seconds=60.0,
    )

    assert returncode == 0
    assert "hello-stdout" in stdout_text
    assert "hello-stderr" in stderr_text


def test_returns_nonzero_without_raising() -> None:
    returncode, _stdout_text, stderr_text = _run_with_tree_kill(
        [sys.executable, "-c", "import sys; sys.stderr.write('bad input'); sys.exit(3)"],
        environment=os.environ.copy(),
        timeout_seconds=60.0,
    )

    assert returncode == 3
    assert "bad input" in stderr_text


def test_effective_timeout_scales_with_page_count() -> None:
    configured = 120.0
    assert _effective_timeout(configured, 1) == 240.0
    assert _effective_timeout(configured, 7) == 600.0
    assert _effective_timeout(configured, 10) == 780.0
    assert _effective_timeout(configured, 0) == configured
    assert _effective_timeout(configured, 1000) == 1800.0
    assert _effective_timeout(5000.0, 3) == 1800.0