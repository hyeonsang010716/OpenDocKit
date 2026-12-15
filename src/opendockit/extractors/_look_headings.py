"""Headings of a word-processor document that has no heading style: a short line in bold over running text.

Many documents never use a heading style: their titles are typed as body text in bold (in a larger size or not), and
they came out as plain lines, the bold over the whole line left out as how the line is styled (`_inline.resolve_inline`).
A reader takes such a line for a title when it is short, reads as a title and not as a label, a date or a sentence,
and plain running text follows it. Those lines are written as headings of the second level, the level two readers gave
most of them, in documents with no heading of their own only: where a heading style is used it says what a heading is.

Measured on 86 public Word documents with no heading style, each line judged twice by independent readers (707 headings
both readers agreed on; the rule was written from half the documents and checked on the other half): of the lines it
takes, 90 in 100 are headings on the half it was written from and 86 on the other, and it finds a quarter and a fifth
of the headings — those set in bold; titles told by their size or place alone are left as they were
(docs/decisions/office.md).
"""

from __future__ import annotations

from collections.abc import Callable
import re
from typing import Generic, TypeVar

from opendockit._compat import sum


_Paragraph = TypeVar("_Paragraph")

# a title is no longer than this, in words (86 in 100 of the headings the readers agreed on are)
TITLE_WORDS = 12
# the text under a title: a line of running text, not another label or a line of a form
BODY_WORDS = 12
# What reads as a value or a date and not as a title: 'Total: 3', 'Adopted: August 24, 2005', 'May 1, 2008'
# the temporary marks of strikes and scripts, and the other control characters a reader leaves in its text, but a tab
# and a line break (`_inline`)
_MARKS = dict.fromkeys(code for code in range(32) if code not in (9, 10))
_LABEL_VALUE = re.compile(r":\s*\S")
_DATE = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d", re.IGNORECASE)


class TitlesByLook(Generic[_Paragraph]):
    """The paragraphs of a body that are titles by their look, to be written as headings of the second level once the
    whole body is read and has no heading style (Pinned by: test_docx_headings_by_look.py).

    The paragraphs written as a block of their own are given in order (`add`); a title is followed right away by a
    paragraph of running text that is not bold as a whole. Only the paragraph before is kept: a long document is
    not held a second time."""

    def __init__(self, wholly_bold: Callable[[_Paragraph], bool], plain: Callable[[str], str] | None = None) -> None:
        """`plain` gives the text a title is read from when `add` is given the text with its temporary marks."""
        self._wholly_bold = wholly_bold
        self._plain = plain
        self._before: tuple[int, _Paragraph, str] | None = None  # the paragraph before, its block and its text
        self.titles: list[_Paragraph] = []

    def add(self, index: int, paragraph: _Paragraph, text: str, item: bool) -> None:
        """The paragraph written as the block `index` of the body with the text `text`, an item of a list or not."""
        before, self._before = self._before, None if item else (index, paragraph, text)
        # (the cheap questions first: most paragraphs are not running text right after another paragraph)
        if (before is not None and not item and before[0] == index - 1
                and len(text.split(None, BODY_WORDS - 1)) >= BODY_WORDS and is_title_text(self._plain(before[2]) if self._plain else before[2])
                and self._wholly_bold(before[1]) and not self._wholly_bold(paragraph)):
            self.titles.append(before[1])


def is_title_text(text: str) -> bool:
    """Whether a line of text reads as a title: one line of at most twelve words that starts with a letter or a digit,
    ends without a full stop, a comma or a semicolon, is no label with its value and no date, holds at least three
    and letters and digits in less than a third of it. It is the text without the marks of links and emphasis: whether a
    paragraph is a title does not depend on what is kept of them."""
    text = text.translate(_MARKS).strip()
    if not text or "\n" in text or not text[0].isalnum() or text.endswith((".", ",", ";")):
        return False
    if len(text.split(None, TITLE_WORDS)) > TITLE_WORDS:
        return False
    if _LABEL_VALUE.search(text) or _DATE.search(text):
        return False
    letters = sum(map(str.isalpha, text))
    digits = sum(map(str.isdigit, text))
    return letters >= 3 and digits * 10 <= len(text) * 3
