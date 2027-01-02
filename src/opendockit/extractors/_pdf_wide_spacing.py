"""Spaces read between East Asian characters that only stand apart by the character spacing of their line."""

from itertools import accumulate, pairwise
from operator import itemgetter
import re
import statistics
import unicodedata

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
# Four gaps or more make a word set apart (`_without_gaps_in_words`), each this near to their middle, in character sizes
_GAPS_OF_A_WORD_MIN = 4
_EVEN_SPACING = 0.06
# ... or three, on a page that writes this many spaces between letters: a line of one word has no space to say so itself
_GAPS_OF_A_LONE_WORD_MIN = 3
_SPACES_WRITTEN_MIN = 12
# How much closer than its word a pair of letters is set by the font itself ('AT', 'PA', 'LT'), in character sizes
_KERNING_MAX = 0.16
# ... which are pairs with a letter that leaves room at a side
_LEAVES_ROOM = frozenset("ATVWYLPFKR\u0410\u0422\u0423\u0413\u0420\u0427\u041b\u0414\u0391\u03a4\u03a5\u0393\u039b\u0394\u03a1")
# Letters in the order of their alphabet are items ('A B C D'), not a word: this many at the start
_IN_ORDER_MIN = 4
_LETTERS_APART = re.compile(r"(?<!\S)\S{1,2}\s+\S{1,2}(?!\S)")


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


def _writes_spaces(lines: list[list[dict]]) -> bool:
    """Whether the lines of a page have space characters between their words (`_without_gaps_in_words`)."""
    written = sum(1 for line in lines for left, space, right in zip(line, line[1:], line[2:], strict=False)
                  if space["text"].isspace() and left["text"].isalpha() and right["text"].isalpha())
    return written >= _SPACES_WRITTEN_MIN


def _without_gaps_in_words(chars: list[dict], text: str, *, spaces_written: bool = False) -> str:
    """The text of a line (`text`, of its characters `chars`) without the spaces inside a word set with character spacing, where
    the file itself says where the words end; `text` itself when there is none.

    Deliberate: `_letter_spaced_text` asks a whole line, so one word set apart among others ('nuclei s h o w i n g prominent'),
    or a pair of capitals set closer ('A N N UA L'), kept its spaces. Here each stretch of characters between two space
    characters of the file is asked (`_spacing_of_a_word`), in a line that has such characters: a program that writes its
    spaces writes no word without them. A shorter word ('D I') and a number are closed up only in a line with a word of their
    spacing: the numbers of an axis stand apart too. The space after a comma stays. Where the other lines of the page have
    space characters (`spaces_written`), a line without any is asked too, as one word: the labels of a designed page
    ('S TAT U S', 'F A B R I C') stand on lines of their own
    (Pinned by: test_pdf_character_spacing.py::TestAWordSetApart)."""
    if not _LETTERS_APART.search(text) or any(len(char["text"]) > 2 and "$" in char["text"] for char in chars):
        return text  # (a formula folded into one character brings a space of its own: 'Add $r_i$ to R ;' of a file without any)
    ordered = sorted(chars, key=itemgetter("x0"))
    if "".join(char["text"] for char in ordered if char["text"].strip()) != "".join(text.split()):
        return text  # read in another order than from left to right
    stretches: list[list[dict]] = [[]]
    for char in ordered:
        if char["text"].strip():
            stretches[-1].append(char)
        elif stretches[-1]:
            stretches.append([])
    stretches = [stretch for stretch in stretches if stretch]
    if len(stretches) < 2 and not spaces_written:
        return text
    # Beside a word that is not set apart four single letters are items or initials
    beside_a_word = any(len(stretch) > 2 and not _spacing_of_a_word(stretch, at_least=2) for stretch in stretches)
    at_least = _GAPS_OF_A_LONE_WORD_MIN if spaces_written and not beside_a_word else _GAPS_OF_A_WORD_MIN
    spacings = [_spacing_of_a_word(stretch, at_least) for stretch in stretches]
    of_words = [spacing for spacing, stretch in zip(spacings, stretches, strict=True)
                if spacing and sum(char["text"].isalpha() for char in stretch) * 2 > len(stretch)]
    closed: set[int] = set()
    before = 0
    for stretch, spacing in zip(stretches, spacings, strict=True):
        size = stretch[0]["size"]
        if not spacing and len(stretch) <= _GAPS_OF_A_WORD_MIN:  # 'D I', 'M O R E': too short to say so alone
            spacing = _spacing_of_a_word(stretch, at_least=1)
        known = spacing and any(abs(spacing - other) <= _EVEN_SPACING * size for other in of_words)
        for left, right in pairwise(stretch):
            before += len("".join(left["text"].split()))
            if known and left["text"] not in ",;" and right["x0"] - left["x1"] <= spacing + _EVEN_SPACING * size:
                closed.add(before)
        before += len("".join(stretch[-1]["text"].split()))
    parts: list[str] = []
    read = 0
    for piece in re.split(r"(\s+)", text):
        if piece.isspace():
            parts.append("" if read in closed else piece)
        else:
            parts.append(piece)
            read += len(piece)
    return "".join(parts)


def _spacing_of_a_word(stretch: list[dict], at_least: int = _GAPS_OF_A_WORD_MIN) -> float:
    """The character spacing (pt) of characters with no space character among them: their middle gap, when it is wide enough to be
    read as a word gap and narrower than a typed space, with three quarters of the gaps like it, or more than half where the
    others are those of pairs the font sets closer and none is wider. 0 for any other, and for fewer than `at_least` gaps."""
    gaps = [right["x0"] - left["x1"] for left, right in pairwise(stretch)]
    size = stretch[0]["size"]
    if len(gaps) < at_least or size <= 0:
        return 0.0
    if any(_is_slanted(char) or _WIDE.search(char["text"]) or unicodedata.category(char["text"][:1]) == "Sm" for char in stretch):
        return 0.0  # a formula ('A \u2192 A \u2297 A by') is set apart by its signs
    if len(stretch) >= _IN_ORDER_MIN and all(len(char["text"]) == 1 for char in stretch[:_IN_ORDER_MIN]) and all(
            ord(right["text"]) - ord(left["text"]) == 1 for left, right in pairwise(stretch[:_IN_ORDER_MIN])):
        return 0.0
    middle = statistics.median(gaps)
    like = sum(abs(gap - middle) <= _EVEN_SPACING * size for gap in gaps)
    kerned = sum(_EVEN_SPACING * size < middle - gap <= _KERNING_MAX * size and not _LEAVES_ROOM.isdisjoint(left["text"] + right["text"])
                 for gap, (left, right) in zip(gaps, pairwise(stretch), strict=True))
    even = like * 4 >= len(gaps) * 3 or like * 2 > len(gaps) and like + kerned == len(gaps)
    return middle if _LETTER_SPACING_MIN * size <= middle < _WIDE_SPACING_MAX * size and even else 0.0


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
