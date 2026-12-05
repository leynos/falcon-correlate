"""Contracts for the Makefile targets that validate package metadata."""

from __future__ import annotations

import re
import typing as typ
from pathlib import Path

from tests.test_makefile_ci_contract import (
    _recipe_tokens,
    _rule_prerequisites,
    _variable_tokens,
)

_MAKEFILE: typ.Final = Path(__file__).resolve().parents[1] / "Makefile"
_SCRIPT: typ.Final = "scripts/check_package_metadata.py"
_UV_RUN: typ.Final = ("$(UV_ENV)", "$(UV)", "run", "python", _SCRIPT)


def test_check_metadata_validates_the_source_in_the_dev_environment() -> None:
    """`check-metadata` runs the source check after syncing the dev group."""
    assert _rule_prerequisites("check-metadata") == ("build",), (
        "check-metadata must sync the locked dev environment first"
    )
    assert _recipe_tokens("check-metadata") == ((*_UV_RUN, "source"),), (
        "check-metadata must run the script's source command through uv"
    )


def test_check_dist_metadata_validates_the_built_artefacts() -> None:
    """`check-dist-metadata` runs the dist check on the configurable DIST_DIR."""
    assert _rule_prerequisites("check-dist-metadata") == ("build",), (
        "check-dist-metadata must sync the locked dev environment first"
    )
    assert _recipe_tokens("check-dist-metadata") == (
        (*_UV_RUN, "dist", "$(DIST_DIR)"),
    ), "check-dist-metadata must run the script's dist command on DIST_DIR"
    assert _variable_tokens("DIST_DIR") == ("dist",), (
        "DIST_DIR must default to the directory that `make build-release` fills"
    )


def test_lint_depends_on_check_metadata() -> None:
    """A classifier PyPI would reject must fail `make lint`."""
    assert "check-metadata" in _rule_prerequisites("lint"), (
        "lint must depend on check-metadata"
    )


def test_metadata_targets_are_declared_phony() -> None:
    """A file named like a metadata target must not make it look up to date."""
    text = _MAKEFILE.read_text(encoding="utf-8")
    declared = re.findall(r"^\.PHONY:((?:.*\\\n)*.*)$", text, re.MULTILINE)
    names = " ".join(declared).replace("\\\n", " ").split()
    for target in ("check-metadata", "check-dist-metadata"):
        assert target in names, f"{target} must be a .PHONY target"
