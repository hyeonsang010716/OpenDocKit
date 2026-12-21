"""Paragraphs a DOCX or ODT sets in a style for code, written as one code block.

The body is read as it always was; only then are the blocks written for a run of such paragraphs replaced by the code block. Lists,
headings, notes and the character limit are settled by then, so nothing else in the document can change, and a run that is not
replaced is written exactly as before (`CodeParagraphs.write`)."""

from collections.abc import Callable
from dataclasses import dataclass, field
import re

from opendockit._compat import sum
from opendockit.extractors._code_lines import _fenced, _read_as_code
from opendockit.markdown import solid_length
from opendockit.models import ConvertOptions, Extraction


# Styles whose name says that the text is code: what Pandoc writes for a code block, and what authors call theirs
_CODE_STYLES = frozenset({"sourcecode", "codeblock", "sourcecodeblock"})
# Styles for text that is set as it is typed. Code is one use of them: their paragraphs must read as code as well
_TYPED_STYLES = frozenset({"htmlpreformatted", "preformattedtext", "preformatted", "code", "codelisting", "programlisting", "verbatim"})
_ANCESTORS_MAX = 16
# How many characters past the limit a run is still read to its end
_READ_ON_MAX = 100_000
# What the two ways to write a paragraph may differ in: white space and the marks of Markdown
_NOT_COMPARED = re.compile(r"[\s\\*~#]+")


def code_style(name: str | None, parent: Callable[[str], str | None], shown: Callable[[str], str] = str) -> bool | None:
    """Whether a paragraph style is one for code: True when its name says so, False when its paragraphs must read as code too (a
    style for typed text, or one based on either), None for any other. `parent` gives the style another is based on, `shown` the name
    of a style."""
    own = True
    for _ in range(_ANCESTORS_MAX):
        if name is None:
            return None
        plain = re.sub(r"_20_|[\s_-]+", "", shown(name)).lower()
        if plain in _CODE_STYLES:
            return own
        if plain in _TYPED_STYLES:
            return False
        name, own = parent(name), False
    return None


@dataclass(slots=True)
class _Run:
    style: str
    sure: bool
    start: int      # the blocks of the body it was written as, from `start` to `end`
    end: int
    texts: list[str] = field(default_factory=list)


class CodeParagraphs:
    """The runs of paragraphs in a style for code among the blocks of a body."""

    def __init__(self) -> None:
        self._runs: list[_Run] = []
        self.open = False   # whether the last paragraph is one of a run, which the next may go on

    def paragraph(self, code: tuple[str, bool, str] | None, rendered: list[str], start: int) -> int:
        """Take in the next element of the body, written as the blocks `rendered` from `start` on; `code` is its style, whether the name
        of that says code, and its text, None when it is no paragraph for this. The characters certain to be written for it."""
        written = sum(solid_length(block) for block in rendered)
        if code is None:
            self.open = False
            return written
        self._add(*code, start, start + len(rendered))
        return min(written, solid_length(code[2]))  # a code block has no backslashes

    def _add(self, style: str, sure: bool, text: str, start: int, end: int) -> None:
        last = self._runs[-1] if self.open else None
        if last is None or last.style != style or last.sure != sure:
            last = _Run(style, sure, start, end)
            self._runs.append(last)
        last.texts.append(text)
        last.end = end
        self.open = True

    def reads_on(self, extraction: Extraction, options: ConvertOptions) -> bool:
        """Whether the body is read past the character limit because a run is open: whether it is code is decided on the whole of
        it, so that the cut text is the front of the full one (Pinned by: test_code_styles.py::TestCharacterLimit)."""
        return self.open and extraction.chars <= (options.max_chars or 0) + _READ_ON_MAX

    def write(self, body: list[str]) -> None:
        """Put the code blocks in the place of the blocks written for the runs.

        Deliberate: a run stays as it was written unless the code block holds the same characters. A note, the address of a
        link, the number of a list or a paragraph joined to the one before would be lost (Pinned by:
        test_code_styles.py::TestNothingIsLost)."""
        for run in self._runs:
            lines = [line.rstrip() for text in run.texts for line in text.split("\n")]
            filled = [line for line in lines if line]
            if not filled or not (run.sure or _read_as_code(filled)):
                continue
            if _compared("".join(body[run.start:run.end])) != _compared("".join(filled)):
                continue
            body[run.start:run.end] = [_fenced("\n".join(lines)), *[""] * (run.end - run.start - 1)]


def _compared(text: str) -> str:
    return _NOT_COMPARED.sub("", text)
