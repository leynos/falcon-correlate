"""Shared structlog test helpers for unit and BDD test suites.

This module provides the ``inject_correlation_context`` processor
function used by both the colocated unit tests and the BDD step
definitions.  Centralizing the implementation here avoids coupling
the BDD suite to the unit-test module and prevents divergence.

The processor mirrors the example documented in the users' guide.
"""

from __future__ import annotations

import typing as typ

from falcon_correlate import correlation_id_var, user_id_var

if typ.TYPE_CHECKING:
    import collections.abc as cabc


def inject_correlation_context(
    logger: object,
    method_name: str,
    event_dict: cabc.MutableMapping[str, typ.Any],
) -> cabc.MutableMapping[str, typ.Any]:
    """Inject correlation ID and user ID into structlog event dict.

    This is the same processor function documented in the users' guide.
    It reads from ``falcon-correlate``'s context variables and injects
    them into the event dictionary using ``setdefault`` so that
    explicitly bound values are preserved.

    Parameters
    ----------
    logger : object
        Structlog logger instance passed through by the processor chain.
    method_name : str
        Name of the logging method that triggered the processor.
    event_dict : MutableMapping[str, Any]
        Event payload to enrich with correlation metadata.

    Returns
    -------
    MutableMapping[str, Any]
        The value produced for the test scenario.
    """
    event_dict.setdefault("correlation_id", correlation_id_var.get() or "-")
    event_dict.setdefault("user_id", user_id_var.get() or "-")
    return event_dict
