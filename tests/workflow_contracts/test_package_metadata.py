"""Contract for the package metadata that PyPI validates on upload.

PyPI rejects an upload whose core metadata names a classifier outside the
official Trove list, and the ``uv_build`` backend does not check classifiers
when it builds the distributions. The first ``v0.2.0`` release run failed at
the upload step for exactly this reason (``Framework :: Falcon``), after the
build, attestation and draft release had succeeded. These tests exercise
``scripts/check_package_metadata.py``, which mirrors
leynos/agent-template-python#140, against synthetic archives, and check that
this repository's own ``pyproject.toml`` passes it.
"""

from __future__ import annotations

import tarfile
import typing as typ
import zipfile
from pathlib import Path

import pytest

from scripts.check_package_metadata import (
    app,
    classifier_problems,
    declared_classifiers,
    find_distributions,
)

if typ.TYPE_CHECKING:
    import collections.abc as cabc

VALID = ["Programming Language :: Python :: 3", "Topic :: Software Development"]
FALCON = "Framework :: Falcon"
# Deprecated upstream, with a documented replacement.
DEPRECATED = "Framework :: Django CMS :: 4.2"
REPLACEMENT = "Framework :: Django CMS :: 5.0"
# Artefact layout that ``actions/download-artifact`` produces under ``dist``.
NESTED_ARTEFACT_DIRECTORY = Path("wheels-pure")
ABSENT_PYPROJECT = Path("absent.toml")
REPO_PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def _metadata(classifiers: list[str]) -> str:
    """Render minimal core metadata carrying the given classifiers.

    Returns
    -------
    str
        Core metadata text with one ``Classifier`` header per name.
    """
    headers = ["Metadata-Version: 2.4", "Name: pkg", "Version: 0.1"]
    headers += [f"Classifier: {name}" for name in classifiers]
    return "\n".join(headers) + "\n\nLong description with Classifier: text.\n"


def _wheel(directory: Path, classifiers: list[str], name: str = "pkg-0.1") -> Path:
    """Write a synthetic wheel that carries the given classifiers.

    Returns
    -------
    pathlib.Path
        The wheel file.
    """
    path = directory / f"{name}-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as wheel:
        wheel.writestr(f"{name}.dist-info/METADATA", _metadata(classifiers))
    return path


def _sdist(directory: Path, classifiers: list[str], member: str = "PKG-INFO") -> Path:
    """Write a synthetic sdist whose top-level metadata file is ``member``.

    Returns
    -------
    pathlib.Path
        The source distribution.
    """
    path = directory / "pkg-0.1.tar.gz"
    source = directory / "metadata-source"
    source.write_text(_metadata(classifiers), encoding="utf-8")
    with tarfile.open(path, "w:gz") as sdist:
        sdist.add(source, arcname=f"pkg-0.1/{member}")
    source.unlink()
    return path


BUILDERS = {"wheel": _wheel, "sdist": _sdist}


def _pyproject(directory: Path, body: str) -> Path:
    """Write a ``pyproject.toml`` whose ``[project]`` table holds ``body``.

    Returns
    -------
    pathlib.Path
        The project file.
    """
    path = directory / "pyproject.toml"
    path.write_text(f'[project]\nname = "pkg"\n{body}\n', encoding="utf-8")
    return path


def _run(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, str, str]:
    """Run the CLI and capture its result.

    Returns
    -------
    tuple[int, str, str]
        Exit status, standard output, and standard error.
    """
    with pytest.raises(SystemExit) as exit_info:
        app(list(arguments))
    captured = capsys.readouterr()
    code = exit_info.value.code
    return code if isinstance(code, int) else 1, captured.out, captured.err


def test_valid_and_empty_classifiers_pass() -> None:
    """Valid, empty, and omitted classifier lists produce no diagnostics."""
    assert classifier_problems(VALID) == [], "valid classifiers must pass"
    assert classifier_problems([]) == [], "empty classifiers must pass"
    assert declared_classifiers({}) == [], "omitted classifiers must pass"


def test_unknown_classifier_is_reported() -> None:
    """``Framework :: Falcon`` is not a Trove classifier and must be named."""
    problems = classifier_problems([*VALID, FALCON])
    assert len(problems) == 1, f"expected one diagnostic, got {problems}"
    assert FALCON in problems[0], "diagnostic must name the classifier"
    assert "unknown" in problems[0], "diagnostic must say it is unknown"
    assert "trove-classifiers" in problems[0], "diagnostic must cite the vocabulary"


def test_deprecated_classifier_names_its_replacement() -> None:
    """A deprecated classifier is reported with the classifier to use instead."""
    (problem,) = classifier_problems([DEPRECATED])
    assert "deprecated" in problem, "diagnostic must say it is deprecated"
    assert REPLACEMENT in problem, "diagnostic must name the replacement"


def test_duplicate_classifiers_are_rejected() -> None:
    """A classifier declared twice is reported once as a duplicate."""
    (problem,) = classifier_problems([VALID[0], VALID[0]])
    assert "duplicate" in problem, "diagnostic must say it is a duplicate"
    assert VALID[0] in problem, "diagnostic must name the classifier"


def test_every_problem_is_reported() -> None:
    """Unknown, deprecated, and duplicate problems are all listed together."""
    problems = classifier_problems([FALCON, DEPRECATED, VALID[0], VALID[0]])
    assert len(problems) == 3, f"expected three diagnostics, got {problems}"


@pytest.mark.parametrize(
    ("body", "is_valid"),
    [
        ('classifiers = ["Programming Language :: Python :: 3"]', True),
        ("classifiers = []", True),
        ("", True),
        (f'classifiers = ["{FALCON}"]', False),
        ('classifiers = "not an array"', False),
    ],
    ids=["valid", "empty", "omitted", "falcon", "wrong-type"],
)
def test_source_command(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    body: str,
    *,
    is_valid: bool,
) -> None:
    """The ``source`` command exits non-zero only for invalid declarations."""
    pyproject = _pyproject(tmp_path, body)
    code, _, err = _run(capsys, "source", "--pyproject", str(pyproject))
    assert (code == 0) is is_valid, f"unexpected exit status {code}: {err}"
    if not is_valid:
        assert str(pyproject) in err, "diagnostic must name the pyproject path"


def test_source_command_skips_dynamic_classifiers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Dynamic classifiers are left to the artefact check, even when invalid."""
    pyproject = _pyproject(
        tmp_path, f'dynamic = ["classifiers"]\nclassifiers = ["{FALCON}"]'
    )
    code, out, _ = _run(capsys, "source", "--pyproject", str(pyproject))
    assert code == 0, "dynamic classifiers must not fail the source check"
    assert "dynamic" in out, "the skip must be reported"


def test_source_command_rejects_unreadable_pyproject(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing project file fails rather than passing silently."""
    code, _, err = _run(
        capsys, "source", "--pyproject", str(tmp_path / ABSENT_PYPROJECT)
    )
    assert code == 1, "a missing pyproject.toml must fail"
    assert "cannot read" in err, "the diagnostic must explain the failure"


@pytest.mark.parametrize("kind", ["wheel", "sdist"])
def test_dist_command_accepts_valid_metadata(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    """Valid shipped classifiers pass for both distribution formats."""
    path = BUILDERS[kind](tmp_path, VALID)
    code, _, err = _run(capsys, "dist", str(path))
    assert code == 0, f"valid metadata must pass: {err}"


@pytest.mark.parametrize("kind", ["wheel", "sdist"])
def test_dist_command_rejects_invalid_metadata(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    """``Framework :: Falcon`` in built metadata fails, naming the artefact."""
    path = BUILDERS[kind](tmp_path, [*VALID, FALCON])
    code, _, err = _run(capsys, "dist", str(path))
    assert code == 1, "invalid built metadata must fail"
    assert path.name in err, "diagnostic must name the artefact"
    assert FALCON in err, "diagnostic must name the classifier"


# A valid classifier folded across two header lines, as RFC 5322 allows.
FOLDED_VALID = "Programming Language ::\n Python :: 3"


@pytest.mark.parametrize("kind", ["wheel", "sdist"])
def test_dist_command_unfolds_folded_classifier_headers(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    """Folded headers are unfolded before the vocabulary and duplicate checks."""
    valid_dir, invalid_dir = tmp_path / "valid", tmp_path / "invalid"
    valid_dir.mkdir()
    invalid_dir.mkdir()
    valid = BUILDERS[kind](valid_dir, [FOLDED_VALID])
    code, _, err = _run(capsys, "dist", str(valid))
    assert code == 0, f"a folded valid classifier must pass: {err}"

    invalid = BUILDERS[kind](
        invalid_dir, [FOLDED_VALID, VALID[0], "Framework ::\n Falcon"]
    )
    err = _dist_failure(capsys, invalid, f"unknown classifier '{FALCON}'")
    assert f"duplicate classifier '{VALID[0]}'" in err, (
        f"a folded duplicate must be reported: {err}"
    )


def _dist_failure(
    capsys: pytest.CaptureFixture[str], target: Path, message: str
) -> str:
    """Run ``dist`` on ``target``, expecting exit status 1 and ``message``.

    Returns
    -------
    str
        Standard error, so a caller can assert further on the diagnostics.
    """
    code, _, err = _run(capsys, "dist", str(target))
    assert code == 1, f"{target.name} must fail the dist check"
    assert message in err, f"expected {message!r} in diagnostics: {err}"
    return err


def test_dist_command_searches_directories_recursively(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A directory is searched for every wheel and sdist beneath it."""
    # Only the nested artefact is invalid, so a non-recursive search passes.
    nested = tmp_path / NESTED_ARTEFACT_DIRECTORY
    nested.mkdir()
    _wheel(tmp_path, VALID)
    _sdist(nested, [FALCON])
    err = _dist_failure(
        capsys, tmp_path, f"pkg-0.1.tar.gz: unknown classifier '{FALCON}'"
    )
    assert "py3-none-any.whl" not in err, "the valid wheel must not be reported"


def test_dist_command_fails_when_nothing_is_found(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An empty directory fails so a missing build cannot pass the gate."""
    _dist_failure(capsys, tmp_path, "no wheels or source distributions")


@pytest.mark.parametrize(
    ("damage", "expected"),
    [
        pytest.param(lambda data: data[: len(data) // 2], "EOFError", id="truncated"),
        pytest.param(
            lambda data: data[:10] + bytes(len(data) - 10), "error", id="corrupt"
        ),
    ],
)
def test_dist_command_reports_damaged_sdists(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    damage: cabc.Callable[[bytes], bytes],
    expected: str,
) -> None:
    """A damaged sdist yields a diagnostic naming it, not a traceback."""
    path = _sdist(tmp_path, VALID)
    path.write_bytes(damage(path.read_bytes()))
    err = _dist_failure(capsys, path, "cannot read distribution metadata")
    assert path.name in err, f"the diagnostic must name {path.name}: {err}"
    assert expected in err, f"expected {expected!r} in the diagnostic: {err}"


def test_dist_command_fails_when_path_is_absent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing ``dist`` directory fails with a clear cause."""
    _dist_failure(capsys, tmp_path / "dist", "does not exist")


def test_dist_command_fails_when_metadata_file_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An archive without its metadata file fails instead of passing."""
    path = _sdist(tmp_path, VALID, member="README")
    _dist_failure(capsys, path, "cannot read distribution metadata")


def test_find_distributions_rejects_other_files(tmp_path: Path) -> None:
    """A file that is not a wheel or sdist is an error, not silently skipped."""
    other = tmp_path / "notes.txt"
    other.write_text("not a distribution", encoding="utf-8")
    with pytest.raises(ValueError, match="not a wheel"):
        find_distributions([other])


def test_repository_pyproject_classifiers_pass(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Accept the classifiers that falcon-correlate itself declares."""
    code, out, err = _run(capsys, "source", "--pyproject", str(REPO_PYPROJECT))
    assert code == 0, f"pyproject.toml classifiers must be valid: {err}"
    assert "valid" in out, "the success message must be reported"
