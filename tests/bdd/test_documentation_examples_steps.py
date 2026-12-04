"""BDD steps that run the published README and user's guide examples.

The steps load each example through the shared loader in
``tests/documentation_examples.py``, so the scenarios exercise the shipped
document text rather than a copy of it.
"""

from __future__ import annotations

import typing as typ

from pytest_bdd import given, parsers, scenarios, then, when

from tests.documentation_examples import documented_example, run_example

if typ.TYPE_CHECKING:
    import subprocess
    from pathlib import Path

    from tests.documentation_examples import DocumentedExample

scenarios("documentation_examples.feature")


@given(
    parsers.parse('the published example "{identifier}"'),
    target_fixture="example",
)
def published_example(identifier: str) -> DocumentedExample:
    """Load the marked example the scenario names."""
    return documented_example(identifier)


@when("I run it in a fresh interpreter", target_fixture="result")
def run_published_example(
    example: DocumentedExample, tmp_path: Path
) -> subprocess.CompletedProcess[str]:
    """Run the example as a reader would, in a fresh interpreter."""
    return run_example(example, tmp_path)


@then("it exits successfully")
def exits_successfully(result: subprocess.CompletedProcess[str]) -> None:
    """Fail with the example's standard error when it exits non-zero."""
    assert result.returncode == 0, f"example failed:\n{result.stderr}"


@then(parsers.parse('it prints the output published as "{identifier}"'))
def prints_published_output(
    result: subprocess.CompletedProcess[str], identifier: str
) -> None:
    """Compare the example's standard output with its published output."""
    expected = documented_example(identifier).body
    assert result.stdout == expected, f"output differs from {identifier}"
