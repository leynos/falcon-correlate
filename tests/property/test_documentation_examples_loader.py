"""Property tests for the published-example fence loader.

``tests/docs/test_documentation_examples_loader.py`` pins the marker contract
with named cases. Three rules hold over a wide input space, so they are stated
here as properties: a closing fence ends a block exactly when its run of the
fence character is at least as long as the opening run, blank lines between a
marker and its fence never change what is loaded, and a body reaches the reader
exactly as published.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.documentation_examples import DocumentationExampleError, parse_document

# Both CommonMark fence characters behave alike, so the properties run against
# either rather than assuming backticks.
_FENCE_CHARACTERS = st.sampled_from("`~")

# A body may hold any character except the two that fence it and the three
# CommonMark line endings that end its line.
_BODY_TEXT = st.text(
    alphabet=st.characters(blacklist_characters="`~\r\n"),
    max_size=40,
)


def _marked_document(opening: str, body: str, closing: str, gap: int = 0) -> str:
    """Return a document holding one marked example built from the parts.

    Returns
    -------
    str
        A Markdown document whose single example holds ``body`` exactly.
    """
    blank_lines = "\n" * gap
    return f"<!-- tested-example: sample -->\n{blank_lines}{opening}\n{body}{closing}"


@settings(max_examples=100, deadline=None)
@given(
    opening_length=st.integers(min_value=3, max_value=10),
    closing_length=st.integers(min_value=1, max_value=10),
    fence_character=_FENCE_CHARACTERS,
)
def test_a_closer_ends_a_block_exactly_when_it_is_not_shorter(
    opening_length: int, closing_length: int, fence_character: str
) -> None:
    """A run of the fence character closes a block iff it is at least as long."""
    document = _marked_document(
        f"{fence_character * opening_length}text",
        "body\n",
        f"{fence_character * closing_length}\n",
    )
    if closing_length >= opening_length:
        [example] = parse_document("doc.md", document)
        assert example.body == "body\n", (
            "a closer at least as long as the opener must end the example"
        )
    else:
        with pytest.raises(DocumentationExampleError, match="not terminated"):
            parse_document("doc.md", document)


@settings(max_examples=50, deadline=None)
@given(gap=st.integers(min_value=0, max_value=5), body=_BODY_TEXT)
def test_blank_lines_before_the_fence_do_not_change_the_example(
    gap: int, body: str
) -> None:
    """The marker pairs with its fence however many blank lines separate them."""
    document = _marked_document("```text", f"{body}\n", "```\n", gap=gap)
    [example] = parse_document("doc.md", document)
    assert (example.id, example.body, example.line) == (
        "sample",
        f"{body}\n",
        gap + 2,
    ), "blank lines must only move the fence, never change the example"


@settings(max_examples=100, deadline=None)
@given(body=_BODY_TEXT)
def test_a_body_reaches_the_reader_exactly_as_published(body: str) -> None:
    """Only Markdown line endings split lines, so a body survives unchanged."""
    document = _marked_document("```text", f"{body}\n", "```\n")
    [example] = parse_document("doc.md", document)
    assert example.body == f"{body}\n", (
        "the example body must reach the reader byte-for-byte"
    )
