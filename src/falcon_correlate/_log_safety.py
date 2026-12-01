"""Rendering rules that keep correlation metadata out of log lines.

``ContextualLogFormatter`` uses this module to escape ``correlation_id`` and
``user_id`` at the output boundary. The rules live here so the formatter module
stays within the repository's file-size budget and the translation table has a
single owner.
"""

from __future__ import annotations

import copy
import logging
import re
import string
import typing as typ

if typ.TYPE_CHECKING:
    import collections.abc as cabc

LOG_FIELD_NAMES: tuple[str, ...] = ("correlation_id", "user_id")

# Values arrive from task producers and remote callers, so every character that
# can start a new line in ``str.splitlines()`` must be escaped. The mapping is
# built once: generic ``\xNN`` forms first, then the readable short forms and
# the two Unicode separators override their generic entries.
_LOG_FIELD_ESCAPES: dict[int, str] = {
    **{code: f"\\x{code:02x}" for code in (*range(0x20), 0x7F, *range(0x80, 0xA0))},
    ord("\\"): "\\\\",
    ord("\r"): "\\r",
    ord("\n"): "\\n",
    ord("\t"): "\\t",
    0x2028: "\\u2028",
    0x2029: "\\u2029",
}
_TRANSLATION_TABLE = str.maketrans(_LOG_FIELD_ESCAPES)

# Percent-style conversions whose output must be escaped explicitly, and those
# whose output is safe by construction because numeric conversions cannot emit
# control characters. ``%c`` is absent deliberately: it renders an integer as
# an arbitrary character and is rejected. ``%%`` is a literal percent sign, so
# it must be consumed before a placeholder is looked for inside it, and the
# legacy ``h``/``l``/``L`` length modifiers are ignored by Python but still
# select the conversion that follows them. Python also accepts an empty
# precision (``%.c``), so the digits after the dot are optional.
_PERCENT_TOKEN_RE = re.compile(
    r"%%|%\((?P<field>correlation_id|user_id)\)"
    r"[#0+ -]*(?:\*|\d+)?(?:\.(?:\*|\d*))?"
    r"(?P<conversion>[hlL]?[diouxXeEfFgGcrsa])"
)

# Template fields are scanned with ``string.Template.pattern`` rather than a
# handwritten copy, so field boundaries match what the formatter will
# substitute exactly. In particular, the pattern matches identifiers in ASCII
# mode, so a character such as the Kelvin sign is literal text after a field.
_REPR_CONVERSIONS = frozenset("ra")
_NUMERIC_CONVERSIONS = frozenset("diouxXeEfFgG")


class UnsafeLogFormatError(ValueError):
    """Raised when a format string cannot render correlation metadata safely."""

    @classmethod
    def for_brace_style(cls) -> UnsafeLogFormatError:
        """Create an error for an unsupported brace-style format string."""
        return cls(
            "ContextualLogFormatter does not support brace-style format "
            "strings; use percent or template style"
        )

    @classmethod
    def for_character_conversion(cls, field: str) -> UnsafeLogFormatError:
        """Create an error for a ``%c`` conversion applied to *field*."""
        return cls(
            f"the %c conversion cannot safely render {field}; "
            "escape the value explicitly or use %s"
        )

    @classmethod
    def for_mixed_conversions(cls, field: str) -> UnsafeLogFormatError:
        """Create an error for conversions of *field* that render differently."""
        return cls(
            f"{field} cannot mix conversions that render it differently; "
            "use one conversion per field"
        )


def field_conversions(style: object, fmt: str | None) -> dict[str, str]:
    """Return the percent conversion used for each correlation metadata field."""
    # ``StrFormatStyle`` and ``StringTemplateStyle`` both subclass
    # ``PercentStyle``, so the more specific styles must be matched first.
    match style:
        case logging.StrFormatStyle():
            raise UnsafeLogFormatError.for_brace_style()
        case logging.StringTemplateStyle():
            return _template_fields(fmt)
        case logging.PercentStyle():
            return _percent_conversions(fmt)
        case _:
            return {}


def _template_fields(fmt: str | None) -> dict[str, str]:
    """Return the correlation fields that a template-style format uses."""
    used = {
        found["named"] or found["braced"]
        for found in string.Template.pattern.finditer(fmt or "")
    }
    return {name: "s" for name in LOG_FIELD_NAMES if name in used}


def _percent_conversions(fmt: str | None) -> dict[str, str]:
    """Return the percent conversions used for correlation metadata fields."""
    conversions: dict[str, str] = {}
    for found in _PERCENT_TOKEN_RE.finditer(fmt or ""):
        field = found["field"]
        if field is None:
            continue
        conversion = found["conversion"][-1]
        if conversion == "c":
            raise UnsafeLogFormatError.for_character_conversion(field)
        conversions[field] = _combine_conversions(
            field, conversions.get(field), conversion
        )
    return conversions


def _combine_conversions(
    field: str,
    existing: str | None,
    conversion: str,
) -> str:
    """Return the safe rendering shared by every occurrence of *field*."""
    if existing is None or existing == conversion:
        return conversion
    # Numeric conversions pass the original value through, so each placeholder
    # applies its own conversion. Text and representation conversions replace
    # the value with a single rendering, so different renderings are rejected.
    if {existing, conversion} <= _NUMERIC_CONVERSIONS:
        return existing
    raise UnsafeLogFormatError.for_mixed_conversions(field)


class _EscapedRepr(str):  # ruff: ignore[subclass-builtin] - controls ``%r`` output.
    """Escaped representation that a ``%r`` conversion emits verbatim."""

    def __repr__(self) -> str:
        """Return the escaped representation without quotation marks."""
        return str.__str__(self)


def escape_log_field(value: object, conversion: str) -> object:
    """Escape the rendering that *conversion* selects for a log field."""
    # Text conversions render ``str(value)`` (``%s`` and template style) or
    # ``repr(value)``/``ascii(value)``. Numeric conversions cannot emit control
    # characters, so their values are left untouched and keep working with
    # specifications such as ``%d``.
    if conversion in _REPR_CONVERSIONS:
        # ``repr`` of an exact string always escapes line boundaries, so it is
        # safe and stays byte-identical to the stock formatter. Any other
        # object may override ``__repr__``, so the rendered representation is
        # escaped and returned as a value whose own ``repr`` is that text. That
        # also avoids calling a stateful ``__repr__`` a second time during the
        # format operation.
        if type(value) is str:
            return value
        text = repr(value) if conversion == "r" else ascii(value)
        return _EscapedRepr(str.translate(text, _TRANSLATION_TABLE))
    if conversion in _NUMERIC_CONVERSIONS:
        return value
    # ``%s`` and template substitutions render ``str(value)``, including any
    # subclass override. Return the checked text so a stateful ``__str__`` is
    # not called a second time with different output. ``str.translate`` is
    # called unbound because a ``str`` subclass may override ``translate`` and
    # otherwise return unchecked text.
    return str.translate(str(value), _TRANSLATION_TABLE)


def _needs_copy(record: logging.LogRecord) -> bool:
    """Return whether base-formatter writes must stay off *record*."""
    # A subclass may expose the target through a slot, descriptor or custom
    # lookup, so never format a subclass in place. An exact ``LogRecord`` is
    # copied only when it carries a target field in its dictionary.
    if type(record) is not logging.LogRecord:
        return True
    return any(name in record.__dict__ for name in LOG_FIELD_NAMES)


def _fields_to_escape(
    record: logging.LogRecord,
    conversions: dict[str, str],
    defaults: cabc.Mapping[str, object],
) -> tuple[list[str], list[str]]:
    """Return rendered record fields and rendered default field names."""
    # Rendering follows ``logging.Formatter`` and resolves from
    # ``record.__dict__``: a slotted or class-level attribute does not displace
    # a default, and no attribute lookup invokes custom behaviour.
    record_fields = record.__dict__
    rendered_present = [
        name
        for name in LOG_FIELD_NAMES
        if name in record_fields and name in conversions
    ]
    rendered_defaults = [
        name
        for name in LOG_FIELD_NAMES
        if name not in record_fields and name in conversions and name in defaults
    ]
    return rendered_present, rendered_defaults


def copy_with_escaped_fields(
    record: logging.LogRecord,
    conversions: dict[str, str],
    defaults: cabc.Mapping[str, object] | None,
) -> logging.LogRecord | None:
    """Return a copy of *record* with escaped correlation fields, if any."""
    # A subclass, or an exact record carrying either target field, is formatted
    # on a copy, so the base formatter's ``message``, ``asctime`` and
    # ``exc_text`` writes do not reach the original. Only fields the format
    # renders are escaped; an unused field or default is left alone, so an
    # object whose ``__str__`` raises cannot break a record the stock formatter
    # would emit. A rendered field absent from the record may come from
    # ``defaults``; escaping it on the copy preserves record precedence and
    # leaves the mapping unchanged.
    default_values = defaults or {}
    rendered_present, rendered_defaults = _fields_to_escape(
        record, conversions, default_values
    )
    if not _needs_copy(record) and not rendered_defaults:
        return None

    escaped_record = copy.copy(record)
    for name in rendered_present:
        escaped_record.__dict__[name] = escape_log_field(
            record.__dict__[name], conversions[name]
        )
    for name in rendered_defaults:
        escaped_record.__dict__[name] = escape_log_field(
            default_values[name], conversions[name]
        )
    return escaped_record
