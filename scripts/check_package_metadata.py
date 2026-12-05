#!/usr/bin/env -S uv run python
# Python 3.12 is the support floor. Cyclopts follows docs/scripting-standards.md;
# the script is a development tool, so it runs in the locked dev environment.
# /// script
# requires-python = ">=3.12"
# dependencies = ["cyclopts>=4.25,<5", "trove-classifiers>=2025.1,<2027"]
# ///
"""Validate PyPI Trove classifiers before a release reaches the index.

PyPI checks classifiers only at upload, so a build, an install, and
``twine check --strict`` all pass for a project that the index then rejects.
This script validates classifiers against the ``trove-classifiers`` vocabulary
that the project's lockfile pins, so it needs no network access or credentials.

Run it inside the project's development environment so the locked vocabulary
is the one in use::

    uv run python scripts/check_package_metadata.py source
    uv run python scripts/check_package_metadata.py dist dist/

``source`` reads ``[project].classifiers`` from ``pyproject.toml``. ``dist``
reads the classifiers a wheel (``*.dist-info/METADATA``) or a source
distribution (``PKG-INFO``) actually ships, which also covers metadata that a
build backend supplies dynamically. It is a development tool, not a runtime
API of the shipped package. The design mirrors leynos/agent-template-python#140.
"""

from __future__ import annotations

import collections
import email.parser
import importlib.metadata
import re
import sys
import tarfile
import tomllib
import typing as typ
import zipfile
from pathlib import Path

import cyclopts
import trove_classifiers

if typ.TYPE_CHECKING:
    import collections.abc as cabc

app = cyclopts.App(help=__doc__)

WHEEL_METADATA_PATTERN = re.compile(r"[^/]+\.dist-info/METADATA")
SDIST_METADATA_PATTERN = re.compile(r"[^/]+/PKG-INFO")
DISTRIBUTION_SUFFIXES = (".whl", ".tar.gz")
HEADER_FOLD = re.compile(r"\r?\n(?=[ \t])")


def _vocabulary_problem(name: str) -> str | None:
    """Diagnose one classifier against the locked vocabulary.

    Returns
    -------
    str | None
        The diagnostic, or ``None`` when the classifier is valid.
    """
    # Deprecated names are absent from ``classifiers``: test them first.
    if name in trove_classifiers.deprecated_classifiers:
        replacements = trove_classifiers.deprecated_classifiers[name]
        advice = (
            "use " + " or ".join(repr(item) for item in replacements) + " instead"
            if replacements
            else "it has no replacement"
        )
        return f"deprecated classifier {name!r}; {advice}"
    if name not in trove_classifiers.classifiers:
        version = importlib.metadata.version("trove-classifiers")
        return f"unknown classifier {name!r} (not in trove-classifiers {version})"
    return None


def classifier_problems(classifiers: cabc.Sequence[str]) -> list[str]:
    """Validate classifiers against the locked Trove vocabulary.

    For example, ``classifier_problems(["Framework :: Falcon"])`` returns one
    diagnostic saying the classifier is unknown, whereas an empty sequence
    returns no diagnostics because declaring no classifiers is valid.

    Parameters
    ----------
    classifiers : collections.abc.Sequence[str]
        Classifier strings in declaration order.

    Returns
    -------
    list[str]
        One diagnostic per duplicate, deprecated, or unknown classifier; empty
        when every classifier is valid.
    """
    counts = collections.Counter(classifiers)
    duplicates = [
        f"duplicate classifier {name!r} (declared {count} times)"
        for name, count in counts.items()
        if count > 1
    ]
    vocabulary = (_vocabulary_problem(name) for name in counts)
    return duplicates + [problem for problem in vocabulary if problem is not None]


def metadata_classifiers(metadata_text: str) -> list[str]:
    """Extract the ``Classifier`` headers from core metadata text.

    Parameters
    ----------
    metadata_text : str
        The text of a ``METADATA`` or ``PKG-INFO`` file.

    Returns
    -------
    list[str]
        Every ``Classifier`` value, in file order. The default parser keeps the
        line breaks of folded headers, so they are removed here.
    """
    message = email.parser.HeaderParser().parsestr(metadata_text)
    values = message.get_all("Classifier", [])
    return [HEADER_FOLD.sub("", str(value)).strip() for value in values]


def _single_member(names: cabc.Iterable[str], pattern: re.Pattern[str]) -> str:
    """Pick the one archive member that matches the metadata pattern.

    Returns
    -------
    str
        The matching member name.

    Raises
    ------
    ValueError
        If no member, or more than one member, matches.
    """
    matches = [name for name in names if pattern.fullmatch(name)]
    if len(matches) != 1:
        message = f"expected one metadata file matching {pattern.pattern!r}, found "
        raise ValueError(message + str(len(matches)))
    return matches[0]


def read_wheel_metadata(path: Path) -> str:
    """Read ``*.dist-info/METADATA`` from a wheel without extracting it.

    Parameters
    ----------
    path : pathlib.Path
        The wheel to read.

    Returns
    -------
    str
        The text of the wheel's ``METADATA`` file.
    """
    with zipfile.ZipFile(path) as wheel:
        name = _single_member(wheel.namelist(), WHEEL_METADATA_PATTERN)
        return wheel.read(name).decode("utf-8")


def read_sdist_metadata(path: Path) -> str:
    """Read the top-level ``PKG-INFO`` from a source distribution.

    The archive is read in memory; no member is ever extracted to disk.

    Parameters
    ----------
    path : pathlib.Path
        The ``.tar.gz`` source distribution to read.

    Returns
    -------
    str
        The text of the sdist's top-level ``PKG-INFO`` file.
    """
    with tarfile.open(path, "r:gz") as sdist:
        files = {
            member.name: member for member in sdist.getmembers() if member.isfile()
        }
        extracted = sdist.extractfile(
            files[_single_member(files, SDIST_METADATA_PATTERN)]
        )
        # A regular file always opens; the guard satisfies the stub's Optional.
        return (extracted.read() if extracted else b"").decode("utf-8")


def _is_distribution(path: Path) -> bool:
    """Report whether ``path`` is a wheel or source distribution file."""
    return path.is_file() and path.name.endswith(DISTRIBUTION_SUFFIXES)


def _distributions_under(path: Path) -> cabc.Iterator[Path]:
    """Yield the distributions one path names; raise ``ValueError`` if none can."""
    if path.is_dir():
        yield from filter(_is_distribution, path.rglob("*"))
    elif _is_distribution(path):
        yield path
    else:
        reason = (
            "not a wheel, source distribution, or directory"
            if path.exists()
            else "does not exist"
        )
        message = f"{path}: {reason}"
        raise ValueError(message)


def find_distributions(paths: cabc.Iterable[Path]) -> list[Path]:
    """Resolve files and directories into distribution files to check.

    Directories are searched recursively, which suits both ``dist/`` and the
    per-artefact subdirectories that ``actions/download-artifact`` creates.

    Parameters
    ----------
    paths : collections.abc.Iterable[pathlib.Path]
        Distribution files and directories that contain them.

    Returns
    -------
    list[pathlib.Path]
        Sorted, de-duplicated wheels and source distributions.

    Raises
    ------
    ValueError
        If a path is neither a directory nor a wheel or sdist, or nothing is
        found to check.
    """
    found = {file for path in paths for file in _distributions_under(path)}
    if not found:
        message = "no wheels or source distributions found to check"
        raise ValueError(message)
    return sorted(found)


def distribution_problems(path: Path) -> list[str]:
    """Validate the classifiers shipped in one wheel or source distribution.

    Parameters
    ----------
    path : pathlib.Path
        A ``.whl`` or ``.tar.gz`` distribution.

    Returns
    -------
    list[str]
        Diagnostics prefixed with the artefact filename. An archive that is
        unreadable or lacks its metadata yields one diagnostic, never a pass.
    """
    reader = read_wheel_metadata if path.name.endswith(".whl") else read_sdist_metadata
    try:
        classifiers = metadata_classifiers(reader(path))
    except (
        OSError,
        ValueError,
        KeyError,
        zipfile.BadZipFile,
        tarfile.TarError,
    ) as error:
        return [f"{path.name}: cannot read distribution metadata: {error!r}"]
    return [f"{path.name}: {problem}" for problem in classifier_problems(classifiers)]


def _project_table(path: Path) -> dict[str, object]:
    """Load the ``[project]`` table of a ``pyproject.toml`` file.

    Returns
    -------
    dict[str, object]
        The table, or an empty mapping when the file has none.

    Raises
    ------
    ValueError
        If the file cannot be read or parsed.
    TypeError
        If ``project`` is not a table.
    """
    try:
        with path.open("rb") as handle:
            project = tomllib.load(handle).get("project", {})
    except (OSError, tomllib.TOMLDecodeError) as error:
        message = f"cannot read {path}: {error}"
        raise ValueError(message) from error
    if not isinstance(project, dict):
        message = "[project] must be a table"
        raise TypeError(message)
    return project


def declared_classifiers(project: cabc.Mapping[str, object]) -> list[str] | None:
    """Return the classifiers declared in ``[project]``.

    Parameters
    ----------
    project : collections.abc.Mapping[str, object]
        The parsed ``[project]`` table.

    Returns
    -------
    list[str] | None
        The declared classifiers (empty when omitted), or ``None`` when
        ``"classifiers"`` is listed in ``[project].dynamic`` and a build
        backend supplies them.

    Raises
    ------
    TypeError
        If ``classifiers`` is not an array of strings.
    """
    dynamic = project.get("dynamic", [])
    if isinstance(dynamic, list) and "classifiers" in dynamic:
        return None
    classifiers = project.get("classifiers", [])
    if not isinstance(classifiers, list) or not all(
        isinstance(item, str) for item in classifiers
    ):
        message = "[project].classifiers must be an array of strings"
        raise TypeError(message)
    return typ.cast("list[str]", classifiers)


def _fail(problems: cabc.Sequence[str]) -> typ.Never:
    """Print every diagnostic to standard error, then exit non-zero.

    Raises
    ------
    SystemExit
        Always, with status 1.
    """
    for problem in problems:
        print(problem, file=sys.stderr)
    print(
        f"{len(problems)} problem(s) found; PyPI would reject this metadata.",
        file=sys.stderr,
    )
    raise SystemExit(1)


@app.command(name="source")
def check_source(pyproject: Path = Path("pyproject.toml")) -> None:
    """Check the classifiers declared in ``pyproject.toml``.

    For example, ``uv run python scripts/check_package_metadata.py source``
    exits non-zero and names each unknown, deprecated, or duplicate classifier.
    Omitted or empty classifiers pass; classifiers listed in
    ``[project].dynamic`` are skipped here and covered by ``dist``.

    Parameters
    ----------
    pyproject : pathlib.Path, default=Path("pyproject.toml")
        The project file to read.
    """
    try:
        classifiers = declared_classifiers(_project_table(pyproject))
    except (ValueError, TypeError) as error:
        _fail([f"{pyproject}: {error}"])
    if classifiers is None:
        print(
            f"{pyproject}: classifiers are dynamic, so the source cannot be "
            "checked; the dist check covers the built artefacts."
        )
        return
    if problems := classifier_problems(classifiers):
        _fail([f"{pyproject}: {problem}" for problem in problems])
    print(f"{pyproject}: classifiers are valid.")


@app.command(name="dist")
def check_dist(paths: list[Path]) -> None:
    """Check the classifiers shipped in built wheels and source distributions.

    For example, ``uv run python scripts/check_package_metadata.py dist dist/``
    reads each wheel's ``METADATA`` and each sdist's ``PKG-INFO``, so metadata
    that a build backend filled in dynamically cannot bypass the check.

    Parameters
    ----------
    paths : list[pathlib.Path]
        Distribution files and directories searched recursively for them.
    """
    try:
        distributions = find_distributions(paths)
    except ValueError as error:
        _fail([str(error)])
    problems = [
        problem for path in distributions for problem in distribution_problems(path)
    ]
    if problems:
        _fail(problems)
    print(f"Checked classifiers in {len(distributions)} distribution(s): all valid.")


if __name__ == "__main__":
    app()
