# Investigation: Celery backend mutation survivors

- **Date**: 2026-10-31
- **Issue**: [#277](https://github.com/leynos/falcon-correlate/issues/277)
- **Branch**: `issue-277-investigate-celery-backend-mutation-survivors`
- **Base revision**: `764975d` (the `main` head this record was last replayed
  on)
- **Historical mutation run**: [40876764226][run]
- **Historical artefact**: [12898890551][artefact]

## Problem statement

The mutation workflow for `main` at `8fe6e33aa4b2681574ec6dd593e8bb794f3d177e`
reported 30 surviving mutants in three result-backend helpers in
`src/falcon_correlate/celery.py`:

- `_app_backend_uses_rpc`, which classifies a backend URI as RPC or non-RPC;
- `_cache_app_backend_rpc_verdict`, which caches only definite verdicts;
- `_current_result_backend_uses_rpc`, the active-app fallback.

Those helpers decide whether a publish may replace Celery's task ID with the
request correlation ID. An RPC or unknown verdict **must** preserve the task
ID; only a definite non-RPC verdict may replace it. A survivor in this code is
therefore a potential contract gap, not merely a style concern.

This record reproduces the survivors at the reported revision, identifies
whether each one is a test gap or an equivalent mutant, and records the
evidence from the rerun.

## Context summary

| Aspect                  | Details                                                  |
| ----------------------- | -------------------------------------------------------- |
| Historical workflow run | [40876764226][run]                                       |
| Historical artefact     | [12898890551][artefact]                                  |
| Historical revision     | `8fe6e33aa4b2681574ec6dd593e8bb794f3d177e`               |
| Mutmut version          | 3.6.0                                                    |
| Local tool versions     | uv 0.13.2, Python 3.15.2, Celery 5.6.3                   |
| Historical counts       | 210 killed, 40 survived, 587 not checked                 |
| Scoped survivors        | 30, across the three helpers above                       |
| Local rerun tree        | `764975d` base; SHA-256 binding below                    |
| Local rerun result      | 26 killed, 4 justified equivalents, 0 unchecked in scope |

_Table 1: Revisions, tooling, and scoped counts._

## Recorded evidence

The historical artefact and workflow logs show Celery installed in the mutation
environment. The Celery-dependent tests executed rather than skipping: the
mutants in `_app_backend_uses_rpc` that another test did cover were reported
killed, and the recorded durations were non-zero. The "Celery was missing, so
the tests were skipped" hypothesis is therefore rejected.

The historical run did not identify which assertion should have noticed each
survivor. The scoped rerun below does.

## Sandbox execution checks

Manual pytest runs that reproduce a single mutant must use the mutmut sandbox
(`mutants/`) as the working directory. Running them from the repository root
makes pytest prepend the repository `src` directory to `sys.path`, so the
**unmutated** production module is imported even when `MUTANT_UNDER_TEST` is
set. An earlier attempt used that arrangement and appeared to prove that
equivalent mutants were killed; that result was invalid.

The scoped `mutmut` invocation, in contrast, runs from the repository root:
mutmut copies the tree into `mutants/` and runs pytest there itself. This
command derives the 30 selectors from the appendix before invoking mutmut:

```sh
tmpdir=$(mktemp -d "${HOME:?}/falcon-correlate-mutation.XXXXXX") || exit 1
names="$tmpdir/mutant-names.txt"
grep -oE '^### `falcon_correlate\.celery\.x[^:]+' \
  docs/debugging/issue-277-celery-backend-mutation-survivors.md |
  sed -E 's/^### `//' > "$names"
if [ "$(sort -u "$names" | wc -l)" -ne 30 ]; then
  echo "expected 30 unique mutant names in $names" >&2
  exit 1
fi
TMPDIR="$tmpdir" uv run --with mutmut==3.6.0 mutmut run $(cat "$names")
```

The selector file lives inside the private temporary directory, and the command
stops before invoking mutmut if the extraction does not produce exactly 30
unique names; an empty or partial extraction therefore cannot run a different
scope.

and, for one mutant at a time, a harness that changes into `mutants/` before
calling `pytest.main` with mutmut's own arguments. The private `TMPDIR` keeps
pytest rootdir discovery away from an unrelated `/tmp/pyproject.toml` owned by
another project; without it, mutmut's stats phase misreads that project's
`addopts` and the sandbox collection fails before any mutant runs.

The unmodified sandbox passed the three focused Celery test modules:

```text
32 passed in 0.48s
```

No test was skipped, which confirms that Celery was importable inside the
sandbox. The focused assertions also pass in the repository checkout before
mutation is applied.

## Findings

### Test-isolation defect found during reproduction

The first clean-test run in the sandbox failed: a fallback test observed an RPC
verdict left behind by another test. The new publisher tests constructed
`Celery` applications without `set_as_current=False`, so the last application
became Celery's process-global current app and leaked into later tests. The
defect was invisible in the default alphabetical order but appeared under
mutmut's duration-sorted order.

All publisher test applications now pass `set_as_current=False`. The combined
modules pass in one session, and the sandbox clean test no longer fails.

### Assertion strengthened for traceback retention

`Logger._log` converts `exc_info=True` into the exception tuple before the
record is created, but leaves `exc_info=False` unchanged as `False`. A mutation
that changed `exc_info=True` to `exc_info=False` therefore produced a record
whose `exc_info` attribute was `False`, which `is not None` accepted. The
assertion now requires the captured traceback tuple itself, so both the `None`
and `False` mutations are killed.

### Active-app tests parametrized for code health

CodeScene reported the two active-app fallback tests as code duplication
(`10.00 → 9.39`). They shared the same Celery setup and differed only in the
backend URI and expected verdict, so they are now one parametrized test with
`rpc-backend` and `non-rpc-backend` cases. Local `cs delta origin/main` reports
no issues in the change, and the hosted review runs again on the pushed head.
The parametrization changes no production behaviour and keeps both verdict
cases covered.

## Mutant dispositions

Each mutation below was reproduced with `mutmut show <name>` at the historical
revision and re-run locally against the focused tests. `Killed` means the
selected tests fail under the mutant. `Equivalent` means the mutation cannot
change observable behaviour.

| Mutant                                       | Source | Mutation                                    | Disposition | Witness test                                                        |
| -------------------------------------------- | ------ | ------------------------------------------- | ----------- | ------------------------------------------------------------------- |
| `app_backend_uses_rpc__mutmut_16`            | L148   | Remove `None` default from `getattr`        | Killed      | `test_backend_without_as_uri_is_a_non_rpc_verdict`                  |
| `app_backend_uses_rpc__mutmut_21`            | L150   | `return True` when `as_uri` is not callable | Killed      | `test_backend_with_non_callable_as_uri_is_a_non_rpc_verdict`        |
| `app_backend_uses_rpc__mutmut_27`            | L155   | Wrap diagnostic prefix in `XX`              | Killed      | `test_backend_uri_failure_is_unknown_and_logged`                    |
| `app_backend_uses_rpc__mutmut_30`            | L157   | Replace `+=` with `=` for task context      | Killed      | `test_backend_uri_failure_with_task_name_logs_publishing_context`   |
| `app_backend_uses_rpc__mutmut_31`            | L157   | Replace `+=` with `-=` for task context     | Killed      | `test_backend_uri_failure_with_task_name_logs_publishing_context`   |
| `app_backend_uses_rpc__mutmut_34`            | L158   | `exc_info=None`                             | Killed      | `test_backend_uri_failure_is_unknown_and_logged`                    |
| `app_backend_uses_rpc__mutmut_35`            | L158   | Pass `message` instead of `"%s"` format     | Killed      | `test_backend_uri_failure_is_unknown_and_logged`                    |
| `app_backend_uses_rpc__mutmut_37`            | L158   | Drop `exc_info` keyword                     | Killed      | `test_backend_uri_failure_is_unknown_and_logged`                    |
| `app_backend_uses_rpc__mutmut_38`            | L158   | Wrap diagnostic format string in `XX`       | Killed      | `test_backend_uri_failure_is_unknown_and_logged`                    |
| `app_backend_uses_rpc__mutmut_39`            | L158   | Lower-case `ID` in the diagnostic           | Killed      | `test_backend_uri_failure_is_unknown_and_logged`                    |
| `app_backend_uses_rpc__mutmut_41`            | L158   | `exc_info=False`                            | Killed      | `test_backend_uri_failure_is_unknown_and_logged`                    |
| `cache_app_backend_rpc_verdict__mutmut_6`    | L171   | Forward `task_name=None`                    | Killed      | `test_cache_forwards_task_name_and_retries_unknown_verdict`         |
| `cache_app_backend_rpc_verdict__mutmut_8`    | L171   | Drop `task_name` argument                   | Killed      | `test_cache_forwards_task_name_and_retries_unknown_verdict`         |
| `current_result_backend_uses_rpc__mutmut_1`  | L214   | Replace imported module with `None`         | Killed      | `test_current_result_backend_uses_rpc_for_current_app[rpc-backend]` |
| `current_result_backend_uses_rpc__mutmut_3`  | L214   | Import `"XXceleryXX"`                       | Killed      | `test_current_result_backend_uses_rpc_for_current_app[rpc-backend]` |
| `current_result_backend_uses_rpc__mutmut_4`  | L214   | Import `"CELERY"`                           | Killed      | `test_current_result_backend_uses_rpc_for_current_app[rpc-backend]` |
| `current_result_backend_uses_rpc__mutmut_5`  | L216   | Return `True` on import failure             | Killed      | `test_current_result_backend_uses_rpc_when_celery_is_unavailable`   |
| `current_result_backend_uses_rpc__mutmut_6`  | L218   | Replace `current_app` lookup with `None`    | Killed      | `test_current_result_backend_uses_rpc_for_current_app[rpc-backend]` |
| `current_result_backend_uses_rpc__mutmut_7`  | L218   | Look up `current_app` on `None`             | Killed      | `test_current_result_backend_uses_rpc_for_current_app[rpc-backend]` |
| `current_result_backend_uses_rpc__mutmut_11` | L218   | Remove `None` default from `getattr`        | Killed      | `test_current_result_backend_uses_rpc_without_current_app`          |
| `current_result_backend_uses_rpc__mutmut_12` | L218   | Look up `"XXcurrent_appXX"`                 | Killed      | `test_current_result_backend_uses_rpc_for_current_app[rpc-backend]` |
| `current_result_backend_uses_rpc__mutmut_13` | L218   | Look up `"CURRENT_APP"`                     | Killed      | `test_current_result_backend_uses_rpc_for_current_app[rpc-backend]` |
| `current_result_backend_uses_rpc__mutmut_14` | L219   | Invert the `current_app is None` guard      | Killed      | `test_current_result_backend_uses_rpc_for_current_app[rpc-backend]` |
| `current_result_backend_uses_rpc__mutmut_15` | L220   | Return `True` when `current_app` is `None`  | Killed      | `test_current_result_backend_uses_rpc_with_none_current_app`        |
| `current_result_backend_uses_rpc__mutmut_16` | L222   | Pass `None` to the backend helper           | Killed      | `test_current_result_backend_uses_rpc_for_current_app[rpc-backend]` |
| `current_result_backend_uses_rpc__mutmut_17` | L222   | `typ.cast(None, current_app)`               | Equivalent  | `typ.cast` returns its second argument unchanged at runtime         |
| `current_result_backend_uses_rpc__mutmut_18` | L222   | `typ.cast(..., None)`                       | Killed      | `test_current_result_backend_uses_rpc_for_current_app[rpc-backend]` |
| `current_result_backend_uses_rpc__mutmut_21` | L222   | Change cast type string to `XX...XX`        | Equivalent  | Cast type strings are not inspected at runtime                      |
| `current_result_backend_uses_rpc__mutmut_22` | L222   | Lower-case the cast type string             | Equivalent  | Cast type strings are not inspected at runtime                      |
| `current_result_backend_uses_rpc__mutmut_23` | L222   | Upper-case the cast type string             | Equivalent  | Cast type strings are not inspected at runtime                      |

_Table 2: Disposition of the 30 scoped survivors._

The `Source` column gives the line in `src/falcon_correlate/celery.py`. The
file is byte-identical at the historical revision `8fe6e33` and at the replay
tree bound above, so the same line numbers identify both.

No production-code suppression was added. The four remaining survivors are true
equivalent mutants, so a suppression would hide a future change to the cast
argument without improving coverage.

## Verification rerun

The 30 names were passed to one scoped `mutmut run` against a freshly
regenerated sandbox on the replay tree bound below, after the focused tests
were split across three modules and the active-app cases were parametrized. The
exact invocation is recorded in
[Sandbox execution checks](#sandbox-execution-checks). The recorded statuses
are 26 killed and 4 survived; the four survivors are
`current_result_backend_uses_rpc__mutmut_17`, `..._21`, `..._22` and `..._23`,
the equivalent cast mutants listed above. Every killed mutant has at least one
focused assertion that fails without the production change and passes when the
mutant is not active.

### Replay binding

The replay and the captured diffs were produced from a tree at base `764975d`
whose mutated production file and test-selection files had these SHA-256
digests:

```text
d1181d010c3d0f24182eb332b5e9b8887344f5ccb7c504f3f884a19751e90bb4  src/falcon_correlate/celery.py
401940632e74b04a940b262a73c69b0ac36e0d40e02b7fd5a46c8aced1392106  src/falcon_correlate/unittests/test_celery_app_resolution.py
b032a5597efb2edc5969d346f99abffb92f07402103a58bac7e1593cfc806543  src/falcon_correlate/unittests/test_celery_backend_verdicts.py
06b41162413af09d4e36a831db88fe6e387587b407b6951d961fa49f25181add  src/falcon_correlate/unittests/test_celery_publisher_context.py
bc78b66e8faef164d9861631f27507ade0d020adb83e5c64af011763750714a9  src/falcon_correlate/unittests/celery_backend_test_doubles.py
66d7189a5fd0432432294d86e5db164524a144a9db2ce4beac4f8cc8a2340133  src/falcon_correlate/unittests/optional_celery_dependency_helpers.py
```

Verify them with `sha256sum <path>` in the checkout. The production file is
byte-identical at the historical revision `8fe6e33`, so the mutation text and
`Source` lines apply to the recorded baseline as well.

The historical baseline used the shared mutation workflow's derived module glob,
`mutmut run 'falcon_correlate.celery.*'`, at `8fe6e33` with mutmut 3.6.0
(issue #277 Coding Plan, Design Choice 1). Its recorded results are the
downloaded artefact described below; the local replay above is separate
evidence bound to these hashes.

The mutant selector list is derived from the appendix's headings, as shown in
[Sandbox execution checks](#sandbox-execution-checks), so the record does not
depend on an author-local scratch file.

Each mutant diff was captured with `mutmut show <name>`; the verbatim output,
including each mutant's recorded status, is in
[the appendix](#appendix-captured-mutmut-show-output). The `Source` line and
mutation text in Table 2 come from that output.

The historical artefact was downloaded and cross-checked:

```sh
gh run download 40876764226 --repo leynos/falcon-correlate \
  --name mutation-report-mutmut --dir /tmp/issue-277-artefact
```

`mutation-mutmut-results.txt` records the same 30 mutants as `survived`, and
`mutants/mutmut-stats.json` records non-zero durations for the Celery tests in
that sandbox, for example
`test_publish_retries_failed_backend_inspection_without_losing_task_id` at
0.006 s. Those statistics also map only two publish-signal tests to
`_current_result_backend_uses_rpc`, which is the historical coverage gap the
focused fallback tests now close.

The original-issue assessment identified two follow-ups, both now closed. One
parametrized handler-level test patches `celery.current_app` without stubbing
`_current_result_backend_uses_rpc`; its two cases assert that an RPC active app
and a failed inspection each leave the full properties mapping unchanged. The
unavailable-Celery test now describes the non-RPC verdict it asserts instead of
claiming that the helper preserves the task ID on its own.

The incorporated plan named the two existing Celery test modules. Expanding the
coverage pushed the combined module past the repository's 400-line limit, so
the backend-verdict tests live in a new `test_celery_backend_verdicts.py` with
shared doubles in `celery_backend_test_doubles.py`; every module remains in the
same `src/falcon_correlate/unittests/` selection the plan intended.

The focused tests are in:

- `src/falcon_correlate/unittests/test_celery_app_resolution.py`;
- `src/falcon_correlate/unittests/test_celery_backend_verdicts.py`;
- `src/falcon_correlate/unittests/test_celery_publisher_context.py`.

Shared doubles for the backend inspection tests live in
`src/falcon_correlate/unittests/celery_backend_test_doubles.py`.

## Remaining survivors and unchecked mutants

- Remaining scoped survivors: the four equivalent cast mutants above.
- Scoped mutants not checked locally: none.
- Historical run: 587 mutants were not checked. This investigation did not
  re-check mutants outside the 30 scoped survivors, and the historical
  survivors outside these three helpers remain out of scope.

## Not verified

- The exact wall-clock ordering of the historical mutation workers.
- Whether the external mutation workflow used the same Python patch release as
  the local rerun.
- The ten historical survivors outside the three scoped helpers.

## Appendix: captured `mutmut show` output

The following is the verbatim `mutmut show` output for the 30 scoped mutants,
captured from the replay tree bound above. Each block starts with the mutant
name and its recorded status together with the exact diff, so this appendix is
the per-mutant result record as well as the mutation text quoted in Table 2.

### `falcon_correlate.celery.x__app_backend_uses_rpc__mutmut_16: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -7,7 +7,7 @@
         if backend is None:
             return False
 
-        as_uri = getattr(backend, "as_uri", None)
+        as_uri = getattr(backend, "as_uri", )
         if not callable(as_uri):
             return False
 
```

### `falcon_correlate.celery.x__app_backend_uses_rpc__mutmut_21: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -9,7 +9,7 @@
 
         as_uri = getattr(backend, "as_uri", None)
         if not callable(as_uri):
-            return False
+            return True
 
         return str(as_uri()).startswith("rpc://")
     except Exception:
```

### `falcon_correlate.celery.x__app_backend_uses_rpc__mutmut_27: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -14,7 +14,7 @@
         return str(as_uri()).startswith("rpc://")
     except Exception:
         # A failed inspection is unknown, not evidence that the backend is non-RPC.
-        message = "Unable to inspect Celery result backend URI"
+        message = "XXUnable to inspect Celery result backend URIXX"
         if isinstance(task_name, str):
             message += f" for publishing task {task_name!r}"
         _logger.debug("%s; preserving task ID.", message, exc_info=True)
```

### `falcon_correlate.celery.x__app_backend_uses_rpc__mutmut_30: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -16,6 +16,6 @@
         # A failed inspection is unknown, not evidence that the backend is non-RPC.
         message = "Unable to inspect Celery result backend URI"
         if isinstance(task_name, str):
-            message += f" for publishing task {task_name!r}"
+            message = f" for publishing task {task_name!r}"
         _logger.debug("%s; preserving task ID.", message, exc_info=True)
         return None
```

### `falcon_correlate.celery.x__app_backend_uses_rpc__mutmut_31: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -16,6 +16,6 @@
         # A failed inspection is unknown, not evidence that the backend is non-RPC.
         message = "Unable to inspect Celery result backend URI"
         if isinstance(task_name, str):
-            message += f" for publishing task {task_name!r}"
+            message -= f" for publishing task {task_name!r}"
         _logger.debug("%s; preserving task ID.", message, exc_info=True)
         return None
```

### `falcon_correlate.celery.x__app_backend_uses_rpc__mutmut_34: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -17,5 +17,5 @@
         message = "Unable to inspect Celery result backend URI"
         if isinstance(task_name, str):
             message += f" for publishing task {task_name!r}"
-        _logger.debug("%s; preserving task ID.", message, exc_info=True)
+        _logger.debug("%s; preserving task ID.", message, exc_info=None)
         return None
```

### `falcon_correlate.celery.x__app_backend_uses_rpc__mutmut_35: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -17,5 +17,5 @@
         message = "Unable to inspect Celery result backend URI"
         if isinstance(task_name, str):
             message += f" for publishing task {task_name!r}"
-        _logger.debug("%s; preserving task ID.", message, exc_info=True)
+        _logger.debug(message, exc_info=True)
         return None
```

### `falcon_correlate.celery.x__app_backend_uses_rpc__mutmut_37: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -17,5 +17,5 @@
         message = "Unable to inspect Celery result backend URI"
         if isinstance(task_name, str):
             message += f" for publishing task {task_name!r}"
-        _logger.debug("%s; preserving task ID.", message, exc_info=True)
+        _logger.debug("%s; preserving task ID.", message, )
         return None
```

### `falcon_correlate.celery.x__app_backend_uses_rpc__mutmut_38: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -17,5 +17,5 @@
         message = "Unable to inspect Celery result backend URI"
         if isinstance(task_name, str):
             message += f" for publishing task {task_name!r}"
-        _logger.debug("%s; preserving task ID.", message, exc_info=True)
+        _logger.debug("XX%s; preserving task ID.XX", message, exc_info=True)
         return None
```

### `falcon_correlate.celery.x__app_backend_uses_rpc__mutmut_39: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -17,5 +17,5 @@
         message = "Unable to inspect Celery result backend URI"
         if isinstance(task_name, str):
             message += f" for publishing task {task_name!r}"
-        _logger.debug("%s; preserving task ID.", message, exc_info=True)
+        _logger.debug("%s; preserving task id.", message, exc_info=True)
         return None
```

### `falcon_correlate.celery.x__app_backend_uses_rpc__mutmut_41: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -17,5 +17,5 @@
         message = "Unable to inspect Celery result backend URI"
         if isinstance(task_name, str):
             message += f" for publishing task {task_name!r}"
-        _logger.debug("%s; preserving task ID.", message, exc_info=True)
+        _logger.debug("%s; preserving task ID.", message, exc_info=False)
         return None
```

### `falcon_correlate.celery.x__cache_app_backend_rpc_verdict__mutmut_6: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -7,7 +7,7 @@
     if cached_verdict is not None:
         return cached_verdict
 
-    backend_uses_rpc = _app_backend_uses_rpc(app, task_name=task_name)
+    backend_uses_rpc = _app_backend_uses_rpc(app, task_name=None)
     if backend_uses_rpc is None:
         return None
 
```

### `falcon_correlate.celery.x__cache_app_backend_rpc_verdict__mutmut_8: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -7,7 +7,7 @@
     if cached_verdict is not None:
         return cached_verdict
 
-    backend_uses_rpc = _app_backend_uses_rpc(app, task_name=task_name)
+    backend_uses_rpc = _app_backend_uses_rpc(app, )
     if backend_uses_rpc is None:
         return None
 
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_1: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -1,7 +1,7 @@
 def _current_result_backend_uses_rpc() -> bool | None:
     """Return whether the active Celery app uses the RPC result backend."""
     try:
-        celery_module = importlib.import_module("celery")
+        celery_module = None
     except ImportError:
         return False
 
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_3: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -1,7 +1,7 @@
 def _current_result_backend_uses_rpc() -> bool | None:
     """Return whether the active Celery app uses the RPC result backend."""
     try:
-        celery_module = importlib.import_module("celery")
+        celery_module = importlib.import_module("XXceleryXX")
     except ImportError:
         return False
 
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_4: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -1,7 +1,7 @@
 def _current_result_backend_uses_rpc() -> bool | None:
     """Return whether the active Celery app uses the RPC result backend."""
     try:
-        celery_module = importlib.import_module("celery")
+        celery_module = importlib.import_module("CELERY")
     except ImportError:
         return False
 
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_5: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -3,7 +3,7 @@
     try:
         celery_module = importlib.import_module("celery")
     except ImportError:
-        return False
+        return True
 
     current_app = getattr(celery_module, "current_app", None)
     if current_app is None:
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_6: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -5,7 +5,7 @@
     except ImportError:
         return False
 
-    current_app = getattr(celery_module, "current_app", None)
+    current_app = None
     if current_app is None:
         return False
 
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_7: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -5,7 +5,7 @@
     except ImportError:
         return False
 
-    current_app = getattr(celery_module, "current_app", None)
+    current_app = getattr(None, "current_app", None)
     if current_app is None:
         return False
 
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_11: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -5,7 +5,7 @@
     except ImportError:
         return False
 
-    current_app = getattr(celery_module, "current_app", None)
+    current_app = getattr(celery_module, "current_app", )
     if current_app is None:
         return False
 
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_12: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -5,7 +5,7 @@
     except ImportError:
         return False
 
-    current_app = getattr(celery_module, "current_app", None)
+    current_app = getattr(celery_module, "XXcurrent_appXX", None)
     if current_app is None:
         return False
 
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_13: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -5,7 +5,7 @@
     except ImportError:
         return False
 
-    current_app = getattr(celery_module, "current_app", None)
+    current_app = getattr(celery_module, "CURRENT_APP", None)
     if current_app is None:
         return False
 
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_14: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -6,7 +6,7 @@
         return False
 
     current_app = getattr(celery_module, "current_app", None)
-    if current_app is None:
+    if current_app is not None:
         return False
 
     return _app_backend_uses_rpc(typ.cast("_CeleryAppLike", current_app))
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_15: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -7,6 +7,6 @@
 
     current_app = getattr(celery_module, "current_app", None)
     if current_app is None:
-        return False
+        return True
 
     return _app_backend_uses_rpc(typ.cast("_CeleryAppLike", current_app))
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_16: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -9,4 +9,4 @@
     if current_app is None:
         return False
 
-    return _app_backend_uses_rpc(typ.cast("_CeleryAppLike", current_app))
+    return _app_backend_uses_rpc(None)
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_17: survived`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -9,4 +9,4 @@
     if current_app is None:
         return False
 
-    return _app_backend_uses_rpc(typ.cast("_CeleryAppLike", current_app))
+    return _app_backend_uses_rpc(typ.cast(None, current_app))
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_18: killed`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -9,4 +9,4 @@
     if current_app is None:
         return False
 
-    return _app_backend_uses_rpc(typ.cast("_CeleryAppLike", current_app))
+    return _app_backend_uses_rpc(typ.cast("_CeleryAppLike", None))
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_21: survived`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -9,4 +9,4 @@
     if current_app is None:
         return False
 
-    return _app_backend_uses_rpc(typ.cast("_CeleryAppLike", current_app))
+    return _app_backend_uses_rpc(typ.cast("XX_CeleryAppLikeXX", current_app))
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_22: survived`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -9,4 +9,4 @@
     if current_app is None:
         return False
 
-    return _app_backend_uses_rpc(typ.cast("_CeleryAppLike", current_app))
+    return _app_backend_uses_rpc(typ.cast("_celeryapplike", current_app))
```

### `falcon_correlate.celery.x__current_result_backend_uses_rpc__mutmut_23: survived`

```diff
--- src/falcon_correlate/celery.py
+++ src/falcon_correlate/celery.py
@@ -9,4 +9,4 @@
     if current_app is None:
         return False
 
-    return _app_backend_uses_rpc(typ.cast("_CeleryAppLike", current_app))
+    return _app_backend_uses_rpc(typ.cast("_CELERYAPPLIKE", current_app))
```

## References

- [Issue #277](https://github.com/leynos/falcon-correlate/issues/277).
- [Mutation run 40876764226][run].
- [Mutation artefact 12898890551][artefact].
- [Python `typing.cast` documentation][cast].
- [Mutmut documentation][mutmut].

[run]: https://github.com/leynos/falcon-correlate/actions/runs/40876764226
[artefact]: https://github.com/leynos/falcon-correlate/actions/runs/40876764226/artifacts/12898890551
[cast]: https://docs.python.org/3/library/typing.html#typing.cast
[mutmut]: https://mutmut.readthedocs.io/
