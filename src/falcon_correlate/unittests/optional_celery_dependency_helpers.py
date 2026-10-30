"""Validate test-suite behaviour when the optional Celery dependency is absent.

Celery support is optional for library consumers, but this repository installs
Celery in the normal development environment so the integration tests can run.
These tests exercise the missing-dependency path without uninstalling Celery by
launching child Python processes with a temporary ``sitecustomize.py`` import
hook that blocks only ``celery`` and ``celery.*``.

The subprocess boundary matters because the Celery test modules guard their
Celery imports and mark themselves ``pytest.mark.skipif`` when Celery is
missing. Running pytest in a child process verifies the same behaviour a
downstream test suite would see: every Celery-dependent unit and
Behaviour-Driven Development (BDD) step test is skipped, while non-Celery
tests continue to run.

Compile-time validation strategy
---------------------------------
This project does not use Rust-style ``trybuild`` tests. Compile-time
correctness is validated by two complementary mechanisms:

1. **Static type checking** — ``make typecheck`` runs ``ty check`` over the entire
   source tree, including this module, and must report zero errors before
   merge.

2. **Import-time subprocess tests** —
   ``test_package_and_celery_module_import_without_celery`` launches child
   Python processes and asserts that ``falcon_correlate`` and
   ``falcon_correlate.celery`` import without error under Celery-blocked
   conditions, covering the import path that would raise at collection time in
   a downstream test suite.
"""

from __future__ import annotations

import os
import re
import subprocess  # ruff: ignore[suspicious-subprocess-import] - tests intentionally spawn isolated Python subprocesses.
import sys
import tempfile
import typing as typ
from pathlib import Path

import pytest

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_CELERY_TEST_GLOBS = (
    "src/falcon_correlate/unittests/test_celery_*.py",
    "tests/bdd/test_celery_*_steps.py",
)
# These tests use signal doubles or direct helper calls and deliberately remain
# runnable without the optional Celery package, so they do not belong in the
# blocked-dependency run.
_CELERY_INDEPENDENT_TEST_MODULES = frozenset(
    {
        "test_celery_diagnostics.py",
        "test_celery_worker_cleanup.py",
    },
)
_MINIMUM_CELERY_TEST_MODULE_COUNT = 6
_PYTEST_DURATION_PATTERN = re.compile(
    r"\d+\.\d+s(?: \(\d+:\d{2}:\d{2}\))?",
)
_PYTEST_PROGRESS_PATTERN = re.compile(
    r"^(?P<progress>[.s]+)\s+\[100%\]$",
    re.MULTILINE,
)
_CELERY_BLOCKED_PYTEST_TIMEOUT_SECONDS = 120
_PYTEST_ENVIRONMENT_PREFIX = "PYTEST_"

pytestmark = pytest.mark.timeout(_CELERY_BLOCKED_PYTEST_TIMEOUT_SECONDS)


def _find_project_root(start: Path) -> Path:
    """Return the nearest ancestor containing the repository project marker.

    Returns
    -------
    Path
        The nearest ancestor containing ``pyproject.toml``.

    Raises
    ------
    FileNotFoundError
        If no ancestor of ``start`` contains ``pyproject.toml``.

    """
    start_dir = start.resolve().parent if start.is_file() else start.resolve()
    for candidate in (start_dir, *start_dir.parents):
        if (candidate / "pyproject.toml").is_file():
            return candidate
    msg = f"no ancestor containing pyproject.toml was found for {start}"
    raise FileNotFoundError(msg)


_PROJECT_ROOT = _find_project_root(Path(__file__))


class _PytestRun(typ.NamedTuple):
    """Captured child pytest result and expected skip output."""

    result: subprocess.CompletedProcess[str]
    normalized_stdout: str
    expected_stdout: str


def _write_celery_import_blocker(sitecustomize_dir: Path) -> Path:
    """Write a child-process hook that makes only Celery imports unavailable."""
    sitecustomize = sitecustomize_dir / "sitecustomize.py"
    sitecustomize.write_text(
        """
from __future__ import annotations

import importlib.abc
import importlib.machinery


class _BlockCeleryFinder(importlib.abc.MetaPathFinder):
    def find_spec(
        self,
        fullname: str,
        path: object | None,
        target: object | None = None,
    ) -> importlib.machinery.ModuleSpec | None:
        if fullname == "celery" or fullname.startswith("celery."):
            raise ModuleNotFoundError("No module named 'celery'", name=fullname)
        return None


import sys

sys.meta_path.insert(0, _BlockCeleryFinder())
""".lstrip(),
        encoding="utf-8",
    )
    return sitecustomize


def _write_child_sentinel_test(project_root: Path) -> Path:
    """Write a passing sentinel inside the child pytest root."""
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix="test_non_celery_sentinel_",
        suffix=".py",
        dir=project_root,
        delete=False,
    ) as sentinel:
        sentinel.write("def test_non_celery_suite_still_runs():\n    assert True\n")
        return Path(sentinel.name)


def _discover_celery_test_paths(project_root: Path) -> tuple[Path, ...]:
    """Return current Celery-dependent unit and BDD step modules."""
    paths = {
        path
        for pattern in _CELERY_TEST_GLOBS
        for path in project_root.glob(pattern)
        if path.is_file() and path.name not in _CELERY_INDEPENDENT_TEST_MODULES
    }
    return tuple(sorted(paths))


def _pythonpath_with_import_blocker(
    sitecustomize_dir: Path,
    environ: cabc.Mapping[str, str],
) -> str:
    """Return a PYTHONPATH with the import blocker taking precedence."""
    existing_pythonpath = environ.get("PYTHONPATH")
    paths = [str(sitecustomize_dir)]
    if existing_pythonpath:
        paths.append(existing_pythonpath)
    return os.pathsep.join(paths)


def _blocked_celery_environment(
    sitecustomize_dir: Path,
    environ: cabc.Mapping[str, str],
) -> dict[str, str]:
    """Build an isolated pytest environment with the Celery import blocker first."""
    return _child_environment(environ) | {
        "PYTHONPATH": _pythonpath_with_import_blocker(sitecustomize_dir, environ),
        # Pytest wraps its progress line to the terminal width. A fixed, wide
        # width keeps the expected skip-count snapshot on a single line.
        "COLUMNS": "1000",
    }


def _child_environment(environ: cabc.Mapping[str, str]) -> dict[str, str]:
    """Return a child environment without pytest's inherited control variables."""
    return {
        key: value
        for key, value in environ.items()
        if not key.startswith(_PYTEST_ENVIRONMENT_PREFIX)
    }


def _partial_output_text(output: str | bytes | None) -> str:
    """Decode any partial output captured before a child timeout."""
    match output:
        case None:
            return ""
        case bytes():
            return output.decode(errors="replace")
        case str():
            return output


def _run_python(
    environ: cabc.Mapping[str, str],
    cwd: Path,
    *args: str,
    phase: str,
) -> subprocess.CompletedProcess[str]:
    """Run a fresh Python child with captured output and the shared timeout."""
    child_environment = _child_environment(environ)
    command = [sys.executable, *args]
    try:
        return subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] -- fixed child interpreter and arguments.
            command,
            check=False,
            cwd=cwd,
            env=child_environment,
            text=True,
            capture_output=True,
            timeout=_CELERY_BLOCKED_PYTEST_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        msg = (
            f"{phase} child process timed out.\n"
            f"Command: {exc.cmd!r}\n"
            f"Timeout: {exc.timeout} seconds\n"
            f"stdout:\n{_partial_output_text(exc.stdout)}\n"
            f"stderr:\n{_partial_output_text(exc.stderr)}"
        )
        raise AssertionError(msg) from exc


def _relative_paths(paths: cabc.Iterable[Path], project_root: Path) -> tuple[str, ...]:
    """Return paths relative to the repository root for subprocess pytest."""
    return tuple(str(path.relative_to(project_root)) for path in paths)


def _normalize_pytest_output(output: str) -> str:
    """Redact nondeterministic pytest duration fields from quiet output."""
    normalized_progress = _PYTEST_PROGRESS_PATTERN.sub(
        r"\g<progress> [100%]",
        output.strip(),
    )
    return _PYTEST_DURATION_PATTERN.sub("<duration>", normalized_progress)


def _count_collected_test_items(
    sitecustomize_dir: Path,
    paths: cabc.Iterable[Path],
    project_root: Path,
) -> int:
    """Return how many test items the blocked child collects from ``paths``."""
    result = _run_python(
        _blocked_celery_environment(sitecustomize_dir, os.environ),
        project_root,
        "-m",
        "pytest",
        "--collect-only",
        "-q",
        "-n=0",
        "--color=no",
        *_relative_paths(paths, project_root),
        phase="collection",
    )
    collected_count = 0
    failure_reason = ""
    if result.returncode != 0:
        failure_reason = "child command failed"
    else:
        collected_count = sum(1 for line in result.stdout.splitlines() if "::" in line)
        if collected_count == 0:
            failure_reason = "no test items were collected"

    if failure_reason:
        msg = (
            f"Pytest collection failed: {failure_reason}.\n"
            f"Exit code: {result.returncode}\n"
            f"stdout:\n{result.stdout}\n"
            f"stderr:\n{result.stderr}"
        )
        raise AssertionError(msg)
    return collected_count


def _run_celery_tests_with_celery_blocked(
    sitecustomize_dir: Path,
    sentinel_test: Path,
    celery_test_paths: tuple[Path, ...],
    project_root: Path,
) -> _PytestRun:
    """Run selected Celery tests in a child process with Celery unavailable."""
    # Force plain output so the captured snapshot is deterministic regardless
    # of an ambient ``FORCE_COLOR``/``PY_COLORS`` that would otherwise make the
    # child emit ANSI escapes the normaliser cannot strip.
    result = _run_python(
        _blocked_celery_environment(sitecustomize_dir, os.environ),
        project_root,
        "-m",
        "pytest",
        "-q",
        # The parent suite may use xdist.  This nested assertion suite is
        # deliberately serial so it does not multiply the worker count.
        "-n=0",
        "--color=no",
        *_relative_paths((sentinel_test,), project_root),
        *_relative_paths(celery_test_paths, project_root),
        phase="blocked execution",
    )
    # Build the expected snapshot from the child's own collection rather than a
    # bare literal. Each Celery module imports cleanly but marks itself
    # ``pytest.mark.skipif`` when Celery is absent, so every collected item
    # skips at setup and emits one ``s`` marker. The passing sentinel emits the
    # leading ``.``; the remaining markers and skip count are the number of
    # collected Celery items.
    skipped_count = _count_collected_test_items(
        sitecustomize_dir,
        celery_test_paths,
        project_root,
    )
    progress = "." + "s" * skipped_count
    expected_stdout = (
        f"{progress} [100%]\n1 passed, {skipped_count} skipped in <duration>"
    )
    return _PytestRun(
        result=result,
        normalized_stdout=_normalize_pytest_output(result.stdout),
        expected_stdout=expected_stdout,
    )
