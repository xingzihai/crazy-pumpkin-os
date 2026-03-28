"""Tests for crazypumpkin.framework.subprocess_util."""

import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

# Ensure src/ is importable when the package is not installed
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from crazypumpkin.framework.paths import WorktreePathError
from crazypumpkin.framework.subprocess_util import GitCommandError, run, run_git


def test_run_returns_completed_process():
    """run() returns a subprocess.CompletedProcess object."""
    result = run([sys.executable, "-c", "print('hello')"])
    assert isinstance(result, subprocess.CompletedProcess)
    assert result.stdout.strip() == "hello"
    assert result.returncode == 0


def test_run_passes_cwd(tmp_path):
    """run() forwards the cwd keyword to subprocess.run."""
    result = run(
        [sys.executable, "-c", "import os; print(os.getcwd())"],
        cwd=str(tmp_path),
    )
    assert result.returncode == 0
    # Resolve both to handle symlinks / short-path differences on Windows
    assert os.path.realpath(result.stdout.strip()) == os.path.realpath(str(tmp_path))


def test_run_passes_timeout():
    """run() forwards the timeout keyword to subprocess.run."""
    with pytest.raises(subprocess.TimeoutExpired):
        run([sys.executable, "-c", "import time; time.sleep(10)"], timeout=0.1)


def test_run_passes_arbitrary_kwargs():
    """run() forwards arbitrary kwargs to subprocess.run."""
    env = {"MY_TEST_VAR": "pumpkin123"}
    # Need to pass enough env for the subprocess to work on Windows
    if sys.platform == "win32":
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
    result = run(
        [sys.executable, "-c", "import os; print(os.environ.get('MY_TEST_VAR', ''))"],
        env=env,
    )
    assert result.returncode == 0
    assert "pumpkin123" in result.stdout


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only behaviour")
def test_run_sets_creation_flags_on_windows():
    """On Windows, CREATE_NO_WINDOW flag is set by default."""
    with mock.patch("crazypumpkin.framework.subprocess_util.subprocess.run") as mocked:
        mocked.return_value = subprocess.CompletedProcess(args=[], returncode=0)
        run(["echo", "hi"])
        _, kwargs = mocked.call_args
        assert kwargs.get("creationflags") == 0x08000000


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only behaviour")
def test_run_does_not_override_explicit_creationflags():
    """If caller supplies creationflags, run() does not overwrite them."""
    with mock.patch("crazypumpkin.framework.subprocess_util.subprocess.run") as mocked:
        mocked.return_value = subprocess.CompletedProcess(args=[], returncode=0)
        run(["echo", "hi"], creationflags=0)
        _, kwargs = mocked.call_args
        assert kwargs.get("creationflags") == 0


# ── run_git tests ────────────────────────────────────────────────────


def test_run_git_raises_on_missing_cwd(tmp_path):
    """run_git() raises WorktreePathError when cwd does not exist."""
    missing = tmp_path / "does_not_exist"
    with pytest.raises(WorktreePathError, match="does not exist"):
        run_git([sys.executable, "-c", "pass"], cwd=str(missing))


def test_run_git_raises_on_file_cwd(tmp_path):
    """run_git() raises WorktreePathError when cwd is a file, not a directory."""
    f = tmp_path / "afile.txt"
    f.write_text("x")
    with pytest.raises(WorktreePathError, match="not a directory"):
        run_git([sys.executable, "-c", "pass"], cwd=str(f))


def test_run_git_succeeds_with_valid_cwd(tmp_path):
    """run_git() runs the command when cwd is a valid directory."""
    result = run_git(
        [sys.executable, "-c", "print('ok')"],
        cwd=str(tmp_path),
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "ok"


def test_run_git_cleans_stale_lock(tmp_path):
    """run_git() removes stale index.lock before running the command."""
    import time as _time

    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    lock = git_dir / "index.lock"
    lock.write_text("")
    old_time = _time.time() - 600
    os.utime(str(lock), (old_time, old_time))

    result = run_git(
        [sys.executable, "-c", "print('done')"],
        cwd=str(tmp_path),
    )
    assert result.returncode == 0
    assert not lock.exists()


def test_run_git_keeps_fresh_lock(tmp_path):
    """run_git() does not remove a fresh (non-stale) index.lock."""
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    lock = git_dir / "index.lock"
    lock.write_text("")

    result = run_git(
        [sys.executable, "-c", "print('done')"],
        cwd=str(tmp_path),
    )
    assert result.returncode == 0
    assert lock.exists()


# ── GitCommandError tests ────────────────────────────────────────────


def test_run_git_raises_on_nonzero_exit(tmp_path):
    """run_git() raises GitCommandError when the command exits non-zero."""
    with pytest.raises(GitCommandError) as exc_info:
        run_git(
            [sys.executable, "-c", "import sys; sys.stderr.write('fatal: bad ref\\n'); sys.exit(1)"],
            cwd=str(tmp_path),
        )
    err = exc_info.value
    assert err.returncode == 1
    assert "fatal: bad ref" in err.stderr
    assert "fatal: bad ref" in str(err)


def test_git_command_error_exposes_stdout(tmp_path):
    """GitCommandError captures stdout from the failed command."""
    with pytest.raises(GitCommandError) as exc_info:
        run_git(
            [sys.executable, "-c", "print('partial output'); import sys; sys.exit(2)"],
            cwd=str(tmp_path),
        )
    err = exc_info.value
    assert err.returncode == 2
    assert "partial output" in err.stdout


def test_git_command_error_includes_stderr_in_message(tmp_path):
    """The exception message includes stderr text for event payloads."""
    with pytest.raises(GitCommandError, match="merge conflict"):
        run_git(
            [sys.executable, "-c", "import sys; sys.stderr.write('merge conflict\\n'); sys.exit(128)"],
            cwd=str(tmp_path),
        )


def test_run_git_success_does_not_raise(tmp_path):
    """run_git() returns normally on exit code 0."""
    result = run_git(
        [sys.executable, "-c", "print('ok')"],
        cwd=str(tmp_path),
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "ok"
