"""Cross-platform subprocess wrapper that suppresses console windows on Windows."""

import logging
import subprocess
import sys
from pathlib import Path

from crazypumpkin.framework.paths import (
    WorktreePathError,
    cleanup_stale_index_locks,
    validate_worktree_path,
)

logger = logging.getLogger("crazypumpkin.subprocess_util")


def run(cmd, *, cwd=None, timeout=120, capture_output=True, text=True, **kwargs) -> subprocess.CompletedProcess:
    """Run a subprocess, adding CREATE_NO_WINDOW on Windows to prevent flashing consoles."""
    if sys.platform == "win32":
        kwargs.setdefault("creationflags", 0x08000000)
    return subprocess.run(
        cmd, cwd=cwd, timeout=timeout, capture_output=capture_output, text=text, **kwargs
    )


def run_git(cmd, *, cwd, timeout=120, capture_output=True, text=True, **kwargs) -> subprocess.CompletedProcess:
    """Run a git command after validating the working directory and cleaning stale locks.

    Raises WorktreePathError with a clear message if *cwd* does not exist or
    is not a directory, instead of letting git fail with a confusing error.

    Stale .git/index.lock files under *cwd* are removed before the command
    runs so that leftover locks from crashed processes do not block git.
    """
    repo_path = Path(cwd)
    validate_worktree_path(repo_path)
    removed = cleanup_stale_index_locks(repo_path)
    if removed:
        logger.info("Cleaned %d stale index lock(s) before git command", len(removed))
    return run(cmd, cwd=str(repo_path), timeout=timeout, capture_output=capture_output, text=text, **kwargs)
