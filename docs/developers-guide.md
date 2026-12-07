# Developers' guide

This guide records day-to-day development practices for `falcon-correlate`. The
project keeps local and Continuous Integration (CI) checks behind Makefile
targets so contributors can run the same gates before opening or updating a
pull request.

## Linting architecture

The Python lint target runs six checks in this order:

- **Check 1: Ruff.** Ruff runs first through the pinned `$(RUFF)` wrapper. It
  owns formatting-adjacent checks, imports, common correctness, docstring and
  security rules, complexity thresholds, and Ruff's Pylint-compatible rules.
- **Check 2: Interrogate.** The `interrogate` target runs second. It runs
  Interrogate with `--fail-under 100` over `INTERROGATE_TARGETS` and also fails
  if the report contains a `MISSED` row.
- **Check 3: Classic Pylint through PyPy.** Vanilla Pylint 4.1.1 with
  Astroid 4.3.3 runs directly under the checksum-verified PyPy 8.0.0/Python
  3.12 binary on Linux x86_64. This pass focuses on rules that complement Ruff,
  including logging format correctness, pattern-matching safety, refactoring
  suggestions, resource handling, and selected design limits.
- **Check 4: DF12 Pylint.** The `df12-python-lints` plug-in runs through
  `$(DF12_PYLINT)` on CPython 3.14 with its explicit message list and the same
  Pylint/Astroid pins. Its GitHub repository is owned by the df12 Productions
  organization, which also owns `falcon-correlate`; the source is pinned to
  release `v0.3.0` by `DF12_PYTHON_LINTS_REF`.
- **Check 5: Ambrleaks.** `$(AMBRLEAKS) tests` checks the Syrupy snapshots for
  leaked test state under CPython 3.14.
- **Check 6: Skylos.** Skylos runs as a blocking dead-code gate over production
  sources. It is separately provisioned at an exact version, so it does not
  expand the project's application dependency set.

Each check runs only after the preceding check passes. This keeps dead-code
analysis focused on code that has already passed the style, package docstring,
classic and DF12 lint, and snapshot checks.

The original linting decision is recorded in
[ADR-001: three-tier linting with Ruff, Interrogate, and PyPy-backed Pylint](adrs/adr-0001-three-tier-linting.md).
DF12 Pylint, Ambrleaks, and Skylos extend that original architecture with
separate plugin, snapshot, and production dead-code checks.

## Internal module architecture

`middleware_config.py` owns validation and freezing of middleware
configuration. Its central export is `CorrelationIDConfig`, an immutable
dataclass that enforces the invariant that all configuration state is immutable
after `__post_init__`, including conversion of `trusted_sources` to a
`frozenset`. `middleware.py` imports this module to construct and expose
validated configuration, and `__init__.py` re-exports the public config class.

`middleware_utils.py` owns the request context-variable lifecycle, logging
integration, and UUID tooling shared by the middleware. It exports
`correlation_id_var` and `user_id_var` for request-scoped state,
`ContextualLogFilter` for logging enrichment, `ContextualLogFormatter` for
plaintext rendering, `RECOMMENDED_LOG_FORMAT` for the paired format string, and
the default UUID generator and validator helpers used by middleware
configuration. The filter and the formatter have separate responsibilities: the
filter copies raw context values onto the record without escaping them, and the
formatter escapes the correlation fields on a shallow record copy at the output
boundary. Keep new logging features on that boundary rather than sanitizing in
the filter, so propagation code and structured sinks still see the original
values.

The translation table and the conversion-aware rendering rules live in
`_log_safety.py`, a private helper module imported only by
`middleware_utils.py`. It is split out to keep the formatter module within the
repository's file-size budget; do not import it from other modules, because the
conversion rules only make sense next to the formatter that validates the
format string.

`celery.py` owns the optional Celery signal integration. Its configuration
helper establishes the publishing app around `send_task()` calls because
Celery's publish signal sender is only a task name. Backend inspection is
deferred until the app's first publish to preserve Celery's lazy configuration;
a definite per-app verdict is then cached. Inspection failures remain retryable
and preserve Celery's task ID. Importing `falcon_correlate` or
`falcon_correlate.celery` does not import Celery or connect signal handlers,
nor do these imports emit activation diagnostics. Publisher and worker
bootstrap code using package-managed propagation calls
`configure_celery_correlation(app)`. The `_celery_worker_signals.py` module
owns the worker receivers and their context-local token stack; it imports no
Celery symbols and registers no signals. `celery.py` re-exports those callbacks
as supported lower-level APIs for custom wiring. The configuration helper is
the recommended package-managed activation path and emits one structured
activation record per distinct outcome for an app through the
`falcon_correlate.celery` logger: `INFO` for active setup and `WARNING` for
incomplete setup. Its fields are `operation`, `registration_state`,
`before_task_publish_state`, `task_prerun_state`, `task_postrun_state`,
`publisher_context_state`, and `backend_rpc_verdict`. The activation record
reports `unknown` because backend inspection is deferred. An eligible publish
caches a definite verdict internally when inspection succeeds; this does not
update the activation record. The `operation` value is
`configure_celery_correlation`. Signal states are `connected`,
`celery_signals_unavailable`, `signal_missing`, `connect_not_callable`, or
`receiver_rejected`; publisher-context states are `configured`,
`send_task_unavailable`, or `assignment_rejected`. The backend verdict is `rpc`,
`non_rpc`, or `unknown`; `unknown` is not a registration failure. Per-app
deduplication uses weak-reference state. Records contain no app representation,
backend URI, credentials, payload, correlation ID, or user ID. The application
controls `INFO` visibility, and these records cannot detect an omitted
configuration call. The full decision and compatibility constraints are
recorded in
[Appendix A.10 of the middleware design](falcon-correlation-id-middleware-design.md#a10-celery-configuration-helper-task-423).

`middleware_base.py` owns `_CorrelationIDMiddlewareBase`, the private lifecycle
shared by `middleware.py` and `middleware_asgi.py`. It resolves either a
`CorrelationIDConfig` object or individual options through
`CorrelationIDConfig.from_kwargs`. `_process_request` calls
`_resolve_correlation_id` to select the ID, then
`_store_request_correlation_id` to store it. The query does not write to the
request or `ContextVar`; it may call configured callbacks, log decisions, and
trigger the default generator's lazy `uuid_utils` import. Its
`_can_accept_incoming_id` predicate checks source trust before validation and
logs a DEBUG rejection when a trusted incoming ID fails validation.
`_store_request_correlation_id` is the only request-side mutation point: it
writes `req.context.correlation_id`, sets the configured `ContextVar`, and
stores the returned reset token on the request context. `_process_response` and
`_reset_correlation_id_context` own cleanup. The module keeps the established
`falcon_correlate.middleware` logger namespace. The concrete WSGI and ASGI
hooks delegate to the base class's `_process_request` and `_process_response`
methods. Its narrow `_RequestLike` and `_ResponseLike` protocols limit the
shared lifecycle to the methods provided by both Falcon request and response
types; `_RequestLike.remote_addr` is a read-only `str` property.

`CorrelationIDConfig.from_kwargs` accepts
`**kwargs: typ.Unpack[CorrelationIDConfigKwargs]` and owns runtime validation
of unknown keys. The middleware base delegates individual options to the
factory after checking for a conflict with an explicit `config` object.

The middleware's request-scoped correlation ID context variable is typed as
`contextvars.ContextVar[str | None]`, matching the exported
`correlation_id_var`. That narrow typing keeps `ty` and Ruff's annotation
checks aligned with the runtime state without changing any public API shape.
The corresponding `ContextVar.reset()` calls cast the verified token back to
`Token[str | None]`, which keeps the middleware clear to the type checker while
preserving the runtime contract.

`middleware_metrics.py` owns the middleware-specific, backend-agnostic metrics
contract. It defines the immutable selection event, the finite outcome and
trust enums, and the `MetricsRecorder` callback type. The module has no metrics
backend dependency; applications inject their own synchronous recorder through
`CorrelationIDConfig`. Reuse stays within correlation ID selection rather than
growing this module into a general metrics framework. Recorder callbacks must
be quick and non-blocking because ASGI invokes them on the event loop.

### Request lifecycle and reset-token storage

`middleware_utils.py` defines `CORRELATION_ID_RESET_TOKEN_ATTR` as
`"_correlation_id_reset_token"`. The shared base imports it under the private
alias `_CORRELATION_ID_RESET_TOKEN_ATTR`, which `middleware.py` re-exports
under the same private name for internal use. The attribute stores the
`contextvars.Token` returned when the middleware sets its correlation ID
`ContextVar`.

The token lives on `req.context`, rather than on the reusable middleware
instance, so concurrent requests keep separate reset state. It also marks
middleware ownership for the response-header echo gate. WSGI and ASGI hooks
delegate to the shared `_CorrelationIDMiddlewareBase` lifecycle methods.

The response header is written only when echo is enabled, a middleware-owned
token is present, and `req.context.correlation_id` is not `None`. The value
written is the resolved request ID, including a regenerated ID, and
`resp.set_header()` overwrites any existing value for that header. If Falcon
skips the request hook, no token exists, so a correlation ID set by other code
is not echoed.

`_process_response` performs the echo inside `try` and always runs cleanup in
`finally`. If `resp.set_header()` fails, the middleware logs a warning, cleanup
runs, and the exception propagates to Falcon. Cleanup first clears the token
attribute to `None`, ignores values that are not `contextvars.Token` instances,
and ignores tokens belonging to a different `ContextVar`. It resets only an
owned token; a `ValueError` from `reset()` is swallowed after a `DEBUG` log.

`test_process_response_echoes_header_before_contextvar_cleanup` verifies the
response header and post-response reset. The test
`test_process_response_cleans_up_context_when_header_echo_fails` verifies that
cleanup still runs and the exception propagates after a header-write failure.
The security test `test_process_response_skips_echo_without_middleware_token`
confirms that a request-context ID without the middleware token is not echoed.
For the lifecycle pseudocode, see
[Section 4.1 of the middleware design](falcon-correlation-id-middleware-design.md#41-core-middleware-code-snippet-falcon-wsgi)
and
[Appendix A.3](falcon-correlation-id-middleware-design.md#a3-context-variable-lifecycle-management-task-242)
for the token-storage rationale.

The architectural boundary is deliberately one-way: `middleware_base.py`
depends on configuration, metrics, and utility modules, and the WSGI and ASGI
modules depend on the base. Configuration, metrics, and utility modules do not
depend on the concrete middleware classes. The `httpx` and `celery` adapters
depend on `middleware_config.py` and `middleware_utils.py`, not on
`middleware.py`. `middleware.py` remains the Falcon orchestration and
compatibility re-export layer. This prevents circular imports and keeps those
helpers usable independently.

`asgi_middleware_helpers.py` lives under `falcon_correlate.unittests` as shared
ASGI middleware test infrastructure. It provides lightweight request and
response doubles (`_Request`, `_Response`, and `_HeaderFailingResponse`) and a
minimal `_Context` object that carries `correlation_id` plus an optional reset
token. Its `_process_request` and `_process_response` async wrappers invoke
`CorrelationIDMiddlewareASGI` hooks with those doubles.
`_HeaderFailingResponse` subclasses `_Response` and raises `RuntimeError` from
`set_header()`, enabling failure-path tests around response-header echo and
cleanup. This module is owned by the unit-test package and must not be imported
by production code.

`celery_worker_helpers.py` lives under `falcon_correlate.unittests` as the
shared Celery task double for worker signal tests. Its `build_task` returns a
namespace with a `request` attribute; passing `correlation_id` sets that
attribute, while omitting it models a task request whose message carried no
correlation ID. The worker signal and cleanup tests share it so their request
shapes stay aligned. This module is owned by the unit-test package and must not
be imported by production code.

`test_httpx_transport_helpers.py` provides recording synchronous and
asynchronous HTTPX transports plus assertions for captured request headers and
successful responses. The HTTPX transport tests use these helpers to verify
header propagation without making network requests. This test support module is
owned by the unit-test package and must not be imported by production code.

`_contextual_log_filter_support.py` provides the `HasCorrelationID`,
`HasUserID`, and `HasContextIDs` protocols and the `make_log_record` factory
shared by the focused contextual log filter tests. Keep this helper scoped to
those unit tests; production code must not import it.

### Celery signal registration

Maintainers changing `src/falcon_correlate/celery.py` should preserve the
shared registration path described below. Design rationale is recorded in
[Appendix A.10](falcon-correlation-id-middleware-design.md#a10-celery-configuration-helper-task-423),
and implementation history is recorded in the
[Celery configuration utilities execution plan](execplans/4-2-3-celery-configuration-utilities.md).

Celery signals are process-global, and the integration uses Celery's global
signal registry. Importing `falcon_correlate` or `falcon_correlate.celery` does
not import Celery or connect its signals. `configure_celery_correlation(app)`
is the only package-managed activation path and its only caller of
`_maybe_connect_celery_signals()`, the shared coordinator. The coordinator calls
`_maybe_connect_celery_publish_signal()` and
`_maybe_connect_celery_worker_signals()`. Both route registration through
`_safe_connect_signal()`, which calls
`connect(handler, dispatch_uid=dispatch_uid, weak=False)` with a fixed dispatch
unique identifier (UID). `weak=False` keeps a strong reference to the receiver.

Table: Celery signals, integration receivers, and stable dispatch UIDs.

| Signal                | Receiver                             | Dispatch UID constant               | Constant value                                               |
| --------------------- | ------------------------------------ | ----------------------------------- | ------------------------------------------------------------ |
| `before_task_publish` | `propagate_correlation_id_to_celery` | `_BEFORE_TASK_PUBLISH_DISPATCH_UID` | `falcon_correlate.celery.propagate_correlation_id_to_celery` |
| `task_prerun`         | `setup_correlation_id_in_worker`     | `_TASK_PRERUN_DISPATCH_UID`         | `falcon_correlate.celery.setup_correlation_id_in_worker`     |
| `task_postrun`        | `clear_correlation_id_in_worker`     | `_TASK_POSTRUN_DISPATCH_UID`        | `falcon_correlate.celery.clear_correlation_id_in_worker`     |

The worker setup receiver pushes exactly one entry onto the context-local token
stack for every call: a reset token for an accepted correlation ID, or a `None`
placeholder for a missing, empty, or non-string ID. The worker cleanup receiver
pops exactly one entry and resets `correlation_id_var` only for a real reset
token, so nested cleanup preserves the enclosing task's correlation ID until
the enclosing cleanup runs. Preserve this one-entry-per-setup pairing when
changing the worker receivers.

Tests that dispatch worker signals must connect the receivers for each scenario
rather than once per session. Other tests disconnect the process-global
receivers by dispatch UID, so a session-scoped connection does not survive
arbitrary test ordering. Reconnecting per scenario is cheap because the stable
dispatch UID makes it idempotent.

Celery deduplicates receivers by `dispatch_uid`, and its internal
`threading.Lock` protects receiver mutation. Stable UIDs therefore leave
exactly one integration receiver per supported signal after successful
registration, including repeated or concurrent configuration calls. Signal
registration has no parallel per-app flag or custom lock. Separately, the
configuration helper keeps weak per-app state: it defers result-backend
inspection until the first publish, caches a definite verdict then, wraps
`send_task` once to establish publisher context, and reports each distinct
activation outcome once. It returns the same app instance.

If importing `celery.signals` raises `ImportError`, signal registration reports
`celery_signals_unavailable`; a later explicit configuration can retry when the
optional dependency becomes importable. `_safe_connect_signal()` returns a
bounded status without logging when a signal is missing, its `connect`
attribute is missing or non-callable, or connecting raises `ValueError` (which
maps to `receiver_rejected`). Other exceptions propagate. The configuration
helper reports each distinct per-app outcome once at `INFO` when complete or
`WARNING` when incomplete.

**Maintainer rules (normative):**

- Keep the dispatch UID constants and their string values stable.
- Route new receivers through the coordinator and `_safe_connect_signal()`
  with their own dispatch UID constants.
- Keep signal registration process-global and deduplicated by dispatch UID;
  keep any per-app configuration state weakly referenced and idempotent.
- In tests, disconnect known receivers by dispatch UID before exercising the
  configuration path, isolating shared process-global state left by earlier
  tests.

## Assertion diagnostics and coverage

Every test assertion must carry a useful failure message. The shared coverage
action instruments test modules as well as production modules, so a message
expression on its own continuation line is counted as executable code that the
passing path does not visit. Keep a short literal on the assertion line when it
fits. Prepare longer or dynamic diagnostics eagerly before the assertion:

```python
failure_message = f"expected {expected!r}, got {actual!r}"
assert actual == expected, failure_message
```

This preserves the diagnostic, keeps the passing path covered, and avoids
coverage exclusions or ratchet-baseline adjustments for test-only syntax.

## Property-based testing

Property-based tests live under `tests/property/` and use Hypothesis for input
generation and repeated execution. Keep this suite focused on behavioural
properties that benefit from broad input coverage rather than example-specific
cases.

Shared fixtures for the property suite live in `tests/conftest.py`. The
`isolated_context` fixture runs each generated example inside
`contextvars.copy_context().run()` so `ContextVar` state does not leak between
examples. Use it whenever a property test mutates request-scoped context.

Follow the existing pattern in `tests/property/test_header_injection.py`:

- generate inputs with Hypothesis strategies;
- use `@given` with a conservative `@settings` cap for stable runs;
- suppress `HealthCheck.function_scoped_fixture` when a fixture is required
  per example; and
- assert on the external behaviour of the property rather than the generated
  example itself.

## BDD context isolation

`tests/bdd/conftest.py` owns `_reset_context_variables`. The fixture is
autouse, so it applies to every scenario collected under `tests/bdd/` and to
plain pytest modules in that directory. It binds `correlation_id_var` and
`user_id_var` to `None` on entry, and restores the ambient values the scenario
found on exit, including when the scenario raises. That matches the middleware
and Celery worker teardown semantics: a scenario starts from a known-clean
public context and cannot leak one into the next.

Do not redefine `_reset_context_variables` in a step module. A local copy
shadows the shared fixture and re-introduces the drift this arrangement exists
to remove. Keep genuinely feature-specific cleanup local instead: structlog
configuration reset, logger handler removal, and Celery signal registration or
token-store cleanup. A local fixture that touches `ContextVar` state must
request `_reset_context_variables` explicitly so the shared setup runs before
the feature fixture and the shared teardown runs after it.

`tests/bdd/test_context_isolation_fixture.py` guards the contract. Its
`pytester` cases run a nested pytest session that re-registers the shared
fixture, seed ambient values first, and then assert the inner test read `None`
and that the ambient values returned after both a passing and a failing inner
test. Coverage that only calls `isolated_context_variables()` cannot detect a
removed `autouse=True` or a bypassed teardown; keep the `pytester` cases for
that.

## Test suite ownership

Give each behaviour one primary test-suite owner:

- BDD tests own user-visible workflows and public behavioural contracts that
  pass through real framework dispatch.
- Unit tests own edge cases, implementation boundaries, defensive paths,
  lifecycle behaviour, public exports, and optional-import boundaries.
- Property tests own generated-input invariants that a small set of examples
  cannot cover well.

Do not repeat the same case matrix across suites. Overlap is justified only
when each test proves a distinct public interface, integration boundary,
lifecycle, import boundary, or generated-input invariant. State that
distinction beside the test, so future changes do not restore duplicate cases.

HTTPX propagation illustrates the ownership boundary:

| Contract                                                                                                              | Primary owner                                                                                                                       |
| --------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| A trusted inbound Falcon request carries its ID through the sync or async wrapper to the outbound call.               | BDD: `tests/bdd/httpx_propagation.feature`                                                                                          |
| A generated ID reaches the outbound wrapper call and is echoed in the Falcon response.                                | BDD: `tests/bdd/httpx_propagation.feature`                                                                                          |
| Wrapper header extraction, copying, precedence, keyword forwarding, and async-client use.                             | Unit: `test_httpx_wrapper*.py`                                                                                                      |
| Sync and async transport injection, caller-header precedence, request delegation, lifecycle, and custom header names. | Unit: `test_httpx_transport.py`                                                                                                     |
| Header injection and caller-header preservation over generated header inputs.                                         | Property: `tests/property/test_header_injection.py`                                                                                 |
| Generated header-pair order, duplicate preservation, and caller ownership during wrapper preparation.                 | Property: `test_httpx_wrapper_headers.py`                                                                                           |
| Public exports and import behaviour when HTTPX is optional.                                                           | Unit: `test_public_exports.py`, `test_httpx_wrapper_exports.py`, `test_httpx_transport.py`, and `test_optional_httpx_dependency.py` |

Table: HTTPX propagation contracts and their primary test owners.

The BDD wrapper scenarios begin with real WSGI or ASGI Falcon requests. Unit
tests retain ownership of wrapper and transport mechanics, including real HTTPX
clients with in-process transports. The property in the wrapper header unit
module covers generated header pairs and caller ownership; the separate
property suite covers injection and caller-header preservation. The shared app
and inbound-dispatch helper in `tests/bdd/httpx_test_helpers.py` is scoped to
the HTTPX wrapper and transport features; keep it test-only and do not reuse it
for unrelated workflows.

Consolidate one behaviour area at a time. First record a contract-to-owner map
and the current test IDs, then remove only cases with the same owner and
assertion boundary. Keep defensive cases and concurrency tests that strengthen
an independent invariant. Validate the mapping with the required repository
gates and the Continuous Integration (CI) repository-wide coverage ratchet. The
ratchet compares aggregate coverage with a stored baseline; passing it does not
establish coverage of changed lines. Treat coverage reports, mutation results,
and clone counts as diagnostic evidence; they are not branch-coverage claims or
a fixed coverage floor.

Test-file placement follows the
[repository layout](repository-layout.md#path-responsibilities). Potential
future consolidation candidates are real-ASGI integration versus ASGI BDD
coverage, Celery publish and worker tests, and the finite UUID `sampled_from`
property. They are not part of the HTTPX consolidation.

### Contextual log formatter coverage

`ContextualLogFormatter` is the plaintext safety boundary for correlation
metadata, so its suite must keep the following expectations explicit:

- **Control-character matrix:** every escape form is exercised for both
  `correlation_id` and `user_id`, covering backslash, CR, LF, tab, the
  remaining C0 controls, DEL, the C1 range, and the Unicode line and paragraph
  separators. A property test generates arbitrary text and checks the exact
  escaped output, that the rendered line contains no raw control characters,
  and that printable input without backslashes is unchanged.
- **Non-text metadata and conversions:** an integer supplied through `extra=`
  is left unchanged, so numeric format specifications such as `%(user_id)d`
  produce the same output as the stock formatter instead of raising `TypeError`.
  `%r` and `%a` escape a hostile custom `__repr__`, an object whose text form
  contains a line break is escaped as text, and the original object stays on
  the record. The suite also asserts that `%c` (including `%hc`, `%lc` and
  `%Lc`), brace-style format strings, and conversions that render one field
  differently are rejected at construction, and that template style escapes
  metadata, because those conversions and styles can render text the formatter
  cannot intercept. Escaped `%%` placeholders, repeated fields, numeric
  conversion mixes, unused fields, `defaults` that supply a rendered field, and
  stateful `__str__`/`__repr__` implementations each have a regression test:
  the text that was checked must be the text that is emitted, an unused field
  or default must not be rendered, and a record value must take precedence over
  a default.
- **Non-mutation:** when the record is a `LogRecord` subclass or carries a
  correlation field, the original record still holds the raw values, keeps its
  identity, and produces the same output on a second pass. The suite also
  checks that `message`, `asctime`, and `exc_text` are not written back to the
  original, since `logging.Formatter.format` sets them in place. This holds
  even when the format does not render the field. When the record carries
  neither field, it is formatted directly and the base formatter may set those
  attributes, exactly as it would without this class.
- **Multiple handlers:** one plain handler and one safe handler attached to the
  same logger render the same record differently without the plain handler
  seeing escaped text. This proves the formatter copies rather than mutates.
- **Worker regression:** the Celery worker receiver tests drive `task_prerun`
  and `task_postrun` with a line-breaking correlation ID through a real logger,
  and assert one escaped line while the context variable and the echoed request
  keep the raw value. The BDD worker scenario covers the same contract through
  the public signal wiring.

Keep these cases in the unit suite unless a scenario needs real framework or
worker dispatch; do not duplicate the matrix in BDD.

## Mutation testing

`[tool.mutmut]` in `pyproject.toml` defines the source paths to mutate and the
test paths copied into mutmut's `mutants/` sandbox. Every repository package or
other source-tree resource used by those tests must also be present there,
either through `source_paths`, the selected test tree, or `also_copy`. The
quickstart BDD tests import runnable modules from `examples/`, the public
Celery export test reads `docs/users-guide.md`, and the published-example
scenarios read `README.md` and the guides. These are copied unmutated with
`also_copy = ["examples/", "docs/", "README.md"]`. A contract test checks that
every document in `tests/documentation_examples.py`'s `DOCUMENTS` is covered,
because run-time file reads are invisible to the import scan.

`tests/workflow_contracts/test_mutmut_config.py` parses imports throughout the
selected tests and their local support modules. It fails when a repository
package is not covered by the configured sandbox paths or a selected Python
file is missing. Pull-request CI also runs `make test-mutmut-sandbox` on Python
3.13; this checks the real sandbox baseline and a focused set of mutants before
the scheduled workflow runs the broader mutation suite.

Every surviving mutant needs a disposition: kill it with an observable
assertion, suppress it narrowly when the mutation cannot change behaviour, or
record it as a justified equivalent in the investigation record. Prefer a test
at the observable boundary over a suppression. Mutmut 3.6 reads inline
`# pragma: no mutate` comments only from whole statement lines, block headers,
and standalone comment lines; a pragma on a continuation line is silently
ignored. For a static-only expression on a continuation line, such as the first
argument to `typing.cast`, add an anchored `do_not_mutate_patterns` entry that
matches the exact source line, then verify in a rerun that the mutant is no
longer generated. Before adding a pragma, check whether the mutated line has
other killable mutations: `# pragma: no mutate` is line-level, so it removes
those mutants from evaluation too. When it does, record the equivalence
argument in a debugging record instead of suppressing it. The publish-boundary
dispositions are recorded in the
[Celery publish mutation survivors](debugging/issue-278-celery-publish-mutation-survivors.md)
investigation, and the cleanup dispositions in the
[Worker cleanup mutation survivors](debugging/debugging-plan-2026-10-30-worker-cleanup-mutation-survivors.md)
record.

## Tested documentation examples

Runnable documentation examples live under `examples/`. They are source files,
not Markdown-only snippets. The classic and DF12 Pylint checks include
`examples` in `PYLINT_TARGETS` so runnable documentation examples are covered
by both passes.

The quickstart guide embeds snippets from `examples/quickstart/`. Each source
region is delimited with sentinel comments:

```python
# [quickstart:region-id]
app.add_route("/hello", HelloResource())

# [/quickstart:region-id]
```

The Markdown guide places an HTML marker immediately before the corresponding
Python fence:

````markdown
<!-- quickstart:region-id -->

```python
app.add_route("/hello", HelloResource())
```
````

`tests/docs/test_quickstart_doc_matches_examples.py` compares the Python
abstract syntax tree (AST) for every marked fence with its source region. This
allows harmless formatting and comment changes while failing on semantic drift.
The `syrupy>=5,<6` development dependency supplies the snapshot fixture used by
the quickstart logging-format test. Run `uv sync --group dev` before the test
to install that fixture. When adding a guarded snippet, add both markers and
run:

```bash
uv run pytest tests/docs/test_quickstart_doc_matches_examples.py -v
```

### Published examples in the README and guides

`README.md`, `docs/users-guide.md`, and `docs/v0-2-0-migration-guide.md` hold
their examples inline rather than embedding regions from `examples/`. Every
fence in those documents is preceded by a
`<!-- tested-example: <identifier> -->` marker; only blank lines may separate
the marker from its fence. The shared loader,
`tests/documentation_examples.py`, reads the published text, so the tests
exercise exactly what readers see:

- `scan_document(source, text)` enforces the marker contract. It raises
  `DocumentationExampleError` for a malformed marker or identifier, a marker
  with anything other than blank lines before its fence, a marked fence without
  a language, an unterminated fence, or a repeated identifier.
- `unmarked_fences()` reports every fence without a marker, and
  `documented_example(identifier)` returns one example with its language, exact
  body, document, and line.
- `run_example(example, cwd, prelude="", epilogue="")` runs a Python example
  in a fresh interpreter under `cwd`. The optional prelude runs first and the
  optional epilogue runs after the body, both in the same namespace. The suite
  uses the epilogue to write an end marker after the example's final `assert`,
  so an example that exits early fails.

`tests/docs/test_documentation_examples.py` applies these rules to the three
documents:

- Every fence must be marked.
- Every Python example must end with a module-level `assert` that checks its
  documented outcome; an `assert` nested in a function, class, or branch might
  never run, so it does not count. The suite appends a marker after that final
  `assert` and fails an example that exits before printing it. The suite runs
  each one, as published, in a fresh interpreter whose working directory is an
  empty temporary directory, and fails if it exits non-zero.
- To show what an example prints, add a `text` or `plaintext` fence marked
  `<id>-output`. Its body must equal the standard output of example `<id>`, so
  write such examples with deterministic output: fixed IDs, and fixed
  timestamps rendered in UTC.
- A `bash` or `shell` fence may contain only `python -m pip install` or
  `uv add` commands. Each requirement must be this project, with extras that
  `pyproject.toml` declares, or a listed peer such as `celery[redis]`. The
  `readme-install-pip` and `guide-install-pip` fences must be identical, as
  must the two `uv add` fences, and `migration-install` must pin the version in
  `pyproject.toml`.
- Any other fence language fails the suite until a check covers it.
- Every name in `falcon_correlate.__all__` must appear in the user's guide.

Examples that send HTTP requests to placeholder hosts are listed in
`OFFLINE_HTTP_EXAMPLES`. They run with HTTPX's default transports replaced by
an in-process echo transport, so the published text runs verbatim without
network access. Celery examples use the `memory://` broker and Celery's
in-process test worker, so they need no external services either.

`tests/docs/test_documentation_examples_loader.py` pins the loader's rules with
named cases, `tests/property/test_documentation_examples_loader.py` states the
fence-closing, blank-line, and body-preservation rules as Hypothesis
properties, and `tests/bdd/documentation_examples.feature` states the
newcomer's path as behavioural scenarios. Run the published-example checks on
their own with:

```bash
uv run pytest tests/docs tests/bdd/test_documentation_examples_steps.py -v
```

## Workflow pins and Dependabot

Dependabot owns the upgrade of GitHub Actions and reusable workflows, including
calls into `leynos/shared-actions`. Contract tests that assert a caller's exact
commit SHA create a lockstep dependency: every time Dependabot opens a bump PR,
the test fails until a human edits the pinned constant to match. That defeats
the purpose of automated dependency updates and turns a routine bump into a
manual chore.

Contract tests may still verify the *shape* of a reusable-workflow caller. They
must not verify the specific SHA value.

- Do assert the workflow references the correct reusable workflow path.
- Do assert the ref is pinned to a full 40-character commit SHA, not a
  mutable branch such as `main` or `rolling`.
- Do assert the expected `on:` triggers, least-privilege `permissions:`, and
  the inputs the caller relies on.
- Do not hard-code the current SHA value as an expected string. Match it with
  a pattern instead.
- Do not fail a test purely because Dependabot bumped the pinned SHA.

```python
import re

SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def test_uses_pinned_full_sha(caller_step):
    ref = caller_step["uses"].split("@")[-1]
    assert SHA_RE.match(ref), f"expected a 40-hex commit SHA, got {ref!r}"
```

If a workflow's behaviour genuinely depends on a feature only present from a
particular commit onwards, express that as a comment or a changelog note, not
as a test assertion on the SHA string.

## Which runner each lane bills for

Seven jobs are fixed to `ubicloud-standard-2`, a per-minute runner. The three
CI jobs also select it for same-repository work, but fall back to GitHub-hosted
runners for fork and Dependabot pull requests.

Table: every lane that bills for a paid runner, the runner it resolves to, and
the ceiling it declares.

| Lane                            | Runner                | Ceiling |
| ------------------------------- | --------------------- | ------- |
| `ci.yml` `build`                | fork fallback         | 10 min  |
| `ci.yml` `lint`                 | fork fallback         | 20 min  |
| `ci.yml` `test`                 | fork fallback         | 10 min  |
| `release.yml` `check-version`   | `ubicloud-standard-2` | 10 min  |
| `release.yml` `pure-wheel`      | `ubicloud-standard-2` | 15 min  |
| `release.yml` `attest`          | `ubicloud-standard-2` | 15 min  |
| `release.yml` `publish-pypi`    | `ubicloud-standard-2` | 20 min  |
| `release.yml` `draft-release`   | `ubicloud-standard-2` | 10 min  |
| `release.yml` `publish-release` | `ubicloud-standard-2` | 20 min  |

The `mutation-testing` and `dependabot-automerge` jobs call reusable workflows
and declare no runner at all: the called workflow places its own jobs.

### The fork fallback

A pull request from a fork cannot obtain an Ubicloud runner, so a lane serving
pull requests names both. A pull request Dependabot opened takes the hosted arm
too: hosted minutes cost nothing on a public repository, and Dependabot opens
many pull requests, which therefore run on the hosted pool, whose fresh
filesystem cannot read Ubicloud's cache store. The guard tests the pull
request's author, not `github.actor`, because the actor is whoever triggered
the run, so a person pushing to a Dependabot branch would flip the runner:

```yaml
runs-on: >-
  ${{ (github.event.pull_request.head.repo.fork
  || github.event.pull_request.user.login == 'dependabot[bot]')
  && 'ubuntu-latest' || 'ubicloud-standard-2' }}
```

**Keep the continuation at the same indent as the first line.** A folded scalar
whose continuation is indented more deeply keeps its line break, and the
resulting value carries a newline inside an expression that GitHub evaluates
anyway. A green run is not evidence the defect is absent, so a contract reads
the parsed value and refuses a line break in it.

A push-only or dispatch-only lane names the paid label literally. Neither event
can carry a fork's pull request, so a fork guard there would be a condition
that is always false.

### Ceilings

An Ubicloud runner is a self-hosted just-in-time runner, so GitHub's six-hour
limit for hosted jobs does not apply; the limit is five days. Every paid lane
therefore declares `timeout-minutes`, and a contract requires it to fall
between 1 and 60. The upper bound matters as much as the requirement: a lane
declaring `timeout-minutes: 7200` has satisfied "declares a ceiling" without
bounding anything.

The values come from measured work rather than from the label. The slowest
`lint` run observed is 308 s, on a merge push with a cold Merman cache; a warm
cache finishes in about 55 s. The slowest `test` leg is 27 s, and
`coverage-upload` has run between 32 s and 42 s.

### The actionlint registry

actionlint knows GitHub's own labels and rejects anything else as a typo, so
every paid label is registered in `.github/actionlint.yaml`. The contract
asserts **equality in both directions**. A subset assertion catches an
unregistered label but not a stale registration left behind when a lane moved
back, and a stale registration is what stops the check being about anything.

"In use" is derived by subtracting a named frozen set of the labels GitHub
hosts, not by matching a vendor prefix. A prefix reading works today and
silently exempts a second paid provider's labels the moment one appears, which
inverts the question the registry exists to ask. The frozen set also keeps the
fork fallback's hosted arm out of the registry question, since that arm is not
registrable.

### Where coverage goes, and where CodeScene does not

A pull request does not reach CodeScene. `ci.yml` generates coverage on the
3.13 leg and compares it against the ratchet baseline; `coverage-main.yml` is
the only lane that uploads, on a push to main.

That division is the point rather than a convenience. The CodeScene CLI is a
third party, and a floating version of it broke its cobertura parser on
2026-09-16 and reddened every branch in this estate whose pull requests ran the
check step, on code that had not changed. The token is also unavailable to a
fork, so the check was a gate that some pull requests silently skipped.
Confining the CLI to one push lane means such a break stops a publication
rather than a review.

Both lanes call `generate-coverage` at the same pin with `language: python`,
the same format and `with-ratchet: 'true'`, so the baseline the publisher
writes and the number the ratchet compares are the same measurement. The
pull-request lane adds `publish-artefact: 'false'`, which is the only part of
this boundary visible in the workflow file at all: the action archives its
report under a step of its own that no scanner over these steps can see. The
publisher states `mode: upload` rather than inheriting it, because the default
is what separates that lane from the `check` this repository no longer runs.
Neither lane fetches full Git history. The ratchet compares the measured
percentage with a stored baseline and reads no commits. The full clone the
`test` job once requested dates from the CodeScene check step, which has left
this lane, and `test_the_pull_request_coverage_lane_fetches_no_history` keeps
it from returning.

The suite runs once per interpreter per event. On a pull request, `ci.yml` runs
plain pytest on 3.12 and 3.14 and generates coverage on 3.13. On a push to main,
`coverage-main.yml` runs the whole suite under coverage on 3.13, so the `test`
matrix excludes its 3.13 leg on push rather than running the same tests on the
same commit a second time. The exclusion is an expression on the event, because
a job-level `if:` cannot read the matrix and a skipped step still starts and
bills a runner. `tests/workflow_contracts/test_suite_runs_once.py` counts, for
each event, which interpreter the suite runs on and how often: every
interpreter exactly once. It fails on a duplicate as well as on an interpreter
that stops being tested.

Both coverage lanes pass `pytest-workers: ''` to the shared action and run the
suite serially. The action exposes the xdist worker count, but not the
`--dist=loadgroup` strategy required for `pytest.mark.xdist_group` to keep a
group on one worker. Serial coverage runs keep tests that provision shared
toolchains from racing. The direct pytest commands use `--dist=loadgroup`, so
those lanes retain bounded parallelism while keeping each group together.

No checksum input is passed. The pinned action carries a CLI manifest naming
`cs-coverage` 1.0.101, so the installation is deterministic without one;
`installer-checksum` is deprecated and rejected when non-empty at that pin, and
`archive-checksum` digests the manifest archive rather than the installer
script, so the old `CODESCENE_CLI_SHA256` value would fail every run.

The upload runs only when `github.ref` is `refs/heads/main` as well as when the
token is present. `workflow_dispatch` can select any branch or tag, and the
push trigger's `branches: [main]` says nothing about a dispatch, so without the
guard a dispatch from a feature branch would publish that branch's coverage as
the trunk's. The contract reads the guard as a conjunction and refuses `||`,
because a substring check passes a guard with
`|| github.event_name == 'workflow_dispatch'` appended, and it evaluates the
guard for a push to main, dispatches from main, a branch and a tag, and a
missing token. The workflow also runs in a concurrency group keyed on the ref
that never cancels a running generation: a cancelled trunk run abandons its
upload and its baseline write, and two overlapping runs let the older commit's
baseline land last. It is not a durable queue. GitHub keeps one pending run per
group, so a newer push replaces an older pending one, which skips an
intermediate commit that no pull request should be measured against anyway.

The token is bound in no `env`. The uploader is a composite action that binds
the token itself from its `access-token` input and hands a step's `env` to its
nested `upload-artifact` and cache steps. A check step with the id
`codescene-token` runs one command,
`echo "available=${{ secrets.CS_ACCESS_TOKEN != '' }}" >> "$GITHUB_OUTPUT"`,
whose expression GitHub evaluates before the shell starts, so the secret
reaches no process. The upload runs only when that output is `'true'` and the
ref is main, and passes `${{ secrets.CS_ACCESS_TOKEN }}` straight to
`access-token`. The shared contract library asserts the exact command with no
`if:` or `env`, the output conjunct, the direct input, and no `env` anywhere in
the publisher carrying the token under any name. A guard on
`env.CS_ACCESS_TOKEN != ''` would not do: with the binding deleted it is simply
false, and the upload skips forever without failing anything.

The publisher job declares `environment: codescene`. That environment admits
deployments from `main` alone and is where the CodeScene token lives, so only
the trunk publisher can read it. The library holds the placement: every
uploading job declares the environment, as a string or as `{name: codescene}`;
no other job declares it; and no workflow a pull request can start declares it
in any job.

One known exception: a Dependabot pull request merged by the automerge workflow
uses `GITHUB_TOKEN`, whose merges fire no push event, so that commit publishes
no coverage until the next push or a dispatch on main.

`make test-workflow-contracts` asserts all of this by running
`cv005-contracts check`, the shared contract library in `leynos/shared-actions`
(`packages/cv005-contracts`), from a full commit named by `CV005_CONTRACTS_REF`
in the Makefile; CI runs it in a "Check the CV-005 contracts" step of the lint
job. A fix to the rules is therefore a pin bump. The target needs `uv`, which
fetches the Python 3.13 the library runs under. The repository's parameters are
in `.github/cv005.toml`: its `repository` name and one `[[pairing]]` for the
pull-request coverage step, which runs on the 3.13 leg of the test matrix alone
(the version the publisher measures under), so its condition is the
pull-request guard plus `matrix.python-version == '3.13'`. The library's own
suite proves each rule refuses the shape it exists to refuse, so this
repository keeps no copy of the readers or the refusal cases.

The library derives the boundary's subject from each workflow's own triggers
rather than from a list of file names. The subject is a closure, not a trigger
list: it starts from every workflow a `pull_request` or `pull_request_target`
event starts, reading the trigger block in any form GitHub accepts, and follows
each job-level call into this repository's workflow directory, recognized by
where the reference resolves rather than by a list of prefixes, GitHub's
recommended `$/` self-repository spelling included. A `workflow_call`-only
workflow a pull-request job calls runs on that pull request, and with
`secrets: inherit` it holds every secret the caller does, so the closure is
scanned and `secrets: inherit` is refused anywhere in it. Workflows are read
strictly, so a credential cannot hide in the discarded half of a repeated key.
Two readings there are worth knowing before changing it. The publisher is
"pushes to main and serves no pull request", because `ci.yml` declares both and
the looser reading would require it to upload and forbid it from uploading at
once. And CodeScene markers are matched against the raw text, because a mention
can sit in a `run:` script, an `env:` value or an action input.

What stays under `tests/workflow_contracts/` is the runner-placement contract
and the suite-runs-once contract, which read the workflows through
`lane_reading.py`, `triggers.py` and `runner_lanes.py`.

Release workflow tests share `release_payloads.py` for artefact names and
recorded PyPI and GitHub response bodies. Parser tests retain fixed payloads as
independent examples of the wire format. Secure-download and action-pin
assertions remain local to their contract test modules.
`scripts/release_assets.py` owns distribution entry validation and final GitHub
digest and bundle checks for the release CLI.

The secure-download contracts use
`tests/workflow_contracts/https_index_server.py`. `LocalHttpsServer` serves TLS
on the loopback interface with a one-day self-signed certificate for
`127.0.0.1`, records each request path and returns a scripted status and body,
so real curl can prove that a literal index URL produces one unexpanded
request. The `https_index_server` fixture starts the server, and
`curl_environment` isolates curl from user configuration and trusts the test
certificate. Both tests skip when `curl` or `openssl` is unavailable.

### Errors the readers raise

`tests/workflow_contracts/errors.py` holds the hierarchy, and it holds it in
one place deliberately. Both readers grew a `WorkflowReadError` of their own
while they were on separate branches, and two classes of that name in one
package defeat the base entirely: `except WorkflowReadError` catches whichever
one the caller imported and silently misses the other.

`WorkflowContractError` is the stable catch point; `WorkflowReadError` derives
from it and carries the workflow and the reason as attributes as well as in its
message, so a caller can act on which file failed without parsing prose written
for a person. They are exceptions rather than `assert` statements because an
`assert` disappears under `python -O`, and a refusal that becomes a silent
empty answer is precisely what these contracts cannot survive.

### The reader, and why it is a separate module

`tests/workflow_contracts/runner_lanes.py` turns the workflow files into
something the contracts can assert about. It is separate from the contracts for
two reasons. A reader can be wrong while no workflow is wrong, and a reader
exercised only over this repository's seven correct documents passes whether or
not it discriminates anything; separating it lets tests drive it over documents
built in the test, including shapes this repository should never contain. And
the raw text matters as much as the parsed value, because a folded scalar's
line break survives the parse.

Table: the reader's queries and what each one answers.

| Query                           | Answers                                         |
| ------------------------------- | ----------------------------------------------- |
| `workflow_texts(directory)`     | file name to raw text, for a directory          |
| `parse_workflow` / `jobs_of`    | one document, and its jobs                      |
| `all_lanes(texts)`              | every job as `(workflow, job, mapping)`         |
| `labels_of` / `billable_labels` | the labels a job resolves to, and which bill    |
| `timeout_minutes_of(job)`       | the declared ceiling, or `None`                 |
| `continue_on_error_sites(job)`  | every place the key appears, whatever its value |
| `serves_pull_requests(w, t)`    | whether a workflow declares `pull_request`      |
| `paid_lanes_by_trigger(...)`    | the agreed lanes either side of that question   |
| `read_actionlint_registry(p)`   | the labels registered for actionlint            |

The reader is five modules, each answering one question, with one error
boundary between them and the contracts:

- `workflow_documents.py` reads files and YAML: the corpus, one document, its
  jobs, and `text_of`, which refuses a workflow name the corpus does not hold
  instead of raising a bare `KeyError`. It knows nothing about runners.
- `strict_yaml.py` holds `StrictLoader`, the `SafeLoader` every workflow is
  parsed with. It refuses a mapping that repeats a key, because PyYAML keeps
  the last value in silence and a lane could then carry a paid label in the
  discarded half, and it refuses a key that constructs as a list or a mapping,
  which would otherwise escape as a raw `TypeError`. Both arrive as
  `yaml.constructor.ConstructorError`, which `parse_workflow` reports as
  `WorkflowReadError` naming the file.
- `runs_on.py` resolves a job's `runs-on` in all three forms GitHub accepts to
  the labels it can bill for, and refuses any other shape.
- `runner_lanes.py` is the lane vocabulary built on those: which lanes are
  paid, their ceilings, and the actionlint registry.
- `errors.py` holds `WorkflowContractError` and `WorkflowReadError`, once, so
  every reader raises the same class and `except WorkflowReadError` catches all
  of them.

Every query that reads the filesystem takes its source as a parameter and
defaults to this repository. Injection is at the boundary rather than one level
down, so a test can ask any of these questions about a corpus it built, and the
answers on a different corpus are observable rather than assumed.

Reading is the fallible step, so it reports its own failure as
`WorkflowReadError` rather than letting an `OSError` or a `yaml.YAMLError`
surface from something that reads like a query. It is a real exception and not
an `assert`, because an `assert` disappears under `python -O` and would turn a
refusal into a silent empty answer. The refusals are: a workflow directory that
is absent or is not a directory; a file that cannot be read or decoded; text
that is not valid YAML; a document or a job that is not a mapping; a runner
declaration in a shape the reader does not support; and a registry whose
`self-hosted-runner.labels` is not a list of strings.

Two of those deserve naming, because each was a silent wrong answer before it
was a refusal. A missing directory made `Path.glob` yield nothing, so the
reader returned an empty mapping and every contract over "every lane" passed
over no lanes. And a `labels:` written as a bare scalar became a set of its
characters, so the registry contract compared nineteen letters against runner
labels.

Supported `runs-on` shapes: a literal label, a list of labels, a mapping with a
`group` or `labels` key, and an expression. A matrix job defers to its legs, so
each leg's image is a declaration and the job's own `runs-on` is only the
deferral; a reusable-workflow caller declares nothing, because the called
workflow places its own jobs.

### Running the lanes locally with act

`act` knows GitHub's own labels and **skips** a job whose label it cannot map,
printing `Skipping unsupported platform` and exiting zero. Nothing fails, and
every later assertion is then about a job that never ran. The mapping lives in
`tests/workflows/act_platforms.py`, deliberately apart from the act tests:
those require `act` and Docker and are excluded from CI, so a guard beside them
could not run where it is needed.

`ubicloud-standard-2` maps to the same image as `ubuntu-latest`, because it is
an ordinary x86-64 Ubuntu runner. The mapping is about what `act` can run
locally, not about what a lane bills for.

`tests/workflow_contracts/test_act_platform_mapping.py` runs in CI and derives
the required labels from `ci.yml`, the workflow the act harness is pointed at,
rather than naming them. The contract covers that workflow's Linux-only build,
lint, and test lanes. An unmapped label reads as a mapping to add. `run_act`
also refuses the skip message outright, so a skipped job fails its test rather
than passing it vacuously. It lives in `tests/workflows/act_runner.py`, apart
from the integration tests so it can be exercised independently, and takes an
optional `act_executable`, so `tests/workflow_contracts/test_act_runner.py`
proves the refusal in CI with a stand-in `act` that prints the skip message and
exits zero, alongside a job that ran and failed, which it must return untouched.

### What the contracts assert

The placement contracts live in `test_runner_placement.py`, the Hypothesis
properties of the lane reader in `test_runner_lanes_properties.py`, and the
reader's refusals and predicates in `test_runner_lanes_errors.py` and
`test_reader_refusals.py`. `test_act_platform_mapping.py` holds the act label
mapping and `test_act_runner.py` the refusal of a skipped job. The counts are
deliberately not stated here, because a count in prose is stale the next time a
case is added. Each rule is proved by a mutation that it must reject and, where
the rule could be drawn too tightly, by a correct variant it must accept.

Which lanes must carry the fork fallback is **derived from each workflow's own
triggers**, not listed. A second list is the gap: a paid lane added to a
pull-request workflow would satisfy every other rule while carrying a literal
label no fork can obtain. The complement is asserted too, so a push-only lane
must name its label literally and a workflow that gains a `pull_request`
trigger moves its lanes into the fallback rule rather than out of every rule.
Moving a lane to a GitHub-hosted label fails the placement contract and
deliberately **not** the registry one; that division is the reason the two are
separate.

A lane can also be placed and switched off, so a separate contract refuses a
job-level `if:` and `continue-on-error` at job or step scope on any paid lane.
A guarded lane can be skipped without failing anything, which makes its
placement a decoration.

`continue-on-error` is refused **by presence**, whatever its value. GitHub
accepts an expression there and PyYAML hands one back as a string, so
`continue-on-error: ${{ true }}` is not `True` and a comparison against `True`
accepts the one spelling hardest to notice in review. `false` is refused too: a
key that becomes true in a one-character change is not a lane that must pass,
and reviewing the flip is cheaper than discovering it.

The ceiling is read with an exact type comparison rather than an `isinstance`
check. `bool` subclasses `int`, so `timeout-minutes: true` would satisfy
`isinstance(value, int)` and then satisfy the range check as the value one,
leaving a lane with no reviewed ceiling past a contract about ceilings. GitHub
does not accept a Boolean there at all.

## Publishing a release

The release workflow publishes one source distribution and one pure-Python
wheel to PyPI, then reconciles the tag's GitHub Release with the files PyPI
holds. Version `0.2.0` was the first PyPI release, published on
5 December 2026. The old `v0.1.0` GitHub Release remains without assets because
its workflow download path did not match the uploaded artefact name. Its wheel
will not be back-filled manually.

### Publishing settings

Both destinations are configured, and each release relies on them:

- In GitHub repository settings, the `pypi` environment has a custom
  deployment branch policy allowing only tags matching `v*.*.*`.
- On PyPI, the `falcon-correlate` project has a GitHub Trusted Publisher for
  owner `leynos`, repository `falcon-correlate`, workflow `release.yml`, and
  environment `pypi`. It began as a pending publisher, which created the
  project on the first successful publish. Renaming the workflow file or the
  environment requires the matching change to this publisher first.
- Do not store a PyPI API token. The `publish-pypi` job receives an OIDC
  identity through the `pypi` environment and holds only `contents: read` and
  `id-token: write`.

### Prepare and publish

Set the version in `pyproject.toml`, update `CHANGELOG.md` with the release
date, and review the complete release entry. Push a `v`-prefixed tag whose
version matches the project version exactly, for example `v0.2.1`.

PyPI validates the metadata only at upload, after the build and attestation
have run and while the draft release is being prepared, and `uv_build` does not
check classifiers. A classifier outside the official Trove list therefore fails
the `publish-pypi` job with `400 Bad Request`, as the first `v0.2.0` run did
with `Framework :: Falcon`. `scripts/check_package_metadata.py` catches this
earlier. It mirrors the design of leynos/agent-template-python#140 and checks
classifiers against the `trove-classifiers` vocabulary that `uv.lock` pins, so
it needs no network access or credentials. Its command-line interface uses
`cyclopts`. Both are bounded `dev`-group dependencies in `pyproject.toml`
(`trove-classifiers>=2025.1,<2027` and `cyclopts>=4.25,<5`), locked in
`uv.lock`, and never runtime dependencies of the package. It reports unknown
classifiers, deprecated classifiers (naming the replacement), and duplicates.
It has two commands:

- `source` checks `[project].classifiers` in `pyproject.toml`. An empty or
  omitted list passes, and classifiers listed in `[project].dynamic` are
  skipped with a notice because only the built artefacts can be checked.
- `dist PATH...` reads the `*.dist-info/METADATA` of each wheel and the
  `PKG-INFO` of each sdist in memory, searching directories recursively. It
  fails if nothing is found or an archive lacks its metadata file.

Two make targets wrap them: `make check-metadata` runs `source` and is a
prerequisite of `make lint`, and `make check-dist-metadata` runs `dist` over
`DIST_DIR` (default `dist`, as `make build-release` fills). The composite action
`.github/actions/pure-python-wheel` runs
`uv run --only-group dev python scripts/check_package_metadata.py dist dist`
between building and uploading the distributions. CI's `build` job uses that
action on every pull request, and the release workflow's `pure-wheel` job uses
it before `attest`, `draft-release`, and `publish-pypi`, so an invalid
classifier fails the pull request and the release before any publish step.
`tests/workflow_contracts/test_package_metadata.py` tests the script with named
examples, `tests/workflow_contracts/test_package_metadata_properties.py` states
its invariants as Hypothesis properties, and
`tests/test_makefile_metadata_contract.py` and
`tests/workflow_contracts/test_ci_wheel_build.py` pin the targets and the step
order.

The workflow checks the tag and builds in parallel. The version check reports
whether the version is a pre-release. The build uses `uv build --out-dir dist`
to produce the sdist first and then a wheel from that sdist. CI applies the
same build on pull requests, checks that exactly one sdist and one wheel exist,
and imports the installed wheel without the optional Celery or HTTPX extras.

The `attest` job collects every wheel and exactly one sdist, creates a Sigstore
build-provenance attestation, and passes the distributions and tag-named bundle
onward as `release-dist`. `draft-release` waits for the version check and
attestation, then prepares or reuses the draft while `publish-pypi` runs.
`publish-pypi` uploads only distribution names missing from PyPI's Simple index.
`publish-release` waits for attestation, PyPI publication, and draft
preparation. It fills missing GitHub assets with the bytes PyPI lists, compares
the destination digests, and publishes the release only after they agree. The
version check marks pre-releases on GitHub.

The release helper commands receive their workflow settings through these
environment variables:

- `release_version.py`: `RELEASE_TAG`, `GITHUB_OUTPUT`.
- `release_assets_cli.py collect`: `SOURCE_DIR`, `DIST_DIR`.
- `release_assets_cli.py stage-pypi`: `DIST_DIR`, `SIMPLE_INDEX_URL`,
  `STAGING_DIR`, `GITHUB_OUTPUT`.
- `release_assets_cli.py ensure-draft`: `DIST_DIR`, `RELEASE_TAG`.
- `release_assets_cli.py publish-release`: `DIST_DIR`, `RELEASE_TAG`,
  `SIMPLE_INDEX_URL`, `BUNDLE_DIR`, `STAGING_DIR`, `PRERELEASE`.

### Bounded distribution downloads

The release helper downloads each missing GitHub asset from the URL that
`SIMPLE_INDEX_URL` advertises for that file. Each `files[].url` is treated as
one literal HTTPS location: curl runs with `--globoff`, so bracket ranges such
as `[1-3]` and brace lists such as `{a,b}` in index metadata do not expand into
additional transfers.

Three limits bound the download:

- `--max-time 300` bounds each transfer attempt.
- `--retry-max-time 300` bounds the window in which curl may schedule retries.
- A 330-second Python deadline bounds the whole download subprocess, including
  every transfer and retry, and sits above both curl limits.

`scripts/release_commands.py` owns the process boundary.
`run_command(arguments, *, timeout=None)` runs a fixed argument vector without
a shell, captures both streams and accepts a keyword-only timeout.
`require_success(result, command)` raises `ReleaseAssetError` from the captured
diagnostic when a command exits non-zero.
`download_pypi_file(file, destination)` applies
`PYPI_DOWNLOAD_DEADLINE_SECONDS`, translates `subprocess.TimeoutExpired` into a
`ReleaseAssetError` naming the deadline and URL, and verifies the advertised
SHA-256 digest. `scripts/release_assets_cli.py` imports these helpers and
defines no subprocess wrapper of its own. The split keeps that orchestrator
under the 400-line module ceiling and leaves one place responsible for bounded
external commands.

If the deadline expires, curl exits unsuccessfully, or a downloaded file's
digest differs from the Simple index, `publish-release` fails with a
`release-assets` workflow annotation. The release is neither uploaded nor
published. A terminated download can leave a partial file in the staging
directory until the next staging pass clears it; re-running the workflow is
safe.

### Re-run and recovery behaviour

Re-running a tag is safe. Published PyPI filenames are not uploaded again; if
none remain, the upload step is skipped and the job succeeds. The GitHub
Release is reused, and only missing assets are added. The release helper takes
PyPI's bytes for missing GitHub assets, so a rebuilt wheel cannot replace a
published file under the same name.

A missing PyPI project (HTTP 404) is treated as an empty index on the first
release. Index and draft lookup retries report their status, attempt, and delay
in the workflow log. Other non-success HTTP responses, an empty or malformed
distribution set, or a digest disagreement fail the run. A digest disagreement
leaves the GitHub Release as a draft. This also protects an interrupted release
where PyPI publication succeeded but GitHub asset upload did not: if a later
build differs from PyPI and the draft has no tag-named bundle, the workflow
fails before uploading assets or publishing the draft. Never attach that
rebuild's bundle to PyPI's earlier bytes.

For recovery, locate the original successful attestation run and download its
`release-dist` artefact while it is retained. Confirm that its distributions
match the filenames and SHA-256 digests currently advertised by PyPI, and that
its tag-named Sigstore bundle attests those same distributions. If they match,
use those original distributions and bundle to restore the missing assets to
the draft, then rerun the release workflow so it checks the GitHub and PyPI
digests before publishing. The workflow does not accept an artefact from an
earlier run as input, so this restoration is a manual recovery step. If the
original artefact is unavailable or its provenance cannot be verified, leave
the release as a draft and investigate the attestation history. Do not upload
the rebuilt bundle or delete or overwrite published PyPI files.

## Roadmap notes

The linting architecture described in
[ADR-001: three-tier linting with Ruff, Interrogate, and PyPy-backed Pylint](adrs/adr-0001-three-tier-linting.md)
is complete. The current six-check pipeline above records the subsequent
additions; keep future changes aligned with it unless a new ADR supersedes it.

The tested quickstart example convention is described in
[ADR-002: tested documentation examples](adrs/adr-0002-tested-documentation-examples.md).

## Running lint checks

Run the full lint gate with:

```bash
make lint
```

`make lint` executes these commands in order:

```bash
$(RUFF) check
$(MAKE) --no-print-directory interrogate
$(MAKE) --no-print-directory classic-pylint
$(MAKE) --no-print-directory df12-pylint
$(AMBRLEAKS) tests
$(SKYLOS) check --repository .
```

Its prerequisites `yamllint`, `actionlint`, and `check-metadata` run first.

Continuous Integration runs the same `make lint` target, then the shared-actions
`df12-skylos` action. `$(SKYLOS)` runs the installed `df12-skylos` command
from df12-python-lints, whose `skylos` extra carries the one Skylos pin; the
production roots live in `[tool.df12_skylos]` and the exclusions in
`[tool.skylos]`. The `interrogate` target runs the Interrogate in the project
environment through `uv run`.

The target should be run before committing changes that affect Python code,
tests, or lint configuration. When diagnosing failures, fix Ruff findings
first, then rerun `make lint` so later checks see the post-Ruff state.

Skylos parses source with the Python runtime's own abstract syntax tree (AST),
so the CLI is pinned to Python 3.14 to avoid phantom findings on newer Python
syntax. The production scan excludes unit-test modules and uses strict gate
mode. Investigate every finding: remove genuine dead code, and record only
verified false positives. Prefer typed `[[tool.skylos.dead_code.entrypoints]]`
rules for implicit runtime callers. Use the `skylos-allow` helper only when an
entry-point rule cannot model the boundary.

For a verified named exception, run
`make skylos-allow SYMBOL=symbol REASON="Verified runtime caller"`. Both values
must contain non-whitespace text; missing or whitespace-only inputs produce a
clear error and exit status 2. `SYMBOL` is intentional: WSL sets `NAME` to the
host name. `df12-skylos allow` serializes updates under the ignored
repository-local `.pyproject.toml.df12.lock` file.

The Makefile contracts are parsed from `makeutil parse Makefile` JSON, for
example in `tests/test_makefile_ci_contract.py`. `make test` checks that the
pinned Makeutil executable is available before running the full suite. The test
and coverage jobs independently install the same parser because each runs all
pytest tests; `tests/test_makeutil_ci_contract.py` holds that arrangement.

For local full-suite runs, install the released parser. Release 0.1.2 publishes
raw Linux binaries only, `makeutil-x86_64-unknown-linux-musl` and
`makeutil-aarch64-unknown-linux-musl`, each with a `.sha256` file, and no macOS
or Windows builds. On Linux, download the binary for your architecture from
<https://github.com/leynos/makeutil/releases/tag/v0.1.2>, check it against its
`.sha256` file, save it as `makeutil` on `PATH` and make it executable. On
macOS or Windows, run the full suite in a Linux environment such as WSL or a
container. CI installs the same version with the shared `install-makeutil`
action and never compiles it.

Use the standard log pattern when capturing lint output for review:

```bash
make lint 2>&1 | tee /tmp/lint-falcon-correlate-$(git branch --show-current).out
```

## Test and typecheck workflow

Workflow testing has three tiers. Deterministic parser contracts in
`tests/workflow_contracts/` run in normal pytest sessions without Docker or
`act`. Run the external CodeScene contracts with
`make test-workflow-contracts`. The expensive `act` integration tests require
Docker and `act`; opt in with `make test-integration`.

`make test` requires the pinned `makeutil` parser on `PATH`. It first runs
`src/falcon_correlate/unittests/test_optional_celery_dependency.py` serially
because its checks spawn nested pytest processes, then runs the remaining suite
with xdist using `PYTEST_WORKERS` (six workers by default). The serial module
is excluded from the xdist run. CI applies the same split; use
`make test-optional-celery` to run the serial checks by themselves.

`make typecheck` runs `ty` through the project `uv` environment. This ensures
the type checker can resolve project dependencies such as `pathspec`.

### Optional-Celery subprocess contract

The optional-Celery checks in
`src/falcon_correlate/unittests/test_optional_celery_dependency.py` launch
Python children through the helpers in
`src/falcon_correlate/unittests/optional_celery_dependency_helpers.py`. Callers
pass the child's environment explicitly. Blocked-Celery callers add the import
blocker to that mapping, and the runner removes inherited `PYTEST_` controls.

`_run_python(..., phase=...)` uses a 120-second child timeout. On timeout it
raises an `AssertionError` containing the phase, command, timeout and captured
partial stdout and stderr. Callers label import checks `import probe`, test
execution `blocked execution`, and pytest collection `collection`. Collection
also fails when pytest exits non-zero or collects no items; its assertion
includes the exit code, stdout and stderr. The enclosing serial test retains a
270-second timeout.

The blocked-Celery harness validates that discovered Celery test modules skip
when the Celery import is blocked. Modules listed in
`_CELERY_INDEPENDENT_TEST_MODULES` are excluded from that discovery: they
deliberately remain runnable without Celery and are not part of the
skip-validation run. Add a module there only when it imports no
Celery-dependent code. `test_celery_worker_cleanup.py` is listed because it
calls the cleanup helper directly without importing Celery.

The rationale and evidence are in the
[issue #34 investigation record][issue-34-investigation].

[issue-34-investigation]: debugging/issue-34-inconclusive-testing-compile-time-ui-pr-33.md

## Spelling policy

Run the spelling gate with:

```bash
make spelling
```

`TYPOS_CONFIG_BUILDER_VERSION` in the `Makefile` pins the
`typos-config-builder` release the gate runs (currently `v0.1.3`). Raise it
together with the regenerated `typos.toml`, never on its own.

The gate runs the shared `typos-config-builder` CLI, which regenerates
`typos.toml` on every run from the live shared dictionary and the
repository-specific `typos.local.toml` overlay, then enforces en-GB-oxendict
spelling across the tracked Markdown. Because the dictionary is live,
`typos.toml` must never be drift checked in continuous integration.

Never edit generated entries by hand. Add only narrow repository terminology to
`typos.local.toml`, as exact or full-line patterns rather than bare accepted
words for machine interfaces or formal names.

Run `make markdownlint` for the combined Markdown and spelling gate, and
`make nixie` to validate Mermaid diagrams with Nixie 1.1.0 and Merman 0.7.0.

## Makefile variables

The lint target is configured by these Makefile variables. The CI workflow sets
matching version pins and runs the same `make lint` entry point.

| Variable                       | Default                                                                              | Purpose                                                      |
| ------------------------------ | ------------------------------------------------------------------------------------ | ------------------------------------------------------------ |
| `UV`                           | First `uv` on `PATH`, falling back to `$(HOME)/.local/bin/uv`                        | Selects the `uv` launcher used by Python tool commands.      |
| `UV_ENV`                       | `UV_CACHE_DIR=.uv-cache UV_TOOL_DIR=.uv-tools`                                       | Keeps project-local `uv` cache and tool directories.         |
| `GIT_SOURCE_ENV`               | `GIT_CONFIG_COUNT=0 GIT_EXEC_PATH= PATH='/usr/bin:/bin:$(PATH)'`                     | Isolates Git-sourced tools from session Git settings.        |
| `RUFF_VERSION`                 | `0.16.4`                                                                             | Pins the Ruff formatter and lint command.                    |
| `RUFF`                         | `$(UV_ENV) $(UV) run --with ruff==$(RUFF_VERSION) ruff`                              | Provides the pinned Ruff command.                            |
| `TY_VERSION`                   | `0.0.74`                                                                             | Pins the Ty type-checking command.                           |
| `TY`                           | `$(UV_ENV) $(UV) run --with ty==$(TY_VERSION) ty`                                    | Provides the pinned Ty command.                              |
| `PYTEST_WORKERS`               | `6`                                                                                  | Bounds the parallel pytest worker count.                     |
| `PYLINT_PYPY_VERSION`          | `8.0.0`                                                                              | Selects the official PyPy release for classic Pylint.        |
| `PYLINT_PYTHON_VERSION`        | `3.12`                                                                               | Sets the classic source/runtime Python baseline.             |
| `PYLINT_PYPY_SHA256`           | `a1b4851459c2b3dffccab71cb08989534fab0839deddd34f0e6bf18add256fd7`                   | Verifies the downloaded PyPy archive.                        |
| `PYLINT_TOOLCHAIN_DIR`         | `.lint-tools`                                                                        | Keeps the PyPy binary outside the project `.venv`.           |
| `PYLINT_PYTHON`                | `$(PYLINT_PYPY_ROOT)/bin/pypy3.12`                                                   | Selects the executable checked before linting.               |
| `PYLINT_VERSION`               | `4.1.1`                                                                              | Pins vanilla Pylint for the classic pass.                    |
| `ASTROID_VERSION`              | `4.3.3`                                                                              | Pins the compatible Astroid release.                         |
| `PYLINT_TARGETS`               | `src tests examples scripts`                                                         | Defines the source trees checked by both Pylint passes.      |
| `PYLINT_HOME`                  | `.pylint_cache/pypy-3.12-8.0.0-pylint-4.1.1-astroid-4.3.3`                           | Separates classic Pylint state.                              |
| `PYLINT`                       | Isolated `uv tool run`, one worker, focused built-in messages and fatal diagnostics. | Runs classic Pylint directly under PyPy.                     |
| `DF12_PYTHON_LINTS_REF`        | `v0.3.0`                                                                             | Pins the df12 plug-in and `ambrleaks` source.                |
| `DF12_PYTHON`                  | `3.14`                                                                               | Selects CPython for DF12 and snapshot passes.                |
| `DF12_PYLINT_VERSION`          | `$(PYLINT_VERSION)`                                                                  | Keeps the DF12 Pylint version aligned with the classic pin.  |
| `DF12_ASTROID_VERSION`         | `$(ASTROID_VERSION)`                                                                 | Keeps the DF12 Astroid version aligned with the classic pin. |
| `DF12_PYLINT_HOME`             | `.pylint_cache/cpython-3.14-df12-v0.3.0-pylint-4.1.1-astroid-4.3.3`                  | Separates CPython DF12 Pylint state.                         |
| `DF12_PYLINT_MESSAGES`         | Twelve messages supplied by `v0.3.0`                                                 | Keeps DF12 checks explicit and reviewable.                   |
| `DF12_PYLINT`                  | Isolated `uv tool run`, one worker, DF12 plug-in plus fatal diagnostics.             | Runs only the DF12 pass under CPython 3.14.                  |
| `AMBRLEAKS`                    | Isolated `uv tool run` under `$(DF12_PYTHON)`                                        | Scans Syrupy snapshots under CPython 3.14.                   |
| `INTERROGATE_TARGETS`          | `src tests examples scripts show_path_sim.py testdata`                               | Defines repo-root-relative Interrogate targets.              |
| `DF12_GATES_SHA`               | `56ad71721c3f1f2164ec84b69150582488f1a927`                                           | Pins the df12-python-lints commit providing the Skylos gate. |
| `SKYLOS`                       | `$(UV_ENV) $(UV) tool run --python 3.14 --from 'df12-python-lints[skylos] @ ...'`    | Runs `df12-skylos` under its Python 3.14 AST runtime.        |
| `DIST_DIR`                     | `dist`                                                                               | Selects the artefacts `make check-dist-metadata` checks.     |
| `MUTMUT_VERSION`               | `3.6.0`                                                                              | Pins the focused mutation sandbox command.                   |
| `MBAKE_VERSION`                | `1.4.6`                                                                              | Pins the Makefile parser used by the workflow contract gate. |
| `TYPOS_CONFIG_BUILDER_VERSION` | `v0.1.3`                                                                             | Pins the spelling policy generator.                          |

Override variables at the command line for targeted investigation. For example:

```bash
make lint PYLINT_TARGETS=src/falcon_correlate/middleware.py
```

The installer downloads the official `pypy3.12-v8.0.0-linux64.tar.gz` archive
only on Linux x86_64 and verifies its published digest before extraction. PyPy
labels its Python 3.12 build beta quality. Before analysis, Make checks the
selected executable's full runtime identity and the installed Pylint and
Astroid versions, including when a caller overrides Make variables. Classic and
df12 tools use isolated `uv tool run` environments and distinct `PYLINTHOME`
directories; neither replaces or changes the project's `.venv`.

Pylint's `py-version` remains `3.12` for both passes. It describes the source
baseline, not the interpreter running the tool: DF12 runs on CPython 3.14 but
does not move baseline code to Python 3.14. Classic Pylint and DF12 both check
`src tests examples scripts`. Any future tooling that requires newer Python
syntax must also receive the focused built-in Pylint checks in a separate
host-appropriate pass.

Do not change the runtime, Pylint, or Astroid pins casually; review them as a
tooling change. Update the `df12-python-lints` dependency and
`DF12_PYTHON_LINTS_REF` together so the plug-in and `ambrleaks` keep the same
rule implementation.

### Git-sourced tool environment

`CV005_CONTRACTS`, `TYPOS_CONFIG_BUILDER` and `DF12_PYLINT_TOOL` install their
tools from public Git sources, so each command starts with `GIT_SOURCE_ENV`.
That prefix sets `GIT_CONFIG_COUNT=0` and clears `GIT_EXEC_PATH`, so session
Git rewrites and transport helpers cannot redirect the fetch. It also puts
`/usr/bin:/bin` before the inherited `PATH`, so the system `git` runs.

The inherited `PATH` is single-quoted. On WSL it can contain an entry such as
`/mnt/c/Program Files (x86)/...`, and unquoted parentheses would end the shell
command line with a syntax error before the tool starts. Keep the quotes, and
start every new Git-sourced tool command with `$(GIT_SOURCE_ENV)`.

`tests/test_git_source_env_contract.py` owns this contract. It runs the
assignment through `make` and the shell under a `PATH` that contains
parentheses, and asks Make to expand each Git-sourced command to check its
prefix. Run it on its own with:

```bash
uv run pytest tests/test_git_source_env_contract.py
```

## Episodic lint policy

The lint policy is imported from `leynos/episodic` and adapted to this package.
The policy is:

- prefer Ruff for fast, broad, deterministic lint coverage;
- enable Ruff preview rules where they improve correctness or maintainability;
- ban deprecated `typing` generic aliases in favour of modern built-ins,
  `collections.abc`, `contextlib`, `collections`, or `re` equivalents;
- enforce consistent import conventions, including `typing as typ`,
  `collections.abc as cabc`, `datetime as dt`, and `unittest.mock as mock`;
- keep docstrings in NumPy style;
- use a focused Pylint allow-list rather than enabling every Pylint message;
- run built-in Pylint checks directly under a pinned PyPy interpreter;
- run all `df12-python-lints` checks and `ambrleaks` under CPython 3.14; and
- add narrow suppressions only when framework callbacks, tests, or existing
  module boundaries make a rule unsuitable for the current change.

New suppressions should explain why the rule is not useful at that location.
Broad suppressions should be treated as design debt and either documented in an
ADR, linked to a follow-up issue, or replaced with a refactor when the scope
allows it.

## Docstring conventions

Python docstrings follow the NumPy convention. Ruff's pydocstyle (`D`) rules
check presence and style, Ruff's pydoclint (`DOC`) rules check that signature
sections agree with the implementation, and the `interrogate` target checks
docstring coverage. The rationale and division of responsibilities are recorded
in
[ADR-003: docstring completeness and doctest gates](adrs/adr-0003-docstring-completeness-and-doctest-gates.md).

Runtime functions and methods should use only the sections that apply:
`Parameters`, `Returns` or `Yields`, `Raises`, and `Examples`. Document
exceptions that are raised directly or deliberately propagated. Test docstrings
should state the behaviour under test and should omit examples that only repeat
the test body.

The following abbreviated template shows the expected order and style:

```python
def is_valid_identifier(value: str) -> bool:
    """Return whether a value is a supported identifier.

    Parameters
    ----------
    value : str
        Candidate identifier.

    Returns
    -------
    bool
        ``True`` when the value is supported; otherwise ``False``.

    Examples
    --------
    >>> is_valid_identifier("018f")
    True

    """
```

Exported module-level variables and constants use an inline attribute
docstring: a bare string literal immediately after the assignment. This form
keeps the documentation next to the value and allows Sphinx `autodata` to
collect it later. Do not duplicate the same value in a module-level
`Attributes` section.

```python
correlation_id_var = contextvars.ContextVar("correlation_id", default=None)
"""ContextVar[str | None]: Correlation ID for the current execution context."""
```

Executable `>>>` examples are reserved for deterministic, offline operations
that do not require optional dependencies. Network, Celery, HTTPX, and full
Falcon integration examples should use non-executable Python code blocks and
must be covered by ordinary tests. `make test` runs package doctests before the
parallel pytest suite, while `test_public_exports.py` verifies documentation
for exported callables and module-level values.

## `pyproject.toml` lint configuration

The lint configuration lives in `pyproject.toml`.

### Ruff

`[tool.ruff]` sets:

- `line-length = 88`;
- `preview = true`; and
- `target-version = "py312"`.

`[tool.ruff.lint]` selects the main Ruff rule families used by the project,
including Pyflakes (`F`), pycodestyle (`E`, `W`), import ordering (`I`),
pyupgrade (`UP`), comprehensions (`C4`), type-checking imports (`TC`), pathlib
usage (`PTH`), security (`S`), boolean traps (`FBT`), naming (`N`),
flake8-bugbear (`B`), Ruff-native rules (`RUF`), logging (`LOG`), pytest style (
`PT`), exceptions (`TRY`), docstrings (`D`), annotations (`ANN`), McCabe
complexity (`C90`), and selected Pylint-compatible rules (`PLR`, `PLE`, and
`PLW`).

The configuration extends the imported policy with explicit preview rules such
as `PLR6301`, `RUF053`, and `RUF066`. It ignores only the pydocstyle conflicts
`D203` and `D213`.

`[tool.ruff.lint.per-file-ignores]` carries targeted exceptions for tests and
workflow tests. These keep test assertions, framework callback shapes, and
workflow subprocess checks practical without weakening the production source
policy.

`[tool.ruff.lint.flake8-import-conventions]` bans selected `from` imports so
call sites make type and module provenance explicit. The alias table defines
the canonical aliases for common modules.

`[tool.ruff.lint.flake8-tidy-imports.banned-api]` rejects deprecated `typing`
aliases and points contributors to the preferred replacements.

`[tool.ruff.lint.pydocstyle]`, `[tool.ruff.lint.mccabe]`, and
`[tool.ruff.lint.pylint]` configure NumPy docstrings, a maximum McCabe
complexity of 8, and Ruff's Pylint-compatible argument, boolean expression, and
local-variable thresholds.

### Pylint

`[tool.pylint.main]` enables recursive directory checking and sets
`max-module-lines = 400`.

`[tool.pylint.design]` keeps Pylint's design thresholds aligned with the Ruff
policy where possible:

- `max-args = 4`;
- `max-locals = 20`;
- `max-statements = 70`; and
- `max-positional-arguments = 4`.

The Makefile commands disable Pylint messages by default and explicitly enable
the focused rule sets plus `syntax-error` and fatal analysis diagnostics. This
keeps the checks deliberate without allowing parse or checker failures to pass
unnoticed, including when the command uses `--disable=all`. Pylint's
`py-version` remains `3.12` for both passes because it describes the source
baseline; the CPython 3.14 DF12 host does not move application code to Python
3.14.

## YAML lint

`make lint` runs `make yamllint` and `make actionlint` as prerequisites.
`make yamllint` runs `yamllint --strict` over every tracked `.yml` and `.yaml`
file, reading `.yamllint.yml`, which extends the estate base
`.yamllint-estate.yml` (a verbatim copy of the estate canon; do not edit it).
The base ignores Helm chart templates (`**/charts/**/templates/`), so a tracked
file there is passed to yamllint but not checked, and a local `ignore` in
`.yamllint.yml` replaces that entry rather than adding to it. Run it from the
repository root, because yamllint resolves `extends` against the current
directory. `make actionlint` checks the GitHub Actions workflows, accepting the
runner labels in `.github/actionlint.yaml`, and runs ShellCheck over their Bash
and `sh` `run:` scripts when it is on `PATH` (it skips PowerShell steps).

Install the tools locally at the versions CI uses:
`uv tool install yamllint==1.38.0`, and the `actionlint` 1.7.12 and
`shellcheck` 0.11.0 release binaries (a package manager's builds can differ and
change what the lint reports). CI installs the same pinned versions with the
`install-yaml-lint` action of `leynos/shared-actions` before it runs
`make lint`. The `YAMLLINT` and `ACTIONLINT` variables name the commands when
they are not on `PATH`.
