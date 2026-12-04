# Migration guide: v0.1.0 to v0.2.0

## Who should read this

This guide is for applications that use `falcon-correlate` 0.1.0, which was
published only as a GitHub tag, and are moving to 0.2.0, the first release on
PyPI.

Most applications need one change at most. Version 0.2.0 has two breaking
changes:

- Celery propagation is no longer switched on by importing the package. Each
  publisher and worker process must call `configure_celery_correlation(app)`.
- The placeholder `hello()` function has been removed.

The release also adds `ContextualLogFormatter`, which stops crafted correlation
IDs from forging log lines, and an optional metrics hook. The middleware, its
configuration options, and the `httpx` helpers keep their 0.1.0 interfaces.

## Impact at a glance

| Priority           | Area                         | What to do                                                              |
| ------------------ | ---------------------------- | ----------------------------------------------------------------------- |
| Required           | Installation                 | Install 0.2.0 from PyPI.                                                |
| Required           | Celery propagation           | Call `configure_celery_correlation(app)` in every publisher and worker. |
| Required if called | `falcon_correlate.hello`     | Delete the call; there is no replacement.                               |
| Recommended        | Plaintext logging            | Replace `logging.Formatter` with `ContextualLogFormatter`.              |
| Review if enabled  | Celery with several apps     | Check which app's result backend now governs propagation.               |
| Review if enabled  | Direct Celery worker helpers | Check nested-task handling and duplicate signal wiring.                 |
| Review if enabled  | Log alerting                 | Expect a new `INFO` or `WARNING` record when Celery is configured.      |
| Optional           | Metrics                      | Count ID selection outcomes with `metrics_recorder`.                    |

*Table 1: Obligations when moving from v0.1.0 to v0.2.0.*

## 1. Install 0.2.0 from PyPI

Version 0.1.0 had no distribution files, so applications installed it from the
Git repository. Version 0.2.0 is published to PyPI as a source distribution and
a pure-Python wheel, both with Sigstore build provenance. Replace the Git
requirement with a pinned PyPI requirement, keeping any extras the application
uses:

<!-- tested-example: migration-install -->

```bash
python -m pip install "falcon-correlate==0.2.0"
```

The supported Python and Falcon versions are unchanged: Python 3.12 or later
and Falcon 4.3.1 or later.

## 2. Configure Celery propagation explicitly

In 0.1.0, importing `falcon_correlate` connected the Celery signal handlers as
a side effect. In 0.2.0 the import connects nothing, so an application that
relied on the import alone now publishes tasks without the request's
correlation ID. Nothing fails; the IDs simply stop arriving in workers. The
reasoning is recorded in
[ADR-004: explicit Celery signal registration](adrs/adr-0004-explicit-celery-signal-registration.md).

### Before: rely on the import

<!-- tested-example: migration-celery-before -->

```python
from celery import Celery
from celery.signals import before_task_publish

import falcon_correlate  # 0.1.0 connected the Celery handlers here

celery_app = Celery("billing", broker="redis://localhost:6379/0")

assert falcon_correlate.correlation_id_var.get() is None
assert not before_task_publish.receivers  # 0.2.0: nothing is connected
```

### After: configure each app

<!-- tested-example: migration-celery-after -->

```python
from celery import Celery
from celery.signals import before_task_publish, task_postrun, task_prerun

from falcon_correlate import configure_celery_correlation

celery_app = configure_celery_correlation(
    Celery("billing", broker="redis://localhost:6379/0"),
)

assert before_task_publish.receivers
assert task_prerun.receivers and task_postrun.receivers
```

Put the call in the module that creates the Celery app, so both the web
application and `celery -A <module> worker` run it on import. The call returns
the same app and is safe to repeat. On success it logs
`Celery correlation configuration active.` at `INFO` on the
`falcon_correlate.celery` logger.

The [user's guide](users-guide.md#propagate-ids-through-celery) shows a
complete request-to-task round trip.

## 3. Remove calls to `hello()`

`falcon_correlate.hello`, the `falcon_correlate.pure` module, and the optional
`_falcon_correlate_rs` extension shim were template residue with no supported
purpose. They are gone, with no replacement. Delete any import or call:

<!-- tested-example: migration-hello-removed -->

```python
import importlib.util

import falcon_correlate

assert not hasattr(falcon_correlate, "hello")
assert importlib.util.find_spec("falcon_correlate.pure") is None
```

## 4. Render plaintext logs with `ContextualLogFormatter`

A correlation ID can come from outside the application: a trusted upstream
service or a Celery task producer. A plain `logging.Formatter` prints a line
break inside that ID verbatim, so one crafted ID can forge a whole extra log
line. `ContextualLogFormatter` escapes control characters in the
`correlation_id` and `user_id` fields, and leaves every other field alone.

### Before: the standard formatter

<!-- tested-example: migration-formatter-before -->

```python
import logging

from falcon_correlate import RECOMMENDED_LOG_FORMAT

formatter = logging.Formatter(RECOMMENDED_LOG_FORMAT)

record = logging.LogRecord(
    "orders", logging.INFO, "orders.py", 1, "charged", None, None
)
record.correlation_id, record.user_id = "abc\nforged line", "-"
assert "\n" in formatter.format(record)  # the ID splits the log line
```

### After: the escaping formatter

<!-- tested-example: migration-formatter-after -->

```python
import logging

from falcon_correlate import RECOMMENDED_LOG_FORMAT, ContextualLogFormatter

formatter = ContextualLogFormatter(RECOMMENDED_LOG_FORMAT)

record = logging.LogRecord(
    "orders", logging.INFO, "orders.py", 1, "charged", None, None
)
record.correlation_id, record.user_id = "abc\nforged line", "-"
assert "\n" not in formatter.format(record)
assert "[abc\\nforged line]" in formatter.format(record)
```

In a `dictConfig` mapping, set the formatter's `"class"` to
`"falcon_correlate.ContextualLogFormatter"`. The formatter supports percent
(`%`) and template (`$`) styles. It rejects brace (`{`) style, so a format
written for `style="{"` must be rewritten in one of the supported styles.

## 5. Review Celery propagation with several apps

Version 0.1.0 decided whether to keep Celery's task ID as the message's
correlation ID by checking the result backend of Celery's *current* app. In
0.2.0, a configured app checks its *own* result backend when it publishes, and
caches the answer once the check succeeds. The check runs on the first publish
that carries a correlation ID, not during configuration.

A process with one Celery app sees no difference. A process with several apps
now gets the right behaviour for each: an app that uses the `rpc://` backend
keeps its task IDs, and the others propagate the request ID. Verify that each
app that publishes is passed to `configure_celery_correlation()`.

## 6. Review direct use of the worker helpers

This section matters only to applications that connect
`setup_correlation_id_in_worker` and `clear_correlation_id_in_worker` to Celery
signals themselves.

- A task without a usable correlation ID now records a placeholder, so its
  cleanup no longer restores the enclosing task's context early. A nested task
  without an ID now keeps the outer task's ID until the outer task finishes.
- Connecting these helpers manually *and* calling
  `configure_celery_correlation()` connects each receiver twice, which
  unbalances the worker's context stack. Choose one approach per process.

The helpers remain supported public API; their signatures have not changed.

## 7. Review alerting on Celery configuration records

`configure_celery_correlation()` now logs its outcome once per app on the
`falcon_correlate.celery` logger: `Celery correlation configuration active.` at
`INFO`, or `Celery correlation configuration incomplete.` at `WARNING` when a
signal handler or the publisher wrapper could not be set up. A rule that alerts
on any `WARNING` will fire for an incomplete setup, which is usually the
intent. The records contain status fields only, never IDs or broker details.

## 8. Optional: record selection metrics

The new `metrics_recorder` option receives one `CorrelationIDSelectionEvent`
per request, with the `IncomingIDOutcome`, the `SourceTrust`, and a bounded
header label. It suits counters that show how often incoming IDs are accepted,
rejected, or replaced:

<!-- tested-example: migration-metrics -->

```python
from falcon_correlate import (
    CorrelationIDMiddleware,
    CorrelationIDSelectionEvent,
    IncomingIDOutcome,
)

outcomes: list[IncomingIDOutcome] = []


def record_selection(event: CorrelationIDSelectionEvent) -> None:
    outcomes.append(event.outcome)


middleware = CorrelationIDMiddleware(metrics_recorder=record_selection)
assert middleware.config.metrics_recorder is record_selection
```

See [Record selection metrics](users-guide.md#record-selection-metrics) for the
full event reference.

## What does not need to change

- `CorrelationIDMiddleware`, `CorrelationIDMiddlewareASGI`, and
  `CorrelationIDConfig` accept the same options with the same defaults.
- Incoming IDs are selected by the same rules: trusted source first, then the
  optional validator, otherwise a new UUIDv7.
- `correlation_id_var`, `user_id_var`, `ContextualLogFilter`, and
  `RECOMMENDED_LOG_FORMAT` behave as before.
- The `httpx` wrappers and transports keep their signatures and header rules.
  The wrappers no longer modify the caller's keyword arguments, which no
  correct caller relied on.
- `propagate_correlation_id_to_celery`, `setup_correlation_id_in_worker`, and
  `clear_correlation_id_in_worker` keep their names and signatures.

## Migration checklist

- [ ] Replace the Git requirement with `falcon-correlate==0.2.0` from PyPI.
- [ ] Call `configure_celery_correlation(app)` where each Celery app is
  created, if the application uses Celery.
- [ ] Remove any use of `falcon_correlate.hello` or `falcon_correlate.pure`.
- [ ] Switch plaintext log handlers to `ContextualLogFormatter`.
- [ ] Check that every Celery app that publishes tasks is configured.
- [ ] Remove manual signal wiring if `configure_celery_correlation()` is now
  called in the same process.
- [ ] Decide whether to add a `metrics_recorder`.

## Common errors and fixes

- **Error:** `ImportError: cannot import name 'hello' from 'falcon_correlate'`
  - **Fix:** Delete the import and its calls; see
    [section 3](#3-remove-calls-to-hello).
- **Error:** `ModuleNotFoundError: No module named 'falcon_correlate.pure'`
  - **Fix:** Delete the import; the module held only `hello()`.
- **Symptom:** Celery workers see `correlation_id_var.get()` return `None`, or
  the task ID, instead of the request's correlation ID.
  - **Fix:** Call `configure_celery_correlation(app)` in both the publishing
    process and the worker process; see
    [section 2](#2-configure-celery-propagation-explicitly).
- **Error:** `Celery correlation configuration incomplete.` logged at `WARNING`
  - **Fix:** Install the `celery` extra in that process, and check that no
    other code replaces the app's `send_task` method.
- **Error:** `ValueError: ContextualLogFormatter does not support brace-style
  format strings; use percent or template style`
  - **Fix:** Rewrite the format string in percent (`%(correlation_id)s`) or
    template (`${correlation_id}`) style.
- **Error:** `ValueError: the %c conversion cannot safely render
  correlation_id; escape the value explicitly or use %s`
  - **Fix:** Render the field with `%s`.
