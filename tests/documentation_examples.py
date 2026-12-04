r"""Load fenced examples from falcon-correlate's user-facing Markdown.

``docs/documentation-style-guide.md`` asks for every example in a user-facing
document to be tested as published. Each example sits beneath a
``<!-- tested-example: <id> -->`` marker, separated from its fence by nothing
but blank lines, and the tests load the published text through this module
rather than keeping copied fixtures. An example that drifts from the library
therefore fails the suite instead of misleading a reader.

``scan_document()`` enforces the marker contract: a malformed marker, a marker
with anything but blank lines between it and its fence, a fence without a
language, an unterminated fence, or a repeated identifier raises
``DocumentationExampleError``. A fence with no marker is not an error here. It
is reported by ``unmarked_fences()``, so the published-example tests can
require every fence to be marked.

Examples
--------
>>> examples = parse_document(
...     "doc.md",
...     "<!-- tested-example: hello -->\n\n```python\nassert True\n```\n",
... )
>>> [(example.id, example.language, example.body) for example in examples]
[('hello', 'python', 'assert True\n')]
>>> unmarked_fences("doc.md", "Intro.\n```bash\nls\n```\n")
['doc.md:2: fence is missing a tested-example marker']
"""

from __future__ import annotations

import dataclasses
import re
import subprocess  # ruff: ignore[suspicious-subprocess-import] examples run in the current interpreter
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = (
    "README.md",
    "docs/users-guide.md",
    "docs/v0-2-0-migration-guide.md",
)
MARKER = re.compile(r"<!-- tested-example: (?P<id>[^ ]*) -->")
MARKER_LIKE = re.compile(r"<!-- tested-example:")
# Both CommonMark fence characters open a block, so neither may hide an
# example from marker validation.
FENCE = re.compile(r"(?P<delimiter>`{3,}|~{3,})(?P<info>.*)")
VALID_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
# CommonMark recognizes only CRLF, CR, and LF as line endings. ``str.splitlines``
# also splits on U+0085 and U+2028, which are ordinary characters inside a code
# fence and must survive into the executed example unchanged.
MARKDOWN_LINE_ENDING = re.compile(r"\r\n|\r|\n")
# A closing fence may carry at most three spaces of indentation before its
# delimiter. Further indentation makes the line content, not a closer.
MAX_CLOSING_FENCE_INDENT = 3
# Each example runs in a fresh interpreter. The slowest published example
# starts an in-process Celery worker, which takes a few seconds to stop.
EXAMPLE_TIMEOUT_SECONDS = 25


class DocumentationExampleError(ValueError):
    """Raised when a document's fences do not follow the marker contract."""


@dataclasses.dataclass(frozen=True, slots=True)
class DocumentedExample:
    """One marked fenced example loaded from a user-facing document."""

    id: str
    language: str
    body: str
    source: str
    line: int


@dataclasses.dataclass(frozen=True, slots=True)
class DocumentScan:
    """The marked examples and the unmarked fences found in one document."""

    examples: tuple[DocumentedExample, ...]
    unmarked: tuple[str, ...]


def _indent_columns(line: str) -> int:
    """Return the column width of ``line``'s leading whitespace.

    Tabs advance to the next multiple-of-four column stop, as CommonMark
    specifies, so a leading tab counts as four columns of indentation.

    Returns
    -------
    int
        The column width of the line's leading whitespace.
    """
    columns = 0
    for character in line:
        match character:
            case " ":
                columns += 1
            case "\t":
                columns += 4 - columns % 4
            case _:
                break
    return columns


def _markdown_lines(text: str) -> list[str]:
    """Split ``text`` on CommonMark line endings only."""
    lines = MARKDOWN_LINE_ENDING.split(text)
    if lines and not lines[-1]:
        lines.pop()
    return lines


@dataclasses.dataclass(frozen=True, slots=True)
class _Fence:
    """The opening line of a fenced code block."""

    delimiter: str
    info: str

    @classmethod
    def parse(cls, line: str) -> _Fence | None:
        """Return the fence ``line`` opens, or ``None`` when it opens none."""
        match = FENCE.fullmatch(line.strip())
        if match is None:
            return None
        delimiter, info = match["delimiter"], match["info"].strip()
        # CommonMark forbids backticks in a backtick fence's info string, so
        # a line such as "```python```" is an inline code span, not a fence.
        if delimiter[0] == "`" and "`" in info:
            return None
        return cls(delimiter, info)

    def is_closed_by(self, line: str) -> bool:
        """Report whether ``line`` closes this fence."""
        # A fence closes only on a run of its own character at least as long
        # as the opening run, with nothing after it but whitespace, so a line
        # such as "```python" stays in the body and a longer fence can quote a
        # shorter one. Four or more columns of indentation make the line
        # content rather than a closer.
        if _indent_columns(line) > MAX_CLOSING_FENCE_INDENT:
            return False
        candidate = line.strip(" \t")
        return len(candidate) >= len(self.delimiter) and set(candidate) == {
            self.delimiter[0]
        }


def _located(source: str, index: int, message: str) -> str:
    """Prefix ``message`` with the document and one-based line number."""
    return f"{source}:{index + 1}: {message}"


def _read_marker(source: str, lines: list[str], index: int) -> str | None:
    """Return the identifier declared on ``lines[index]``, if any."""
    line = lines[index].strip()
    match = MARKER.fullmatch(line)
    if match is None:
        if MARKER_LIKE.match(line):
            raise DocumentationExampleError(
                _located(source, index, "malformed tested-example marker")
            )
        return None
    identifier = match["id"]
    if VALID_ID.fullmatch(identifier) is None:
        raise DocumentationExampleError(
            _located(source, index, f"invalid tested-example identifier {identifier!r}")
        )
    return identifier


def _first_non_blank(lines: list[str], start: int) -> int | None:
    """Return the index of the first non-blank line from ``start``, if any."""
    return next(
        (index for index in range(start, len(lines)) if lines[index].strip()), None
    )


def _next_fence(source: str, lines: list[str], index: int) -> tuple[int, _Fence]:
    """Return the fence that follows the marker at ``index``."""
    # Markdown formatters may put a blank line between the marker and its
    # fence, so blank lines are skipped; anything else breaks the pairing.
    candidate = _first_non_blank(lines, index + 1)
    if candidate is None:
        raise DocumentationExampleError(_located(source, index, "marker has no fence"))
    line = lines[candidate]
    fence = _Fence.parse(line)
    if fence is None or line[:1].isspace():
        raise DocumentationExampleError(
            _located(source, index, "marker is not followed by a fence")
        )
    if not fence.info:
        raise DocumentationExampleError(
            _located(source, candidate, "fence should declare a language")
        )
    return candidate, fence


def _read_body(
    source: str, lines: list[str], opening: int, fence: _Fence
) -> tuple[int, str]:
    """Return the index after the closing fence and the exact fence body."""
    for candidate in range(opening + 1, len(lines)):
        if fence.is_closed_by(lines[candidate]):
            body = "".join(f"{line}\n" for line in lines[opening + 1 : candidate])
            return candidate + 1, body
    raise DocumentationExampleError(
        _located(source, opening, "fence is not terminated")
    )


def _unmarked_reason(line: str) -> str:
    """Explain why the unmarked fence opened by ``line`` is not an example."""
    # An indented fence would carry its indentation into the executed body,
    # so a fence must start at column 0 before it can be marked at all.
    if line[:1].isspace():
        return "fence must start at column 0"
    return "fence is missing a tested-example marker"


def scan_document(source: str, text: str) -> DocumentScan:
    """Return the marked examples and unmarked fences in ``text``.

    A malformed marker, a marker with no fence beneath it, a marked fence with
    no language, an unterminated fence, or a repeated identifier raises
    ``DocumentationExampleError``.

    Parameters
    ----------
    source
        The document's repository-relative path, used in diagnostics.
    text
        The document's Markdown text.

    Returns
    -------
    DocumentScan
        The examples in document order, and one located diagnostic for each
        fence that has no marker.
    """
    lines = _markdown_lines(text)
    examples: list[DocumentedExample] = []
    unmarked: list[str] = []
    index = 0
    while index < len(lines):
        identifier = _read_marker(source, lines, index)
        if identifier is not None:
            opening, fence = _next_fence(source, lines, index)
            index, body = _read_body(source, lines, opening, fence)
            examples.append(
                DocumentedExample(identifier, fence.info, body, source, opening + 1)
            )
            continue
        fence = _Fence.parse(lines[index])
        if fence is None:
            index += 1
            continue
        # Skip the whole unmarked block, so text inside it that looks like a
        # marker or a fence is never read as one.
        unmarked.append(_located(source, index, _unmarked_reason(lines[index])))
        index, _ = _read_body(source, lines, index, fence)
    _reject_duplicates(examples)
    return DocumentScan(tuple(examples), tuple(unmarked))


def parse_document(source: str, text: str) -> list[DocumentedExample]:
    """Return every marked example in ``text``, in document order.

    Returns
    -------
    list[DocumentedExample]
        The marked examples. A contract breach raises
        ``DocumentationExampleError``, as it does in ``scan_document()``.
    """
    return list(scan_document(source, text).examples)


def unmarked_fences(source: str, text: str) -> list[str]:
    """Return a located diagnostic for every fence in ``text`` with no marker.

    Returns
    -------
    list[str]
        One ``document:line: reason`` entry per unmarked fence.
    """
    return list(scan_document(source, text).unmarked)


def _reject_duplicates(examples: list[DocumentedExample]) -> None:
    """Raise, naming both locations, when two examples share an identifier."""
    first_seen: dict[str, DocumentedExample] = {}
    for example in examples:
        original = first_seen.setdefault(example.id, example)
        if original is not example:
            msg = (
                f"{example.source}:{example.line}: duplicate tested-example "
                f"identifier {example.id!r} (first declared at "
                f"{original.source}:{original.line})"
            )
            raise DocumentationExampleError(msg)


def read_document(path: str) -> str:
    """Return the text of the published document at repository path ``path``."""
    return (REPOSITORY_ROOT / path).read_text(encoding="utf-8")


def load_documented_examples() -> list[DocumentedExample]:
    """Load every marked example across the published documents.

    Returns
    -------
    list[DocumentedExample]
        The examples of each document in ``DOCUMENTS`` order. A contract
        breach, or an identifier shared by two documents, raises
        ``DocumentationExampleError``.
    """
    examples: list[DocumentedExample] = []
    for path in DOCUMENTS:
        examples.extend(parse_document(path, read_document(path)))
    _reject_duplicates(examples)
    return examples


def documented_example(identifier: str) -> DocumentedExample:
    """Return the published example named ``identifier``.

    Returns
    -------
    DocumentedExample
        The example whose marker declares ``identifier``.

    Raises
    ------
    KeyError
        When no document declares ``identifier``.
    """
    for example in load_documented_examples():
        if example.id == identifier:
            return example
    raise KeyError(identifier)


def run_example(
    example: DocumentedExample, cwd: Path, *, prelude: str = "", epilogue: str = ""
) -> subprocess.CompletedProcess[str]:
    """Run a published Python example in a fresh interpreter under ``cwd``.

    A fresh interpreter starts with empty logging and Celery signal registries,
    as a reader's would, and ``cwd`` keeps any files the example writes out of
    the repository.

    Parameters
    ----------
    example
        The published example to run.
    cwd
        The working directory for the interpreter.
    prelude
        Source that runs before the published body, for an example whose
        environment must be prepared without changing its text, such as
        replacing the network for an example that sends an HTTP request. The
        body still runs verbatim, in the namespace the prelude populated.
    epilogue
        Source that runs after the published body, such as a marker proving
        that execution reached the end of the example.

    Returns
    -------
    subprocess.CompletedProcess[str]
        The finished interpreter, with its captured output.
    """
    return subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] runs the current interpreter on published example text
        [sys.executable, "-c", prelude + example.body + epilogue],
        capture_output=True,
        check=False,
        cwd=cwd,
        text=True,
        timeout=EXAMPLE_TIMEOUT_SECONDS,
    )
