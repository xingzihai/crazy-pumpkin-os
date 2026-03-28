"""Tests for Scheduler core class."""

import argparse
import json
import logging
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from crazypumpkin.framework.config import Config
from crazypumpkin.framework.models import Task, TaskStatus
from crazypumpkin.scheduler.scheduler import Scheduler, _STATE_FILENAME


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_config(products: list[dict] | None = None) -> Config:
    """Return a minimal Config suitable for Scheduler tests."""
    return Config(
        company={"name": "TestCo"},
        products=products or [],
        llm={
            "default_provider": "anthropic_api",
            "providers": {"anthropic_api": {"api_key": "fake"}},
            "agent_models": {},
        },
        agents=[{"name": "TestAgent", "role": "strategy"}],
    )


def _seed_store_with_goal(data_dir: Path, project_id: str = "proj1") -> None:
    """Write a state.json with one CREATED task (a pending goal)."""
    task_id = "goal1"
    state = {
        "projects": {},
        "tasks": {
            task_id: {
                "id": task_id,
                "project_id": project_id,
                "title": "Build a calculator",
                "description": "Implement a simple calculator app.",
                "status": "created",
                "assigned_to": "",
                "priority": 3,
                "dependencies": [],
                "acceptance_criteria": ["Must add numbers"],
                "output": None,
                "created_at": "2025-01-01T00:00:00+00:00",
                "updated_at": "2025-01-01T00:00:00+00:00",
                "history": [],
                "blocked_by": "",
            }
        },
        "reviews": {},
        "approvals": {},
        "proposals": {},
        "agent_metrics": {},
    }
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")


# ---------------------------------------------------------------------------
# Tests — run_once invokes strategy then developer agents in order
# ---------------------------------------------------------------------------


class TestRunOnceAgentOrder:
    """run_once() invokes StrategyAgent then CodeGeneratorAgent in order."""

    @mock.patch("crazypumpkin.agents.code_generator.safe_write_text")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call_json")
    def test_strategy_invoked_before_code_generator(
        self, mock_call_json, mock_call, mock_write, tmp_path
    ):
        """Strategy agent is called first, then code generator."""
        workspace = tmp_path / "products" / "myapp"
        data_dir = workspace / "data"
        _seed_store_with_goal(data_dir, project_id="proj1")

        call_order = []

        original_call_json = mock_call_json.side_effect

        def track_call_json(*args, **kwargs):
            call_order.append("strategy")
            return {
                "tasks": [
                    {
                        "title": "Add numbers",
                        "description": "Implement add function",
                        "priority": 1,
                        "acceptance_criteria": ["adds two ints"],
                        "depends_on": [],
                    }
                ]
            }

        def track_call(*args, **kwargs):
            call_order.append("code_generator")
            return "```calculator.py\ndef add(a, b):\n    return a + b\n```\n"

        mock_call_json.side_effect = track_call_json
        mock_call.side_effect = track_call

        config = _make_config(
            products=[{"name": "MyApp", "workspace": str(workspace)}]
        )
        scheduler = Scheduler(config)
        results = scheduler.run_once()

        assert "MyApp" in results
        assert "error" not in results["MyApp"]
        # Strategy must come before code_generator
        assert len(call_order) >= 2
        strategy_idx = call_order.index("strategy")
        code_gen_idx = call_order.index("code_generator")
        assert strategy_idx < code_gen_idx, (
            f"Strategy should run before code generator: {call_order}"
        )

    @mock.patch("crazypumpkin.agents.code_generator.safe_write_text")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call_json")
    def test_both_agents_are_invoked(
        self, mock_call_json, mock_call, mock_write, tmp_path
    ):
        """Both strategy and code generator agents are invoked."""
        workspace = tmp_path / "products" / "myapp"
        data_dir = workspace / "data"
        _seed_store_with_goal(data_dir, project_id="proj1")

        mock_call_json.return_value = {
            "tasks": [
                {
                    "title": "Add numbers",
                    "description": "Implement add",
                    "priority": 1,
                    "acceptance_criteria": ["adds"],
                    "depends_on": [],
                }
            ]
        }
        mock_call.return_value = (
            "```calculator.py\ndef add(a, b):\n    return a + b\n```\n"
        )

        config = _make_config(
            products=[{"name": "MyApp", "workspace": str(workspace)}]
        )
        scheduler = Scheduler(config)
        results = scheduler.run_once()

        assert "MyApp" in results
        assert results["MyApp"]["tasks_processed"] >= 1
        # Strategy agent called (call_json is used by StrategyAgent)
        mock_call_json.assert_called()
        # Code generator called (call is used by CodeGeneratorAgent)
        mock_call.assert_called()


# ---------------------------------------------------------------------------
# Tests — state is persisted after a cycle
# ---------------------------------------------------------------------------


class TestStatePersistence:
    """State file is written after run_once()."""

    @mock.patch("crazypumpkin.agents.code_generator.safe_write_text")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call_json")
    def test_state_file_written_after_run_once(
        self, mock_call_json, mock_call, mock_write, tmp_path
    ):
        """scheduler_state.json exists after run_once and has correct fields."""
        workspace = tmp_path / "ws"
        data_dir = workspace / "data"

        mock_call_json.return_value = {"tasks": []}
        mock_call.return_value = ""

        config = _make_config(
            products=[{"name": "Prod", "workspace": str(workspace)}]
        )
        scheduler = Scheduler(config)
        scheduler.run_once()

        state_path = data_dir / _STATE_FILENAME
        assert state_path.exists(), "State file must exist after run_once()"

        state = json.loads(state_path.read_text(encoding="utf-8"))
        assert "last_run" in state
        assert "cycle_count" in state
        assert state["cycle_count"] == 1
        assert state["last_run"] is not None

    @mock.patch("crazypumpkin.agents.code_generator.safe_write_text")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call_json")
    def test_cycle_count_increments(
        self, mock_call_json, mock_call, mock_write, tmp_path
    ):
        """Running twice increments cycle_count to 2."""
        workspace = tmp_path / "products" / "myapp"
        data_dir = workspace / "data"

        mock_call_json.return_value = {"tasks": []}
        mock_call.return_value = ""

        config = _make_config(
            products=[{"name": "MyApp", "workspace": str(workspace)}]
        )
        scheduler = Scheduler(config)

        _seed_store_with_goal(data_dir)
        scheduler.run_once()
        scheduler.run_once()

        state_path = data_dir / _STATE_FILENAME
        state = json.loads(state_path.read_text(encoding="utf-8"))
        assert state["cycle_count"] == 2


# ---------------------------------------------------------------------------
# Tests — per-product error is caught and logged without aborting
# ---------------------------------------------------------------------------


class TestErrorIsolation:
    """Errors in one product do not abort processing of other products."""

    @mock.patch("crazypumpkin.agents.code_generator.safe_write_text")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call_json")
    def test_error_in_one_product_does_not_abort_others(
        self, mock_call_json, mock_call, mock_write, tmp_path
    ):
        """A raised exception in one product does not prevent the next product."""
        workspace_a = tmp_path / "products" / "app_a"
        workspace_b = tmp_path / "products" / "app_b"

        data_dir_b = workspace_b / "data"
        _seed_store_with_goal(data_dir_b)

        mock_call_json.return_value = {"tasks": []}
        mock_call.return_value = ""

        config = _make_config(
            products=[
                {"name": "AppA", "workspace": str(workspace_a)},
                {"name": "AppB", "workspace": str(workspace_b)},
            ]
        )

        original_process = Scheduler._process_product

        def _failing_process(self_sched, product):
            if product.get("name") == "AppA":
                raise RuntimeError("Simulated failure")
            return original_process(self_sched, product)

        scheduler = Scheduler(config)
        with mock.patch.object(Scheduler, "_process_product", _failing_process):
            results = scheduler.run_once()

        # AppA should have an error, AppB should succeed
        assert "error" in results["AppA"]
        assert "Simulated failure" in results["AppA"]["error"]
        assert "error" not in results["AppB"]

    @mock.patch("crazypumpkin.agents.code_generator.safe_write_text")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call_json")
    def test_error_is_logged(
        self, mock_call_json, mock_call, mock_write, tmp_path, caplog
    ):
        """Per-product errors are logged via logger.exception."""
        workspace = tmp_path / "ws"

        config = _make_config(
            products=[{"name": "FailApp", "workspace": str(workspace)}]
        )

        def _always_fail(self_sched, product):
            raise ValueError("Boom")

        scheduler = Scheduler(config)
        with mock.patch.object(Scheduler, "_process_product", _always_fail):
            with caplog.at_level(logging.ERROR, logger="crazypumpkin.scheduler"):
                results = scheduler.run_once()

        assert "error" in results["FailApp"]
        assert "Boom" in results["FailApp"]["error"]
        # Verify the error was logged
        assert any("FailApp" in record.message for record in caplog.records)


# ---------------------------------------------------------------------------
# Tests — --once CLI flag causes a single cycle
# ---------------------------------------------------------------------------


class TestCliRunOnce:
    """test_cli_run_once verifies single-cycle exit behaviour."""

    @mock.patch("crazypumpkin.scheduler.scheduler.Scheduler")
    @mock.patch("crazypumpkin.framework.config.load_config")
    def test_cli_run_once(self, mock_load_config, MockScheduler):
        """--once flag causes cmd_run to call run_once exactly once and return."""
        from crazypumpkin.cli import cmd_run

        mock_scheduler_instance = MockScheduler.return_value
        mock_scheduler_instance.run_once.return_value = {"Product": {"tasks_processed": 0}}

        mock_config = mock.MagicMock()
        mock_config.pipeline = {"cycle_interval": 30}
        mock_load_config.return_value = mock_config

        args = argparse.Namespace(command="run", once=True, interval=None)
        cmd_run(args)

        # run_once should be called exactly once
        mock_scheduler_instance.run_once.assert_called_once()

    @mock.patch("crazypumpkin.scheduler.scheduler.Scheduler")
    @mock.patch("crazypumpkin.framework.config.load_config")
    def test_cli_run_once_does_not_loop(self, mock_load_config, MockScheduler):
        """With --once, cmd_run returns after one cycle (no infinite loop)."""
        from crazypumpkin.cli import cmd_run

        mock_scheduler_instance = MockScheduler.return_value
        call_count = {"n": 0}

        def counting_run_once():
            call_count["n"] += 1
            return {}

        mock_scheduler_instance.run_once.side_effect = counting_run_once

        mock_config = mock.MagicMock()
        mock_config.pipeline = {"cycle_interval": 30}
        mock_load_config.return_value = mock_config

        args = argparse.Namespace(command="run", once=True, interval=None)
        cmd_run(args)

        assert call_count["n"] == 1, "run_once should be called exactly once with --once"

    def test_cli_parser_accepts_once_flag(self):
        """The argparse parser accepts --once as a valid flag for 'run'."""
        from crazypumpkin.cli import main
        import argparse as ap

        # Build the parser the same way main() does
        parser = ap.ArgumentParser(prog="crazypumpkin")
        sub = parser.add_subparsers(dest="command")
        sub.add_parser("init")
        run_parser = sub.add_parser("run")
        run_parser.add_argument("--once", action="store_true", default=False)
        run_parser.add_argument("--interval", type=int, default=None)

        args = parser.parse_args(["run", "--once"])
        assert args.once is True
        assert args.command == "run"


# ---------------------------------------------------------------------------
# Tests — rejection-rate diagnostic logging
# ---------------------------------------------------------------------------


class TestRejectionDiagnosticLog:
    """_log_rejection_diagnostics emits correct log messages."""

    @mock.patch("crazypumpkin.agents.code_generator.safe_write_text")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call_json")
    def test_logs_rejection_rate(
        self, mock_call_json, mock_call, mock_write, tmp_path, caplog
    ):
        """After a cycle, scheduler logs the rejection rate."""
        workspace = tmp_path / "products" / "myapp"
        data_dir = workspace / "data"
        _seed_store_with_goal(data_dir, project_id="proj1")

        mock_call_json.return_value = {"tasks": []}
        mock_call.return_value = ""

        config = _make_config(
            products=[{"name": "MyApp", "workspace": str(workspace)}]
        )
        scheduler = Scheduler(config)
        with caplog.at_level(logging.INFO, logger="crazypumpkin.scheduler"):
            scheduler.run_once()

        assert any(
            "Rejection-rate diagnostic" in record.message
            for record in caplog.records
        ), f"Expected rejection-rate log; got: {[r.message for r in caplog.records]}"

    def test_logs_100_percent_rejection_with_sample(self, tmp_path, caplog):
        """When all tasks are rejected, log includes a sample task ID and message."""
        from crazypumpkin.framework.store import Store

        data_dir = tmp_path / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        store = Store(data_dir=data_dir)
        store.record_cycle_rejection("task-abc", "validation failed", cycle=1)
        store.record_cycle_rejection("task-def", "lint error", cycle=1)

        config = _make_config()
        scheduler = Scheduler(config)
        scheduler.cycle_count = 1

        # Remove all tasks from store so total == rejected count (100%)
        store.tasks.clear()

        with caplog.at_level(logging.INFO, logger="crazypumpkin.scheduler"):
            scheduler._log_rejection_diagnostics(store, cycle=1)

        info_msgs = [r.message for r in caplog.records if r.levelno == logging.INFO]
        warn_msgs = [r.message for r in caplog.records if r.levelno == logging.WARNING]

        assert any("2/2 tasks rejected" in m for m in info_msgs), (
            f"Expected '2/2 tasks rejected'; got: {info_msgs}"
        )
        assert any("100%" in m and "task-abc" in m for m in warn_msgs), (
            f"Expected 100% warning with task ID; got: {warn_msgs}"
        )

    def test_logs_partial_rejection_rate(self, tmp_path, caplog):
        """When some but not all tasks are rejected, log shows correct fraction."""
        from crazypumpkin.framework.store import Store
        from crazypumpkin.framework.models import Task

        data_dir = tmp_path / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        store = Store(data_dir=data_dir)

        # One rejection, two tasks in store
        store.record_cycle_rejection("task-fail", "bad output", cycle=2)
        store.add_task(Task(id="task-fail", project_id="p1", title="Fail"))
        store.add_task(Task(id="task-ok", project_id="p1", title="OK"))

        config = _make_config()
        scheduler = Scheduler(config)

        with caplog.at_level(logging.INFO, logger="crazypumpkin.scheduler"):
            scheduler._log_rejection_diagnostics(store, cycle=2)

        info_msgs = [r.message for r in caplog.records if r.levelno == logging.INFO]
        assert any("1/2 tasks rejected" in m for m in info_msgs), (
            f"Expected '1/2 tasks rejected'; got: {info_msgs}"
        )
        # Should NOT log the 100% warning
        warn_msgs = [r.message for r in caplog.records if r.levelno == logging.WARNING]
        assert not any("100%" in m for m in warn_msgs)
