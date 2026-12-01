"""Formatter ``defaults`` handling for ``ContextualLogFormatter``.

Defaults can supply a correlation field when a record does not, so they must
pass through the same rendering checks as record attributes.
"""

from __future__ import annotations

import logging
import sys
import typing as typ

import pytest

from falcon_correlate import ContextualLogFormatter
from falcon_correlate.unittests.contextual_log_formatter_fixtures import (
    HOSTILE_TEXT,
    Unrenderable,
    make_record,
    raise_value_error,
)

_ESCAPED_HOSTILE_TEXT = HOSTILE_TEXT.replace("\r", "\\r").replace("\n", "\\n")


class _SlottedRecord(logging.LogRecord):
    """Record subclass whose correlation ID is a slot, not a dict entry."""

    __slots__ = ("correlation_id",)


class _ClassFieldRecord(logging.LogRecord):
    """Record subclass whose correlation ID is a class attribute."""

    correlation_id = "class-only"


class _PropertyRecord(logging.LogRecord):
    """Record subclass whose correlation ID property must not be evaluated."""

    @property
    def correlation_id(self) -> str:
        """Fail if the formatter reads unused metadata through the instance."""
        raise RuntimeError


class _RaisingDescriptor:
    """Descriptor whose access raises ``RuntimeError``."""

    def __get__(self, instance: object, owner: type | None = None) -> str:
        """Fail rather than return a value."""
        raise RuntimeError


class _MissingDescriptor:
    """Descriptor whose access raises ``AttributeError``."""

    def __get__(self, instance: object, owner: type | None = None) -> str:
        """Pretend the attribute is absent."""
        raise AttributeError


class _DescriptorBase(logging.LogRecord):
    """Record base exposing a raising correlation ID descriptor."""

    correlation_id = _RaisingDescriptor()


class _InheritedDescriptorRecord(_DescriptorBase):
    """Record that inherits the raising descriptor."""


class _MissingDescriptorRecord(logging.LogRecord):
    """Record exposing a descriptor that raises ``AttributeError``."""

    correlation_id = _MissingDescriptor()


def _assert_single_safe_line(output: str) -> None:
    """Assert *output* holds one line with no raw control characters."""
    lines = output.splitlines()
    assert len(lines) == 1, f"expected one log line, got {lines!r}"
    assert not any(
        ord(character) < 0x20 or 0x7F <= ord(character) <= 0x9F
        for character in lines[0]
    ), f"expected no raw control characters, got {lines[0]!r}"


@pytest.mark.parametrize(
    ("fmt", "style"),
    [
        pytest.param("%(correlation_id)s|%(message)s", "%", id="percent"),
        pytest.param("$correlation_id|$message", "$", id="template"),
    ],
)
def test_default_is_escaped(fmt: str, style: typ.Literal["%", "$"]) -> None:
    """A rendered default correlation field is escaped like a record value."""
    formatter = ContextualLogFormatter(
        fmt, style=style, defaults={"correlation_id": HOSTILE_TEXT}
    )

    output = formatter.format(make_record())

    _assert_single_safe_line(output)
    assert _ESCAPED_HOSTILE_TEXT in output, f"expected escaped CRLF, got {output!r}"


def test_repr_default_is_escaped() -> None:
    """A representation conversion escapes the default's rendering."""
    formatter = ContextualLogFormatter(
        "%(correlation_id)r", defaults={"correlation_id": HOSTILE_TEXT}
    )

    output = formatter.format(make_record())

    _assert_single_safe_line(output)
    assert "abc\\r\\n" in output, f"expected escaped CRLF, got {output!r}"


def test_record_value_takes_precedence_over_default() -> None:
    """A record field is rendered instead of the default."""
    formatter = ContextualLogFormatter(
        "%(correlation_id)s", defaults={"correlation_id": HOSTILE_TEXT}
    )

    output = formatter.format(make_record(correlation_id="record-id"))

    assert output == "record-id", f"expected the record value, got {output!r}"


def test_missing_field_from_record_and_defaults_raises() -> None:
    """A field absent from both sources still raises the standard error."""
    formatter = ContextualLogFormatter("%(correlation_id)s")

    with pytest.raises(ValueError, match="correlation_id"):
        formatter.format(make_record())


def test_other_target_field_does_not_block_default_escaping() -> None:
    """A record carrying another target field still escapes the default."""
    formatter = ContextualLogFormatter(
        "%(correlation_id)s", defaults={"correlation_id": HOSTILE_TEXT}
    )

    output = formatter.format(make_record(user_id="user-1"))

    _assert_single_safe_line(output)
    assert _ESCAPED_HOSTILE_TEXT in output, f"expected escaped CRLF, got {output!r}"


def test_unused_default_is_not_rendered() -> None:
    """A default the format does not render cannot break the record."""
    formatter = ContextualLogFormatter(
        "%(message)s", defaults={"correlation_id": Unrenderable()}
    )

    output = formatter.format(make_record())

    assert output == "handled request", f"expected the message, got {output!r}"


@pytest.mark.parametrize(
    ("fmt", "style"),
    [
        pytest.param("%(correlation_id)s|%(message)s", "%", id="percent"),
        pytest.param("$correlation_id|$message", "$", id="template"),
    ],
)
def test_slotted_record_uses_escaped_default(
    fmt: str,
    style: typ.Literal["%", "$"],
) -> None:
    """A slotted field is not a dict entry, so the escaped default renders."""
    record = _SlottedRecord(
        "test.slotted", logging.INFO, __file__, 1, "handled request", (), None
    )
    record.correlation_id = "record-value"
    formatter = ContextualLogFormatter(
        fmt, style=style, defaults={"correlation_id": HOSTILE_TEXT}
    )

    output = formatter.format(record)

    _assert_single_safe_line(output)
    assert output == f"{_ESCAPED_HOSTILE_TEXT}|handled request", (
        f"expected the escaped default, got {output!r}"
    )
    assert record.correlation_id == "record-value", (
        f"expected the slot unchanged, got {record.correlation_id!r}"
    )
    assert "correlation_id" not in record.__dict__, (
        f"expected no dict entry on the original, got {record.__dict__!r}"
    )


@pytest.mark.parametrize("record_class", [_SlottedRecord, _ClassFieldRecord])
def test_non_dict_field_without_default_raises(
    record_class: type[logging.LogRecord],
) -> None:
    """A non-dict field does not satisfy logging's field lookup."""
    record = record_class(
        "test.non_dict", logging.INFO, __file__, 1, "handled request", (), None
    )
    formatter = ContextualLogFormatter("%(correlation_id)s")

    with pytest.raises(ValueError, match="correlation_id"):
        formatter.format(record)


def test_class_field_does_not_displace_default() -> None:
    """A class attribute is not a dict entry, so the escaped default renders."""
    record = _ClassFieldRecord(
        "test.class_field", logging.INFO, __file__, 1, "handled request", (), None
    )
    formatter = ContextualLogFormatter(
        "%(correlation_id)s", defaults={"correlation_id": HOSTILE_TEXT}
    )

    output = formatter.format(record)

    _assert_single_safe_line(output)
    assert output == _ESCAPED_HOSTILE_TEXT, (
        f"expected the escaped default, got {output!r}"
    )
    assert record.correlation_id == "class-only", (
        f"expected the class attribute unchanged, got {record.correlation_id!r}"
    )


@pytest.mark.parametrize("record_class", [_SlottedRecord, _ClassFieldRecord])
@pytest.mark.parametrize(
    ("fmt", "style"),
    [
        pytest.param("%(asctime)s|%(message)s", "%", id="percent"),
        pytest.param("$asctime|$message", "$", id="template"),
    ],
)
def test_unrendered_subclass_field_still_copies(
    record_class: type[logging.LogRecord],
    fmt: str,
    style: typ.Literal["%", "$"],
) -> None:
    """A target attribute keeps base writes off the original even if unused."""
    record = record_class(
        "test.unrendered", logging.INFO, __file__, 1, "handled request", (), None
    )
    if record_class is _SlottedRecord:
        typ.cast("_SlottedRecord", record).correlation_id = "slot-value"
    try:
        raise_value_error()
    except ValueError:
        record.exc_info = sys.exc_info()
    original_value = getattr(record, "correlation_id", None)

    output = ContextualLogFormatter(fmt, style=style).format(record)

    assert "handled request" in output, f"expected the message, got {output!r}"
    assert "message" not in record.__dict__, (
        f"expected message to stay off the original, got {record.__dict__!r}"
    )
    assert "asctime" not in record.__dict__, (
        f"expected asctime to stay off the original, got {record.__dict__!r}"
    )
    assert record.exc_text is None, (
        f"expected exc_text to stay unset, got {record.exc_text!r}"
    )
    assert getattr(record, "correlation_id", None) == original_value, (
        f"expected the target attribute unchanged, got {record.__dict__!r}"
    )


def test_unused_property_is_not_evaluated() -> None:
    """Presence detection must not invoke an unrendered property getter."""
    record = _PropertyRecord(
        "test.property", logging.INFO, __file__, 1, "handled request", (), None
    )

    output = ContextualLogFormatter("%(message)s").format(record)

    assert output == "handled request", f"expected the message, got {output!r}"
    assert "message" not in record.__dict__, (
        f"expected message to stay off the original, got {record.__dict__!r}"
    )


@pytest.mark.parametrize(
    "record_class", [_InheritedDescriptorRecord, _MissingDescriptorRecord]
)
@pytest.mark.parametrize(
    ("fmt", "style"),
    [
        pytest.param("%(asctime)s|%(message)s", "%", id="percent"),
        pytest.param("$asctime|$message", "$", id="template"),
    ],
)
def test_unused_descriptor_is_not_invoked(
    record_class: type[logging.LogRecord],
    fmt: str,
    style: typ.Literal["%", "$"],
) -> None:
    """Class-level descriptor detection must not call ``__get__``."""
    record = record_class(
        "test.descriptor", logging.INFO, __file__, 1, "handled request", (), None
    )
    try:
        raise_value_error()
    except ValueError:
        record.exc_info = sys.exc_info()

    output = ContextualLogFormatter(fmt, style=style).format(record)

    assert "handled request" in output, f"expected the message, got {output!r}"
    assert "message" not in record.__dict__, (
        f"expected message to stay off the original, got {record.__dict__!r}"
    )
    assert "asctime" not in record.__dict__, (
        f"expected asctime to stay off the original, got {record.__dict__!r}"
    )
    assert record.exc_text is None, (
        f"expected exc_text to stay unset, got {record.exc_text!r}"
    )


def test_defaults_mapping_is_not_modified() -> None:
    """Escaping a default leaves the caller's mapping unchanged."""
    defaults = {"correlation_id": HOSTILE_TEXT}

    ContextualLogFormatter("%(correlation_id)s", defaults=defaults).format(
        make_record()
    )

    assert defaults == {"correlation_id": HOSTILE_TEXT}, (
        f"expected the defaults mapping unchanged, got {defaults!r}"
    )
