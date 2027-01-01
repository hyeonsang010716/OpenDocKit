"""The titles of sections a document's own numbers say are missing: '2.3. Devices' left as text between the headings '2.2.'
and '2.4.' (`_skipped_sections`)."""

from collections.abc import Callable
from itertools import pairwise
import re
from typing import NamedTuple

from opendockit.extractors._pdf_model import _Line, _Page, _Paragraph


_Number = tuple[int, ...]

# A title is this many words and lines long at most
_SKIPPED_TITLE_WORDS = 20
_SKIPPED_TITLE_LINES = 3
# ... and set no smaller than this share of the size of the text
_SKIPPED_TITLE_SIZE = 0.9
# The title after the number: a letter, a figure or an opening quotation mark first, a word of two letters in it
_TITLE_AFTER_A_NUMBER = re.compile(r"^\d{1,2}(?:\.\d{1,2}){0,4}\.?\s+(?P<title>[^\W_a-z].*|[\"'\u201c\u2018(].*)$")
_A_WORD = re.compile(r"[^\W\d_]{2}")


class _Numbered(NamedTuple):
    """A paragraph that begins with a decimal number, in the order of the document: a heading with its level, or text that
    may be a title the document's other rules did not find (`level` 0)."""

    page: _Page
    paragraph: _Paragraph
    number: _Number
    level: int

    @property
    def line(self) -> _Line:
        return self.paragraph.lines[0]


def _next_numbers(number: _Number) -> set[_Number]:
    """The numbers that may come right after a section: its first subsection, the next of its depth, the next of each
    section it stands in ('2.1' → '2.1.1', '2.2', '3')."""
    return {(*number, 1)} | {(*number[:depth], number[depth] + 1) for depth in range(len(number))}


def _reads_as_a_title(paragraph: _Paragraph, body_size: float, a_sentence: Callable[[str], bool]) -> bool:
    """Whether the paragraph is short, no smaller than the text and no sentence, with a title after its number."""
    text = " ".join(line.text.strip() for line in paragraph.lines)
    match = _TITLE_AFTER_A_NUMBER.match(text)
    return (len(paragraph.lines) <= _SKIPPED_TITLE_LINES and match is not None and _A_WORD.search(match["title"]) is not None
            and len(text.split()) <= _SKIPPED_TITLE_WORDS and paragraph.lines[0].size >= body_size * _SKIPPED_TITLE_SIZE
            and text[-1] not in ".,;:" and not a_sentence(text))


def _skipped_sections(numbered: list[_Numbered]) -> list[tuple[_Numbered, int]]:
    """The paragraphs of text that are the titles of the sections the headings skip, each with its level.

    Between two headings that follow each other in the document, a number is skipped when the second cannot come right
    after the first ('2.2' and '2.4', '1' and '3'), and it is found when texts between the two fill the gap without one
    left out, each number met once among them. A number met twice says nothing: one of the two is an item of a list. The
    level is that of a heading beside it: of the same depth, or deeper or shallower by as many levels as its number."""
    found: list[tuple[_Numbered, int]] = []
    heads = [place for place, entry in enumerate(numbered) if entry.level]
    for first, second in pairwise(heads):
        before, after = numbered[first], numbered[second]
        if second - first == 1 or after.number <= before.number or after.number in _next_numbers(before.number):
            continue
        between = [entry for entry in numbered[first + 1:second] if before.number < entry.number < after.number]
        numbers = [entry.number for entry in between]
        chain: list[_Numbered] = []
        last = before.number
        for entry in between:
            if entry.number in _next_numbers(last) and numbers.count(entry.number) == 1:
                chain.append(entry)
                last = entry.number
        if not chain or after.number not in _next_numbers(last):
            continue
        for entry in chain:
            beside = min((before, after), key=lambda head: abs(len(head.number) - len(entry.number)))
            found.append((entry, max(beside.level + len(entry.number) - len(beside.number), 1)))
    return found
