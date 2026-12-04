"""Verify every example published in falcon-correlate's user-facing documents.

Python examples run, exactly as published, in a fresh interpreter whose working
directory is an empty temporary directory. Every other fence is matched to the
check that verifies it, and a fence with no check fails the suite rather than
going untested. The loader and the marker contract live in
``tests/documentation_examples.py``.
"""

from __future__ import annotations

import ast
import re
import shlex
import textwrap
import tomllib
import typing as typ

import pytest

import falcon_correlate
from tests.documentation_examples import (
    DOCUMENTS,
    REPOSITORY_ROOT,
    DocumentedExample,
    documented_example,
    load_documented_examples,
    parse_document,
    read_document,
    run_example,
    unmarked_fences,
)

if typ.TYPE_CHECKING:
    from pathlib import Path

EXAMPLES = load_documented_examples()
PYTHON_EXAMPLES = [example for example in EXAMPLES if example.language == "python"]
OUTPUT_SUFFIX = "-output"
OUTPUT_LANGUAGES = frozenset({"text", "plaintext"})
INSTALL_LANGUAGES = frozenset({"bash", "shell"})
USERS_GUIDE = "docs/users-guide.md"
PYPROJECT = tomllib.loads((REPOSITORY_ROOT / "pyproject.toml").read_text("utf-8"))
PROJECT_NAME: str = PYPROJECT["project"]["name"]
PROJECT_VERSION: str = PYPROJECT["project"]["version"]
PROJECT_EXTRAS = frozenset(PYPROJECT["project"]["optional-dependencies"])
# Install commands may also name these third-party requirements, which the
# documents introduce alongside the package.
THIRD_PARTY_REQUIREMENTS = frozenset({"celery[redis]", "gunicorn", "uvicorn"})
INSTALLERS = (("python", "-m", "pip", "install"), ("uv", "add"))
# The requirement forms the documents may use: a name, optional extras, and an
# optional exact pin. Anything else, such as an empty pin, is malformed.
REQUIREMENT = re.compile(
    r"(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)"
    r"(?:\[(?P<extras>[a-z0-9_-]+(?:,[a-z0-9_-]+)*)\])?"
    r"(?:==(?P<pin>[0-9][A-Za-z0-9.+!-]*))?"
)
# README and user's guide install commands that must stay identical.
INSTALL_PAIRS = (
    ("readme-install-pip", "guide-install-pip"),
    ("readme-install-uv", "guide-install-uv"),
)
# These examples send HTTP requests to a placeholder host. They run with
# HTTPX's default transports replaced by an in-process echo, so the published
# text is executed verbatim without touching the network.
OFFLINE_HTTP_EXAMPLES = frozenset({
    "guide-httpx-wrapper",
    "guide-httpx-wrapper-options",
    "guide-httpx-async-wrapper",
    "guide-httpx-transport",
    "guide-httpx-async-transport",
})
OFFLINE_HTTP_PRELUDE = textwrap.dedent(
    """\
    import httpx as _httpx
    import httpx._client as _httpx_client


    def _echo_headers(request):
        return _httpx.Response(200, json={"headers": dict(request.headers)})


    class _OfflineTransport(_httpx.MockTransport):
        def __init__(self, *args, **kwargs):
            super().__init__(_echo_headers)


    _httpx.HTTPTransport = _httpx_client.HTTPTransport = _OfflineTransport
    _httpx.AsyncHTTPTransport = _httpx_client.AsyncHTTPTransport = _OfflineTransport
    """
)


# Written to standard error after an example's final statement, so its
# presence proves execution reached, and passed, the closing assert.
REACHED_END = "tested-example: reached the closing assert"
REACHED_END_EPILOGUE = f"\nimport sys as _sys\n_sys.stderr.write({REACHED_END!r})\n"


def _ends_with_outcome_assertion(code: str) -> bool:
    """Return whether ``code`` ends with a module-level ``assert``."""
    # An assert nested in a function, class, or branch may never execute, so
    # the outcome check must be the example's final top-level statement. The
    # epilogue then proves that the interpreter reached it.
    body = ast.parse(code).body
    return bool(body) and isinstance(body[-1], ast.Assert)


def _prelude_for(example: DocumentedExample) -> str:
    """Return the environment preparation the example needs, if any."""
    return OFFLINE_HTTP_PRELUDE if example.id in OFFLINE_HTTP_EXAMPLES else ""


def _located(example: DocumentedExample) -> str:
    """Return a diagnostic prefix naming the example and its location."""
    return f"{example.source}:{example.line}: {example.id}"


@pytest.mark.parametrize(
    "example", PYTHON_EXAMPLES, ids=[example.id for example in PYTHON_EXAMPLES]
)
def test_published_python_example_runs(
    example: DocumentedExample, tmp_path: Path
) -> None:
    """Each Python example runs cleanly and checks its own outcome."""
    assert _ends_with_outcome_assertion(example.body), (
        f"{_located(example)} does not end with a module-level outcome check"
    )
    result = run_example(
        example,
        tmp_path,
        prelude=_prelude_for(example),
        epilogue=REACHED_END_EPILOGUE,
    )
    assert result.returncode == 0, (
        f"{_located(example)} failed\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    assert REACHED_END in result.stderr, (
        f"{_located(example)} exited before its closing assert ran"
    )


OUTPUT_EXAMPLES = [
    example for example in EXAMPLES if example.id.endswith(OUTPUT_SUFFIX)
]


@pytest.mark.parametrize(
    "output", OUTPUT_EXAMPLES, ids=[example.id for example in OUTPUT_EXAMPLES]
)
def test_published_output_matches_its_example(
    output: DocumentedExample, tmp_path: Path
) -> None:
    """An ``<id>-output`` fence shows exactly what example ``<id>`` prints."""
    assert output.language in OUTPUT_LANGUAGES, (
        f"{_located(output)} should be a text or plaintext fence"
    )
    example = documented_example(output.id.removesuffix(OUTPUT_SUFFIX))
    result = run_example(example, tmp_path, prelude=_prelude_for(example))
    assert result.stdout == output.body, (
        f"{_located(output)}: output differs from {example.id}\n"
        f"printed:\n{result.stdout}"
    )


@pytest.mark.parametrize("document", DOCUMENTS)
def test_every_fence_is_marked(document: str) -> None:
    """Every fence in a published document is a tested example."""
    unmarked = unmarked_fences(document, read_document(document))
    assert not unmarked, f"fences without a tested-example marker: {unmarked}"


def test_every_published_example_has_a_check() -> None:
    """No fence may be published in a language that no check verifies."""
    unverified = [
        f"{_located(example)} ({example.language})"
        for example in EXAMPLES
        if example.language != "python"
        and example.language not in INSTALL_LANGUAGES
        and not (
            example.language in OUTPUT_LANGUAGES and example.id.endswith(OUTPUT_SUFFIX)
        )
    ]
    assert not unverified, f"examples without a check: {unverified}"


def test_offline_http_examples_are_published() -> None:
    """Every example granted the offline network still exists."""
    published = {example.id for example in PYTHON_EXAMPLES}
    stale = sorted(OFFLINE_HTTP_EXAMPLES - published)
    assert not stale, f"offline HTTP examples no longer published: {stale}"


def _install_commands(example: DocumentedExample) -> list[list[str]]:
    """Return the shell words of each command line in an install example."""
    commands = []
    for line in example.body.splitlines():
        words = shlex.split(line, comments=True)
        if words:
            commands.append(words)
    return commands


def _requirement_problem(requirement: str) -> str | None:
    """Describe why ``requirement`` is not a valid documented install target."""
    if requirement in THIRD_PARTY_REQUIREMENTS:
        return None
    match = REQUIREMENT.fullmatch(requirement)
    if match is None:
        return f"{requirement!r} is not a well-formed requirement"
    if match["name"] != PROJECT_NAME:
        return f"{requirement!r} is not {PROJECT_NAME} or an allowed requirement"
    pin, extras = match["pin"], match["extras"] or ""
    unknown = set(filter(None, extras.split(","))) - PROJECT_EXTRAS
    if unknown:
        return f"{requirement!r} names unknown extras {sorted(unknown)}"
    if pin and pin != PROJECT_VERSION:
        return f"{requirement!r} pins {pin}, not {PROJECT_VERSION}"
    return None


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        pytest.param("x = 1\nassert x == 1\n", True, id="module-level"),
        pytest.param("assert True\nx = 1\n", False, id="not-final"),
        pytest.param("def unused():\n    assert False\n", False, id="in-function"),
        pytest.param("if False:\n    assert True\n", False, id="in-branch"),
        pytest.param("class C:\n    assert True\n", False, id="in-class"),
    ],
)
def test_only_a_closing_module_level_assert_counts_as_an_outcome_check(
    code: str, *, expected: bool
) -> None:
    """An assert that might never run does not prove an example's outcome."""
    assert _ends_with_outcome_assertion(code) is expected, code


def test_an_early_exit_is_caught_before_the_closing_assert(tmp_path: Path) -> None:
    """An example that exits early never reaches the end-of-example marker."""
    [example] = parse_document(
        "doc.md",
        "<!-- tested-example: early-exit -->\n"
        "```python\nraise SystemExit(0)\nassert False\n```\n",
    )
    result = run_example(example, tmp_path, epilogue=REACHED_END_EPILOGUE)
    assert result.returncode == 0, result.stderr
    assert REACHED_END not in result.stderr, "an early exit must be detected"


@pytest.mark.parametrize(
    ("requirement", "problem"),
    [
        pytest.param(PROJECT_NAME, None, id="unpinned"),
        pytest.param(f"{PROJECT_NAME}[httpx,celery]", None, id="extras"),
        pytest.param(f"{PROJECT_NAME}=={PROJECT_VERSION}", None, id="pinned"),
        pytest.param(f"{PROJECT_NAME}==", "not a well-formed", id="empty-pin"),
        pytest.param(f"{PROJECT_NAME}[httpx", "not a well-formed", id="open-extras"),
        pytest.param(f"{PROJECT_NAME}==0.0.1", "pins 0.0.1", id="wrong-pin"),
        pytest.param(f"{PROJECT_NAME}[nope]", "unknown extras", id="unknown-extra"),
        pytest.param("requests", "is not", id="other-project"),
    ],
)
def test_requirement_validation(requirement: str, problem: str | None) -> None:
    """Requirements are well-formed before their name, extras, and pin count."""
    found = _requirement_problem(requirement)
    if problem is None:
        assert found is None, found
    else:
        assert found is not None, f"{requirement!r} should be rejected"
        assert problem in found, found


INSTALL_EXAMPLES = [
    example for example in EXAMPLES if example.language in INSTALL_LANGUAGES
]


@pytest.mark.parametrize(
    "example", INSTALL_EXAMPLES, ids=[example.id for example in INSTALL_EXAMPLES]
)
def test_install_commands_install_this_project(example: DocumentedExample) -> None:
    """Each shell fence installs this project, its real extras, or a known peer."""
    commands = _install_commands(example)
    assert commands, f"{_located(example)} holds no command"
    for words in commands:
        installer = next(
            (prefix for prefix in INSTALLERS if tuple(words[: len(prefix)]) == prefix),
            None,
        )
        assert installer is not None, f"{_located(example)}: unexpected {words}"
        requirements = words[len(installer) :]
        assert requirements, f"{_located(example)}: {words} installs nothing"
        problems = list(filter(None, map(_requirement_problem, requirements)))
        assert not problems, f"{_located(example)}: {problems}"


@pytest.mark.parametrize(("readme_id", "guide_id"), INSTALL_PAIRS)
def test_readme_and_guide_install_commands_agree(readme_id: str, guide_id: str) -> None:
    """The README and the user's guide give the same install command."""
    assert documented_example(readme_id).body == documented_example(guide_id).body, (
        f"{readme_id} and {guide_id} disagree"
    )


def test_migration_guide_pins_this_release() -> None:
    """The migration guide's install command pins the release it describes."""
    pin = f"{PROJECT_NAME}=={PROJECT_VERSION}"
    commands = _install_commands(documented_example("migration-install"))
    assert commands == [["python", "-m", "pip", "install", pin]], (
        f"migration-install should pip-install exactly {pin}"
    )


def test_every_root_export_is_documented_in_the_users_guide() -> None:
    """Each name exported from the package root appears in the user's guide."""
    guide = read_document(USERS_GUIDE)
    # Match whole identifiers, so a name found only inside a longer one, such
    # as ``Foo`` inside ``FooBar``, does not count as documented.
    missing = sorted(
        name
        for name in falcon_correlate.__all__
        if re.search(rf"\b{re.escape(name)}\b", guide) is None
    )
    assert not missing, f"root exports missing from {USERS_GUIDE}: {missing}"
