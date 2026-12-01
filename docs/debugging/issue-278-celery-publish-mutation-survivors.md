# Investigation: Celery publish mutation survivors

- **Date**: 2026-12-01
- **Issue**: [#278](https://github.com/leynos/falcon-correlate/issues/278)
- **Branch**: `issue-278-investigate-celery-publish-mutation-survivors`
- **Historical revision**: `8fe6e33aa4b2681574ec6dd593e8bb794f3d177e`
- **Historical mutation run**: [40876764226][run]
- **Historical artefact**: [12898890551][artefact]

## Problem statement

The mutation workflow for `main` at `8fe6e33aa4b2681574ec6dd593e8bb794f3d177e`
reported 210 killed, 40 survived, and 587 not checked. Seven survivors sit on
the Celery publish boundary:

- one in `_configure_app_send_task_context`, which wraps a configured app's
  `send_task` so the publish signal can identify the publisher; and
- six in `propagate_correlation_id_to_celery`, which copies the ambient
  correlation ID into the outgoing message properties.

Those functions decide whether a publish may replace Celery's task ID with the
request correlation ID. The observable contract is:

- an absent ambient correlation ID or absent properties mapping leaves the
  publication unchanged;
- a configured publisher takes precedence over an unrelated active app;
- only a definite non-RPC backend verdict permits propagation, while RPC and
  unknown verdicts preserve Celery's task ID; and
- the `send_task` wrapper preserves arguments, return values, and exceptions,
  restores the previous publisher context, and remains idempotent.

A survivor in this code is therefore a potential contract gap, not a style
concern. This record reproduces each listed survivor at the reported revision,
records its exact diff, and states whether the cause was a test gap or a true
equivalent mutation.

## Context summary

| Aspect                  | Details                                                      |
| ----------------------- | ------------------------------------------------------------ |
| Historical workflow run | [40876764226][run]                                           |
| Historical artefact     | [12898890551][artefact]                                      |
| Historical revision     | `8fe6e33aa4b2681574ec6dd593e8bb794f3d177e`                   |
| Historical counts       | 210 killed, 40 survived, 587 not checked                     |
| Scoped survivors        | 7, across the two publish-boundary functions                 |
| Mutmut version          | 3.6.0                                                        |
| Local baseline          | Detached worktree at `8fe6e33`; 60 killed, 7 survived        |
| Python and Celery       | Python 3.15.2 free-threading; Celery 5.6.3                   |
| Final rerun             | 63 killed, 1 justified equivalent, 3 suppressed, 0 unchecked |

_Table 1: Revisions, tooling, and scoped counts._

The historical 40 survivors partition across three investigations: 30 in the
backend-verdict helpers ([#277][issue-277]), three in worker cleanup
([#279][issue-279]), and the seven publish-boundary survivors recorded here.

## Recorded evidence

The artefact's `mutation-mutmut-results.txt` lists exactly the seven survivor
IDs in the issue. A count of the two functions in that file gives 67 scoped
mutants: 60 killed and 7 survived. The artefact's `mutmut-stats.json`
attributes Celery-dependent tests to both functions, including
`test_celery_publisher_context.py`, `test_celery_publish_signal.py`, and the
Celery publish BDD scenarios. The "Celery was missing, so the tests were
skipped" hypothesis is therefore rejected.

The local baseline rerun reproduced the artefact exactly: the same seven mutant
names survived, with the same numbering and diffs. Mutant numbers were mapped
by inspecting each diff with `mutmut show`; the issue text's numbering was not
assumed to identify the mutations.

### Sandbox execution proof

Inside the generated `mutants/` sandbox at the baseline revision, the four
focused Celery unit-test modules ran against the sandbox source:

```text
falcon_correlate: .../mutants/src/falcon_correlate/__init__.py
celery: 5.6.3
28 passed in 1.74s
```

No test was skipped. The focused assertions also pass in the repository
checkout before mutation is applied.

### Head-sandbox verification

After the fixes and the rebase onto `06843df`, a freshly generated `mutants/`
sandbox ran the witness tests with Celery installed:

```text
falcon_correlate: .../mutants/src/falcon_correlate/__init__.py
celery: 5.6.3
...::test_publish_preserves_task_id_and_logs_sender_when_inspection_fails PASSED
...::test_missing_send_task_attribute_leaves_publishing_unavailable PASSED
...::test_unavailable_publisher_context_reports_warning[send_task_unavailable] PASSED
...::test_unavailable_publisher_context_reports_warning[send_task_attribute_missing] PASSED
...::test_unavailable_publisher_context_reports_warning[assignment_rejected] PASSED
5 passed, 13 deselected in 0.41s
```

No test was skipped. The dependency-free diagnostics parameters also run in
that sandbox, so the boundary is covered both with a real Celery app and
without importing Celery.

### Rebase reconciliation

Main merged the backend-verdict investigation ([#277][issue-277]) at `06843df`
while this branch was in review. That change added
`test_publish_preserves_task_id_and_logs_sender_when_inspection_fails`, which
asserts the same failed-inspection diagnostic with the publishing task name.
This branch was rebased onto `06843df`; the equivalent test added here was
removed to avoid duplicate coverage, and the scoped rerun confirms the
inherited test still kills both task-name mutants. The debugging-record list in
`docs/contents.md` keeps both investigations.

### Reproduction note for the current head

At the branch head, `tests/bdd/test_context_isolation_fixture.py` runs nested
`pytester` sessions. On this host, a scratch `/tmp/pyproject.toml` from another
project is discovered as the nested session's root configuration because the
session's base temporary directory sits under `/tmp`. That file injects
`--doctest-modules -p descriptor_guard -p skip_guard` and makes the nested run
fail before any mutant is tested. The baseline revision predates that BDD
meta-test, so its reproduction is unaffected. For head reruns, point
`PYTEST_DEBUG_TEMPROOT` at a clean directory outside `/tmp`. This is host
contamination, not a repository defect.

## Mutant dispositions

The source lines refer to `src/falcon_correlate/celery.py` at `8fe6e33`. The
exact pairs below come from `mutmut show` at that revision.

```diff
# x__configure_app_send_task_context__mutmut_9, line 185
-bound_send_task = getattr(app, "send_task", None)
+bound_send_task = getattr(app, "send_task", )

# x_propagate_correlation_id_to_celery__mutmut_2, line 115
-        "cabc.MutableMapping[str, object] | None",
+        None,

# x_propagate_correlation_id_to_celery__mutmut_6, line 115
-        "cabc.MutableMapping[str, object] | None",
+        "XXcabc.MutableMapping[str, object] | NoneXX",

# x_propagate_correlation_id_to_celery__mutmut_7, line 115
-        "cabc.MutableMapping[str, object] | None",
+        "cabc.mutablemapping[str, object] | none",

# x_propagate_correlation_id_to_celery__mutmut_8, line 115
-        "cabc.MutableMapping[str, object] | None",
+        "CABC.MUTABLEMAPPING[STR, OBJECT] | NONE",

# x_propagate_correlation_id_to_celery__mutmut_20, line 130
-            publishing_app, task_name=sender
+            publishing_app, task_name=None

# x_propagate_correlation_id_to_celery__mutmut_22, line 130
-            publishing_app, task_name=sender
-        )
+            publishing_app, )
```

| Historical mutant                                 | Line | Mutation                                   | Disposition | Witness test                                                             |
| ------------------------------------------------- | ---- | ------------------------------------------ | ----------- | ------------------------------------------------------------------------ |
| `x__configure_app_send_task_context__mutmut_9`    | 185  | Remove the `None` default from `getattr`   | Killed      | `test_missing_send_task_attribute_leaves_publishing_unavailable`         |
| `x_propagate_correlation_id_to_celery__mutmut_2`  | 115  | Replace the `typing.cast` type with `None` | Equivalent  | `typing.cast` ignores its first argument; the string has no side effects |
| `x_propagate_correlation_id_to_celery__mutmut_6`  | 115  | Wrap the `typing.cast` type string in `XX` | Suppressed  | Behaviourally inert; excluded by `do_not_mutate_patterns`                |
| `x_propagate_correlation_id_to_celery__mutmut_7`  | 115  | Lower-case the `typing.cast` type string   | Suppressed  | Behaviourally inert; excluded by `do_not_mutate_patterns`                |
| `x_propagate_correlation_id_to_celery__mutmut_8`  | 115  | Upper-case the `typing.cast` type string   | Suppressed  | Behaviourally inert; excluded by `do_not_mutate_patterns`                |
| `x_propagate_correlation_id_to_celery__mutmut_20` | 130  | Forward `task_name=None`                   | Killed      | `test_publish_preserves_task_id_and_logs_sender_when_inspection_fails`   |
| `x_propagate_correlation_id_to_celery__mutmut_22` | 130  | Drop the `task_name=sender` argument       | Killed      | `test_publish_preserves_task_id_and_logs_sender_when_inspection_fails`   |

_Table 2: Disposition of the seven scoped survivors._

### Missing `send_task` attribute

`_configure_app_send_task_context` deliberately tolerates an application with no
`send_task` member through the `None` default on `getattr`. The previous
diagnostics test set `send_task` to `None`, which exercises the `callable`
guard but not the missing-attribute default. Two cases now cover the gap:

- `test_missing_send_task_attribute_leaves_publishing_unavailable` removes
  `send_task` from the real `Celery` class for the test, so a genuine Celery
  instance reaches the missing-member path and reports the bounded
  `send_task_unavailable` warning.
- The dependency-free
  `test_unavailable_publisher_context_reports_warning[send_task_attribute_missing]`
  keeps the same boundary covered when Celery is not installed.

Under the mutant, configuration raises `AttributeError` in both cases.

### Task name in the failed-inspection diagnostic

`task_name` reaches observable behaviour only when backend inspection raises:
`_app_backend_uses_rpc` then logs a debug record naming the publishing task.
Successful inspection never reads the argument, which is why the earlier
publish tests did not notice its removal.

The rebase onto `06843df` brought #277's
`test_publish_preserves_task_id_and_logs_sender_when_inspection_fails`, which
publishes a registered task with a failing backend and asserts the exact
diagnostic, including `'failing-inspection-publish-task'`. That test kills both
task-name mutants; the equivalent test added on this branch before the rebase
was removed to avoid duplicate coverage. The scoped rerun still reports both
mutants killed.

### Equivalent `typing.cast` mutations

Python evaluates both arguments before calling `typing.cast`, which ignores the
first and returns the second unchanged. The first argument here is a
side-effect-free type string, so replacing it with `None` or mutating the
string cannot change behaviour and no test can observe those mutants.

Three of the four string mutations are removed by a precise
`do_not_mutate_patterns` entry. An inline `# pragma: no mutate` is ineffective
here because mutmut 3.6 reads pragmas only from whole statement lines, block
headers, and standalone comment lines, not from continuation lines:

```toml
do_not_mutate_patterns = [
    '^\s*"cabc\.MutableMapping\[str, object\] \| None",$',
]
```

The pattern is anchored to the exact source line and matches nowhere else. The
argument-replacement mutant (`mutmut_2`) is generated from the enclosing call
node, not from the string line. Suppressing that call line would also suppress
the observable assignment and value-argument mutants, so `mutmut_2` remains as
a justified equivalent rather than being suppressed.

## Verification rerun

The scoped rerun used the same selectors at the branch head:

```bash
uv run --with mutmut==3.6.0 mutmut run \
  'falcon_correlate.celery.x_propagate_correlation_id_to_celery*' \
  'falcon_correlate.celery.x__configure_app_send_task_context*'
```

It generated 64 mutants: 63 killed and one survived. The three suppressed
string mutants were no longer generated, and no scoped mutant was left
unchecked.

| Function                             | Historical            | Rerun                                 |
| ------------------------------------ | --------------------- | ------------------------------------- |
| `_configure_app_send_task_context`   | 39 killed, 1 survived | 40 killed, 0 survived                 |
| `propagate_correlation_id_to_celery` | 21 killed, 6 survived | 23 killed, 1 equivalent, 3 suppressed |
| Scoped total                         | 60 killed, 7 survived | 63 killed, 1 equivalent, 3 suppressed |

_Table 3: Scoped results before and after the change._

Mutant numbers shift when suppressed mutants are no longer generated, so the
historical and current IDs were mapped by diff content:

| Historical mutant | Current mutant | Resolution                     |
| ----------------- | -------------- | ------------------------------ |
| `mutmut_9`        | `mutmut_9`     | Killed                         |
| `mutmut_2`        | `mutmut_2`     | Justified equivalent, survives |
| `mutmut_6`        | not generated  | Suppressed by line pattern     |
| `mutmut_7`        | not generated  | Suppressed by line pattern     |
| `mutmut_8`        | not generated  | Suppressed by line pattern     |
| `mutmut_20`       | `mutmut_17`    | Killed                         |
| `mutmut_22`       | `mutmut_19`    | Killed                         |

_Table 4: Historical and current mutant mapping._

Each killing test was also checked individually with `mutmut apply`:

- `x__configure_app_send_task_context__mutmut_9` fails
  `test_missing_send_task_attribute_leaves_publishing_unavailable` and
  `test_unavailable_publisher_context_reports_warning[send_task_attribute_missing]`
  with the expected `AttributeError`.
- `x_propagate_correlation_id_to_celery__mutmut_17` and `mutmut_19` fail
  `test_publish_preserves_task_id_and_logs_sender_when_inspection_fails`,
  inherited from #277, because the diagnostic omits the publishing task name.

Each test passes against the unmodified implementation.

## Remaining survivors and unchecked mutants

- Remaining scoped survivors: one, `x_propagate_correlation_id_to_celery`
  `mutmut_2`, a justified equivalent.
- Scoped mutants not checked locally: none.
- Historical run: 587 mutants were not checked. This investigation did not
  re-check mutants outside the seven publish-boundary survivors.

## Not verified

- The exact wall-clock ordering of the historical mutation workers.
- Whether the external mutation workflow used the same Python patch release as
  the local rerun.
- The 33 historical survivors outside this publish-boundary group; they are
  tracked by [#277][issue-277] and [#279][issue-279].

## Related work

The configured-publisher precedence at this boundary builds on the
publisher-identity work in [#159][issue-159]. The pull request links that issue
and this record.

## References

- [Issue #278](https://github.com/leynos/falcon-correlate/issues/278).
- [Issue #159: publisher identity in the earlier implementation][issue-159].
- [Issue #277: Celery backend mutation survivors][issue-277].
- [Issue #279: worker cleanup mutation survivors][issue-279].
- [Mutation run 40876764226][run].
- [Mutation artefact 12898890551][artefact].
- [Python `typing.cast` documentation][cast].
- [Mutmut documentation][mutmut].

[run]: https://github.com/leynos/falcon-correlate/actions/runs/40876764226
[artefact]: https://github.com/leynos/falcon-correlate/actions/runs/40876764226/artifacts/12898890551
[issue-159]: https://github.com/leynos/falcon-correlate/issues/159
[issue-277]: https://github.com/leynos/falcon-correlate/issues/277
[issue-279]: https://github.com/leynos/falcon-correlate/issues/279
[cast]: https://docs.python.org/3/library/typing.html#typing.cast
[mutmut]: https://mutmut.readthedocs.io/
