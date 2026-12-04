# 🔗 falcon-correlate

[![Ask DeepWiki][dw]][deepwiki] [![PyPI Version][pypi]][package]

[dw]: https://deepwiki.com/badge.svg
[deepwiki]: https://deepwiki.com/leynos/falcon-correlate
[pypi]: https://img.shields.io/pypi/v/falcon-correlate "PyPI package"
[package]: https://pypi.org/project/falcon-correlate/

*Give every Falcon request a correlation ID, then keep it through the logs, the
next HTTP hop, and the task queue.*

`falcon-correlate` is middleware for the
[Falcon web framework](https://falconframework.org/). It gives each request a
correlation ID, hands that ID to your application code, and carries it into
standard-library logs, outbound `httpx` calls, and Celery tasks.

______________________________________________________________________

## Why falcon-correlate?

A single request rarely stays inside one service. Your Falcon app logs it,
forwards it to a downstream API, and queues a background task for it. Without a
shared identifier, stitching those records back into one story is guesswork.

- **Trusted IDs, not just generated ones**: An incoming ID is accepted only
  from a source you trust, and only if it passes your validator when you set
  one. Everything else gets a fresh UUIDv7.
- **Both Falcon flavours**: Web Server Gateway Interface (WSGI) and
  Asynchronous Server Gateway Interface (ASGI) apps get the same behaviour from
  one shared configuration object.
- **Propagation where you need it**: The middleware, the logging filter, the
  `httpx` transports, and the Celery signal handlers all read one request-local
  context variable.
- **Optional stays optional**: Install only the extras you use. A Falcon-only
  application pulls in neither `httpx` nor Celery.

______________________________________________________________________

## Quick start

### Installation

`falcon-correlate` needs Python 3.12 or newer and Falcon 4.3.1 or newer.
Install it with pip:

<!-- tested-example: readme-install-pip -->

```bash
python -m pip install falcon-correlate
```

Or add it to a [uv](https://docs.astral.sh/uv/) project:

<!-- tested-example: readme-install-uv -->

```bash
uv add falcon-correlate
```

Two extras switch on the propagation helpers when you need them:

<!-- tested-example: readme-install-extras -->

```bash
python -m pip install "falcon-correlate[httpx]"   # outbound HTTP calls
python -m pip install "falcon-correlate[celery]"  # Celery tasks
```

### Quick taste

This example builds a tiny Falcon app, then sends it a request through Falcon's
own test client, so it runs without starting a server:

<!-- tested-example: readme-quick-start -->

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
assert result.headers["X-Correlation-ID"] == result.json["correlation_id"]
```

Three things happened there:

1. The request carried no trusted ID, so the middleware generated one.
2. The resource read that ID from `req.context.correlation_id`.
3. The response echoed the same ID in its `X-Correlation-ID` header.

Running an ASGI app? Use `falcon.asgi.App` and `CorrelationIDMiddlewareASGI`,
and make each responder a coroutine (`async def on_get`). The user's guide has
a [complete ASGI example][guide-asgi].

### Where next?

- **New to falcon-correlate?** The [quickstart][quickstart] serves this app
  with a real server and adds correlation IDs to your log lines.
- **Wiring up a real service?** The [user's guide][guide] walks through each
  task in turn: trusting upstream IDs, logging, outbound HTTP, Celery, and
  metrics.
- **Upgrading from 0.1.0?** The [0.2.0 migration guide][migration] lists the
  two breaking changes first, each with its fix.

______________________________________________________________________

## Features

- **Trusted-source checks** – Accept incoming IDs only from listed IP addresses
  or Classless Inter-Domain Routing (CIDR) ranges
  ([accept IDs from upstream services][guide-trust]).
- **Validation and generation** – Check incoming IDs with the built-in UUID
  validator or your own, and generate new IDs your way
  ([validate incoming IDs][guide-validate]).
- **Request-local access** – Read the ID from `req.context` or from a context
  variable anywhere in the call stack ([read the correlation ID][guide-read]).
- **Safe log lines** – A logging filter adds correlation and user IDs to every
  record, and a formatter escapes control characters so a crafted ID cannot
  forge extra log lines ([add IDs to log records][guide-logging]).
- **structlog recipe** – A small processor brings the same fields into
  structured logs ([use structlog][guide-structlog]).
- **Outbound HTTP** – `httpx` transports and wrapper functions forward the ID
  to downstream services ([propagate IDs over HTTP][guide-httpx]).
- **Celery tasks** – Publishers copy the ID into task messages, and workers
  restore it for the task body ([propagate IDs through Celery][guide-celery]).
- **Metrics hook** – One bounded, low-cardinality event per request tells you
  how often IDs are accepted, rejected, or generated
  ([record selection metrics][guide-metrics]).

______________________________________________________________________

## Status

Version 0.2.0 is the first release published to PyPI. Every example in this
README, the user's guide, and the migration guide is run by the test suite. The
project is still alpha: the public API may change before a stable 1.0 release,
so pin the version you depend on and read the [changelog][changelog] when you
upgrade.

______________________________________________________________________

## Learn more

- [Quickstart][quickstart] — from an empty project to a served app with
  correlation headers and logging
- [User's guide][guide] — every feature, task by task, with tested examples
- [0.2.0 migration guide][migration] — upgrading from 0.1.0
- [Changelog][changelog] — what changed in each release
- [Roadmap][roadmap] — planned features and progress
- [Developer's guide][developers] — building, testing, and releasing the
  project
- [Design document][design] — the architecture and the reasoning behind it

______________________________________________________________________

## Licence

ISC — see [LICENSE][licence] for details.

______________________________________________________________________

## Contributing

Contributions are welcome! Start with the [developer's guide][developers] for
how to build and test the project; automated contributors should also follow
[AGENTS.md][agents].

falcon-correlate is made by [df12 Productions](https://df12.studio/).

<!-- This README is also the PyPI project description, where relative links do
not resolve, so every link to a repository file is absolute. -->

[quickstart]: https://github.com/leynos/falcon-correlate/blob/main/docs/quickstart.md
[guide]: https://github.com/leynos/falcon-correlate/blob/main/docs/users-guide.md
[guide-asgi]: https://github.com/leynos/falcon-correlate/blob/main/docs/users-guide.md#run-under-asgi
[guide-trust]: https://github.com/leynos/falcon-correlate/blob/main/docs/users-guide.md#accept-ids-from-upstream-services
[guide-validate]: https://github.com/leynos/falcon-correlate/blob/main/docs/users-guide.md#validate-incoming-ids
[guide-read]: https://github.com/leynos/falcon-correlate/blob/main/docs/users-guide.md#read-the-correlation-id-in-application-code
[guide-logging]: https://github.com/leynos/falcon-correlate/blob/main/docs/users-guide.md#add-ids-to-log-records
[guide-structlog]: https://github.com/leynos/falcon-correlate/blob/main/docs/users-guide.md#use-structlog
[guide-httpx]: https://github.com/leynos/falcon-correlate/blob/main/docs/users-guide.md#propagate-ids-to-downstream-http-services
[guide-celery]: https://github.com/leynos/falcon-correlate/blob/main/docs/users-guide.md#propagate-ids-through-celery
[guide-metrics]: https://github.com/leynos/falcon-correlate/blob/main/docs/users-guide.md#record-selection-metrics
[migration]: https://github.com/leynos/falcon-correlate/blob/main/docs/v0-2-0-migration-guide.md
[changelog]: https://github.com/leynos/falcon-correlate/blob/main/CHANGELOG.md
[roadmap]: https://github.com/leynos/falcon-correlate/blob/main/docs/roadmap.md
[developers]: https://github.com/leynos/falcon-correlate/blob/main/docs/developers-guide.md
[design]: https://github.com/leynos/falcon-correlate/blob/main/docs/falcon-correlation-id-middleware-design.md
[licence]: https://github.com/leynos/falcon-correlate/blob/main/LICENSE
[agents]: https://github.com/leynos/falcon-correlate/blob/main/AGENTS.md
