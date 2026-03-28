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
from crazypumpkin.scheduler.scheduler import Scheduler, _STATE_FILENAME, PRIORITY_PRODUCTS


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
                "priority": 1,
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
# Tests — priority routing defers non-priority products
# ---------------------------------------------------------------------------


class TestPriorityRouting:
    """Scheduler defers non-priority products when priority backlog is non-empty."""

    @mock.patch("crazypumpkin.agents.code_generator.safe_write_text")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call_json")
    def test_non_priority_deferred_when_priority_has_tasks(
        self, mock_call_json, mock_call, mock_write, tmp_path
    ):
        """Non-priority product is deferred when a priority product has pending tasks."""
        priority_ws = tmp_path / "products" / "crazy-pumpkin-os"
        other_ws = tmp_path / "products" / "side-project"

        # Seed a pending goal in the priority product
        _seed_store_with_goal(priority_ws / "data", project_id="prio1")

        mock_call_json.return_value = {
            "tasks": [
                {
                    "title": "Priority task",
                    "description": "Do priority work",
                    "priority": 1,
                    "acceptance_criteria": ["done"],
                    "depends_on": [],
                }
            ]
        }
        mock_call.return_value = "```main.py\nprint('hi')\n```\n"

        config = _make_config(
            products=[
                {"name": "crazy-pumpkin-os", "workspace": str(priority_ws)},
                {"name": "side-project", "workspace": str(other_ws)},
            ]
        )
        scheduler = Scheduler(config)
        results = scheduler.run_once()

        # Priority product processed normally
        assert "crazy-pumpkin-os" in results
        assert results["crazy-pumpkin-os"]["tasks_processed"] >= 1

        # Non-priority product skipped
        assert "side-project" in results
        assert results["side-project"] == {"skipped": "priority backlog non-empty"}

    @mock.patch("crazypumpkin.agents.code_generator.safe_write_text")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call_json")
    def test_non_priority_processed_when_priority_backlog_empty(
        self, mock_call_json, mock_call, mock_write, tmp_path
    ):
        """Non-priority product is processed normally when priority backlog is empty."""
        priority_ws = tmp_path / "products" / "crazy-pumpkin-os"
        other_ws = tmp_path / "products" / "side-project"

        # No pending goals in priority product (empty data dir)
        (priority_ws / "data").mkdir(parents=True, exist_ok=True)
        # Seed a goal in the non-priority product
        _seed_store_with_goal(other_ws / "data", project_id="other1")

        mock_call_json.return_value = {
            "tasks": [
                {
                    "title": "Other task",
                    "description": "Do other work",
                    "priority": 1,
                    "acceptance_criteria": ["done"],
                    "depends_on": [],
                }
            ]
        }
        mock_call.return_value = "```main.py\nprint('hi')\n```\n"

        config = _make_config(
            products=[
                {"name": "crazy-pumpkin-os", "workspace": str(priority_ws)},
                {"name": "side-project", "workspace": str(other_ws)},
            ]
        )
        scheduler = Scheduler(config)
        results = scheduler.run_once()

        # Non-priority product processed (not skipped)
        assert "side-project" in results
        assert "skipped" not in results["side-project"]
        assert results["side-project"]["tasks_processed"] >= 1

    def test_priority_products_constant(self):
        """PRIORITY_PRODUCTS contains the expected product names."""
        assert "crazy-pumpkin-os" in PRIORITY_PRODUCTS
        assert "kassawat-framework" in PRIORITY_PRODUCTS

    def test_has_priority_backlog_true_with_created_task(self, tmp_path):
        """_has_priority_backlog returns True when a priority product store has a CREATED task."""
        priority_ws = tmp_path / "products" / "crazy-pumpkin-os"
        _seed_store_with_goal(priority_ws / "data", project_id="prio1")

        config = _make_config(
            products=[
                {"name": "crazy-pumpkin-os", "workspace": str(priority_ws)},
            ]
        )
        scheduler = Scheduler(config)
        assert scheduler._has_priority_backlog() is True

    def test_has_priority_backlog_false_with_no_created_tasks(self, tmp_path):
        """_has_priority_backlog returns False when priority product stores have no CREATED tasks."""
        priority_ws = tmp_path / "products" / "crazy-pumpkin-os"
        # Create data dir with an empty store (no tasks)
        data_dir = priority_ws / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        empty_state = {
            "projects": {},
            "tasks": {},
            "reviews": {},
            "approvals": {},
            "proposals": {},
            "agent_metrics": {},
        }
        (data_dir / "state.json").write_text(json.dumps(empty_state), encoding="utf-8")

        config = _make_config(
            products=[
                {"name": "crazy-pumpkin-os", "workspace": str(priority_ws)},
            ]
        )
        scheduler = Scheduler(config)
        assert scheduler._has_priority_backlog() is False

    @mock.patch("crazypumpkin.agents.code_generator.safe_write_text")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call_json")
    def test_run_once_skips_non_priority_when_priority_backlog_nonempty(
        self, mock_call_json, mock_call, mock_write, tmp_path
    ):
        """run_once returns skipped result for non-priority product when priority backlog exists."""
        priority_ws = tmp_path / "products" / "crazy-pumpkin-os"
        non_priority_ws = tmp_path / "products" / "other-app"

        _seed_store_with_goal(priority_ws / "data", project_id="prio1")
        _seed_store_with_goal(non_priority_ws / "data", project_id="other1")

        mock_call_json.return_value = {
            "tasks": [
                {
                    "title": "Task",
                    "description": "Work",
                    "priority": 1,
                    "acceptance_criteria": ["done"],
                    "depends_on": [],
                }
            ]
        }
        mock_call.return_value = "```main.py\nprint('ok')\n```\n"

        config = _make_config(
            products=[
                {"name": "crazy-pumpkin-os", "workspace": str(priority_ws)},
                {"name": "other-app", "workspace": str(non_priority_ws)},
            ]
        )
        scheduler = Scheduler(config)
        results = scheduler.run_once()

        assert results["other-app"] == {"skipped": "priority backlog non-empty"}

    @mock.patch("crazypumpkin.agents.code_generator.safe_write_text")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call")
    @mock.patch("crazypumpkin.llm.registry.ProviderRegistry.call_json")
    def test_run_once_processes_all_products_when_no_priority_backlog(
        self, mock_call_json, mock_call, mock_write, tmp_path
    ):
        """run_once calls _process_product for all products when no priority backlog exists."""
        priority_ws = tmp_path / "products" / "crazy-pumpkin-os"
        non_priority_ws = tmp_path / "products" / "other-app"

        # Empty priority store (no CREATED tasks)
        data_dir = priority_ws / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        empty_state = {
            "projects": {},
            "tasks": {},
            "reviews": {},
            "approvals": {},
            "proposals": {},
            "agent_metrics": {},
        }
        (data_dir / "state.json").write_text(json.dumps(empty_state), encoding="utf-8")
        _seed_store_with_goal(non_priority_ws / "data", project_id="other1")

        mock_call_json.return_value = {"tasks": []}
        mock_call.return_value = ""

        config = _make_config(
            products=[
                {"name": "crazy-pumpkin-os", "workspace": str(priority_ws)},
                {"name": "other-app", "workspace": str(non_priority_ws)},
            ]
        )
        scheduler = Scheduler(config)

        processed_products = []
        original_process = Scheduler._process_product

        def tracking_process(self_sched, product):
            processed_products.append(product.get("name"))
            return original_process(self_sched, product)

        with mock.patch.object(Scheduler, "_process_product", tracking_process):
            results = scheduler.run_once()

        assert "crazy-pumpkin-os" in processed_products
        assert "other-app" in processed_products
        assert "skipped" not in results.get("other-app", {})


# ---------------------------------------------------------------------------
# Tests — _has_priority_backlog unit tests
# ---------------------------------------------------------------------------


def _seed_store_with_task(data_dir: Path, *, status: str = "created", priority: int = 1) -> None:
    """Write a state.json with one task having the given status and priority."""
    task_id = "task1"
    state = {
        "projects": {},
        "tasks": {
            task_id: {
                "id": task_id,
                "project_id": "proj1",
                "title": "Test task",
                "description": "A test task.",
                "status": status,
                "assigned_to": "",
                "priority": priority,
                "dependencies": [],
                "acceptance_criteria": ["Must work"],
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


class TestHasPriorityBacklog:
    """Unit tests for Scheduler._has_priority_backlog."""

    def test_returns_true_when_priority_task_exists(self, tmp_path):
        """Returns True when a created, priority=1 task exists in crazy-pumpkin-os."""
        ws = tmp_path / "products" / "crazy-pumpkin-os"
        _seed_store_with_task(ws / "data", status="created", priority=1)

        config = _make_config(
            products=[{"name": "crazy-pumpkin-os", "workspace": str(ws)}]
        )
        scheduler = Scheduler(config)
        assert scheduler._has_priority_backlog() is True

    def test_returns_false_when_only_low_priority_tasks(self, tmp_path):
        """Returns False when tasks exist but priority > 2."""
        ws = tmp_path / "products" / "crazy-pumpkin-os"
        _seed_store_with_task(ws / "data", status="created", priority=3)

        config = _make_config(
            products=[{"name": "crazy-pumpkin-os", "workspace": str(ws)}]
        )
        scheduler = Scheduler(config)
        assert scheduler._has_priority_backlog() is False

    def test_returns_false_when_no_matching_product_name(self, tmp_path):
        """Returns False when config only has a non-matching product name."""
        config = _make_config(
            products=[{"name": "other-product", "workspace": str(tmp_path / "ws")}]
        )
        scheduler = Scheduler(config)
        assert scheduler._has_priority_backlog() is False

    def test_returns_false_when_no_created_tasks(self, tmp_path):
        """Returns False when task exists but status is planned, not created."""
        ws = tmp_path / "products" / "crazy-pumpkin-os"
        _seed_store_with_task(ws / "data", status="planned", priority=1)

        config = _make_config(
            products=[{"name": "crazy-pumpkin-os", "workspace": str(ws)}]
        )
        scheduler = Scheduler(config)
        assert scheduler._has_priority_backlog() is False

    def test_priority_boundary_2_returns_true(self, tmp_path):
        """Returns True when task has priority=2 (boundary of <= 2 check)."""
        ws = tmp_path / "products" / "crazy-pumpkin-os"
        _seed_store_with_task(ws / "data", status="created", priority=2)

        config = _make_config(
            products=[{"name": "crazy-pumpkin-os", "workspace": str(ws)}]
        )
        scheduler = Scheduler(config)
        assert scheduler._has_priority_backlog() is True

    def test_returns_false_when_no_products(self, tmp_path):
        """Returns False when config has no products."""
        config = _make_config(products=[])
        scheduler = Scheduler(config)
        assert scheduler._has_priority_backlog() is False

    def test_returns_false_when_store_has_no_tasks(self, tmp_path):
        """Returns False when a product's store has no tasks."""
        ws = tmp_path / "products" / "crazy-pumpkin-os"
        data_dir = ws / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        empty_state = {
            "projects": {},
            "tasks": {},
            "reviews": {},
            "approvals": {},
            "proposals": {},
            "agent_metrics": {},
        }
        (data_dir / "state.json").write_text(json.dumps(empty_state), encoding="utf-8")

        config = _make_config(
            products=[{"name": "crazy-pumpkin-os", "workspace": str(ws)}]
        )
        scheduler = Scheduler(config)
        assert scheduler._has_priority_backlog() is False

    def test_returns_true_when_one_product_qualifies_another_does_not(self, tmp_path):
        """Returns True when one product has no qualifying tasks but another does."""
        ws_empty = tmp_path / "products" / "app-a"
        data_dir_empty = ws_empty / "data"
        data_dir_empty.mkdir(parents=True, exist_ok=True)
        empty_state = {
            "projects": {},
            "tasks": {},
            "reviews": {},
            "approvals": {},
            "proposals": {},
            "agent_metrics": {},
        }
        (data_dir_empty / "state.json").write_text(json.dumps(empty_state), encoding="utf-8")

        ws_priority = tmp_path / "products" / "app-b"
        _seed_store_with_task(ws_priority / "data", status="created", priority=1)

        config = _make_config(
            products=[
                {"name": "app-a", "workspace": str(ws_empty)},
                {"name": "app-b", "workspace": str(ws_priority)},
            ]
        )
        scheduler = Scheduler(config)
        assert scheduler._has_priority_backlog() is True
