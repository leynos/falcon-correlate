"""Contract for the Makefile environment used by Git-sourced tools.

``GIT_SOURCE_ENV`` prefixes the commands that run tools installed from public
Git sources, such as df12-pylint and the typos configuration builder. It
prepends the system directories to the inherited ``PATH``. An inherited entry
such as ``/mnt/c/Program Files (x86)/...`` on WSL contains parentheses, so an
unquoted assignment breaks the shell command line with a syntax error before
the tool runs. These tests run the real assignment through ``make`` and the
shell with such a ``PATH``, and ask Make to expand each Git-sourced tool command
to prove that it applies the environment.
"""

from __future__ import annotations

import os
import shutil
import subprocess  # ruff: ignore[suspicious-subprocess-import] - runs the project's own make.
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_MAKEFILE = _PROJECT_ROOT / "Makefile"
_PARENTHESIZED_ENTRY = "/nonexistent/Program Files (x86)/bin"
_PROBE_TARGET = "git-source-env-probe"
# ``git-source-env-expand-NAME`` prints the value Make expands ``NAME`` to,
# without running it, so the probe sees each command exactly as Make builds it.
_EXPAND_PREFIX = "git-source-env-expand-"
_PROBE_RULES = (
    f"{_PROBE_TARGET}:\n\t@$(GIT_SOURCE_ENV) printenv PATH\n"
    f"{_EXPAND_PREFIX}%:\n\t@$(info $($*))true\n"
)
# Each variable below runs a Git-sourced tool, so each must apply the
# environment whose quoting the probe checks.
_GIT_SOURCED_TOOLS = ("CV005_CONTRACTS", "TYPOS_CONFIG_BUILDER", "DF12_PYLINT_TOOL")

pytestmark = pytest.mark.skipif(
    shutil.which("make") is None, reason="make is not installed"
)


def _run_make(tmp_path: Path, *targets: str) -> subprocess.CompletedProcess[str]:
    """Run the probe ``targets`` against the Makefile under a parenthesized PATH."""
    probe = tmp_path / "probe.mk"
    probe.write_text(_PROBE_RULES, encoding="utf-8")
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
            *targets,
        ],
        capture_output=True,
        check=False,
        cwd=_PROJECT_ROOT,
        env=environment,
        text=True,
    )


def test_git_source_env_survives_parentheses_in_path(tmp_path: Path) -> None:
    """A ``PATH`` entry with parentheses reaches the tool intact."""
    result = _run_make(tmp_path, _PROBE_TARGET)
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
def test_git_sourced_tools_apply_the_environment(tmp_path: Path, variable: str) -> None:
    """Each Git-sourced tool command, as Make expands it, applies the environment."""
    result = _run_make(
        tmp_path, f"{_EXPAND_PREFIX}GIT_SOURCE_ENV", f"{_EXPAND_PREFIX}{variable}"
    )
    assert result.returncode == 0, result.stderr
    environment, command = result.stdout.splitlines()
    assert environment.startswith("GIT_CONFIG_COUNT=0 "), (
        f"the probe did not expand GIT_SOURCE_ENV: {environment!r}"
    )
    assert command.startswith(f"{environment} "), (
        f"{variable} must start with the expanded GIT_SOURCE_ENV"
    )
