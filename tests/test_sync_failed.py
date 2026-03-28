"""Regression tests for the sync_failed worktree path flow.

Covers:
- Missing worktree path raises a descriptive WorktreePathError.
- Stale index.lock is cleaned before subprocess git runs.
- sync_failed event payload contains stderr and task_id.
"""

import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from crazypumpkin.framework.events import EventBus
from crazypumpkin.framework.paths import WorktreePathError
from crazypumpkin.framework.subprocess_util import GitCommandError, run_git


# ── Missing worktree path ────────────────────────────────────────────


class TestMissingWorktreePathRaisesDescriptiveError:
    def test_run_git_missing_path_raises_worktree_error(self, tmp_path):
        missing = tmp_path / "nonexistent_worktree"
        with pytest.raises(WorktreePathError, match="does not exist"):
            run_git(["git", "status"], cwd=str(missing))

    def test_error_message_contains_full_path(self, tmp_path):
        missing = tmp_path / "vanished"
        with pytest.raises(WorktreePathError) as exc_info:
            run_git(["git", "status"], cwd=str(missing))
        assert str(missing.resolve()) in str(exc_info.value)

    def test_file_instead_of_directory_raises_worktree_error(self, tmp_path):
        not_a_dir = tmp_path / "file.txt"
        not_a_dir.write_text("x")
        with pytest.raises(WorktreePathError, match="not a directory"):
            run_git(["git", "status"], cwd=str(not_a_dir))


# ── Stale lock cleanup before git ────────────────────────────────────


class TestStaleLockCleanedBeforeGit:
    def test_stale_lock_removed_before_subprocess(self, tmp_path):
        git_dir = tmp_path / ".git"
        git_dir.mkdir()
        lock = git_dir / "index.lock"
        lock.write_text("")
        old = time.time() - 600
        os.utime(str(lock), (old, old))

        # Use a trivial command that succeeds so we can check the lock
        run_git(
            [sys.executable, "-c", "print('ok')"],
            cwd=str(tmp_path),
        )
        assert not lock.exists(), "Stale index.lock should be removed before git runs"

    def test_stale_lock_removed_even_when_command_fails(self, tmp_path):
        git_dir = tmp_path / ".git"
        git_dir.mkdir()
        lock = git_dir / "index.lock"
        lock.write_text("")
        old = time.time() - 600
        os.utime(str(lock), (old, old))

        with pytest.raises(GitCommandError):
            run_git(
                [sys.executable, "-c", "import sys; sys.exit(1)"],
                cwd=str(tmp_path),
            )
        assert not lock.exists(), "Stale lock should still be cleaned on command failure"

    def test_fresh_lock_preserved(self, tmp_path):
        git_dir = tmp_path / ".git"
        git_dir.mkdir()
        lock = git_dir / "index.lock"
        lock.write_text("")

        run_git(
            [sys.executable, "-c", "print('ok')"],
            cwd=str(tmp_path),
        )
        assert lock.exists(), "Fresh index.lock must not be removed"


# ── sync_failed event payload ────────────────────────────────────────


class TestSyncFailedEventPayload:
    def test_payload_contains_task_id(self):
        bus = EventBus()
        event = bus.emit_sync_failed(task_id="task_42")
        assert event.metadata["task_id"] == "task_42"

    def test_payload_contains_stderr_from_git_error(self):
        bus = EventBus()
        # Simulate run_git failure and surface stderr via emit_sync_failed
        try:
            run_git(
                [sys.executable, "-c",
                 "import sys; sys.stderr.write('fatal: bad object\\n'); sys.exit(128)"],
                cwd=os.getcwd(),
            )
        except GitCommandError as exc:
            event = bus.emit_sync_failed(
                task_id="task_99",
                metadata={"stderr": exc.stderr},
            )
        assert "stderr" in event.metadata
        assert "fatal: bad object" in event.metadata["stderr"]

    def test_payload_task_id_and_stderr_both_present(self):
        bus = EventBus()
        event = bus.emit_sync_failed(
            task_id="task_77",
            metadata={"stderr": "error: cannot lock ref"},
        )
        assert "task_id" in event.metadata
        assert "stderr" in event.metadata
        assert event.metadata["task_id"] == "task_77"
        assert event.metadata["stderr"] == "error: cannot lock ref"

    def test_entity_id_matches_task_id(self):
        bus = EventBus()
        event = bus.emit_sync_failed(task_id="task_55")
        assert event.entity_id == "task_55"

    def test_action_is_sync_failed(self):
        bus = EventBus()
        event = bus.emit_sync_failed(task_id="task_55")
        assert event.action == "pull_request.sync_failed"
