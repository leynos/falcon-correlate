# Architectural decision record (ADR) 002: tested documentation examples

## Status

Accepted on 2026-06-24. The quickstart guide embeds snippets from runnable
Python modules and uses an AST drift guard to keep the prose and source in sync.

## Date

2026-06-24.

## Context and Problem Statement

The quickstart guide needs examples that newcomers can copy, but Markdown-only
code fences are easy to let drift. This project already treats formatting,
linting, typechecking, unit tests, behavioural tests, and documentation linting
as commit gates, so the tutorial examples need to participate in those gates
rather than living only in prose.

Several Markdown execution tools were considered, including `doctest`, Sybil,
pytest-markdown-docs, mktestdocs, phmdoctest/phmutest, pytest-examples, and
pytest-codeblocks. They can execute fenced code, but they do not make those
fences normal Python modules inspected by Ruff, `ty`, and PyPy-backed Pylint.
Byte-for-byte snippet comparison was also rejected because it fails on harmless
formatter changes and comments.

## Decision

Keep runnable documentation examples under `examples/`. For the quickstart, the
source modules live under `examples/quickstart/` and are imported directly by
tests.

Embed guide-visible regions by placing sentinel comments around source regions:

```python
# [quickstart:region-id]
app.add_route("/hello", HelloResource())
# [/quickstart:region-id]
```

Place a matching HTML marker immediately before each Markdown Python fence:

````markdown
<!-- quickstart:region-id -->

```python
app.add_route("/hello", HelloResource())
```
````

`tests/docs/test_quickstart_doc_matches_examples.py` parses both sides and
compares `ast.dump(ast.parse(...), include_attributes=False)`. This checks the
semantic Python shape, while ignoring whitespace, comments, and line wrapping.

`make lint` includes `examples` in `PYLINT_TARGETS` so the second lint tier
inspects runnable examples as well as `src` and `tests`.

## Architectural Rationale

- Tutorial examples are importable, typechecked, linted, tested, and
  behaviourally exercised.
- The quickstart can show short snippets, while source files remain the
  executable source of truth.
- The AST guard catches semantic drift without creating brittle formatting
  failures.

## Known Risks and Limitations

- Contributors must maintain sentinel comments in source and HTML markers in
  Markdown when changing quickstart snippets.
- Snapshot testing adds a dev-only dependency on `syrupy`.
- The lint gate now checks `examples`, so example code must meet the same style
  bar as tests and package source.

## Addendum (2026-09-30): current lint coverage for examples

The examples remain part of `PYLINT_TARGETS`. The current `make lint` pipeline
runs both classic Pylint and DF12 Pylint over that target, so both passes
inspect `src`, `tests`, and `examples`.

## Addendum (2026-12-04): published examples in the README and guides

The README, the user's guide, and the migration guide now follow the
documentation style guide's tested-correctness rule directly. Their fences stay
inline, each preceded by a `<!-- tested-example: <identifier> -->` marker, and
the shared loader in `tests/documentation_examples.py` reads the published
text. Python examples run in a fresh interpreter and must end by asserting
their outcome at module level; output, install-command, and other non-Python
fences each need a matching check, and an unmarked fence fails the suite.

Inline examples suit these documents because each example is short and
self-contained, so executing the published text verifies it without a separate
source file. The quickstart keeps the AST-guarded region convention above,
because its snippets build up one multi-file application in stages. The
[developers' guide](../developers-guide.md#published-examples-in-the-readme-and-guides)
describes the rules and the checks that enforce them.
