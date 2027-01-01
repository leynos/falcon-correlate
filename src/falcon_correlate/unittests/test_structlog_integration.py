"""Unit tests for structlog integration patterns.

These tests validate the structlog integration approaches documented in
the users' guide.  They prove that:

1. ``structlog.contextvars.merge_contextvars()`` does NOT automatically
   pick up ``correlation_id_var`` and ``user_id_var`` (negative test
   documenting the limitation).
2. A custom structlog processor that reads from the library's context
   variables works correctly.
3. The ``bind_contextvars`` bridging approach works correctly.

All tests are skipped when ``structlog`` is not installed.
"""

from __future__ import annotations

import typing as typ

import pytest

structlog = pytest.importorskip("structlog")

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from structlog.typing import Processor

from falcon_correlate import (  # ruff: ignore[module-import-not-at-top-of-file] -- dependency probe first.
    correlation_id_var,
    user_id_var,
)
from tests.structlog_helpers import (  # ruff: ignore[module-import-not-at-top-of-file] -- dependency probe first.
    inject_correlation_context,
)


@pytest.fixture(autouse=True)
def _reset_structlog() -> cabc.Generator[None, None, None]:
    """Reset structlog configuration before and after each test."""
    structlog.contextvars.clear_contextvars()
    structlog.reset_defaults()
    yield
    structlog.contextvars.clear_contextvars()
    structlog.reset_defaults()


def _configure_structlog_with_capture(
    captured: list[dict[str, object]],
    *,
    include_custom_processor: bool = False,
) -> None:
    """Configure structlog with a capture processor.

    Parameters
    ----------
    captured : list[dict[str, object]]
        List to append captured event dicts to.
    include_custom_processor : bool
        If True, include ``inject_correlation_context`` in the
        processor chain.

    """
    processors: list[Processor] = [
        structlog.contextvars.merge_contextvars,
    ]
    if include_custom_processor:
        processors.append(inject_correlation_context)

    def _capture(
        logger: object,
        method_name: str,
        event_dict: cabc.MutableMapping[str, typ.Any],
    ) -> cabc.MutableMapping[str, typ.Any]:
        """Capture a structlog event for later assertions."""
        captured.append(dict(event_dict))
        raise structlog.DropEvent

    processors.append(_capture)

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(0),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )


def _run_isolated_structlog_test(
    isolated_context: cabc.Callable[[cabc.Callable[[], None]], None],
    setup_and_log: cabc.Callable[[list[dict[str, object]]], None],
) -> list[dict[str, object]]:
    """Run a structlog test in isolated context.

    Parameters
    ----------
    isolated_context : Callable
        The isolated_context fixture.
    setup_and_log : Callable
        A function that receives the captured list, sets up context
        variables, configures structlog, and logs a test message.

    Returns
    -------
    list[dict[str, object]]
        The captured log events.

    """
    captured: list[dict[str, object]] = []

    def test_logic() -> None:
        """Exercise the isolated logging scenario."""
        setup_and_log(captured)

    isolated_context(test_logic)
    return captured


class TestMergeContextvarsLimitation:
    """Tests proving merge_contextvars does not pick up library variables.

    These negative tests document the limitation that
    ``structlog.contextvars.merge_contextvars()`` only reads context
    variables bound via ``structlog.contextvars.bind_contextvars()``,
    not arbitrary ``contextvars.ContextVar`` instances such as
    ``correlation_id_var`` and ``user_id_var``.
    """

    def test_merge_contextvars_ignores_correlation_id_var(
        self,
        isolated_context: cabc.Callable[[cabc.Callable[[], None]], None],
    ) -> None:
        """Verify merge_contextvars does not pick up correlation_id_var."""

        def setup_and_log(
            captured: list[dict[str, object]],
        ) -> None:
            """Configure structlog state and emit a test event."""
            correlation_id_var.set("should-not-appear")
            _configure_structlog_with_capture(captured)
            structlog.get_logger().info("test")

        captured = _run_isolated_structlog_test(isolated_context, setup_and_log)

        assert len(captured) == 1, "expected len(captured) to equal 1"
        assert "correlation_id" not in captured[0], (
            "merge_contextvars should NOT pick up correlation_id_var, "
            f"but event contained: {captured[0]}"
        )

    def test_merge_contextvars_ignores_user_id_var(
        self,
        isolated_context: cabc.Callable[[cabc.Callable[[], None]], None],
    ) -> None:
        """Verify merge_contextvars does not pick up user_id_var."""

        def setup_and_log(
            captured: list[dict[str, object]],
        ) -> None:
            """Configure structlog state and emit a test event."""
            user_id_var.set("should-not-appear")
            _configure_structlog_with_capture(captured)
            structlog.get_logger().info("test")

        captured = _run_isolated_structlog_test(isolated_context, setup_and_log)

        assert len(captured) == 1, "expected len(captured) to equal 1"
        assert "user_id" not in captured[0], (
            "merge_contextvars should NOT pick up user_id_var, "
            f"but event contained: {captured[0]}"
        )


class TestCustomProcessorApproach:
    """Tests for the custom processor integration approach.

    These tests validate the ``inject_correlation_context`` processor
    function documented in the users' guide.
    """

    def test_custom_processor_injects_ids(
        self,
        isolated_context: cabc.Callable[[cabc.Callable[[], None]], None],
    ) -> None:
        """Verify custom processor injects both IDs from context variables."""

        def setup_and_log(
            captured: list[dict[str, object]],
        ) -> None:
            """Configure structlog state and emit a test event."""
            correlation_id_var.set("proc-cid-001")
            user_id_var.set("proc-uid-001")
            _configure_structlog_with_capture(captured, include_custom_processor=True)
            structlog.get_logger().info("test")

        captured = _run_isolated_structlog_test(isolated_context, setup_and_log)

        assert len(captured) == 1, "expected len(captured) to equal 1"
        assert captured[0]["correlation_id"] == "proc-cid-001", (
            f"expected 'proc-cid-001', got {captured[0].get('correlation_id')!r}"
        )
        assert captured[0]["user_id"] == "proc-uid-001", (
            f"expected 'proc-uid-001', got {captured[0].get('user_id')!r}"
        )

    def test_custom_processor_uses_placeholder_when_unset(
        self,
        isolated_context: cabc.Callable[[cabc.Callable[[], None]], None],
    ) -> None:
        """Verify custom processor uses '-' placeholder when context is empty."""

        def setup_and_log(
            captured: list[dict[str, object]],
        ) -> None:
            """Configure structlog state and emit a test event."""
            _configure_structlog_with_capture(captured, include_custom_processor=True)
            structlog.get_logger().info("test")

        captured = _run_isolated_structlog_test(isolated_context, setup_and_log)

        assert len(captured) == 1, "expected len(captured) to equal 1"
        assert captured[0]["correlation_id"] == "-", (
            f"expected '-', got {captured[0].get('correlation_id')!r}"
        )
        assert captured[0]["user_id"] == "-", (
            f"expected '-', got {captured[0].get('user_id')!r}"
        )

    def test_custom_processor_preserves_explicit_binding(
        self,
        isolated_context: cabc.Callable[[cabc.Callable[[], None]], None],
    ) -> None:
        """Verify setdefault preserves explicitly bound values."""
        captured: list[dict[str, object]] = []

        def test_logic() -> None:
            """Exercise the isolated logging scenario."""
            correlation_id_var.set("contextvar-value")
            structlog.contextvars.bind_contextvars(correlation_id="explicit-value")
            _configure_structlog_with_capture(captured, include_custom_processor=True)
            log = structlog.get_logger()
            log.info("test")

        isolated_context(test_logic)

        assert len(captured) == 1, "expected len(captured) to equal 1"
        assert captured[0]["correlation_id"] == "explicit-value", (
            "setdefault should preserve the explicitly bound value, "
            f"got {captured[0].get('correlation_id')!r}"
        )


class TestBindContextvarsApproach:
    """Tests for the bind_contextvars bridging approach.

    These tests validate the alternative approach where the user calls
    ``structlog.contextvars.bind_contextvars()`` to bridge the library's
    context variables into structlog's own context.
    """

    def test_bind_contextvars_makes_ids_available(
        self,
        isolated_context: cabc.Callable[[cabc.Callable[[], None]], None],
    ) -> None:
        """Verify bind_contextvars bridges library values into structlog."""
        captured: list[dict[str, object]] = []

        def test_logic() -> None:
            """Exercise the isolated logging scenario."""
            correlation_id_var.set("bind-cid-001")
            user_id_var.set("bind-uid-001")

            structlog.contextvars.bind_contextvars(
                correlation_id=correlation_id_var.get(),
                user_id=user_id_var.get(),
            )

            _configure_structlog_with_capture(captured)
            log = structlog.get_logger()
            log.info("test")

        isolated_context(test_logic)

        assert len(captured) == 1, "expected len(captured) to equal 1"
        assert captured[0]["correlation_id"] == "bind-cid-001", (
            f"expected 'bind-cid-001', got {captured[0].get('correlation_id')!r}"
        )
        assert captured[0]["user_id"] == "bind-uid-001", (
            f"expected 'bind-uid-001', got {captured[0].get('user_id')!r}"
        )
