"""Contract for the Makefile environment used by Git-sourced tools.

``GIT_SOURCE_ENV`` prefixes the commands that run tools installed from public
Git sources, such as df12-pylint and the typos configuration builder. It
prepends the system directories to the inherited ``PATH``. An inherited entry
such as ``/mnt/c/Program Files (x86)/...`` on WSL contains parentheses, so an
unquoted assignment breaks the shell command line with a syntax error before
the tool runs. These tests run the real assignment through ``make`` and the
shell with such a ``PATH``.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess  # ruff: ignore[suspicious-subprocess-import] - runs the project's own make.
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_MAKEFILE = _PROJECT_ROOT / "Makefile"
_PARENTHESIZED_ENTRY = "/nonexistent/Program Files (x86)/bin"
_PROBE_TARGET = "git-source-env-probe"
# Each variable below runs a Git-sourced tool, so each must apply the
# environment whose quoting the probe checks.
_GIT_SOURCED_TOOLS = ("CV005_CONTRACTS", "TYPOS_CONFIG_BUILDER", "DF12_PYLINT_TOOL")


def _run_probe(tmp_path: Path) -> subprocess.CompletedProcess[str]:
    """Print ``PATH`` through ``GIT_SOURCE_ENV`` under a parenthesized ``PATH``."""
    probe = tmp_path / "probe.mk"
    probe.write_text(
        f"{_PROBE_TARGET}:\n\t@$(GIT_SOURCE_ENV) printenv PATH\n", encoding="utf-8"
    )
    make = shutil.which("make")
    assert make is not None, "make must be available for this contract"
    environment = {
        **os.environ,
        "PATH": f"{_PARENTHESIZED_ENTRY}{os.pathsep}{os.environ['PATH']}",
    }
    return subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] fixed make invocation.
        [
            make,
            "--no-print-directory",
            "-f",
            str(_MAKEFILE),
            "-f",
            str(probe),
            _PROBE_TARGET,
        ],
        capture_output=True,
        check=False,
        cwd=_PROJECT_ROOT,
        env=environment,
        text=True,
    )


@pytest.mark.skipif(shutil.which("make") is None, reason="make is not installed")
def test_git_source_env_survives_parentheses_in_path(tmp_path: Path) -> None:
    """A ``PATH`` entry with parentheses reaches the tool intact."""
    result = _run_probe(tmp_path)
    assert result.returncode == 0, (
        f"GIT_SOURCE_ENV broke the shell command line:\n{result.stderr}"
    )
    entries = result.stdout.strip().split(os.pathsep)
    assert entries[:2] == ["/usr/bin", "/bin"], (
        "GIT_SOURCE_ENV must put the system directories first"
    )
    assert _PARENTHESIZED_ENTRY in entries, (
        "GIT_SOURCE_ENV must keep the inherited PATH entries intact"
    )


@pytest.mark.parametrize("variable", _GIT_SOURCED_TOOLS)
def test_git_sourced_tools_apply_the_environment(variable: str) -> None:
    """Every Git-sourced tool command starts with ``$(GIT_SOURCE_ENV)``."""
    makefile = _MAKEFILE.read_text(encoding="utf-8")
    pattern = rf"^{variable} = \$\(GIT_SOURCE_ENV\) "
    assert re.search(pattern, makefile, flags=re.MULTILINE), (
        f"{variable} must start with $(GIT_SOURCE_ENV)"
    )
