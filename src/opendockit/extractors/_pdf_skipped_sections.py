"""The titles of sections a document's own numbers say are missing: '2.3. Devices' left as text between the headings '2.2.'
and '2.4.' (`_skipped_sections`)."""

from collections import Counter
from collections.abc import Callable
from itertools import pairwise
import re
from typing import NamedTuple

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _Line, _Page, _Paragraph


_Number = tuple[int, ...]

# A title is this many words, characters and lines long at most; the letters of Chinese, Japanese and Korean, which set no
# space between words or few, count three times
_SKIPPED_TITLE_WORDS = 20
_SKIPPED_TITLE_LENGTH = 120
_SKIPPED_TITLE_LINES = 3
# ... and set no smaller than this share of the size of the text
_SKIPPED_TITLE_SIZE = 0.9
# The title after the number: a letter, a figure or an opening quotation mark or bracket first, a word of two letters in it
_TITLE_AFTER_A_NUMBER = re.compile(r"^\d{1,2}(?:\.\d{1,2}){0,4}\.?\s+(?P<title>[^\W_].*|[\"'\u201c\u2018(].*)$")
_A_WORD = re.compile(r"[^\W\d_]{2}")
_NEVER_ENDS_A_TITLE = (".", ",", ";", ":", "\u3002", "\u3001", "\uff0c", "\uff1b", "\uff1a", "\uff61", "\uff64")
# The comma or the full stop of Chinese and Japanese inside a text: clauses, no title
_EAST_ASIAN_CLAUSE = re.compile("[\u3002\uff0c]")


class _Numbered(NamedTuple):
    """A paragraph with a line that begins with a decimal number, or a heading without one (`number` empty), in the order
    of the document."""

    page: _Page
    paragraph: _Paragraph
    number: _Number
    level: int  # of a heading; 0 for text
    may_be_a_title: bool = False  # text that reads as a title
    outlined: bool = False  # a heading the outline of the document names
    inside: frozenset[_Number] = frozenset()  # the numbers that lines of a text after its first begin with

    @property
    def line(self) -> _Line:
        return self.paragraph.lines[0]


def _next_numbers(number: _Number) -> set[_Number]:
    """The numbers that may come right after a section: its first subsection, the next of its depth, the next of each
    section it stands in ('2.1' → '2.1.1', '2.2', '3')."""
    return {(*number, 1)} | {(*number[:depth], number[depth] + 1) for depth in range(len(number))}


def _reads_as_a_title(paragraph: _Paragraph, body_size: float, a_sentence: Callable[[str], bool]) -> bool:
    """Whether the paragraph is short, no smaller than the text and no sentence, with a title after its number that
    starts with no small letter."""
    text = " ".join(line.text.strip() for line in paragraph.lines)
    match = _TITLE_AFTER_A_NUMBER.match(text)
    return (len(paragraph.lines) <= _SKIPPED_TITLE_LINES and match is not None and _A_WORD.search(match["title"]) is not None
            and match["title"][0] == match["title"][0].upper()
            and len(text.split()) <= _SKIPPED_TITLE_WORDS
            and sum(3 if char > "\u2e7f" else 1 for char in text) <= _SKIPPED_TITLE_LENGTH
            and paragraph.lines[0].size >= body_size * _SKIPPED_TITLE_SIZE
            and not text.endswith(_NEVER_ENDS_A_TITLE) and not _EAST_ASIAN_CLAUSE.search(text) and not a_sentence(text))


def _skipped_sections(numbered: list[_Numbered]) -> list[tuple[_Numbered, int]]:
    """The paragraphs of text that are the titles of the sections the headings skip, each with its level.

    Between two numbered headings that follow each other in the document, a number is skipped when the second cannot come
    right after the first ('2.2' and '2.4', '1' and '3'), and it is found when texts between the two fill the gap without
    one left out. The level is that of the heading beside it, by the depth of the number.

    Deliberate, each built by a reviewer as a page whose list became headings: an item of a list fills a gap as well.
    Nothing is found
    - of a depth no numbered heading of the document has: under 'Chapter 2' the sections go from '1.4' to '2.1', and the
      '2.' between them is the second item of any list;
    - where the number is met twice between the two, or a text between them has the number before or after it at the
      same depth and is not itself skipped ('1.' or '3.' beside '2.');
    - where a heading without a number stands between it and the second: another part of the document has begun;
    - between two headings the outline of the document names: it would name this one too."""
    found: list[tuple[_Numbered, int]] = []
    heads = [place for place, entry in enumerate(numbered) if entry.level and entry.number]
    depths = {len(numbered[place].number) for place in heads}
    for first, second in pairwise(heads):
        before, after = numbered[first], numbered[second]
        if second - first == 1 or after.number <= before.number or after.number in _next_numbers(before.number):
            continue
        between = numbered[first + 1:second]
        if before.outlined and after.outlined:
            continue
        times = Counter(number for entry in between for number in (entry.number, *entry.inside) if number)
        chain: list[_Numbered] = []
        last = before.number
        for entry in between:
            if (entry.may_be_a_title and entry.number < after.number and entry.number in _next_numbers(last)
                    and times[entry.number] == 1 and len(entry.number) in depths):
                chain.append(entry)
                last = entry.number
        if not chain or after.number not in _next_numbers(last):
            continue
        if any(entry.level for entry in between[next(place for place, entry in enumerate(between) if entry is chain[0]):]):
            continue
        filled = {entry.number for entry in chain}
        beside = {(*number[:-1], number[-1] + step) for number in filled for step in (-1, 1)} - filled
        if beside & times.keys():
            continue
        for entry in chain:
            head = min((before, after), key=lambda head: abs(len(head.number) - len(entry.number)))
            found.append((entry, max(head.level + len(entry.number) - len(head.number), 1)))
    return found
