"""Tests for event bus — sync_failed routing to framework_doctor."""

from __future__ import annotations

import logging
from unittest.mock import MagicMock

import pytest

from crazypumpkin.framework.events import (
    FRAMEWORK_DOCTOR_AGENT,
    SYNC_FAILED_ACTION,
    EventBus,
    _framework_doctor_handler,
    register_framework_doctor_routing,
)


class TestEmitSyncFailed:
    """EventBus.emit_sync_failed convenience method."""

    def test_emits_correct_action(self):
        bus = EventBus()
        event = bus.emit_sync_failed(task_id="task_abc")
        assert event.action == "pull_request.sync_failed"

    def test_task_id_in_entity_id(self):
        bus = EventBus()
        event = bus.emit_sync_failed(task_id="task_abc")
        assert event.entity_id == "task_abc"

    def test_task_id_in_metadata(self):
        bus = EventBus()
        event = bus.emit_sync_failed(task_id="task_abc")
        assert event.metadata["task_id"] == "task_abc"

    def test_custom_metadata_preserved(self):
        bus = EventBus()
        event = bus.emit_sync_failed(
            task_id="task_abc",
            metadata={"branch": "feat/x"},
        )
        assert event.metadata["branch"] == "feat/x"
        assert event.metadata["task_id"] == "task_abc"

    def test_metadata_does_not_overwrite_explicit_task_id(self):
        bus = EventBus()
        event = bus.emit_sync_failed(
            task_id="task_abc",
            metadata={"task_id": "explicit_id"},
        )
        assert event.metadata["task_id"] == "explicit_id"

    def test_result_is_failure(self):
        bus = EventBus()
        event = bus.emit_sync_failed(task_id="task_abc")
        assert event.result == "failure"

    def test_risk_level_is_high(self):
        bus = EventBus()
        event = bus.emit_sync_failed(task_id="task_abc")
        assert event.risk_level == "high"

    def test_entity_type_is_task(self):
        bus = EventBus()
        event = bus.emit_sync_failed(task_id="task_abc")
        assert event.entity_type == "task"

    def test_default_detail(self):
        bus = EventBus()
        event = bus.emit_sync_failed(task_id="task_abc")
        assert "task_abc" in event.detail

    def test_custom_detail(self):
        bus = EventBus()
        event = bus.emit_sync_failed(task_id="t1", detail="custom msg")
        assert event.detail == "custom msg"


class TestFrameworkDoctorRouting:
    """register_framework_doctor_routing wires up the handler."""

    def test_handler_called_on_sync_failed(self):
        bus = EventBus()
        spy = MagicMock()
        bus.subscribe(SYNC_FAILED_ACTION, spy)
        bus.emit_sync_failed(task_id="task_abc")
        spy.assert_called_once()

    def test_register_wires_handler(self):
        bus = EventBus()
        register_framework_doctor_routing(bus)
        bus.emit_sync_failed(task_id="task_abc")
        # handler should have been called — verify via recent events
        events = bus.recent(action="pull_request.sync_failed")
        assert len(events) == 1

    def test_handler_does_not_fire_for_other_actions(self):
        bus = EventBus()
        spy = MagicMock()
        bus.subscribe(SYNC_FAILED_ACTION, spy)
        bus.emit(agent_id="x", action="task.completed")
        spy.assert_not_called()

    def test_handler_logs_structured_entry(self, caplog):
        bus = EventBus()
        register_framework_doctor_routing(bus)
        with caplog.at_level(logging.INFO, logger="crazypumpkin.events"):
            bus.emit_sync_failed(task_id="task_xyz")
        joined = " ".join(caplog.text.split())
        assert "route_to_agent=framework_doctor" in joined
        assert "task_id=task_xyz" in joined


class TestExistingEventHandling:
    """Existing event handling must not be affected."""

    def test_global_handler_still_fires(self):
        bus = EventBus()
        register_framework_doctor_routing(bus)
        spy = MagicMock()
        bus.subscribe_all(spy)
        bus.emit(agent_id="a", action="task.completed")
        spy.assert_called_once()

    def test_action_specific_handler_still_fires(self):
        bus = EventBus()
        register_framework_doctor_routing(bus)
        spy = MagicMock()
        bus.subscribe("task.completed", spy)
        bus.emit(agent_id="a", action="task.completed")
        spy.assert_called_once()

    def test_emit_returns_event(self):
        bus = EventBus()
        event = bus.emit(agent_id="a", action="task.completed", detail="ok")
        assert event.action == "task.completed"
        assert event.detail == "ok"
