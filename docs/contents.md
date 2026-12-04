# Documentation contents

- [Documentation contents](contents.md) is this index for the repository's
  documentation set.
- [User's guide](users-guide.md) explains how application developers use
  `falcon-correlate` in Falcon Web Server Gateway Interface (WSGI) and
  Asynchronous Server Gateway Interface (ASGI) applications.
- [Quickstart](quickstart.md) gives the shortest tested path to a Falcon WSGI
  app with correlation ID response headers and logging.
- [Migration guide: v0.1.0 to v0.2.0](v0-2-0-migration-guide.md) lists the
  observable changes in version 0.2.0, each with its fix.
- [Developers' guide](developers-guide.md) records maintainer workflows,
  quality gates, linting policy, and implementation conventions for
  contributors.
- [Repository layout](repository-layout.md) explains where source code, tests,
  documentation, plans, and project configuration live.

## Architecture and decisions

- [Falcon correlation ID middleware design](falcon-correlation-id-middleware-design.md)
  explains the middleware architecture, request lifecycle, configuration model,
  and correlation ID propagation rules.
- [ADR-001: Python linting architecture](adrs/adr-0001-three-tier-linting.md)
  records the original decision and its amendments; the current pipeline has
  six checks, from pinned Ruff through strict Skylos dead-code detection.
- [ADR-002: tested documentation examples](adrs/adr-0002-tested-documentation-examples.md)
  records the convention for runnable examples, AST-guarded quickstart
  snippets, and the published examples run from the README and guides.
- [ADR-003: docstring completeness and doctest gates](adrs/adr-0003-docstring-completeness-and-doctest-gates.md)
  records the NumPy docstring convention, exported-value documentation form,
  and layered completeness checks.
- [ADR-004: explicit Celery signal registration](adrs/adr-0004-explicit-celery-signal-registration.md)
  records the opt-in Celery integration boundary introduced in version 0.2.0.
- [ADR-005: attested, reconciled release pipeline](adrs/adr-0005-attested-reconciled-release-pipeline.md)
  records PyPI as the source of truth and GitHub Releases as the reconciled
  second destination.
- [Documentation style guide](documentation-style-guide.md) defines spelling,
  Markdown, document-structure, roadmap, Architecture Decision Record (ADR),
  and Request for Comments (RFC) conventions for this repository.

## Reference material

- [Complexity antipatterns and refactoring strategies](complexity-antipatterns-and-refactoring-strategies.md)
  provides maintainers with refactoring guidance for identifying and reducing
  implementation complexity.
- [Local validation of GitHub Actions with act and pytest](local-validation-of-github-actions-with-act-and-pytest.md)
  explains how to reproduce selected workflow checks locally.
- [Scripting standards](scripting-standards.md) describes secure helper-script
  conventions, including `Cyclopts`, `cuprum`, `pathlib`, and `cmd-mox` usage.

## Debugging records

- [PR #33 inconclusive Testing check](debugging/issue-34-inconclusive-testing-compile-time-ui-pr-33.md)
  records the repository gate reruns and the limits of the available external
  review evidence.
- [Optional-Celery subprocess timeout](debugging/debugging-plan-2026-08-21-optional-celery-subprocess-timeout.md)
  records the earlier investigation of child pytest timeouts and its
  falsification results.
- [Celery backend mutation survivors](debugging/issue-277-celery-backend-mutation-survivors.md)
  records the scoped rerun of 30 survivors in the Celery result-backend helpers
  and the disposition of each mutant.
- [Celery publish mutation survivors](debugging/issue-278-celery-publish-mutation-survivors.md)
  records the seven publish-boundary survivors from the scheduled mutation run,
  their exact diffs, and their dispositions.
- [Worker cleanup mutation survivors](debugging/debugging-plan-2026-10-30-worker-cleanup-mutation-survivors.md)
  records the #279 classification of surviving cleanup mutants, including the
  equivalent-mutant proof and the tests that close the real gaps.

## Planning documents

- [Roadmap](roadmap.md) tracks the structured delivery plan for the middleware.
- [Execution plans](execplans/) hold task-level implementation plans:
  - [2.1.1 Header retrieval](execplans/2-1-1-header-retrieval.md).
  - [2.1.2 Trusted source checking](execplans/2-1-2-implement-trusted-source-checking.md).
  - [2.2.1 Default UUIDv7 generator](execplans/2-2-1-default-uuidv7-generator.md).
  - [2.2.2 Custom generator injection](execplans/2-2-2-custom-generator-injection.md).
  - [2.3.1 Default UUID validator](execplans/2-3-1-implement-default-uuid-validator.md).
  - [2.3.2 Request validation integration](execplans/2-3-2-integrate-validation-into-request-processing.md).
  - [2.4.1 Context variables](execplans/2-4-1-define-contextvars.md).
  - [2.4.2 Context variable lifecycle](execplans/2-4-2-contextvar-lifecycle.md).
  - [2.4.3 Request context integration](execplans/2-4-3-integrate-with-req-context.md).
  - [3.1.1 Contextual log filter](execplans/3-1-1-contextual-log-filter.md).
  - [3.1.2 Example logging configuration](execplans/3-1-2-example-logging-configuration.md).
  - [3.2.1 Structlog integration pattern](execplans/3-2-1-document-structlog-integration-pattern.md).
  - [4.1.1 HTTPX wrapper function](execplans/4-1-1-httpx-wrapper-function.md).
  - [4.1.2 Custom HTTPX transport](execplans/4-1-2-custom-httpx-transport.md).
  - [4.2.1 Celery task publish signal handler](execplans/4-2-1-celery-task-publish-signal-handler.md).
  - [4.2.2 Celery worker signal handlers](execplans/4-2-2-celery-worker-signal-handlers.md).
  - [4.2.3 Celery configuration utilities](execplans/4-2-3-celery-configuration-utilities.md).
  - [4.2.4 Optional Celery integration validation](execplans/4-2-4-validate-optional-celery-integration.md).
  - [5.1.1 Async middleware methods](execplans/5-1-1-implement-async-middleware-methods.md).
  - [5.1.2 Async context variable compatibility](execplans/5-1-2-ensure-context-variable-compatibility-with-async.md).
  - [6.1.1 Public API docstrings](execplans/6-1-1-docstrings-for-public-apis.md).
  - [6.2.1 Write quickstart guide](execplans/6-2-1-write-quickstart-guide.md).
