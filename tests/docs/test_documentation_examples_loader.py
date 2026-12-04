"""Contracts for the published-example fence loader.

``tests/documentation_examples.py`` reads the README and the guides, pairs each
``<!-- tested-example: id -->`` marker with the fenced block beneath it, and
runs Python examples in a fresh interpreter. ``test_documentation_examples.py``
trusts that loader to see every example exactly as a reader does, so this
module pins the loader's own rules with named cases:

- marked fences keep their order, language, opening line, and exact body;
- blank lines may separate a marker from its fence, but prose may not;
- a fence closes only on a bare run of its own character at least as long as
  the opener, and a backtick opener cannot carry backticks in its info string;
- every breach of the marker contract, and every unmarked fence, is reported
  with its document and line rather than skipped; and
- ``run_example`` runs a prelude before, and an epilogue after, the verbatim
  published body.

``tests/property/test_documentation_examples_loader.py`` states the fence
closing, blank-line, and body-preservation rules as Hypothesis properties.
"""

from __future__ import annotations

import re
import typing as typ

import pytest

from tests.documentation_examples import (
    DocumentationExampleError,
    documented_example,
    load_documented_examples,
    parse_document,
    run_example,
    scan_document,
    unmarked_fences,
)

if typ.TYPE_CHECKING:
    from pathlib import Path


def test_examples_keep_their_order_and_exact_text() -> None:
    """Each marked fence, in either fence style, yields its exact body."""
    text = (
        "<!-- tested-example: first -->\n```python\nassert 1\n```\n"
        "Prose between examples.\n"
        "<!-- tested-example: second -->\n\n~~~text\nshown\n~~~\n"
    )
    examples = parse_document("doc.md", text)
    assert [(example.id, example.line) for example in examples] == [
        ("first", 2),
        ("second", 8),
    ], "examples must keep their order and opening line"
    assert [(example.language, example.body) for example in examples] == [
        ("python", "assert 1\n"),
        ("text", "shown\n"),
    ], "examples must keep their language and exact text"


def test_blank_lines_may_separate_a_marker_from_its_fence() -> None:
    """Formatters may insert blank lines, which do not break the pairing."""
    text = "<!-- tested-example: spaced -->\n\n\n```python\nassert 1\n```\n"
    [example] = parse_document("doc.md", text)
    assert example.id == "spaced", "blank lines must not detach a marker"


def test_a_longer_fence_can_quote_a_shorter_one() -> None:
    """A four-backtick fence stays open across a three-backtick line."""
    text = "<!-- tested-example: quoted -->\n````markdown\n```\n````\n"
    [example] = parse_document("doc.md", text)
    assert example.body == "```\n", "the quoted fence should stay in the body"


def test_an_inline_code_span_is_not_a_fence() -> None:
    """A backtick in a backtick opener's info string makes the line prose."""
    text = "Use ```python``` here.\n```python```\n"
    scan = scan_document("doc.md", text)
    assert (scan.examples, scan.unmarked) == ((), ()), (
        "an inline code span must not open a fence"
    )


def test_a_tilde_fence_may_carry_backticks_in_its_info_string() -> None:
    """Only a backtick fence restricts backticks in its info string."""
    text = "<!-- tested-example: tilde -->\n~~~text `quoted`\nshown\n~~~\n"
    [example] = parse_document("doc.md", text)
    assert example.language == "text `quoted`", "a tilde opener keeps its info"


def test_a_fence_line_with_an_info_string_stays_in_the_body() -> None:
    """Only a bare fence closes an example, as CommonMark requires."""
    text = "<!-- tested-example: nested -->\n```markdown\n```python\nx = 1\n```\n"
    [example] = parse_document("doc.md", text)
    assert example.body == "```python\nx = 1\n", (
        "the inner opening fence and its code should stay in the body"
    )


def _with_indented_closer(indent: str) -> str:
    """Return a one-line example whose only closer carries ``indent``."""
    return f"<!-- tested-example: indented -->\n```python\nx = 1\n{indent}```\n"


@pytest.mark.parametrize(
    "indent",
    [
        pytest.param("", id="column-0"),
        pytest.param(" ", id="one-space"),
        pytest.param("  ", id="two-spaces"),
        pytest.param("   ", id="three-spaces"),
    ],
)
def test_a_closer_indented_up_to_three_columns_closes(indent: str) -> None:
    """A closer may carry at most three columns of indentation."""
    [example] = parse_document("doc.md", _with_indented_closer(indent))
    assert example.body == "x = 1\n", "the indented closer must end the body"


@pytest.mark.parametrize(
    "indent",
    [
        pytest.param("    ", id="four-spaces"),
        pytest.param("     ", id="five-spaces"),
        pytest.param("\t", id="tab-counts-as-four"),
        pytest.param(" \t", id="space-then-tab-reaches-four"),
    ],
)
def test_a_closer_indented_four_columns_is_content(indent: str) -> None:
    """Four or more columns of indentation, tabs included, do not close."""
    with pytest.raises(
        DocumentationExampleError,
        match=re.escape("doc.md:2: fence is not terminated"),
    ):
        parse_document("doc.md", _with_indented_closer(indent))


@pytest.mark.parametrize(
    ("text", "diagnostic"),
    [
        pytest.param(
            "<!-- tested-example: gap -->\nProse.\n```python\nassert 1\n```\n",
            "doc.md:1: marker is not followed by a fence",
            id="marker-separated-by-text",
        ),
        pytest.param(
            "<!-- tested-example: nested -->\n  ```python\n  assert 1\n  ```\n",
            "doc.md:1: marker is not followed by a fence",
            id="marker-above-indented-fence",
        ),
        pytest.param(
            "Intro.\n<!-- tested-example: orphan -->\n",
            "doc.md:2: marker has no fence",
            id="marker-without-fence",
        ),
        pytest.param(
            "<!-- tested-example: open -->\n```python\nassert 1\n",
            "doc.md:2: fence is not terminated",
            id="unterminated-fence",
        ),
        pytest.param(
            "<!-- tested-example: bare -->\n```\nassert 1\n```\n",
            "doc.md:2: fence should declare a language",
            id="fence-without-language",
        ),
        pytest.param(
            "<!-- tested-example: Bad_Name -->\n```python\nassert 1\n```\n",
            "doc.md:1: invalid tested-example identifier 'Bad_Name'",
            id="invalid-identifier",
        ),
        pytest.param(
            "<!-- tested-example:missing-space -->\n```python\nassert 1\n```\n",
            "doc.md:1: malformed tested-example marker",
            id="malformed-marker",
        ),
        pytest.param(
            "<!-- tested-example: twice -->\n```python\nassert 1\n```\n"
            "<!-- tested-example: twice -->\n```python\nassert 2\n```\n",
            "doc.md:6: duplicate tested-example identifier 'twice'",
            id="duplicate-identifier",
        ),
    ],
)
def test_contract_breaches_report_their_location(text: str, diagnostic: str) -> None:
    """Each breach of the marker contract names the document and line."""
    with pytest.raises(DocumentationExampleError, match=re.escape(diagnostic)):
        parse_document("doc.md", text)


@pytest.mark.parametrize(
    ("text", "diagnostic"),
    [
        pytest.param(
            "```bash\nls\n```\n",
            "doc.md:1: fence is missing a tested-example marker",
            id="unmarked-backtick-fence",
        ),
        pytest.param(
            "~~~python\nassert 1\n~~~\n",
            "doc.md:1: fence is missing a tested-example marker",
            id="unmarked-tilde-fence",
        ),
        pytest.param(
            "- item\n\n  ```python\n  assert 1\n  ```\n",
            "doc.md:3: fence must start at column 0",
            id="indented-fence",
        ),
    ],
)
def test_unmarked_fences_are_reported(text: str, diagnostic: str) -> None:
    """A fence without a marker is reported rather than silently skipped."""
    assert unmarked_fences("doc.md", text) == [diagnostic], (
        "the unmarked fence must be reported with its location"
    )


def test_marker_text_inside_an_unmarked_fence_is_ignored() -> None:
    """A marker quoted inside an unmarked block is content, not a marker."""
    text = "````markdown\n<!-- tested-example: quoted -->\n```python\n```\n````\n"
    assert parse_document("doc.md", text) == [], "quoted markers must not count"
    assert len(unmarked_fences("doc.md", text)) == 1, "only the outer fence counts"


def test_published_identifiers_are_unique_across_documents() -> None:
    """Loading every document succeeds, so no identifier is reused."""
    identifiers = [example.id for example in load_documented_examples()]
    assert len(identifiers) == len(set(identifiers)), "identifiers must be unique"


def test_an_unknown_identifier_raises_key_error() -> None:
    """Asking for an unpublished example fails loudly."""
    with pytest.raises(KeyError, match="no-such-example"):
        documented_example("no-such-example")


def test_run_example_runs_the_prelude_before_the_body(tmp_path: Path) -> None:
    """The prelude prepares the namespace that the published body then uses."""
    [example] = parse_document(
        "doc.md",
        "<!-- tested-example: uses-prelude -->\n```python\nprint(GREETING)\n```\n",
    )
    result = run_example(example, tmp_path, prelude="GREETING = 'hello'\n")
    assert (result.returncode, result.stdout) == (0, "hello\n"), result.stderr


def test_run_example_runs_the_epilogue_after_the_body(tmp_path: Path) -> None:
    """The epilogue sees the namespace that the published body left behind."""
    [example] = parse_document(
        "doc.md",
        "<!-- tested-example: uses-epilogue -->\n```python\nvalue = 'done'\n```\n",
    )
    result = run_example(example, tmp_path, epilogue="\nprint(value)\n")
    assert (result.returncode, result.stdout) == (0, "done\n"), result.stderr
