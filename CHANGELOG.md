# Changelog

## 0.2.0 - 2026-12-05

### Added

- Publish an sdist and pure-Python wheel with Sigstore build provenance through
  an idempotent Trusted Publishing pipeline. PyPI is the source of truth, and
  the GitHub Release is reconciled with the same distribution bytes.
- Version 0.2.0 is the first release with distribution artefacts. The `v0.1.0`
  GitHub Release has no assets because its former download path did not match
  the uploaded artefact name; it will not be manually back-filled.
- Add `ContextualLogFormatter`, which escapes control characters in the
  `correlation_id` and `user_id` fields of plaintext log output so a crafted ID
  cannot forge log lines
  ([#275](https://github.com/leynos/falcon-correlate/issues/275)).
- Add the `metrics_recorder` option and the `CorrelationIDSelectionEvent`,
  `IncomingIDOutcome`, `SourceTrust`, and `MetricsRecorder` types for bounded
  correlation ID selection metrics
  ([#40](https://github.com/leynos/falcon-correlate/issues/40)).
- Log rejected configuration values at `DEBUG` on the
  `falcon_correlate.middleware_config` logger, rendering strings safely and
  callables by type name only.

### Changed

- Decide whether to preserve Celery's task ID per publishing app, from that
  app's own result backend, and cache a definite verdict once inspection
  succeeds ([#159](https://github.com/leynos/falcon-correlate/issues/159)).

### Fixed

- Keep the enclosing task's correlation ID when a nested Celery task without
  an ID finishes
  ([#264](https://github.com/leynos/falcon-correlate/issues/264)).
- Stop the `httpx` wrapper functions from modifying the caller's keyword
  arguments ([#50](https://github.com/leynos/falcon-correlate/issues/50)).

### Breaking changes

- Remove `falcon_correlate.hello` and its optional `_falcon_correlate_rs`
  shim. The function was template residue with no supported replacement; remove
  any calls to it ([#53](https://github.com/leynos/falcon-correlate/issues/53)).
- Remove import-time Celery signal registration. Applications must call
  `configure_celery_correlation(app)` during publisher and worker setup to
  enable correlation propagation; explicit setup reports bounded activation
  outcomes at `INFO` or `WARNING`
  ([#158](https://github.com/leynos/falcon-correlate/issues/158)).

### Documentation

- Rewrite the README and the user's guide around task-based sections, and add
  the [0.2.0 migration guide](docs/v0-2-0-migration-guide.md). Every example in
  those documents now runs in the test suite.
- Document the Celery worker helpers as supported lower-level API and recommend
  `configure_celery_correlation(app)` for standard activation.
