"""Spaces read between East Asian characters that only stand apart by the character spacing of their line."""

from itertools import accumulate
from operator import itemgetter
import re

from opendockit._compat import sum
from opendockit.extractors._pdf_chars import _LETTER_SPACING_MIN, _SPACING_TOLERANCE, _is_hangul, _is_slanted
from opendockit.extractors._pdf_pdfminer import _LAPARAMS


# Characters that fill a square of their own: Han characters, kana, Hangul, their punctuation and the full-width digits and
# marks. Not the signs that are items of a row (U+3007, a circle for a win or a yes), and not the full-width Latin letters,
# in which Chinese journals set whole sentences of English
_WIDE = re.compile(r"[\u3001-\u3003\u3005\u3006\u3008-\u3011\u3014-\u301f\u3041-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7a3\uf900-\ufaff"
                   r"\uff01-\uff20\uff3b-\uff40\uff5b-\uff60\uffe0-\uffe6]")
_BESIDE_A_SPACE = re.compile(f"{_WIDE.pattern} | {_WIDE.pattern}")
# The mark of a list item at the start of a line: the space behind it is part of it
_ITEM_MARK = re.compile(r"(?:[-*\u2013\u2022\u00b7\u25a0\u25a1\u25aa\u25c6\u25c7\u25cb\u25cf\u25e6\u2460-\u2473]|\d{1,2}[.)])")
# How much wider than the spacing of its line a gap between two characters of Chinese or Japanese may be and still be no space, in
# character sizes: a quarter is what a justified line is set apart by at most, and what stands beside a digit. In 195 real
# documents the gaps that part two words or two cells begin at 0.29 (Pinned by: test_pdf_wide_spacing.py::TestJapaneseLines::
# test_a_gap_wider_than_a_quarter_over_the_spacing_is_a_space)
_JUSTIFIED_GAP = 0.25
# A spacing is narrower than this: at half a size the gap is a space that was typed, which Hangul writes without a glyph
_WIDE_SPACING_MAX = 0.47


def _without_spacing_gaps(chars: list[dict], text: str, spacings: list[float]) -> str:
    """The text of a line (`text`, of its characters `chars`) without the spaces that stand beside an East Asian character
    for the character spacing alone; `text` itself when there is none.

    Deliberate: `_letter_spaced_text` takes the narrowest gap of a whole line for its spacing, so one comma, digit or bracket
    close to its neighbour said the line had none: in a letter in Japanese every line with a comma was read '保 護 者 の 皆 様
    に', beside lines without one that read well. Here the spacing is that of the East Asian letters alone (`_spacing_of`).
    A space goes only where the page has no space character, and the gap is no wider than the spacing and

    - a quarter of the size (`_JUSTIFIED_GAP`) between two characters of Chinese or Japanese, which are written without
      spaces. A line without a spacing of its own is asked too;
    - the word gap of every line (`word_margin`) where one of them is Hangul, whose words do stand apart by a gap alone,
      where both are digits, and beside a mark or a digit of another kind. A line without a spacing of its own keeps these
      spaces;
    - the spacing itself beside a letter of another script: 'Omron Toolbus 驱动程序' parts its words by little more.

    The space behind the mark of a list item stays (`_ITEM_MARK`).

    Known accepted gaps: letters half a size apart or more (a title spread over the page, the days of a calendar) stay apart,
    and so does a line in synthetic italic; two labels of Japanese set less than a quarter of a size apart are joined
    (Pinned by: test_pdf_wide_spacing.py)."""
    if not _BESIDE_A_SPACE.search(text):
        return text
    ordered = sorted(chars, key=itemgetter("x0"))
    if "".join(char["text"] for char in ordered if char["text"].strip()) != "".join(text.split()):
        return text  # read in another order than from left to right
    pairs = [(left, right) if left["text"].strip() and right["text"].strip() and not (_is_slanted(left) or _is_slanted(right))
             else None for left, right in zip(ordered, ordered[1:], strict=False)]
    spacing = _spacing_of([pair for pair in pairs if pair and all(char["text"].isalpha() for char in pair)], spacings)
    # Where a space is none: the number of letters before it in the line
    ends = accumulate(len("".join(char["text"].split())) for char in ordered)
    closed = {end for end, pair in zip(ends, pairs, strict=False) if pair and _is_spacing(*pair, spacing)}
    parts: list[str] = []
    before = 0
    for piece in re.split(r"(\s+)", text):
        if piece.isspace():
            parts.append("" if before in closed and not (len(parts) == 1 and _ITEM_MARK.fullmatch(parts[0])) else piece)
        else:
            parts.append(piece)
            before += len(piece)
    return "".join(parts)


def _spacing_of(pairs: list[tuple[dict, dict]], spacings: list[float]) -> float:
    """The character spacing (pt) of a line, from its pairs of neighbouring letters: the narrowest gap between two East Asian
    ones, when it is wide enough to be read as a word gap and three gaps or more, and 60% of them, are that wide — or when
    it is one of the page's (`spacings`). 0 for a line that has none."""
    wide = [pair for pair in pairs if all(map(_is_wide, pair))]
    if not wide:
        return 0.0
    gaps = [right["x0"] - left["x1"] for left, right in wide]
    size = max(char["size"] for pair in wide for char in pair)
    narrowest = min(gaps)
    if not _LETTER_SPACING_MIN * size <= narrowest < _WIDE_SPACING_MAX * size:
        return 0.0
    near = sum(1 for gap in gaps if gap - narrowest <= _SPACING_TOLERANCE)
    if (near >= 3 and near >= len(gaps) * 0.6) or any(abs(narrowest - known) <= _SPACING_TOLERANCE for known in spacings):
        return narrowest
    return 0.0


def _is_wide(char: dict) -> bool:
    return _WIDE.fullmatch(char["text"]) is not None


def _is_spacing(left: dict, right: dict, spacing: float) -> bool:
    """Whether the gap between two neighbouring characters is the `spacing` of their line and no space."""
    texts = (left["text"], right["text"])
    wide = [_is_wide(left), _is_wide(right)]
    if not any(wide):
        return False
    gap, size = right["x0"] - left["x1"], max(left["size"], right["size"])
    if any(text.isalpha() for text, is_wide in zip(texts, wide, strict=True) if not is_wide):
        return spacing > 0 and gap <= spacing + _SPACING_TOLERANCE
    if not all(wide) or any(map(_is_hangul, texts)) or all(text.isdecimal() for text in texts):
        return spacing > 0 and gap <= spacing + _LAPARAMS["word_margin"] * size
    return gap <= spacing + _JUSTIFIED_GAP * size
