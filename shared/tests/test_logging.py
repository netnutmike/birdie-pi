"""Unit tests for birdnet_shared.logging module."""

from __future__ import annotations

import json
import logging

import pytest

from birdnet_shared.logging import (
    JSONFormatter,
    _resolve_level,
    correlation_id_var,
    get_logger,
    request_trace,
    setup_logging,
)


class TestJSONFormatter:
    """Tests for the JSONFormatter class."""

    def _make_record(self, message: str = "hello", level: int = logging.INFO) -> logging.LogRecord:
        return logging.LogRecord(
            name="test.logger",
            level=level,
            pathname="test.py",
            lineno=1,
            msg=message,
            args=(),
            exc_info=None,
        )

    def test_output_is_valid_json(self):
        fmt = JSONFormatter(service_name="test-svc")
        record = self._make_record()
        output = fmt.format(record)
        parsed = json.loads(output)
        assert isinstance(parsed, dict)

    def test_required_fields_present(self):
        fmt = JSONFormatter(service_name="listener")
        record = self._make_record("test message")
        parsed = json.loads(fmt.format(record))

        assert parsed["level"] == "INFO"
        assert parsed["service"] == "listener"
        assert parsed["message"] == "test message"
        assert parsed["logger"] == "test.logger"
        assert "timestamp" in parsed

    def test_correlation_id_included_when_set(self):
        fmt = JSONFormatter(service_name="api")
        record = self._make_record()

        with request_trace("abc-123"):
            parsed = json.loads(fmt.format(record))

        assert parsed["correlation_id"] == "abc-123"

    def test_correlation_id_absent_when_unset(self):
        fmt = JSONFormatter(service_name="api")
        record = self._make_record()
        parsed = json.loads(fmt.format(record))
        assert "correlation_id" not in parsed

    def test_extra_context_included(self):
        fmt = JSONFormatter(service_name="decoder")
        record = self._make_record()
        record.context = {"request_id": "r-1", "user": "admin"}  # type: ignore[attr-defined]
        parsed = json.loads(fmt.format(record))
        assert parsed["context"] == {"request_id": "r-1", "user": "admin"}

    def test_exception_info_included(self):
        fmt = JSONFormatter(service_name="api")
        try:
            raise ValueError("boom")
        except ValueError:
            import sys

            record = logging.LogRecord(
                name="test",
                level=logging.ERROR,
                pathname="test.py",
                lineno=1,
                msg="error occurred",
                args=(),
                exc_info=sys.exc_info(),
            )
        parsed = json.loads(fmt.format(record))
        assert "exception" in parsed
        assert "ValueError" in parsed["exception"]

    def test_timestamp_is_utc_iso(self):
        fmt = JSONFormatter(service_name="svc")
        record = self._make_record()
        parsed = json.loads(fmt.format(record))
        # UTC ISO timestamps end with +00:00
        assert "+00:00" in parsed["timestamp"]


class TestSetupLogging:
    """Tests for setup_logging function."""

    def teardown_method(self):
        # Reset root logger after each test
        root = logging.getLogger()
        root.handlers.clear()
        root.setLevel(logging.WARNING)

    def test_sets_root_level(self):
        setup_logging("test-svc", level="DEBUG")
        assert logging.getLogger().level == logging.DEBUG

    def test_adds_json_handler(self):
        setup_logging("test-svc")
        root = logging.getLogger()
        assert len(root.handlers) == 1
        assert isinstance(root.handlers[0].formatter, JSONFormatter)

    def test_repeated_calls_do_not_duplicate_handlers(self):
        setup_logging("svc1")
        setup_logging("svc2")
        assert len(logging.getLogger().handlers) == 1

    def test_warn_alias(self):
        setup_logging("svc", level="WARN")
        assert logging.getLogger().level == logging.WARNING


class TestGetLogger:
    """Tests for get_logger function."""

    def test_returns_named_logger(self):
        logger = get_logger("my.module")
        assert logger.name == "my.module"

    def test_inherits_root_formatter(self):
        setup_logging("svc", level="DEBUG")
        logger = get_logger("child")
        # The child logger should propagate to root which has the JSON handler
        assert logger.parent is logging.getLogger()


class TestRequestTrace:
    """Tests for the request_trace context manager."""

    def test_sets_and_clears_correlation_id(self):
        assert correlation_id_var.get() is None
        with request_trace("trace-1") as cid:
            assert cid == "trace-1"
            assert correlation_id_var.get() == "trace-1"
        assert correlation_id_var.get() is None

    def test_generates_id_when_none_provided(self):
        with request_trace() as cid:
            assert cid is not None
            assert len(cid) > 0
            assert correlation_id_var.get() == cid

    def test_nested_traces_restore_outer(self):
        with request_trace("outer") as outer_cid:
            assert correlation_id_var.get() == "outer"
            with request_trace("inner") as inner_cid:
                assert correlation_id_var.get() == "inner"
            assert correlation_id_var.get() == "outer"
        assert correlation_id_var.get() is None

    def test_clears_on_exception(self):
        with pytest.raises(RuntimeError):
            with request_trace("err-trace"):
                raise RuntimeError("fail")
        assert correlation_id_var.get() is None


class TestResolveLevel:
    """Tests for _resolve_level helper."""

    @pytest.mark.parametrize(
        "name,expected",
        [
            ("DEBUG", logging.DEBUG),
            ("INFO", logging.INFO),
            ("WARN", logging.WARNING),
            ("WARNING", logging.WARNING),
            ("ERROR", logging.ERROR),
            ("CRITICAL", logging.CRITICAL),
        ],
    )
    def test_valid_levels(self, name: str, expected: int):
        assert _resolve_level(name) == expected

    def test_case_insensitive(self):
        assert _resolve_level("debug") == logging.DEBUG
        assert _resolve_level("Info") == logging.INFO

    def test_invalid_level_raises(self):
        with pytest.raises(ValueError, match="Invalid log level"):
            _resolve_level("TRACE")
