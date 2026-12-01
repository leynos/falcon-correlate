# falcon-correlate User's Guide

This guide provides instructions for using `falcon-correlate`, a correlation ID
middleware for the Falcon web framework.

## Installation

```bash
pip install falcon-correlate
```

## Quick Start

Follow the [quickstart](quickstart.md) for the canonical tutorial. It shows a
minimal Falcon WSGI app, common configuration options, and standard logging
integration using runnable examples that are checked by the test suite.

## How It Works

The middleware provides two hook points in the request/response lifecycle:

1. **`process_request(req, resp)`**: Called before routing the request to a
   resource. This is where the correlation ID will be retrieved from incoming
   headers or generated.

2. **`process_response(req, resp, resource, req_succeeded)`**: Called after the
   resource responder has been invoked. This is where the correlation ID
   established by this middleware will be added to response headers and any
   cleanup will be performed.

For Falcon ASGI applications, `CorrelationIDMiddlewareASGI` exposes the same
hook names as coroutine methods. Request selection, response-header echoing,
and cleanup follow the same rules as the WSGI middleware.

ASGI context variables are request-local. While an ASGI request is running,
`req.context.correlation_id` and `correlation_id_var.get()` expose the same
active correlation ID to application code. Concurrent ASGI requests keep
separate values even when their resource responders overlap in the event loop.
After response processing completes, `correlation_id_var` is reset to its
previous ambient value. That value is usually `None` when no correlation ID was
set before the request, but nested or already-populated contexts can restore a
non-`None` value. Response header echoing still follows the
`echo_header_in_response` setting.

### Header retrieval and trusted source behaviour

During `process_request`, the middleware reads the configured header name and
checks whether the request originates from a trusted source. The correlation ID
stored on `req.context.correlation_id` is determined as follows:

1. If a valid header value is present, the request source is trusted, and the
   value passes validation (when a validator is configured), the incoming ID is
   accepted after trimming leading and trailing whitespace.

2. If a valid header value is present and the request source is trusted, but
   the value fails validation, the incoming ID is rejected and a new ID is
   generated. The validation failure is logged at `DEBUG` level.

3. If a valid header value is present but the request source is not trusted,
   the incoming ID is rejected and a new ID is generated using the configured
   generator. The validator is not called in this case.

4. If the header is missing, empty, or contains only whitespace, a new ID is
   generated using the configured generator.

When no validator is configured (the default), incoming IDs from trusted
sources are accepted without format checking, preserving backwards
compatibility.

This design ensures that every request receives a correlation ID for complete
traceability, while preventing untrusted clients from injecting arbitrary IDs
into the system.

## Configuration Options

The middleware accepts several configuration options as keyword-only arguments:

### `CorrelationIDConfig`

`CorrelationIDConfig` is the exported immutable configuration object used by
`CorrelationIDMiddleware`. It is a frozen dataclass, so configuration state is
validated and copied during construction, then exposed as read-only fields.

| Field                     | Type                        | Default                   | Description                                                                         |
| ------------------------- | --------------------------- | ------------------------- | ----------------------------------------------------------------------------------- |
| `header_name`             | `str`                       | `"X-Correlation-ID"`      | Header used for incoming and outgoing IDs.                                          |
| `trusted_sources`         | `Iterable[str]`             | `frozenset()`             | Trusted IP addresses or CIDR ranges.                                                |
| `generator`               | `Callable[[], str]`         | `default_uuid7_generator` | Callable used when the middleware creates a new ID.                                 |
| `validator`               | callable or `None`          | `None`                    | Optional validator for incoming trusted IDs.                                        |
| `echo_header_in_response` | `bool`                      | `True`                    | Whether to copy the resolved ID into the response header during `process_response`. |
| `metrics_recorder`        | `MetricsRecorder` or `None` | `None`                    | Optional synchronous callback for one selection event per request.                  |

*Table 1: `CorrelationIDConfig` fields and defaults.*

Pass a config object directly to build or share middleware configuration
explicitly:

```python
import falcon
from falcon_correlate import CorrelationIDConfig, CorrelationIDMiddleware

config = CorrelationIDConfig(
    trusted_sources=["10.0.0.0/8"],
    echo_header_in_response=True,
)
middleware = CorrelationIDMiddleware(config=config)
app = falcon.App(middleware=[middleware])
```

The `CorrelationIDConfig.from_kwargs()` classmethod mirrors the middleware's
keyword arguments and returns a validated config object. When `trusted_sources`
is omitted or `None`, it defaults to an empty `frozenset`. When `generator` is
omitted or `None`, it defaults to `default_uuid7_generator`. Unknown keyword
arguments raise `TypeError("Unknown keyword arguments: …")`, with the unknown
names sorted in the message.

```python
from falcon_correlate import CorrelationIDConfig, CorrelationIDMiddleware

config = CorrelationIDConfig.from_kwargs(
    header_name="X-Request-ID",
    trusted_sources=("127.0.0.1",),
)
middleware = CorrelationIDMiddleware(config=config)
```

The `trusted_sources` field is always frozen. Regardless of whether a `list`,
`set`, `tuple`, or other iterable is supplied, `config.trusted_sources` is a
`frozenset`, and mutations to the original input do not affect the config:

```python
from falcon_correlate import CorrelationIDConfig

sources = ["10.0.0.0/8"]
config = CorrelationIDConfig(trusted_sources=sources)
sources.append("192.168.0.0/16")  # mutation has no effect
assert "192.168.0.0/16" not in config.trusted_sources
```

### header_name

The HTTP header name used for incoming and outgoing correlation IDs.

- **Type**: `str`
- **Default**: `"X-Correlation-ID"`

```python
middleware = CorrelationIDMiddleware(header_name="X-Request-ID")
```

### trusted_sources

A collection of IP addresses or Classless Inter-Domain Routing (CIDR) subnets
considered trusted. Correlation IDs will only be accepted from requests
originating from these addresses.

- **Type**: `Iterable[str] | None`
- **Default**: `None` (no sources trusted)

Both exact IP addresses and CIDR subnet notation are supported:

```python
middleware = CorrelationIDMiddleware(
    trusted_sources=[
        "127.0.0.1",  # Exact IPv4 address
        "10.0.0.0/8",  # IPv4 CIDR subnet
        "192.168.1.0/24",  # Another IPv4 subnet
        "::1",  # Exact IPv6 address
        "2001:db8::/32",  # IPv6 CIDR subnet
    ]
)
```

**Important notes:**

- IP addresses and CIDR notations are validated at configuration time. Invalid
  formats will raise `ValueError`.
- CIDR notation must specify network addresses, not host addresses. For example,
  `10.0.0.0/24` is valid, but `10.0.0.5/24` will raise an error because it has
  host bits set.
- An empty or unspecified `trusted_sources` means no sources are trusted, and
  all incoming IDs are rejected. New IDs will be generated for every request.

**Security note**: Only add IP addresses that are fully trusted to propagate
correlation IDs. Misconfiguration could allow malicious actors to inject
arbitrary IDs.

### generator

A callable that generates new correlation IDs. Must take no arguments and
return a string.

- **Type**: `Callable[[], str] | None`
- **Default**: `default_uuid7_generator` (returns UUIDv7 hex strings via
  `uuid.uuid7()` when available, otherwise `uuid-utils`)

```python
import uuid


def custom_generator() -> str:
    return f"req-{uuid.uuid4().hex[:8]}"


middleware = CorrelationIDMiddleware(generator=custom_generator)
```

### validator

An optional callable that validates incoming correlation IDs during request
processing. Takes a string and returns `True` if the ID is valid, `False`
otherwise. When a validator is configured, incoming IDs from trusted sources
are checked before acceptance. Invalid IDs are discarded, a new ID is
generated, and the failure is logged at `DEBUG` level.

- **Type**: `Callable[[str], bool] | None`
- **Default**: `None` (no validation beyond trust checking)

When no validator is configured, incoming IDs from trusted sources are accepted
without format checking. This maintains backwards compatibility.

The library provides `default_uuid_validator` as a ready-to-use validator that
accepts any standard UUID format (versions 1-8), both hyphenated (
`xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx`) and hex-only (32 characters). It is
case-insensitive and rejects empty, malformed, or excessively long strings.

```python
from falcon_correlate import CorrelationIDMiddleware, default_uuid_validator

# Use the built-in UUID validator
middleware = CorrelationIDMiddleware(validator=default_uuid_validator)
```

For custom validation requirements, a custom validator function can be provided:

```python
import re

UUID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


def uuid_validator(value: str) -> bool:
    return bool(UUID_PATTERN.match(value))


middleware = CorrelationIDMiddleware(validator=uuid_validator)
```

**Logging note**: When an incoming ID fails validation, the middleware logs a
`DEBUG`-level message. The rejected value is not included in the log to avoid
log injection and privacy risks. To see these messages, configure logging to
capture `DEBUG` output from the `falcon_correlate.middleware` logger.

### Configuration and generator errors

Configuration validation failures are logged at `DEBUG` by the
`falcon_correlate.middleware_config` logger. Each record has the structured
fields `config_field` and `config_rejected_value`. Rejected strings are
rendered with `repr()`, which escapes carriage returns and newlines. Other
rejected values are rendered by qualified type name. Non-callable `generator`
and `validator` values, and non-callable or asynchronous `metrics_recorder`
values, are reported by type name only.

If the configured generator raises during a request, the
`falcon_correlate.middleware` logger emits an `ERROR` record with
`exc_info=True` and the configured `header_name`. It does not attach the
incoming ID. The middleware then propagates the original exception.

### `metrics_recorder`

`metrics_recorder` receives one immutable `CorrelationIDSelectionEvent` after
the incoming ID has been classified and before any fallback ID is generated.
One event is sent for every request outcome, including missing and untrusted
headers, so the selection result remains available even if fallback generation
later fails. Its fields are `outcome`, `trust`, and the configured
`header_name` mapped to a finite label. `X-Correlation-ID` and `X-Request-ID`
retain their canonical names; every other configured header maps to `other`.
The event does not contain the incoming ID or `remote_addr`.

The callback runs synchronously for both WSGI and ASGI middleware. Keep it
quick and non-blocking: an ASGI callback runs on the event loop. If a recorder
raises an exception, the middleware logs a `WARNING`, ignores the recorder
failure, and continues processing the request.

The possible selection outcomes are:

| Outcome                    | Meaning                                                     |
| -------------------------- | ----------------------------------------------------------- |
| `missing`                  | No non-blank incoming ID was supplied.                      |
| `untrusted`                | An incoming ID came from a source outside configured trust. |
| `accepted`                 | A trusted incoming ID passed validation.                    |
| `rejected_invalid`         | A trusted incoming ID failed validation.                    |
| `rejected_validator_error` | The validator or its result raised during validation.       |

*Table 2: Incoming correlation ID selection outcomes.*

The trust value records whether the source was checked:

| Trust           | Meaning                                                        |
| --------------- | -------------------------------------------------------------- |
| `trusted`       | The request source matched a configured trusted network.       |
| `untrusted`     | The request source did not match a configured trusted network. |
| `not_evaluated` | No non-blank incoming ID was present.                          |

*Table 3: Source trust values in selection events.*

A backend can use the enum outcomes, trust values, and allowlisted header
labels as stable counter labels. Assuming `counter` is a counter supplied by
the backend, a recorder can increment it with bounded event labels and be
passed directly to middleware or through a pre-built configuration:

```python
from falcon_correlate import (
    CorrelationIDConfig,
    CorrelationIDMiddleware,
    CorrelationIDSelectionEvent,
)


def record_selection(event: CorrelationIDSelectionEvent) -> None:
    counter.labels(
        outcome=event.outcome.value,
        trust=event.trust.value,
        header_name=event.header_name,
    ).inc()


middleware = CorrelationIDMiddleware(metrics_recorder=record_selection)
config = CorrelationIDConfig(metrics_recorder=record_selection)
configured_middleware = CorrelationIDMiddleware(config=config)
```

The event omits request-specific values, and its header label comes from a
finite allowlist. Do not derive labels from incoming IDs or client addresses.

## Context Variables

The middleware provides two `contextvars.ContextVar` instances for
request-scoped storage. These variables make the correlation ID and user ID
available throughout the application — including code that does not have access
to Falcon's `req` object, such as logging filters, utility functions, and
downstream service clients.

### correlation_id_var

A context variable for the current request's correlation ID.

- **Type**: `contextvars.ContextVar[str | None]`
- **Default**: `None`

```python
from falcon_correlate import correlation_id_var

# Retrieve the current correlation ID (None if not set)
cid = correlation_id_var.get()
```

### user_id_var

A context variable for the current request's authenticated user ID.

- **Type**: `contextvars.ContextVar[str | None]`
- **Default**: `None`

```python
from falcon_correlate import user_id_var

# Retrieve the current user ID (None if not set)
uid = user_id_var.get()
```

**Note**: `correlation_id_var` lifecycle is managed automatically by the
middleware. It is set during `process_request` and reset during
`process_response`, including request-failure paths. The `user_id_var` is
intended for use by authentication middleware or application code that
identifies the current user.

## Accessing the correlation ID

The middleware provides two ways to access the current request's correlation
ID. Both methods always return the same value for the duration of a request,
because the middleware sets them from the same source in `process_request`.

### Via `req.context.correlation_id`

Within Falcon responders, hooks, and any code that has access to the `req`
object, the correlation ID is available directly on the request context:

```python
class MyResource:
    def on_get(self, req, resp):
        cid = req.context.correlation_id
        resp.media = {"correlation_id": cid}
```

This is the simplest approach when `req` is already in scope.

### Via `correlation_id_var.get()`

In code that does not have access to the Falcon `req` object — such as logging
filters, utility functions, and downstream service clients — use the context
variable instead:

```python
from falcon_correlate import correlation_id_var


def build_downstream_headers():
    cid = correlation_id_var.get()
    if cid is not None:
        return {"X-Correlation-ID": cid}
    return {}
```

### When to use each method

| Method                       | Use when                                                                                                                    |
| ---------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| `req.context.correlation_id` | Code already has access to the Falcon `req` object (responders, hooks, middleware). Simpler and more explicit.              |
| `correlation_id_var.get()`   | Code does not have access to `req` (logging filters, utility functions, service clients, Celery tasks). Framework-agnostic. |

Both methods are kept in sync by the middleware. There is no need to choose one
exclusively — use whichever is most convenient for the call site.

### echo_header_in_response

Whether to copy the resolved correlation ID into the configured response header
during `process_response`.

- **Type**: `bool`
- **Default**: `True`

When enabled, the middleware uses the same `header_name` value for both the
incoming request header and the outgoing response header. It only echoes a
correlation ID that this middleware established during `process_request`; a
pre-existing `req.context.correlation_id` from other code is not echoed. If the
response already has a header with that name, it is overwritten with the
resolved correlation ID.

```python
# Disable echoing correlation ID in responses
middleware = CorrelationIDMiddleware(echo_header_in_response=False)
```

Example request and response:

```http
GET /hello HTTP/1.1
Host: api.example.com
X-Correlation-ID: 7f0c8a2f1b2e4a3b9d0f5c6e7a8b9c0d

HTTP/1.1 200 OK
Content-Type: application/json
X-Correlation-ID: 7f0c8a2f1b2e4a3b9d0f5c6e7a8b9c0d
```

With `echo_header_in_response=False`, the request still gets a correlation ID
internally, but the response omits the correlation header.

## Logging integration

The library provides `ContextualLogFilter`, a `logging.Filter` subclass that
automatically injects the current correlation ID and user ID into log records,
and `ContextualLogFormatter`, a `logging.Formatter` subclass that safely
renders them. This allows format strings to include `%(correlation_id)s` and
`%(user_id)s` without any manual per-call effort.

When a context variable is not set (for example, outside a request), the
placeholder string `"-"` is used instead.  If the record already carries the
attribute (e.g. attached via `extra=` or a `LoggerAdapter`), the existing value
is preserved and the filter does not overwrite it.

### Basic usage

Attach the filter and formatter to a handler:

```python
import logging
from falcon_correlate import ContextualLogFilter, ContextualLogFormatter

handler = logging.StreamHandler()
handler.addFilter(ContextualLogFilter())
handler.setFormatter(
    ContextualLogFormatter(
        "%(asctime)s [%(correlation_id)s] [%(user_id)s] %(name)s - %(message)s"
    )
)

logger = logging.getLogger("myapp")
logger.addHandler(handler)
logger.setLevel(logging.INFO)
```

### Recommended format string

The library exports `RECOMMENDED_LOG_FORMAT`, a ready-made format string that
includes a timestamp, log level, correlation ID, user ID, logger name, and
message:

```python
from falcon_correlate import RECOMMENDED_LOG_FORMAT

# Value:
# "%(asctime)s - [%(levelname)s] - [%(correlation_id)s] - "
# "[%(user_id)s] - %(name)s - %(message)s"
```

This produces output like:

```plaintext
2026-02-25 14:30:00,123 - [INFO] - [abc123] - [user42] - myapp - Handling request
```

Use it with a handler:

```python
import logging
from falcon_correlate import (
    RECOMMENDED_LOG_FORMAT,
    ContextualLogFilter,
    ContextualLogFormatter,
)

handler = logging.StreamHandler()
handler.addFilter(ContextualLogFilter())
handler.setFormatter(ContextualLogFormatter(RECOMMENDED_LOG_FORMAT))

logger = logging.getLogger("myapp")
logger.addHandler(handler)
logger.setLevel(logging.INFO)
```

The constant is provided as a convenience; callers may supply a custom format
string if the recommended layout does not suit their needs. Use
`ContextualLogFormatter` rather than `logging.Formatter` so the correlation
fields are escaped; see [Safe plaintext rendering](#safe-plaintext-rendering).

### Using `dictConfig`

For applications that configure logging via `logging.config.dictConfig`, the
filter and formatter can be referenced by their dotted paths:

```python
import logging.config

LOGGING_CONFIG = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "contextual": {
            "()": "falcon_correlate.ContextualLogFilter",
        },
    },
    "formatters": {
        "standard": {
            "class": "falcon_correlate.ContextualLogFormatter",
            "format": (
                "%(asctime)s [%(levelname)s] [%(correlation_id)s] "
                "[%(user_id)s] %(name)s: %(message)s"
            ),
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
            "filters": ["contextual"],
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
}

logging.config.dictConfig(LOGGING_CONFIG)
```

### Placeholder behaviour

When the correlation ID or user ID context variable is not set, the filter
substitutes the string `"-"` on the log record. This ensures that format
strings referencing `%(correlation_id)s` or `%(user_id)s` never raise a
`KeyError` and produce clean output even outside request handling:

```plaintext
2026-02-23 12:00:00 [INFO] [-] [-] myapp: Application started
2026-02-23 12:00:01 [INFO] [abc123] [user42] myapp: Handling request
```

### Preserving explicit metadata

The filter only fills in attributes that are **missing** from the record. If a
caller already attached `correlation_id` or `user_id` via `extra=` or a
`LoggerAdapter`, the filter preserves those values.  This is useful for
background jobs or other non-request code paths that want to supply their own
traceability IDs:

```python
logger.info(
    "Running background job",
    extra={"correlation_id": "job-abc-123"},
)
# The filter will NOT overwrite "job-abc-123" with the contextvar
# value (or the "-" placeholder).
```

`ContextualLogFormatter` escapes explicit metadata too, because it escapes
whatever `correlation_id` and `user_id` the record carries at render time.

### Safe plaintext rendering

Correlation metadata can come from outside the application. A Celery task
producer controls `task.request.correlation_id`, for example, and a trusted
HTTP peer can supply an incoming ID. Those values may contain line breaks,
escape sequences, or other control characters. A plain `logging.Formatter`
renders them verbatim, so a crafted ID could fabricate log records or corrupt a
terminal.

`ContextualLogFormatter` is the logging-output safety boundary. It copies each
record before formatting and escapes the `correlation_id` and `user_id` fields
on the copy:

| Character kind                        | Rendered as        |
| ------------------------------------- | ------------------ |
| Backslash                             | `\\`               |
| Carriage return, line feed, tab       | `\r`, `\n`, `\t`   |
| Other C0 controls, DEL, C1 controls   | `\xNN`             |
| Unicode line and paragraph separators | `\u2028`, `\u2029` |

Printable text, including non-ASCII identifiers, is unchanged.

Wire it with the filter:

```python
import logging
from falcon_correlate import (
    RECOMMENDED_LOG_FORMAT,
    ContextualLogFilter,
    ContextualLogFormatter,
)

handler = logging.StreamHandler()
handler.addFilter(ContextualLogFilter())
handler.setFormatter(ContextualLogFormatter(RECOMMENDED_LOG_FORMAT))
```

Or through `dictConfig`:

```python
"formatters": {
    "standard": {
        "class": "falcon_correlate.ContextualLogFormatter",
        "format": RECOMMENDED_LOG_FORMAT,
    },
},
```

The escaped fields are `correlation_id` and `user_id` only, whichever way the
record received them: from the context variables, from `extra=`, or from a
`LoggerAdapter`. The formatter escapes the rendering selected by the format
string: text conversions (`%s`, `%r`, `%a`, and template substitutions) escape
their text, `repr`, or `ascii` output, while numeric conversions such as
`%(user_id)d` keep working because numeric conversions cannot emit control
characters. A non-text value whose selected rendering contains a control
character is escaped as text instead. Only fields that the format string
renders are escaped, so an unused metadata attribute cannot affect formatting.

Percent (`%`) and template (`$`) styles are supported. The `%c` conversion is
rejected, including its `%hc`, `%lc` and `%Lc` forms, because it renders an
integer as an arbitrary character; brace (`{`) style is rejected because its
format-spec language can render arbitrary text that the formatter cannot
intercept. A field may appear more than once when its occurrences use the same
conversion, or several numeric conversions, which each apply to the original
value. Mixing conversions that render a field differently, such as `%s` with
`%r`, raises `ValueError`. These errors are raised when the formatter is
constructed. Messages, exception text and other record attributes are outside
the formatter's scope. A `defaults` value that supplies a rendered correlation
field is escaped like a record value, with the record taking precedence.

Escaping is a rendering decision. When a correlation field is rendered, the
original record and the context variables keep their raw values, so structured
handlers still see the original data and downstream propagation (HTTP headers,
Celery message properties) still receives the exact correlation ID. Escaping
does not make every value valid on every transport: HTTPX, for example, can
reject a correlation ID containing CR or LF when it sends an HTTP/1.1 request.

An exact `LogRecord` that carries neither correlation field is formatted
directly, preserving the standard `logging.Formatter` behaviour, including the
`ValueError` raised when a format string references a missing field. A record
that carries a field the format does not render, and every `LogRecord`
subclass, is still formatted on a copy, so the base formatter cannot add
`message`, `asctime` or `exc_text` to the original.

## Structlog integration

For applications using [structlog](https://www.structlog.org/) for structured
logging, the correlation ID and user ID context variables can be included in
structured log output without any additional library code.

### How it works

The `falcon-correlate` middleware stores the correlation ID and user ID in
standard `contextvars.ContextVar` instances (`correlation_id_var` and
`user_id_var`). Structlog provides a `merge_contextvars` processor that merges
context variables into the log event dictionary, but this processor only picks
up variables bound via `structlog.contextvars.bind_contextvars()` — it does not
automatically read arbitrary `ContextVar` instances such as
`correlation_id_var` and `user_id_var`.

To bridge this gap, a small custom processor can be added to the structlog
configuration that reads directly from `falcon-correlate`'s context variables.

### Custom processor (recommended)

Define a processor function that reads from the library's context variables and
adds them to the structlog event dictionary:

```python
from falcon_correlate import correlation_id_var, user_id_var


def inject_correlation_context(
    logger: object,
    method_name: str,
    event_dict: dict[str, object],
) -> dict[str, object]:
    """Inject correlation ID and user ID into structlog event dict."""
    event_dict.setdefault("correlation_id", correlation_id_var.get() or "-")
    event_dict.setdefault("user_id", user_id_var.get() or "-")
    return event_dict
```

Then include it in the structlog processor chain at application startup:

```python
import structlog

structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,  # optional, see note below
        inject_correlation_context,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.dev.ConsoleRenderer(),
    ],
    logger_factory=structlog.PrintLoggerFactory(),
)
```

`merge_contextvars` is not required by `inject_correlation_context` — the
custom processor reads directly from `falcon-correlate`'s context variables.
However, including `merge_contextvars` allows any additional values bound via
`structlog.contextvars.bind_contextvars()` elsewhere in the application to
appear in the log output as well. It can safely be omitted if that capability
is not needed.

This produces structured output like:

```plaintext
2026-02-27T12:00:00Z [info     ] Handling request    correlation_id=abc123 user_id=user42
```

The processor uses `setdefault` so that values explicitly bound via
`structlog.contextvars.bind_contextvars()` or passed as keyword arguments to
the logger are preserved, matching the "fill, don't overwrite" behaviour of
`ContextualLogFilter`.

This enrichment does not escape values. `structlog.dev.ConsoleRenderer` also
does not guarantee single-line output for arbitrary field values. When
correlation metadata can come from an untrusted producer, render with
`structlog.processors.JSONRenderer` (or another structured renderer) rather than
`ConsoleRenderer`.

### Alternative: `bind_contextvars` in middleware

As an alternative to the custom processor, the context variables can be bridged
by calling `structlog.contextvars.bind_contextvars()` in a second Falcon
middleware that runs after `CorrelationIDMiddleware`:

```python
import structlog
from falcon_correlate import correlation_id_var, user_id_var


class StructlogContextMiddleware:
    """Bridge falcon-correlate context variables into structlog."""

    def process_request(self, req, resp):
        cid = correlation_id_var.get()
        uid = user_id_var.get()
        structlog.contextvars.bind_contextvars(
            correlation_id=cid or "-",
            user_id=uid or "-",
        )

    def process_response(self, req, resp, resource, req_succeeded):
        structlog.contextvars.clear_contextvars()
```

This approach works with `structlog.contextvars.merge_contextvars()` in the
processor chain without needing a custom processor. However, the custom
processor approach above is preferred because it requires no additional
middleware and no per-request bridging calls.

### Note on `merge_contextvars`

`structlog.contextvars.merge_contextvars()` only merges context variables bound
via `structlog.contextvars.bind_contextvars()`. It does not automatically pick
up arbitrary `contextvars.ContextVar` instances such as `correlation_id_var` and
`user_id_var`. This is why a bridging step — either the custom processor or
the middleware approach above — is required.

## httpx propagation

When making outgoing HTTP calls to downstream services, the correlation ID
should be propagated so that the entire request chain can be traced. The
library provides both wrapper functions and reusable transports for `httpx`
that handle this automatically.

**Note**: `httpx` is an optional dependency. Install it separately:

```bash
pip install httpx
```

### Choosing an approach

Use the wrapper functions when requests are made ad hoc and the call site
already controls the `httpx.request(...)` invocation. Use the transport classes
when the application relies on shared `httpx.Client` or `httpx.AsyncClient`
instances and wants correlation header injection to happen transparently for
every request sent through that client.

### Synchronous wrapper usage

Use `request_with_correlation_id` as a drop-in replacement for `httpx.request`:

```python
from falcon_correlate import request_with_correlation_id

# The correlation ID header is injected automatically
# when correlation_id_var is set (e.g. during a Falcon request).
response = request_with_correlation_id("GET", "https://api.example.com/data")
```

All keyword arguments are passed through to `httpx.request`:

```python
response = request_with_correlation_id(
    "POST",
    "https://api.example.com/submit",
    json={"key": "value"},
    headers={"Authorization": "Bearer token"},
    timeout=10,
)
```

### Asynchronous wrapper usage

Use `async_request_with_correlation_id` for async code:

```python
from falcon_correlate import async_request_with_correlation_id

response = await async_request_with_correlation_id(
    "GET", "https://api.example.com/data"
)
```

The async variant creates a temporary `httpx.AsyncClient` for each call.

### Transport usage with shared clients

Use `CorrelationIDTransport` for a reusable synchronous client:

```python
import httpx
from falcon_correlate import CorrelationIDTransport

base_transport = httpx.HTTPTransport()

with httpx.Client(transport=CorrelationIDTransport(base_transport)) as client:
    response = client.get("https://api.example.com/data")
```

Calling `CorrelationIDTransport.close()` delegates shutdown to the wrapped
transport and forwards its runtime return value. Its declared return type
remains `None` to match the HTTPX transport interface.

Use `AsyncCorrelationIDTransport` for a reusable async client:

```python
import httpx
from falcon_correlate import AsyncCorrelationIDTransport

base_transport = httpx.AsyncHTTPTransport()

async with httpx.AsyncClient(
    transport=AsyncCorrelationIDTransport(base_transport)
) as client:
    response = await client.get("https://api.example.com/data")
```

Calling `AsyncCorrelationIDTransport.aclose()` delegates shutdown to the
wrapped transport and forwards its runtime return value, although its declared
return type remains `None` to match the HTTPX transport interface.

The transport classes preserve an explicitly supplied correlation header on the
outgoing request. If the caller already set `X-Correlation-ID`,
`falcon-correlate` leaves that value unchanged.

### HTTP client behaviour

- When `correlation_id_var` is set (i.e. during a Falcon request handled
  by `CorrelationIDMiddleware`), the `X-Correlation-ID` header is added to the
  outgoing request.
- When `correlation_id_var` is not set (e.g. outside request handling),
  no header is added.
- Existing headers passed by the caller are always preserved. The correlation
  ID header is added alongside them, never replacing them.
- If the caller explicitly sets the correlation header itself, both the wrapper
  functions and the transport classes keep the caller's value.

## Celery propagation

When Falcon request-handling code publishes Celery tasks, the current
correlation ID can be copied into the outgoing task message's Advanced Message
Queuing Protocol (AMQP) `correlation_id` property. When a Celery worker later
executes a task carrying that value, `falcon-correlate` also makes it available
through `correlation_id_var` for the lifetime of the task body.

**Note**: Celery is an optional dependency. Install the package with the Celery
extra in any process that publishes tasks:

```bash
pip install "falcon-correlate[celery]"
```

If the Celery extra is not installed, importing `falcon_correlate` and
`falcon_correlate.celery` remains safe. The Celery signal integration simply
stays inactive, and Celery-specific project tests are reported as skipped in
test environments where the optional dependency is absent.

### Recommended setup with `configure_celery_correlation()`

Use `configure_celery_correlation(app)` in each publisher and worker process.
This is the recommended and required activation API for automatic integration.

Call it during Celery application setup:

```python
from celery import Celery
from falcon_correlate import CorrelationIDMiddleware, configure_celery_correlation

celery_app = configure_celery_correlation(
    Celery("myapp", broker="redis://localhost:6379/0")
)
middleware = CorrelationIDMiddleware()
```

The helper connects the `before_task_publish`, `task_prerun`, and
`task_postrun` receivers with stable dispatch UIDs in one idempotent call and
returns the same app instance. It also wraps the app's `send_task` method so
the publish handler can identify the actual publishing app while Celery emits
its global signal. The helper defers result-backend inspection until an
eligible publish has an ambient correlation ID and message properties, so it
does not freeze Celery's lazy backend before application configuration has
loaded. The first eligible publish attempts inspection, and only a definite
verdict is cached for that app; failed inspections remain uncached and can be
retried on later eligible publishes. While the verdict is unknown, Celery's
task ID is preserved. Configured app instances must be hashable and
weak-referenceable for the per-app verdict cache; Celery's own application
instances satisfy this requirement.

Calling the helper is required for package-managed Celery propagation. Importing
`falcon_correlate` or `falcon_correlate.celery` does not import Celery or
connect the handlers, so library consumers can safely read the ambient context
variable without mutating Celery's process-global signal registry. For workers,
put the call in the module that defines the Celery app so
`celery -A <module> worker` activates the handlers when it imports that module.

Those imports also emit no activation diagnostics. Each explicit configuration
outcome is reported once per app through the `falcon_correlate.celery` logger:
complete activation is `INFO`, and incomplete setup is `WARNING`. The record
describes the three signal connections, publisher context setup, and the
result-backend verdict. The activation record reports `unknown` because
inspection is deferred. An eligible publish caches a definite verdict
internally when inspection succeeds; this does not update or replace the
activation record. An `unknown` backend verdict does not make registration
incomplete. Records contain bounded status fields only; they do not include app
representations, backend URIs, credentials, payloads, correlation IDs, or user
IDs. The application controls whether `INFO` records are visible. These records
confirm explicit setup only; they cannot detect a missing call to
`configure_celery_correlation()`.

After explicit publisher configuration, normal task publishing APIs such as
`delay()` and `apply_async()` propagate the request correlation ID when the
publishing app's result backend is not `rpc://`. With the `rpc://` backend,
Celery's task-ID correlation value is preserved. After explicit worker
configuration, task execution sees the incoming value through
`correlation_id_var.get()`.

```python
from falcon_correlate import correlation_id_var


def enqueue_invoice_email(user_id: str) -> None:
    # During request handling, CorrelationIDMiddleware has already populated
    # correlation_id_var for the current context.
    send_invoice_email.delay(user_id)
    assert correlation_id_var.get() is not None
```

```python
from falcon_correlate import correlation_id_var


@celery_app.task(bind=True)
def send_invoice_email(self, user_id: str) -> None:
    task_correlation_id = correlation_id_var.get()
    assert task_correlation_id == self.request.correlation_id
```

### Behaviour

- When `correlation_id_var` is set and a configured app publishes through its
  `send_task` method, the first eligible publish with message properties
  attempts result-backend inspection if no verdict is cached. A definite
  verdict is cached only after successful inspection, and that cached value
  controls later propagation. A non-RPC backend uses the ambient request value
  as the publish-time `correlation_id`; an RPC backend preserves Celery's task
  ID. This remains correct when `send_task()` publishes a task name registered
  on another app.
- The `before_task_publish` signal's `sender` is a task name, not the publisher
  app. Configured apps therefore establish publisher identity around
  `send_task()`; the handler does not infer it from task-registry ownership.
  Signals emitted without that configured publisher context fall back to
  Celery's active app.
- If backend URI inspection raises, the verdict is not cached and the handler
  preserves Celery's task ID until a later inspection succeeds.
- When `correlation_id_var` is not set, `falcon-correlate` leaves Celery's
  generated publish value unchanged.
- If the caller passes `apply_async(correlation_id=...)` while a request
  correlation ID is present, the ambient request value wins. Celery already
  fills `correlation_id` by default, so overwriting the publish value is the
  only way to guarantee request-to-task propagation through
  `before_task_publish`.
- If the publishing app's result backend is `rpc://`, `falcon-correlate`
  preserves Celery's task-id correlation contract and does not overwrite the
  publish `correlation_id`.
- Inside a running Celery task, `correlation_id_var.get()` returns the
  incoming task request correlation ID when one is present.
- After the task finishes, `falcon-correlate` resets worker context
  automatically so the next task does not inherit stale correlation data.

### Advanced: direct worker lifecycle helpers

The package root also exports these supported lower-level signal receivers:

- `propagate_correlation_id_to_celery` for `before_task_publish` in publisher
  processes;
- `setup_correlation_id_in_worker` for `task_prerun` in worker processes; and
- `clear_correlation_id_in_worker` for `task_postrun` in worker processes.

Use direct connection when custom signal wiring, a non-standard worker
bootstrap, or a test harness needs to control receiver registration. These
helpers are public API, and their signatures follow the public API
compatibility policy. `configure_celery_correlation(app)` remains the
recommended setup for the standard integration.

Worker setup reads `task.request.correlation_id`. A non-empty string sets
`correlation_id_var` and adds one reset token to a context-local stack. A
missing, empty, or non-string ID adds a placeholder entry instead and leaves
the correlation context unchanged. The setup helper takes `task` as a
keyword-only argument and ignores other signal keyword arguments. Setup is not
idempotent: every call adds one entry. Cleanup ignores all signal arguments,
including `task`, and pops exactly one entry in LIFO order. A reset token
restores the value it saved; a placeholder leaves the correlation context
unchanged. Cleanup does nothing when the store or stack is empty.

Pair every setup with one cleanup in the same context and in LIFO order. A
nested task without an ID therefore retains the enclosing task's correlation ID
until the enclosing task finishes. Do not manually connect a receiver for a
signal already managed by `configure_celery_correlation(app)`: duplicate work
can unbalance the context token stack. Choose one registration approach per
process.

The following example uses `SimpleNamespace` as a task stand-in. Celery passes
the real task to its `task_prerun` receiver:

```python
from types import SimpleNamespace

from falcon_correlate import (
    clear_correlation_id_in_worker,
    correlation_id_var,
    setup_correlation_id_in_worker,
)

task = SimpleNamespace(request=SimpleNamespace(correlation_id="task-correlation-id"))


def run_task_body() -> None:
    assert correlation_id_var.get() == "task-correlation-id"


try:
    setup_correlation_id_in_worker(task=task)
    run_task_body()
finally:
    clear_correlation_id_in_worker()
```

## Full Configuration Example

```python
import falcon
from falcon_correlate import CorrelationIDMiddleware


def custom_generator() -> str:
    import uuid

    return str(uuid.uuid4())


def custom_validator(value: str) -> bool:
    # Accept any non-empty string up to 64 characters
    return bool(value) and len(value) <= 64


middleware = CorrelationIDMiddleware(
    header_name="X-Request-ID",
    trusted_sources=["10.0.0.0/8", "192.168.0.0/16"],
    generator=custom_generator,
    validator=custom_validator,
    echo_header_in_response=True,
)

app = falcon.App(middleware=[middleware])
```

## Current Status

The following functionality is now implemented:

- Middleware configuration options (header name, generator, validator, etc.).
- Header retrieval and whitespace normalization.
- Trusted source IP/CIDR matching.
- Default UUIDv7 generator implementation.
- Automatic correlation ID generation for requests without valid incoming IDs.
- Custom generator injection support.
- Default UUID validator for incoming ID format validation.
- Validation integration into request processing: incoming IDs from trusted
  sources are validated (when a validator is configured) before acceptance, with
  `DEBUG`-level logging of failures.
- Context variables (`correlation_id_var` and `user_id_var`) for
  request-scoped storage via `contextvars`.
- Correlation ID context variable lifecycle management: `correlation_id_var` is
  set during request processing and reset during response cleanup.
- Dual access to the correlation ID via `req.context.correlation_id` and
  `correlation_id_var.get()`, both always in sync during request handling.
- `ContextualLogFilter` for injecting correlation ID and user ID into standard
  library log records, with `"-"` placeholder when context is not set.
  Pre-existing record attributes (e.g. from `extra=`) are preserved.
- `ContextualLogFormatter` for escaping correlation ID and user ID control
  characters in plaintext log output while keeping the raw values intact.
- `RECOMMENDED_LOG_FORMAT` constant providing a ready-made format string for
  use with `ContextualLogFormatter` or `dictConfig`.
- Structlog integration documentation with custom processor and
  `bind_contextvars` bridging approaches (task 3.2).
- httpx propagation wrapper functions (`request_with_correlation_id` and
  `async_request_with_correlation_id`) for injecting the correlation ID into
  outgoing HTTP requests (task 4.1.1).
- httpx transport classes (`CorrelationIDTransport` and
  `AsyncCorrelationIDTransport`) for shared client configuration that injects
  the correlation ID into outgoing HTTP requests (task 4.1.2).
- Celery publish propagation via `propagate_correlation_id_to_celery`, which
  injects the ambient request correlation ID into outgoing task message
  properties (task 4.2.1).

See the [roadmap](roadmap.md) for the full implementation plan.
