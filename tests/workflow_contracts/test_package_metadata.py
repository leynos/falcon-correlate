"""Contract for the package metadata that PyPI validates on upload.

PyPI rejects an upload whose core metadata names a classifier outside the
official Trove list, and the ``uv_build`` backend does not check classifiers
when it builds the distributions. The ``v0.2.0`` release run failed at the
upload step for exactly this reason, after the build, attestation and draft
release had already succeeded. This module checks the classifiers declared in
``pyproject.toml`` against the ``trove-classifiers`` package, the list PyPI
itself validates against, so an invalid classifier fails the test suite before
a tag is pushed.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from trove_classifiers import classifiers as valid_classifiers
from trove_classifiers import deprecated_classifiers

_PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"
_PROJECT = tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))["project"]
_CLASSIFIERS: list[str] = _PROJECT.get("classifiers", [])


def test_classifiers_are_declared() -> None:
    """The project declares classifiers, so the validity check is not vacuous."""
    assert _CLASSIFIERS, "pyproject.toml should declare [project].classifiers"


def test_every_classifier_is_accepted_by_pypi() -> None:
    """Each declared classifier is on the official, current Trove list."""
    unknown = sorted(set(_CLASSIFIERS) - valid_classifiers)
    assert not unknown, f"PyPI would reject these classifiers: {unknown}"
    deprecated = sorted(set(_CLASSIFIERS) & deprecated_classifiers.keys())
    assert not deprecated, f"these classifiers are deprecated: {deprecated}"


def test_classifiers_are_unique() -> None:
    """No classifier is declared twice."""
    assert len(_CLASSIFIERS) == len(set(_CLASSIFIERS)), "duplicate classifiers"
