"""Fixtures shared by ``ContextualLogFormatter`` conversion tests.

The values here exercise hostile renderings: custom ``__str__``/``__repr__``
implementations, string subclasses that override ``translate``, and objects
whose text form raises. Keeping them in one module lets each test module stay
within the repository's file-size budget.
"""

from __future__ import annotations

import collections
import logging
import typing as typ

HOSTILE_TEXT = "abc\r\n2026-01-01 - [CRITICAL] - [forged] - injected"


def make_record(**fields: object) -> logging.LogRecord:
    """Create a log record carrying explicit correlation metadata."""
    record = logging.LogRecord(
        "test.contextual_log_formatter.conversions",
        logging.INFO,
        __file__,
        1,
        "handled request",
        (),
        None,
    )
    for name, value in fields.items():
        setattr(record, name, value)
    return record


def raise_value_error() -> None:
    """Raise a ``ValueError`` for traceback rendering."""
    raise ValueError("boom")


class HostileRepr:
    """Object whose string form is safe but whose representation is hostile."""

    @typ.override
    def __str__(self) -> str:
        """Return a safe text form."""
        return "safe-text"

    @typ.override
    def __repr__(self) -> str:
        """Return metadata that would forge an extra log line."""
        return HOSTILE_TEXT


class HostileStr(collections.UserString):
    """String-like value whose ``str`` rendering is hostile."""

    @typ.override
    def __str__(self) -> str:
        """Return metadata that would forge an extra log line."""
        return HOSTILE_TEXT


class StatefulStr:
    """Object whose first ``str`` call is safe and whose second is hostile."""

    def __init__(self) -> None:
        """Start with no recorded ``str`` calls."""
        self.calls = 0

    @typ.override
    def __str__(self) -> str:
        """Return safe text once, then forge an extra log line."""
        self.calls += 1
        return "safe" if self.calls == 1 else HOSTILE_TEXT


class StatefulRepr:
    """Object whose first ``repr`` call is safe and whose second is hostile."""

    def __init__(self) -> None:
        """Start with no recorded ``repr`` calls."""
        self.calls = 0

    @typ.override
    def __repr__(self) -> str:
        """Return a safe representation once, then forge a log line."""
        self.calls += 1
        return "safe" if self.calls == 1 else HOSTILE_TEXT


class Unrenderable:
    """Object whose text form raises, like a broken metadata value."""

    @typ.override
    def __str__(self) -> str:
        """Fail rather than produce text."""
        raise RuntimeError


class TranslateHostileStr(str):  # ruff: ignore[subclass-builtin] - test override.
    """String subclass whose ``translate`` returns unchecked text."""

    @typ.override
    def translate(self, table: object) -> str:
        """Ignore the table and return text that would forge a log line."""
        return HOSTILE_TEXT


class StrReturnsSubclass:
    """Object whose ``__str__`` returns a string subclass."""

    @typ.override
    def __str__(self) -> str:
        """Return a subclass whose ``translate`` must not be trusted."""
        return TranslateHostileStr("safe-content")


class ReprReturnsSubclass:
    """Object whose ``__repr__`` returns a string subclass."""

    @typ.override
    def __repr__(self) -> str:
        """Return a subclass whose ``translate`` must not be trusted."""
        return TranslateHostileStr("safe-content")
