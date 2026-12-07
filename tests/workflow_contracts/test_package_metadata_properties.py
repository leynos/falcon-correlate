"""Property tests for the PyPI classifier checker's invariants.

``tests/workflow_contracts/test_package_metadata.py`` pins named examples.
These properties generalize them over generated inputs:

- ``classifier_problems`` is silent exactly when every classifier is valid and
  unique, and otherwise reports each duplicate, deprecated, or unknown name
  once;
- ``metadata_classifiers`` returns only ``Classifier`` header values, in file
  order, whether or not a header is folded, and ignores lookalike body text;
  and
- ``find_distributions`` returns each distribution once, sorted, however the
  same files and directories are repeated on the command line.
"""

from __future__ import annotations

import collections
import tempfile
import typing as typ
from pathlib import Path

import trove_classifiers
from hypothesis import given, settings
from hypothesis import strategies as st

from scripts.check_package_metadata import (
    classifier_problems,
    find_distributions,
    metadata_classifiers,
)

if typ.TYPE_CHECKING:
    import random

_VALID = sorted(trove_classifiers.classifiers)
_DEPRECATED = sorted(trove_classifiers.deprecated_classifiers)
# Header-safe text: no line breaks, and no edge whitespace that parsing trims.
_HEADER_TEXT = (
    st
    .text(
        alphabet=st.characters(min_codepoint=0x21, max_codepoint=0x7E) | st.just(" "),
        min_size=1,
        max_size=40,
    )
    .map(str.strip)
    .filter(bool)
)
_UNKNOWN = _HEADER_TEXT.filter(
    lambda name: (
        name not in trove_classifiers.classifiers
        and name not in trove_classifiers.deprecated_classifiers
    )
)
_CLASSIFIER = st.one_of(st.sampled_from(_VALID), st.sampled_from(_DEPRECATED), _UNKNOWN)
_DISTRIBUTION_NAMES = st.sampled_from([
    "a-1.0-py3-none-any.whl",
    "b-2.0.tar.gz",
    "nested/c-3.0-py3-none-any.whl",
])


def _expected_diagnostics(names: list[str]) -> collections.Counter[str]:
    """Return the diagnostic prefix expected for each name and category."""
    counts = collections.Counter(names)
    expected: collections.Counter[str] = collections.Counter()
    for name, count in counts.items():
        if count > 1:
            expected[f"duplicate classifier {name!r}"] += 1
        if name in trove_classifiers.deprecated_classifiers:
            expected[f"deprecated classifier {name!r}"] += 1
        elif name not in trove_classifiers.classifiers:
            expected[f"unknown classifier {name!r}"] += 1
    return expected


@given(st.lists(_CLASSIFIER, max_size=12))
def test_classifier_problems_reports_each_bad_name_once(names: list[str]) -> None:
    """Exactly one diagnostic per category that applies to each distinct name.

    A duplicated deprecated or unknown name therefore yields two diagnostics:
    one for the duplicate and one for the vocabulary problem.
    """
    expected = _expected_diagnostics(names)
    problems = classifier_problems(names)

    # A key matches only when followed by its separator, so ``'a'`` never
    # matches a diagnostic about ``'a b'``.
    reported = collections.Counter(
        key
        for key in expected
        for problem in problems
        if problem.startswith(key) and problem[len(key) : len(key) + 1] in {" ", ";"}
    )
    message = f"expected {dict(expected)}, got {problems}"
    assert len(problems) == sum(expected.values()), message
    assert reported == expected, message


@given(
    values=st.lists(st.sampled_from(_VALID) | _HEADER_TEXT, max_size=8),
    fold=st.booleans(),
    body=st.lists(_HEADER_TEXT, max_size=4),
)
def test_metadata_classifiers_returns_header_values_in_order(
    values: list[str], *, fold: bool, body: list[str]
) -> None:
    """Header values come back in order; folding and body text change nothing."""
    # Folding replaces a space with a line break plus that space, which the
    # parser must undo to recover the original value.
    rendered = [value.replace(" ", "\n ", 1) if fold else value for value in values]
    headers = ["Metadata-Version: 2.4", "Name: pkg", "Version: 0.1"]
    headers += [f"Classifier: {value}" for value in rendered]
    lookalikes = [f"Classifier: {line}" for line in body]
    text = "\n".join(headers) + "\n\n" + "\n".join(lookalikes) + "\n"

    message = f"expected {values} from headers only"
    assert metadata_classifiers(text) == values, message


@settings(max_examples=50)
@given(
    names=st.sets(_DISTRIBUTION_NAMES, min_size=1),
    repeats=st.integers(min_value=1, max_value=3),
    include_directory=st.booleans(),
    shuffler=st.randoms(use_true_random=False),
)
def test_find_distributions_is_sorted_and_unique(
    names: set[str],
    repeats: int,
    *,
    include_directory: bool,
    shuffler: random.Random,
) -> None:
    """Repeated files and directories, in any order, yield each file once, sorted."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        files = []
        for name in names:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"")
            files.append(path)
        arguments = files * repeats + ([root] * repeats if include_directory else [])
        # Unsorted input, so first-seen de-duplication alone cannot pass.
        shuffler.shuffle(arguments)

        found = find_distributions(arguments)

        expected = sorted(set(files))
        assert found == expected, f"expected {expected}, got {found}"
