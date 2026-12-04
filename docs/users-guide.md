# falcon-correlate user's guide

This guide is for developers who build Falcon applications and want every
request to carry a correlation ID through logs, outbound HTTP calls, and Celery
tasks. It covers `falcon-correlate` 0.2.0, the first release published to PyPI.
The project is still alpha: its public interfaces may change before 1.0, so pin
the version an application depends on.

The guide runs from a first working app to the advanced integration points. A
reader new to the library can stop after
[Add correlation IDs to an application](#add-correlation-ids-to-an-application)
and return to later sections as each need arises. The
[quickstart](quickstart.md) covers the same first steps as a tutorial that
serves the app with a real server. Readers upgrading from 0.1.0 should start
with the [0.2.0 migration guide](v0-2-0-migration-guide.md).

Every Python example in this guide is complete, and the test suite runs each
one exactly as published. Each example ends with an `assert` that states its
outcome, so it can be copied into a file and run to confirm the behaviour on
any supported platform. The one exception to self-containment is the outbound
`httpx` examples: they call a placeholder service at `inventory.example.com`,
so running them needs a reachable service at that address. The test suite
supplies an in-process stand-in.

## Install the package

`falcon-correlate` needs Python 3.12 or later and Falcon 4.3.1 or later. It is
a pure-Python package and runs on Linux, macOS, and Windows. Install it with
pip:

<!-- tested-example: guide-install-pip -->

```bash
python -m pip install falcon-correlate
```

Or add it to a [uv](https://docs.astral.sh/uv/) project:

<!-- tested-example: guide-install-uv -->

```bash
uv add falcon-correlate
```

The core package depends only on Falcon and, before Python 3.14, on
`uuid-utils` for UUIDv7 generation. Two optional extras enable the propagation
helpers:

| Extra    | Installs         | Enables                                                                                 |
| -------- | ---------------- | --------------------------------------------------------------------------------------- |
| `httpx`  | `httpx>=0.27,<1` | [Propagate IDs to downstream HTTP services](#propagate-ids-to-downstream-http-services) |
| `celery` | `celery>=5,<6`   | [Propagate IDs through Celery](#propagate-ids-through-celery)                           |

*Table 1: Optional extras and the features they enable.*

<!-- tested-example: guide-install-extras -->

```bash
python -m pip install "falcon-correlate[httpx,celery]"
```

The `celery` extra installs Celery itself but no broker transport. Install the
transport for the broker in use alongside it, for example Redis:

<!-- tested-example: guide-install-celery-redis -->

```bash
python -m pip install "falcon-correlate[celery]" "celery[redis]"
```

Importing `falcon_correlate` never imports `httpx` or Celery, so an application
that uses neither can install the core package alone.

## Add correlation IDs to an application

Add `CorrelationIDMiddleware` to a Falcon WSGI app. Every request then gets a
correlation ID, which application code reads from `req.context.correlation_id`
and which the response echoes in an `X-Correlation-ID` header.

The example sends a request through `falcon.testing.TestClient`, so it runs
without a server:

<!-- tested-example: guide-first-app -->

```python
import falcon
import falcon.testing

from falcon_correlate import CorrelationIDMiddleware


class HelloResource:
    def on_get(self, req: falcon.Request, resp: falcon.Response) -> None:
        resp.media = {"correlation_id": req.context.correlation_id}


app = falcon.App(middleware=[CorrelationIDMiddleware()])
app.add_route("/hello", HelloResource())

result = falcon.testing.TestClient(app).simulate_get("/hello")
correlation_id = result.headers["X-Correlation-ID"]
assert result.json == {"correlation_id": correlation_id}
assert len(correlation_id) == 32  # a UUIDv7 in hexadecimal form
```

The request carried no correlation header, so the middleware generated a
UUIDv7. UUIDv7 values start with a timestamp, so IDs generated later sort
later, which keeps log searches and index lookups tidy.

Place `CorrelationIDMiddleware` first in the middleware list. Falcon runs
`process_request` hooks in list order, so any middleware listed after it can
read the correlation ID, for example to log the start of each request.

### What the middleware does on each request

Falcon calls two hooks on the middleware:

1. `process_request(req, resp)` runs before routing. It chooses the
   correlation ID, stores it on `req.context.correlation_id`, and sets the
   `correlation_id_var` context variable.
2. `process_response(req, resp, resource, req_succeeded)` runs after the
   responder, including when the responder raised an error. It echoes the ID in
   the response header, when enabled, and then restores `correlation_id_var` to
   the value it held before the request.

The next sections explain how the ID is chosen and how to change each step.

## Run under ASGI

For a `falcon.asgi.App`, use `CorrelationIDMiddlewareASGI`. It accepts the same
options and behaves the same way; only its hooks are coroutines:

<!-- tested-example: guide-asgi-app -->

```python
import falcon.asgi
import falcon.testing

from falcon_correlate import CorrelationIDMiddlewareASGI, correlation_id_var


class HelloResource:
    async def on_get(
        self, req: falcon.asgi.Request, resp: falcon.asgi.Response
    ) -> None:
        resp.media = {
            "from_request": req.context.correlation_id,
            "from_context": correlation_id_var.get(),
        }


app = falcon.asgi.App(middleware=[CorrelationIDMiddlewareASGI()])
app.add_route("/hello", HelloResource())

result = falcon.testing.TestClient(app).simulate_get("/hello")
correlation_id = result.headers["X-Correlation-ID"]
assert result.json == {"from_request": correlation_id, "from_context": correlation_id}
```

Context variables are request-local under ASGI. Concurrent requests keep
separate correlation IDs even when their responders interleave on the event
loop, and after `process_response` completes, `correlation_id_var` returns to
its previous value: usually `None`, but a nested or pre-populated context keeps
its own value.

## Understand how an ID is chosen

During `process_request`, the middleware reads the configured header, strips
leading and trailing whitespace, and then decides:

1. A header that is missing, empty, or only whitespace: generate a new ID.
2. A header from a source that is not trusted: generate a new ID. The
   validator is not called.
3. A header from a trusted source that passes the validator, or any header
   from a trusted source when no validator is configured: accept it.
4. A header from a trusted source that fails the validator, or whose validator
   raises: generate a new ID.

No source is trusted by default, so out of the box every request gets a fresh
ID and a client cannot inject an arbitrary value into the logs. Each decision
is also reported as a selection outcome, described in
[Record selection metrics](#record-selection-metrics).

## Accept IDs from upstream services

When a gateway, load balancer, or another service already assigns correlation
IDs, list its addresses in `trusted_sources`. Each entry is an IP address or a
Classless Inter-Domain Routing (CIDR) network, in IPv4 or IPv6 form:

<!-- tested-example: guide-trusted-sources -->

```python
import falcon
import falcon.testing

from falcon_correlate import CorrelationIDMiddleware


class EchoResource:
    def on_get(self, req: falcon.Request, resp: falcon.Response) -> None:
        resp.media = {"correlation_id": req.context.correlation_id}


middleware = CorrelationIDMiddleware(
    trusted_sources=[
        "10.0.0.0/8",  # IPv4 network
        "192.168.1.20",  # single IPv4 address
        "2001:db8::/32",  # IPv6 network
    ],
)
app = falcon.App(middleware=[middleware])
app.add_route("/echo", EchoResource())
client = falcon.testing.TestClient(app)
headers = {"X-Correlation-ID": "gateway-7f3a"}

from_gateway = client.simulate_get("/echo", headers=headers, remote_addr="10.1.2.3")
from_internet = client.simulate_get("/echo", headers=headers, remote_addr="203.0.113.9")

assert from_gateway.json["correlation_id"] == "gateway-7f3a"
assert from_internet.json["correlation_id"] != "gateway-7f3a"
```

Trusted sources are checked when the configuration is built:

- An invalid address or network raises `ValueError`, for example
  `Invalid IP address or CIDR notation: 'not-an-ip'`.
- A network with host bits set, such as `10.0.0.5/24`, raises
  `ValueError: Invalid CIDR notation '10.0.0.5/24': has host bits set`. Write
  the network address, `10.0.0.0/24`, instead.
- An empty string raises `ValueError`, and a bare string such as
  `trusted_sources="10.0.0.1"` raises `TypeError`, because a string is not a
  collection of sources.

The trust check uses `req.remote_addr`, the address of the peer that opened the
connection. Behind a reverse proxy, that peer is the proxy, so list the proxy's
address. Falcon does not consult `X-Forwarded-For` for `remote_addr`, which
keeps a client from claiming a trusted address.

Only trust addresses that are fully under the operator's control. A trusted
peer can set any correlation ID it likes, including values that contain control
characters; see [Keep log lines safe](#keep-log-lines-safe).

## Validate incoming IDs

A validator adds a format check for IDs from trusted sources. It takes the
stripped header value and returns `True` to accept it. The built-in
`default_uuid_validator` accepts any UUID, versions 1 to 8, in hyphenated or
32-character hexadecimal form, in either case:

<!-- tested-example: guide-default-validator -->

```python
import falcon
import falcon.testing

from falcon_correlate import CorrelationIDMiddleware, default_uuid_validator


class EchoResource:
    def on_get(self, req: falcon.Request, resp: falcon.Response) -> None:
        resp.media = {"correlation_id": req.context.correlation_id}


middleware = CorrelationIDMiddleware(
    trusted_sources=["127.0.0.1"],
    validator=default_uuid_validator,
)
app = falcon.App(middleware=[middleware])
app.add_route("/echo", EchoResource())
client = falcon.testing.TestClient(app)

uuid_id = "550e8400-e29b-41d4-a716-446655440000"
accepted = client.simulate_get("/echo", headers={"X-Correlation-ID": uuid_id})
replaced = client.simulate_get("/echo", headers={"X-Correlation-ID": "not-a-uuid"})

assert accepted.json["correlation_id"] == uuid_id
assert replaced.json["correlation_id"] != "not-a-uuid"
assert default_uuid_validator("550E8400E29B41D4A716446655440000")
```

Falcon's test client sends requests from `127.0.0.1`, which is why the example
trusts that address.

Any callable that takes a string and returns a boolean works as a validator:

<!-- tested-example: guide-custom-validator -->

```python
import re

from falcon_correlate import CorrelationIDMiddleware

REQUEST_ID = re.compile(r"req-[0-9a-f]{8}")


def is_request_id(value: str) -> bool:
    return REQUEST_ID.fullmatch(value) is not None


middleware = CorrelationIDMiddleware(
    trusted_sources=["10.0.0.0/8"],
    validator=is_request_id,
)
assert middleware.validator is is_request_id
assert is_request_id("req-0badf00d") and not is_request_id("req-0badf00d\n")
```

When an ID fails validation, the middleware generates a new one and logs
`Correlation ID failed validation, generating new ID` at `DEBUG` on the
`falcon_correlate.middleware` logger. If the validator itself raises, the
middleware also logs
`Validator raised an exception for correlation ID, treating as invalid` at
`WARNING`, with the traceback, and carries on with a new ID. Neither message
includes the rejected value. The attached traceback does include the
validator's exception message, so a validator should not put the value it
rejects into the exceptions it raises.

Without a validator, the middleware accepts any non-blank ID from a trusted
source.

## Generate IDs

By default, new IDs come from `default_uuid7_generator`, which returns a UUIDv7
as 32 hexadecimal characters. It uses the standard library's `uuid.uuid7()` on
Python 3.14 and later, and the `uuid-utils` package on earlier versions.

To use another format, pass any callable that takes no arguments and returns a
string:

<!-- tested-example: guide-custom-generator -->

```python
import itertools

import falcon
import falcon.testing

from falcon_correlate import CorrelationIDMiddleware

sequence = itertools.count(1)


def next_request_id() -> str:
    return f"req-{next(sequence):06d}"


app = falcon.App(middleware=[CorrelationIDMiddleware(generator=next_request_id)])
client = falcon.testing.TestClient(app)

first = client.simulate_get("/missing")
second = client.simulate_get("/missing")

assert first.headers["X-Correlation-ID"] == "req-000001"
assert second.headers["X-Correlation-ID"] == "req-000002"
```

The response header is echoed even for a `404 Not Found`, because
`process_response` runs for every request.

If the generator raises, the middleware logs
`Correlation ID generator raised an exception` at `ERROR` with the traceback
and lets the exception propagate to Falcon's error handling. Keep generators
simple and free of failure modes.

## Control the response header

`header_name` sets the header used both for incoming IDs and for the response
echo. `echo_header_in_response=False` keeps the ID internal:

<!-- tested-example: guide-response-header -->

```python
import falcon
import falcon.testing

from falcon_correlate import CorrelationIDMiddleware


class EchoResource:
    def on_get(self, req: falcon.Request, resp: falcon.Response) -> None:
        resp.media = {"correlation_id": req.context.correlation_id}


renamed = falcon.App(middleware=[CorrelationIDMiddleware(header_name="X-Request-ID")])
renamed.add_route("/echo", EchoResource())
quiet = falcon.App(middleware=[CorrelationIDMiddleware(echo_header_in_response=False)])
quiet.add_route("/echo", EchoResource())

renamed_result = falcon.testing.TestClient(renamed).simulate_get("/echo")
quiet_result = falcon.testing.TestClient(quiet).simulate_get("/echo")

assert renamed_result.headers["X-Request-ID"] == renamed_result.json["correlation_id"]
assert "X-Correlation-ID" not in quiet_result.headers
assert quiet_result.json["correlation_id"]  # still assigned internally
```

When echoing is enabled, the middleware overwrites any response header of the
same name that a responder set. It echoes only an ID that it established
itself: a `req.context.correlation_id` set by other code is left alone.

## Configure the middleware

Both middleware classes accept their options as keyword arguments, or as one
`CorrelationIDConfig` object. A config object is immutable, validated when it
is built, and safe to share between WSGI and ASGI apps:

<!-- tested-example: guide-config-object -->

```python
import falcon
import falcon.asgi

from falcon_correlate import (
    CorrelationIDConfig,
    CorrelationIDMiddleware,
    CorrelationIDMiddlewareASGI,
    default_uuid_validator,
)

config = CorrelationIDConfig(
    header_name="X-Request-ID",
    trusted_sources=["10.0.0.0/8"],
    validator=default_uuid_validator,
)

wsgi_app = falcon.App(middleware=[CorrelationIDMiddleware(config=config)])
asgi_app = falcon.asgi.App(middleware=[CorrelationIDMiddlewareASGI(config=config)])

assert config.trusted_sources == frozenset({"10.0.0.0/8"})
assert CorrelationIDMiddleware(config=config).header_name == "X-Request-ID"
```

| Field                     | Type                                      | Default                   | Meaning                                                |
| ------------------------- | ----------------------------------------- | ------------------------- | ------------------------------------------------------ |
| `header_name`             | `str`                                     | `"X-Correlation-ID"`      | Header read for incoming IDs and written in responses. |
| `trusted_sources`         | iterable of `str`                         | empty                     | IP addresses and CIDR networks allowed to supply IDs.  |
| `generator`               | `Callable[[], str]`                       | `default_uuid7_generator` | Creates new IDs.                                       |
| `validator`               | `Callable[[str], bool]` or `None`         | `None`                    | Checks IDs from trusted sources.                       |
| `echo_header_in_response` | `bool`                                    | `True`                    | Whether to write the ID into the response header.      |
| `metrics_recorder`        | `MetricsRecorder` or `None`, keyword-only | `None`                    | Receives one selection event per request.              |

*Table 2: `CorrelationIDConfig` fields and defaults.*

The config stores `trusted_sources` as a `frozenset`, whatever iterable it was
given, so later changes to the original list have no effect.
`CorrelationIDConfig.from_kwargs()` builds a config from the same keyword
arguments the middleware accepts, and also treats `trusted_sources=None` and
`generator=None` as "use the default".

Configuration mistakes fail fast, when the config or middleware is built:

- `ValueError: header_name must not be empty` for an empty or blank header.
- `TypeError: generator must be callable`, `validator must be callable`, or
  `metrics_recorder must be callable` for a value that cannot be called.
- `TypeError: metrics_recorder must be a synchronous callable` for an
  `async def` recorder.
- `TypeError: Unknown keyword arguments: …` for a misspelt option, with the
  unknown names in sorted order.
- `ValueError: Cannot specify both 'config' and individual parameters` when a
  middleware gets both `config=` and keyword options.

Each rejection is also logged at `DEBUG` on the
`falcon_correlate.middleware_config` logger, with the structured fields
`config_field` and `config_rejected_value`. Rejected strings appear in their
escaped `repr()` form; other values, and every rejected callable, appear only
as a type name.

The middleware exposes its settings as read-only properties: `config`,
`header_name`, `trusted_sources`, `generator`, `validator`, and
`echo_header_in_response`.

## Read the correlation ID in application code

Inside a request, the correlation ID is available in two equivalent places:

| Read it from                 | Use it when                                                                                          |
| ---------------------------- | ---------------------------------------------------------------------------------------------------- |
| `req.context.correlation_id` | The code already has the Falcon request: responders, hooks, and middleware.                          |
| `correlation_id_var.get()`   | The code has no request object: logging, service clients, utility functions, and Celery task bodies. |

*Table 3: Two ways to read the active correlation ID.*

The middleware sets both from the same value, so they always agree during a
request:

<!-- tested-example: guide-read-context-var -->

```python
import falcon
import falcon.testing

from falcon_correlate import CorrelationIDMiddleware, correlation_id_var


def downstream_headers() -> dict[str, str]:
    """Build headers for a call made deep inside the application."""
    correlation_id = correlation_id_var.get()
    return {"X-Correlation-ID": correlation_id} if correlation_id else {}


class ReportResource:
    def on_get(self, req: falcon.Request, resp: falcon.Response) -> None:
        resp.media = {
            "request": req.context.correlation_id,
            "helper": downstream_headers()["X-Correlation-ID"],
        }


app = falcon.App(middleware=[CorrelationIDMiddleware()])
app.add_route("/report", ReportResource())

result = falcon.testing.TestClient(app).simulate_get("/report")
assert result.json["request"] == result.json["helper"]
assert correlation_id_var.get() is None  # restored once the request ended
assert downstream_headers() == {}
```

`correlation_id_var` is a standard `contextvars.ContextVar[str | None]` whose
default is `None`. Outside a request, for example in a script, a scheduled job,
or a test, set it directly and restore it with the returned token. The logging
filter, the `httpx` helpers, and the Celery publisher all read the value set
this way:

<!-- tested-example: guide-set-context-var -->

```python
from falcon_correlate import correlation_id_var

token = correlation_id_var.set("nightly-report-2026-12-04")
try:
    assert correlation_id_var.get() == "nightly-report-2026-12-04"
finally:
    correlation_id_var.reset(token)

assert correlation_id_var.get() is None
```

The middleware constructors also accept `correlation_id_context_var=` to store
the ID in a different context variable. The logging filter and the `httpx` and
Celery helpers read only `correlation_id_var`, so keep the default unless an
application supplies all of its own integrations.

## Attach a user ID

`user_id_var` is a second context variable, for the authenticated user. The
middleware never sets it; the application's authentication code does, and the
[logging filter](#add-ids-to-log-records) and
[structlog processor](#use-structlog) read it. A small middleware placed after
authentication can set and restore it:

<!-- tested-example: guide-user-id -->

```python
import falcon
import falcon.testing

from falcon_correlate import CorrelationIDMiddleware, user_id_var


class UserIDMiddleware:
    """Expose the authenticated user to logging for one request."""

    def process_request(self, req: falcon.Request, resp: falcon.Response) -> None:
        user_id = req.get_header("X-User-ID")  # stand-in for real authentication
        req.context.user_id_token = user_id_var.set(user_id)

    def process_response(
        self,
        req: falcon.Request,
        resp: falcon.Response,
        resource: object,
        req_succeeded: bool,
    ) -> None:
        token = getattr(req.context, "user_id_token", None)
        if token is not None:
            user_id_var.reset(token)


class WhoAmIResource:
    def on_get(self, req: falcon.Request, resp: falcon.Response) -> None:
        resp.media = {"user_id": user_id_var.get()}


app = falcon.App(middleware=[CorrelationIDMiddleware(), UserIDMiddleware()])
app.add_route("/whoami", WhoAmIResource())

result = falcon.testing.TestClient(app).simulate_get(
    "/whoami", headers={"X-User-ID": "user-42"}
)
assert result.json == {"user_id": "user-42"}
assert user_id_var.get() is None
```

Like the correlation ID, a user ID ends up in log output. Store an opaque
identifier rather than a name or email address.

## Add IDs to log records

`ContextualLogFilter` copies the active correlation ID and user ID onto every
log record as the `correlation_id` and `user_id` attributes.
`ContextualLogFormatter` renders them. Attach both to a handler:

<!-- tested-example: guide-logging -->

```python
import logging
import sys

import falcon
import falcon.testing

from falcon_correlate import (
    ContextualLogFilter,
    ContextualLogFormatter,
    CorrelationIDMiddleware,
)

handler = logging.StreamHandler(sys.stdout)
handler.addFilter(ContextualLogFilter())
handler.setFormatter(
    ContextualLogFormatter("[%(correlation_id)s] [%(user_id)s] %(name)s: %(message)s")
)
logger = logging.getLogger("orders")
logger.addHandler(handler)
logger.setLevel(logging.INFO)


class OrdersResource:
    def on_get(self, req: falcon.Request, resp: falcon.Response) -> None:
        logger.info("listing orders")
        resp.media = []


app = falcon.App(middleware=[CorrelationIDMiddleware(trusted_sources=["127.0.0.1"])])
app.add_route("/orders", OrdersResource())

logger.info("application started")
result = falcon.testing.TestClient(app).simulate_get(
    "/orders", headers={"X-Correlation-ID": "req-7f3a"}
)
assert result.headers["X-Correlation-ID"] == "req-7f3a"
```

It prints:

<!-- tested-example: guide-logging-output -->

```text
[-] [-] orders: application started
[req-7f3a] [-] orders: listing orders
```

Outside a request, and when no user ID is set, the filter writes the placeholder
`-`, so a format string that names `%(correlation_id)s` or `%(user_id)s` never
fails. The filter never drops a record.

Attach the filter to the handler, as above, rather than to a logger. A handler
filter sees records from every logger that propagates to it, while a logger
filter sees only records logged directly on that logger.

### Use the recommended format

`RECOMMENDED_LOG_FORMAT` adds a timestamp, level, both IDs, the logger name,
and the message:

<!-- tested-example: guide-recommended-format -->

```python
from falcon_correlate import RECOMMENDED_LOG_FORMAT

assert RECOMMENDED_LOG_FORMAT == (
    "%(asctime)s - [%(levelname)s] - [%(correlation_id)s] - "
    "[%(user_id)s] - %(name)s - %(message)s"
)
```

This example formats one record in that layout. It fixes the record's time and
renders it in Coordinated Universal Time (UTC), so the output is the same on
every machine:

<!-- tested-example: guide-recommended-format-sample -->

```python
import logging
import time

from falcon_correlate import RECOMMENDED_LOG_FORMAT, ContextualLogFormatter

formatter = ContextualLogFormatter(RECOMMENDED_LOG_FORMAT)
formatter.converter = time.gmtime

record = logging.LogRecord(
    "orders", logging.INFO, "orders.py", 1, "listing orders", None, None
)
record.created, record.msecs = 1796394600.0, 123.0  # 2026-12-04 14:30:00.123 UTC
record.correlation_id, record.user_id = "req-7f3a", "user-42"

line = formatter.format(record)
print(line)
assert line.endswith("[req-7f3a] - [user-42] - orders - listing orders")
```

It prints:

<!-- tested-example: guide-recommended-format-sample-output -->

```plaintext
2026-12-04 14:30:00,123 - [INFO] - [req-7f3a] - [user-42] - orders - listing orders
```

### Configure logging with `dictConfig`

Applications that configure logging with `logging.config.dictConfig` can name
the filter and formatter by their dotted paths:

<!-- tested-example: guide-dict-config -->

```python
import logging
import logging.config

from falcon_correlate import (
    RECOMMENDED_LOG_FORMAT,
    ContextualLogFilter,
    ContextualLogFormatter,
)

logging.config.dictConfig({
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "contextual": {"()": "falcon_correlate.ContextualLogFilter"},
    },
    "formatters": {
        "standard": {
            "class": "falcon_correlate.ContextualLogFormatter",
            "format": RECOMMENDED_LOG_FORMAT,
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
            "filters": ["contextual"],
        },
    },
    "root": {"handlers": ["console"], "level": "INFO"},
})

[console] = logging.getLogger().handlers
assert isinstance(console.formatter, ContextualLogFormatter)
assert any(isinstance(item, ContextualLogFilter) for item in console.filters)
```

### Supply IDs explicitly

The filter fills in only the attributes a record lacks. A value passed with
`extra=` or through a `logging.LoggerAdapter` wins over the context variables,
which suits background work that has its own identifier:

<!-- tested-example: guide-explicit-metadata -->

```python
import logging
import sys

from falcon_correlate import ContextualLogFilter, ContextualLogFormatter

handler = logging.StreamHandler(sys.stdout)
handler.addFilter(ContextualLogFilter())
handler.setFormatter(ContextualLogFormatter("[%(correlation_id)s] %(message)s"))
logger = logging.getLogger("jobs")
logger.addHandler(handler)
logger.setLevel(logging.INFO)

logger.info("running cleanup", extra={"correlation_id": "job-abc-123"})
job_logger = logging.LoggerAdapter(logger, {"correlation_id": "job-def-456"})
job_logger.info("running export")
assert job_logger.extra == {"correlation_id": "job-def-456"}
```

It prints:

<!-- tested-example: guide-explicit-metadata-output -->

```text
[job-abc-123] running cleanup
[job-def-456] running export
```

### Keep log lines safe

Correlation metadata can come from outside the application: a trusted peer
supplies the incoming header, and a Celery task producer supplies
`task.request.correlation_id`. Such a value might contain a line break, and a
plain `logging.Formatter` would print it verbatim, letting one crafted ID forge
a whole extra log line.

`ContextualLogFormatter` escapes the `correlation_id` and `user_id` fields on a
copy of the record, so each record stays on one line:

<!-- tested-example: guide-safe-rendering -->

```python
import logging
import sys

from falcon_correlate import ContextualLogFilter, ContextualLogFormatter

handler = logging.StreamHandler(sys.stdout)
handler.addFilter(ContextualLogFilter())
handler.setFormatter(ContextualLogFormatter("[%(correlation_id)s] %(message)s"))
logger = logging.getLogger("payments")
logger.addHandler(handler)
logger.setLevel(logging.INFO)

forged = "abc\n[admin-session] refund approved"
logger.info("card charged", extra={"correlation_id": forged})
assert "\n" in forged  # the original value is untouched
```

It prints a single line:

<!-- tested-example: guide-safe-rendering-output -->

```text
[abc\n[admin-session] refund approved] card charged
```

| Character                             | Rendered as      |
| ------------------------------------- | ---------------- |
| Backslash                             | `\\`             |
| Carriage return, line feed, tab       | `\r`, `\n`, `\t` |
| Other C0 controls, DEL, C1 controls   | `\xNN`           |
| Unicode line and paragraph separators | ` `, ` `         |

*Table 4: How `ContextualLogFormatter` escapes correlation fields.*

Printable text, including non-ASCII identifiers, is unchanged. Escaping is only
a rendering decision: the record, the context variables, and therefore outbound
HTTP headers and Celery messages keep the exact original value.

The formatter's scope and limits are deliberate:

- It escapes only `correlation_id` and `user_id`, whether they came from the
  context variables, `extra=`, a `LoggerAdapter`, or the formatter's
  `defaults`. Messages, exception text, and other attributes are not changed.
- It supports percent (`%`) and template (`$`) styles. It rejects brace (`{`)
  style, and the `%c` conversion for either field, with `ValueError` when it is
  constructed, because both can render text it cannot intercept.
- Text conversions (`%s`, `%r`, `%a`) are escaped; numeric conversions such as
  `%(user_id)d` still work. One field may not mix conversions that render it
  differently, such as `%s` and `%r`.
- A record that carries neither field formats exactly as it would with
  `logging.Formatter`, including the standard `ValueError` for a format string
  that names a missing field.

Use `ContextualLogFormatter` for every plaintext handler that renders
correlation fields. A structured handler, such as one writing JSON, encodes the
raw values safely by itself.

## Use structlog

[structlog](https://www.structlog.org/) can include the same fields with a
small processor. structlog's own `merge_contextvars` processor reads only
values bound with `structlog.contextvars.bind_contextvars()`, not arbitrary
context variables, so the processor reads `correlation_id_var` and
`user_id_var` directly:

<!-- tested-example: guide-structlog -->

```python
import io
import json

import structlog

from falcon_correlate import correlation_id_var, user_id_var


def inject_correlation_context(
    logger: object, method_name: str, event_dict: dict[str, object]
) -> dict[str, object]:
    """Add the correlation and user IDs unless the event already has them."""
    event_dict.setdefault("correlation_id", correlation_id_var.get() or "-")
    event_dict.setdefault("user_id", user_id_var.get() or "-")
    return event_dict


output = io.StringIO()
structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        inject_correlation_context,
        structlog.processors.add_log_level,
        structlog.processors.JSONRenderer(),
    ],
    logger_factory=structlog.PrintLoggerFactory(file=output),
)

token = correlation_id_var.set("req-7f3a")  # the middleware does this per request
try:
    structlog.get_logger().info("handling request")
finally:
    correlation_id_var.reset(token)

assert json.loads(output.getvalue()) == {
    "event": "handling request",
    "correlation_id": "req-7f3a",
    "user_id": "-",
    "level": "info",
}
```

The processor uses `setdefault`, so a value bound with `bind_contextvars()` or
passed to the logger call wins, matching `ContextualLogFilter`. Keeping
`merge_contextvars` in the chain is optional; it adds any other values the
application binds.

The processor does not escape values. Render with `JSONRenderer` or another
structured renderer when correlation metadata can come from an untrusted
producer; `structlog.dev.ConsoleRenderer` does not guarantee one line per event.

An alternative is a second Falcon middleware, placed after
`CorrelationIDMiddleware`, that calls `bind_contextvars()` in `process_request`
and `clear_contextvars()` in `process_response`. The processor is simpler: it
needs no extra middleware and also covers code that runs outside Falcon
requests.

## Propagate IDs to downstream HTTP services

Install the `httpx` extra in the service that makes outbound calls:

<!-- tested-example: guide-install-httpx -->

```bash
python -m pip install "falcon-correlate[httpx]"
```

Without `httpx`, importing `falcon_correlate` still works; calling a wrapper or
creating a transport raises
`ImportError: httpx is required to use falcon_correlate.httpx`.

The examples in this section send requests to `https://inventory.example.com`,
a placeholder for a downstream service. To run one, point the URL at a
reachable service, or give the client an offline `httpx.MockTransport`, as the
`header_name` example under
[Wrap a shared client's transport](#wrap-a-shared-clients-transport) does.

### Wrap a shared client's transport

For an `httpx.Client` that the application reuses, wrap its transport in
`CorrelationIDTransport`. Every request sent through the client then carries
the active correlation ID:

<!-- tested-example: guide-httpx-transport -->

```python
import httpx

from falcon_correlate import CorrelationIDTransport, correlation_id_var

client = httpx.Client(transport=CorrelationIDTransport(httpx.HTTPTransport()))

token = correlation_id_var.set("req-7f3a")  # the middleware does this per request
try:
    response = client.get("https://inventory.example.com/stock")
finally:
    correlation_id_var.reset(token)
    client.close()

assert response.request.headers["X-Correlation-ID"] == "req-7f3a"
```

`AsyncCorrelationIDTransport` does the same for `httpx.AsyncClient`:

<!-- tested-example: guide-httpx-async-transport -->

```python
import asyncio

import httpx

from falcon_correlate import AsyncCorrelationIDTransport, correlation_id_var


async def check_stock() -> httpx.Response:
    transport = AsyncCorrelationIDTransport(httpx.AsyncHTTPTransport())
    async with httpx.AsyncClient(transport=transport) as client:
        return await client.get("https://inventory.example.com/stock")


token = correlation_id_var.set("req-7f3a")
try:
    response = asyncio.run(check_stock())
finally:
    correlation_id_var.reset(token)

assert response.request.headers["X-Correlation-ID"] == "req-7f3a"
```

The transports wrap any `httpx` transport, so they compose with retries,
proxies, and test doubles. Closing or exiting the wrapper closes the wrapped
transport.

Both transports take an optional `header_name`. When the middleware uses a
custom header, pass the same name so the ID travels under the header the next
service reads:

<!-- tested-example: guide-httpx-header-name -->

```python
import httpx

from falcon_correlate import CorrelationIDTransport, correlation_id_var


def echo(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200)


transport = CorrelationIDTransport(
    httpx.MockTransport(echo), header_name="X-Request-ID"
)
token = correlation_id_var.set("req-7f3a")
try:
    with httpx.Client(transport=transport) as client:
        response = client.get("https://inventory.example.com/stock")
finally:
    correlation_id_var.reset(token)

assert response.request.headers["X-Request-ID"] == "req-7f3a"
assert "X-Correlation-ID" not in response.request.headers
```

`httpx.MockTransport` stands in for the network here, so the example runs
offline.

### Send one-off requests

`request_with_correlation_id` is a drop-in replacement for `httpx.request`, and
`async_request_with_correlation_id` is its asynchronous counterpart. Both pass
their keyword arguments through unchanged:

<!-- tested-example: guide-httpx-wrapper -->

```python
from falcon_correlate import correlation_id_var, request_with_correlation_id

token = correlation_id_var.set("req-7f3a")
try:
    response = request_with_correlation_id("GET", "https://inventory.example.com/stock")
finally:
    correlation_id_var.reset(token)

assert response.request.headers["X-Correlation-ID"] == "req-7f3a"
```

<!-- tested-example: guide-httpx-wrapper-options -->

```python
from falcon_correlate import correlation_id_var, request_with_correlation_id

token = correlation_id_var.set("req-7f3a")
try:
    response = request_with_correlation_id(
        "POST",
        "https://inventory.example.com/reservations",
        json={"sku": "BOOK-1", "quantity": 1},
        headers={"Authorization": "Bearer example-token"},
        timeout=10,
    )
finally:
    correlation_id_var.reset(token)

assert response.request.headers["Authorization"] == "Bearer example-token"
assert response.request.headers["X-Correlation-ID"] == "req-7f3a"
```

<!-- tested-example: guide-httpx-async-wrapper -->

```python
import asyncio

from falcon_correlate import async_request_with_correlation_id, correlation_id_var

token = correlation_id_var.set("req-7f3a")
try:
    response = asyncio.run(
        async_request_with_correlation_id("GET", "https://inventory.example.com/stock")
    )
finally:
    correlation_id_var.reset(token)

assert response.request.headers["X-Correlation-ID"] == "req-7f3a"
```

The wrappers always use the `X-Correlation-ID` header, and the asynchronous
wrapper opens a new `httpx.AsyncClient` for each call. For a custom header
name, or to reuse connections, use a transport instead.

### Header rules

- When `correlation_id_var` holds a non-empty value, the helpers add it to the
  outgoing request. Outside a request they add nothing.
- A correlation header that the caller sets explicitly is kept as it is,
  whatever its case, in both the wrappers and the transports.
- Every other caller-supplied header, including repeated headers, is kept.
  The wrappers never modify the caller's `headers` object or keyword arguments.
- `httpx` can reject a header value that contains a carriage return or line
  feed, so a malformed ID from a trusted peer may fail at the outbound call.
  Configure a [validator](#validate-incoming-ids) to reject such IDs at the
  edge instead.

## Propagate IDs through Celery

Celery propagation has two halves. A publisher process copies the request's
correlation ID into each task message, and a worker process restores it for the
task body, so logs and outbound calls made by the task carry the same ID as the
request that queued it.

Install the `celery` extra, plus a broker transport, in every process that
publishes or runs tasks; see [Install the package](#install-the-package).

### Configure the Celery application

Call `configure_celery_correlation(app)` where the Celery application is
created. It returns the same app, and repeated calls are harmless:

<!-- tested-example: guide-celery-configure -->

```python
from celery import Celery

from falcon_correlate import configure_celery_correlation

celery_app = configure_celery_correlation(
    Celery("billing", broker="redis://localhost:6379/0"),
)

assert configure_celery_correlation(celery_app) is celery_app
```

Configuration is required in 0.2.0: importing `falcon_correlate` neither
imports Celery nor registers any signal handlers. Put the call in the module
that defines the Celery app, so that both the web application and
`celery -A <module> worker` run it when they import that module. Creating the
app does not connect to the broker.

### Follow a request into a task

This example runs the whole round trip in one process. The `memory://` broker
and Celery's in-process test worker stand in for a real broker and a separate
`celery worker` process:

<!-- tested-example: guide-celery-round-trip -->

```python
import queue

import falcon
import falcon.testing
from celery import Celery
from celery.contrib.testing.worker import start_worker

from falcon_correlate import (
    CorrelationIDMiddleware,
    configure_celery_correlation,
    correlation_id_var,
)

celery_app = configure_celery_correlation(Celery("billing", broker="memory://"))
seen_by_worker: queue.Queue[str | None] = queue.Queue()


@celery_app.task
def send_invoice_email(order_id: str) -> None:
    seen_by_worker.put(correlation_id_var.get())


class InvoiceResource:
    def on_post(
        self, req: falcon.Request, resp: falcon.Response, order_id: str
    ) -> None:
        send_invoice_email.delay(order_id)
        resp.status = falcon.HTTP_202


app = falcon.App(middleware=[CorrelationIDMiddleware()])
app.add_route("/orders/{order_id}/invoice", InvoiceResource())

with start_worker(celery_app, pool="solo", perform_ping_check=False):
    result = falcon.testing.TestClient(app).simulate_post("/orders/42/invoice")
    task_correlation_id = seen_by_worker.get(timeout=10)

assert task_correlation_id == result.headers["X-Correlation-ID"]
```

### Publishing and worker rules

- Publishing with `delay()`, `apply_async()`, or `send_task()` while
  `correlation_id_var` is set copies the value into the message's
  `correlation_id` property, the Advanced Message Queuing Protocol (AMQP) field
  Celery already sends.
- The request value replaces Celery's default, which is the task ID. It also
  replaces an explicit `apply_async(correlation_id=...)`, because that is the
  only way to guarantee request-to-task propagation.
- With no correlation ID set, the message is left exactly as Celery built it.
- When the publishing app uses the `rpc://` result backend, the task ID is
  kept as the message's correlation ID, because that backend relies on it to
  return results. Such tasks do not inherit the request ID.
- The result-backend check happens on the first publish that carries a
  correlation ID, not during configuration, so it never forces Celery to load
  its backend early. Until the check succeeds, the task ID is kept.
- Inside a running task, `correlation_id_var.get()` returns the message's
  correlation ID. After the task finishes, the worker context is restored, so
  the next task never inherits a stale value.

### Confirm the configuration

`configure_celery_correlation()` logs its outcome once per app on the
`falcon_correlate.celery` logger:

- `Celery correlation configuration active.` at `INFO` when all three signal
  handlers are connected and the app's `send_task` is wrapped.
- `Celery correlation configuration incomplete.` at `WARNING` otherwise, for
  example when Celery is not installed.

The records carry bounded status fields, such as `registration_state`,
`before_task_publish_state`, and `backend_rpc_verdict`. Their
`backend_rpc_verdict` is always `unknown`, because the backend is checked
later, on publish. The records never include app representations, backend URIs,
credentials, payloads, or IDs. They confirm a call that was made; they cannot
detect a process that forgot to make it.

### Advanced: connect the signal handlers directly

The package also exports the three signal receivers that
`configure_celery_correlation()` connects:

- `propagate_correlation_id_to_celery` for `before_task_publish`, in
  publisher processes;
- `setup_correlation_id_in_worker` for `task_prerun`, in worker processes; and
- `clear_correlation_id_in_worker` for `task_postrun`, in worker processes.

They are public API for custom signal wiring, unusual worker bootstraps, and
test harnesses. Choose one approach per process: connecting a receiver manually
for a signal that `configure_celery_correlation()` already manages can
unbalance the worker's context stack. When connected directly, the publish
receiver checks Celery's current app for the `rpc://` backend, because only a
configured app records which app is publishing.

The worker receivers keep a context-local stack. Setup reads
`task.request.correlation_id`: a non-empty string is set on
`correlation_id_var` and its reset token is pushed; anything else pushes a
placeholder and leaves the context unchanged. Cleanup pops one entry and
restores it. Pair every setup with exactly one cleanup, in the same context and
in last-in, first-out (LIFO) order. A nested task without an ID therefore keeps
the enclosing task's ID until the enclosing task finishes:

<!-- tested-example: guide-celery-worker-helpers -->

```python
from types import SimpleNamespace

from falcon_correlate import (
    clear_correlation_id_in_worker,
    correlation_id_var,
    setup_correlation_id_in_worker,
)

outer = SimpleNamespace(request=SimpleNamespace(correlation_id="outer-id"))
inner = SimpleNamespace(request=SimpleNamespace(correlation_id=None))

setup_correlation_id_in_worker(task=outer)
try:
    setup_correlation_id_in_worker(task=inner)
    try:
        assert correlation_id_var.get() == "outer-id"
    finally:
        clear_correlation_id_in_worker()
    assert correlation_id_var.get() == "outer-id"
finally:
    clear_correlation_id_in_worker()

assert correlation_id_var.get() is None
```

`SimpleNamespace` stands in for the Celery task that the `task_prerun` signal
passes as `task=`. Setup ignores every other signal argument, and cleanup
ignores all of them.

## Record selection metrics

`metrics_recorder` receives one `CorrelationIDSelectionEvent` per request,
after the incoming ID has been classified and before any new ID is generated.
An event has three fields, all with a small, fixed set of values, so they make
safe metric labels:

- `outcome`, an `IncomingIDOutcome`;
- `trust`, a `SourceTrust`; and
- `header_name`: `X-Correlation-ID`, `X-Request-ID`, or `other` for any other
  configured header.

| `IncomingIDOutcome`        | Meaning                                                     |
| -------------------------- | ----------------------------------------------------------- |
| `missing`                  | No non-blank incoming ID was supplied.                      |
| `untrusted`                | An incoming ID came from a source outside configured trust. |
| `accepted`                 | A trusted incoming ID passed validation.                    |
| `rejected_invalid`         | A trusted incoming ID failed validation.                    |
| `rejected_validator_error` | The validator, or the truth test of its result, raised.     |

*Table 5: Incoming correlation ID selection outcomes.*

| `SourceTrust`   | Meaning                                                         |
| --------------- | --------------------------------------------------------------- |
| `trusted`       | The request source matched a configured trusted network.        |
| `untrusted`     | The request source did not match a configured trusted network.  |
| `not_evaluated` | No non-blank incoming ID was present, so trust was not checked. |

*Table 6: Source trust values in selection events.*

Both enums are string enums, so `event.outcome.value` is a plain label. This
recorder counts events by label; a real one would increment a counter in the
application's metrics library instead:

<!-- tested-example: guide-metrics -->

```python
import collections

import falcon
import falcon.testing

from falcon_correlate import (
    CorrelationIDMiddleware,
    CorrelationIDSelectionEvent,
    IncomingIDOutcome,
    MetricsRecorder,
    SourceTrust,
)

counts: collections.Counter[tuple[str, str, str]] = collections.Counter()


def record_selection(event: CorrelationIDSelectionEvent) -> None:
    counts[event.outcome.value, event.trust.value, event.header_name] += 1


recorder: MetricsRecorder = record_selection
middleware = CorrelationIDMiddleware(
    trusted_sources=["127.0.0.1"], metrics_recorder=recorder
)
client = falcon.testing.TestClient(falcon.App(middleware=[middleware]))

client.simulate_get("/")
client.simulate_get("/", headers={"X-Correlation-ID": "upstream-1"})
client.simulate_get("/", headers={"X-Correlation-ID": "x"}, remote_addr="203.0.113.9")

assert counts == {
    (
        IncomingIDOutcome.missing.value,
        SourceTrust.not_evaluated.value,
        "X-Correlation-ID",
    ): 1,
    ("accepted", "trusted", "X-Correlation-ID"): 1,
    ("untrusted", "untrusted", "X-Correlation-ID"): 1,
}
```

The recorder runs synchronously in both WSGI and ASGI middleware; under ASGI it
runs on the event loop, so keep it quick and non-blocking. An `async def`
recorder is rejected when the middleware is configured. If a recorder raises,
the middleware logs `Metrics recorder raised an exception, ignoring` at
`WARNING` and handles the request normally.

Events never contain the incoming ID or the client address. Do not derive
labels from either: both are unbounded and can identify people.

## Interpret diagnostics

All diagnostics use standard-library logging under the `falcon_correlate`
logger namespace. No message text includes a correlation ID, and a rejected
incoming value is never placed in a message or a field. Records emitted after
the middleware has selected the request's ID, such as the response-header and
cleanup diagnostics, carry that ID in their `correlation_id` field. Records
emitted during validation, before an ID is selected, carry only `header_name`;
when `ContextualLogFilter` is attached, it fills their `correlation_id` from
whatever ID was already active in the context, or `-` when none was. A
traceback is different: the validator-failure warning attaches the validator's
traceback, which contains whatever the validator put in its exception message,
including a rejected ID if the validator quotes it.

| Logger                               | Level     | Message                                                                 | Meaning                                                    |
| ------------------------------------ | --------- | ----------------------------------------------------------------------- | ---------------------------------------------------------- |
| `falcon_correlate.middleware`        | `DEBUG`   | `Correlation ID failed validation, generating new ID`                   | A trusted ID was rejected by the validator.                |
| `falcon_correlate.middleware`        | `WARNING` | `Validator raised an exception for correlation ID, treating as invalid` | The validator is faulty; the traceback is attached.        |
| `falcon_correlate.middleware`        | `WARNING` | `Metrics recorder raised an exception, ignoring`                        | The metrics recorder is faulty; the request carries on.    |
| `falcon_correlate.middleware`        | `ERROR`   | `Correlation ID generator raised an exception`                          | The generator failed; the exception propagates.            |
| `falcon_correlate.middleware`        | `WARNING` | `Failed to echo correlation ID response header`                         | Writing the response header failed; the error propagates.  |
| `falcon_correlate.middleware_config` | `DEBUG`   | `Correlation ID configuration validation failed for …`                  | A configuration value was rejected; see the exception.     |
| `falcon_correlate.celery`            | `INFO`    | `Celery correlation configuration active.`                              | Celery propagation is fully configured.                    |
| `falcon_correlate.celery`            | `WARNING` | `Celery correlation configuration incomplete.`                          | A signal or the publisher wrapper could not be configured. |

*Table 7: Diagnostics emitted by `falcon-correlate`.*

Middleware records carry a structured `header_name` field. The middleware also
logs `DEBUG` records about response-header echoing, which help when a response
unexpectedly lacks its header.

Log records and metrics events contain only text labels, never colour or
symbols alone, so they read the same in a terminal, a log viewer, or a screen
reader.

## Understand the safety and privacy boundary

`falcon-correlate` is built so that correlation IDs help tracing without
becoming an attack surface or a privacy leak:

- Incoming IDs are accepted only from configured trusted sources. By default,
  none are trusted.
- The library never puts a rejected ID into a log message or a record field.
  Diagnostics name the header, not the value. An attached traceback is outside
  that guarantee: if a custom validator quotes the value in an exception it
  raises, the validator-failure warning's traceback carries it.
- Metrics events contain bounded labels only: no IDs and no client addresses.
- Celery configuration records contain status fields only: no app details,
  backend URIs, credentials, payloads, or IDs.
- `ContextualLogFormatter` stops a crafted ID from forging extra lines in
  plaintext logs, while leaving the original value intact for propagation.
- The library stores nothing beyond the current request's context. It writes
  no files and opens no network connections of its own.

Correlation IDs and user IDs do appear in application logs, response headers,
outbound requests, and task messages: that is their purpose. Use opaque values
for both, and never put personal data in a correlation ID.

## Put it all together

This example combines the options covered above for a service behind an
internal gateway:

<!-- tested-example: guide-complete-configuration -->

```python
import logging
import uuid

import falcon

from falcon_correlate import (
    RECOMMENDED_LOG_FORMAT,
    ContextualLogFilter,
    ContextualLogFormatter,
    CorrelationIDConfig,
    CorrelationIDMiddleware,
    CorrelationIDSelectionEvent,
)


def generate_id() -> str:
    return str(uuid.uuid4())


def accept_short_ids(value: str) -> bool:
    return 0 < len(value) <= 64 and value.isprintable()


def record_selection(event: CorrelationIDSelectionEvent) -> None:
    logging.getLogger("metrics").debug("correlation id %s", event.outcome.value)


config = CorrelationIDConfig(
    header_name="X-Request-ID",
    trusted_sources=["10.0.0.0/8", "192.168.0.0/16"],
    generator=generate_id,
    validator=accept_short_ids,
    echo_header_in_response=True,
    metrics_recorder=record_selection,
)
app = falcon.App(middleware=[CorrelationIDMiddleware(config=config)])

handler = logging.StreamHandler()
handler.addFilter(ContextualLogFilter())
handler.setFormatter(ContextualLogFormatter(RECOMMENDED_LOG_FORMAT))
logging.getLogger().addHandler(handler)

assert config.validator is accept_short_ids
assert not accept_short_ids("x" * 65)
```

## Where to go next

- The [quickstart](quickstart.md) serves an app with Gunicorn and shows the
  header with `curl`.
- The [0.2.0 migration guide](v0-2-0-migration-guide.md) lists what changed
  since 0.1.0.
- The [changelog](../CHANGELOG.md) records every release.
- The [design document](falcon-correlation-id-middleware-design.md) explains
  the architecture and the reasoning behind these behaviours.
- The [roadmap](roadmap.md) shows planned features and progress.
