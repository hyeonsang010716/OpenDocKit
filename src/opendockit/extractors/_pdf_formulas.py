"""Formulas of a page set by TeX, written in LaTeX before its lines are made: each becomes one character of the line it stands in, so
that the raised and lowered letters of a formula no longer break the line into pieces (docs/decisions/pdf-formulas.md; pinned by:
test_pdf_formulas.py).
"""

from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import lru_cache
from itertools import groupby
import re

from pdfminer.layout import LTChar, LTContainer, LTFigure, LTPage, LTTextLineHorizontal
from pdfplumber.page import DerivedPage, Page

from opendockit._compat import sum
from opendockit.extractors._pdf_formula_fonts import (
    _FUNCTIONS,
    _ITALIC,
    _LARGE,
    _MORE,
    _OPERATORS,
    _SIGNS,
    _WITH_BRACKETS,
    _WITH_ITS_SIZE,
    _as_meant,
    _formula_font,
    _height_of_a_brace,
    _in_latex,
    _is_a_capital_of_tex,
    _piece_of,
)
from opendockit.extractors._pdf_formula_text import _note_formula
from opendockit.extractors._pdf_pdfminer import _RISES
from opendockit.extractors._pdf_pieces import _page_text_lines
from opendockit.extractors._pdf_sideways import _as_drawn, _layout_char


_BUILT = "built"  # the font of a part put together: a fraction, a root
# A letter no larger than this share of the letters of its line is raised or lowered, when it stands off their base. Not 0.88 itself: letters
# of 8.8 pt beside 10 pt are on both sides of that by the last digit of their sizes
_SMALLER = 0.8805
_SAME_BASE = 0.08  # letters whose bases differ by no more than this share of the size stand on one line
_SCRIPT_SHIFT = 0.45  # a letter is raised or lowered by less than this share of the size of the line
# The upper limit of a large sign stands less than this many sizes over the top of it (Pinned by: test_an_index_over_a_sum_is_no_limit_of_it)
_OVER_A_SIGN = 0.45
_GAP = 1.3  # a formula ends at a gap of this many sizes
_CELL_GAP = 0.45  # and at one of this many when nothing joins the two sides: TeX sets letters next to each other closer
_ONE_SIDED = 0.3  # a sign that joins two sides has as much room on both, but for this many sizes
_FAR = 1e6  # no page reaches as far (pt)
_ROWS_BESIDE = 12  # how many rows before it a row is compared with
_ROWS_NEAR = 400  # and how many a raised or lowered letter is looked for in
_GLYPHS_MAX = 20_000  # a page of more letters than this is left as it is
_THIN_SPACE = 0.13  # the space TeX sets after a comma, less what a slanted letter takes of it, in sizes
_OPERATORS_AS_CHARACTERS = {
    "\u222e": r"\oint", "\u2a00": r"\bigodot", "\u2a01": r"\bigoplus", "\u2a02": r"\bigotimes", "\u2211": r"\sum", "\u220f": r"\prod",
    "\u222b": r"\int", "\u22c3": r"\bigcup", "\u22c2": r"\bigcap", "\u2a04": r"\biguplus", "\u22c0": r"\bigwedge", "\u22c1": r"\bigvee",
    "\u2210": r"\coprod"}
# Words in a formula: `\text{true} \text{elements}`, which LaTeX sets without the space between them
_WORDS_APART = re.compile(r"(?<=\\text\{)([^\W\d_]+(?:\} \\text\{[^\W\d_]+)+)(?=\})")
_LIMITS_WITHIN = 30  # letters drawn before or after the sign
_LIMIT_LETTERS_MAX = 60
_SHIFT_OF_A_LETTER = 0.7  # what is raised higher than this beside an integral is no exponent
_AMOUNT = re.compile(r"\d{1,3}(?:[.,]\d+)+")
_NO_SIGN_OF_A_FRACTION = frozenset((r"\cdot", r"\bullet", r"\to", r"\}"))  # what points at two lines of a list, or holds them together
_HANGS_FROM = 1.05  # how far over the line TeX draws the large sign of a formula on a line of its own, in sizes
_WORD_GAP = 0.17  # words are this far apart at least, in sizes

_TEXT_STYLE = re.compile(r"(?P<bold>CMBX|SFBX|Bold|Medi)|(?P<italic>CMTI|SFTI|Ital|Obl)")
_WORDS_OF_ONE_LETTER = frozenset("aAI")

_ACCENTS = {"\u02c6": r"\hat", "^": r"\hat", "\u02dc": r"\tilde", "~": r"\tilde", "\u00af": r"\bar", "\u02c9": r"\bar", "\u02d9": r"\dot",
            "\u00a8": r"\ddot", "\u02c7": r"\check", "\u02d8": r"\breve", "\u20d7": r"\vec", "\u0302": r"\hat", "\u0303": r"\tilde",
            "\u0304": r"\bar", "\u0307": r"\dot"}
_WIDE = (r"\widehat", r"\widetilde")
_STOPS = frozenset(",.;:!'")
_TEXT_IN_FORMULAS = frozenset("0123456789()[]=+,.;:!/|<>*'")
_OTHER_NAMES = frozenset("diag rank span sgn tr Tr Re Im Var Cov div supp argmax argmin Hom End Aut Ext Tor id Id im coker sign vol Vol".split())
_WITH_LIMITS = frozenset("lim sup inf max min".split())
_RELATIONS = frozenset(r"= < > \le \ge \ne \equiv \approx \simeq \cong \sim \propto \ll \gg \in \notin \ni \subset \supset \subseteq \supseteq "
                       r"\to \mapsto \Rightarrow \Leftrightarrow \prec \succ \preceq \succeq \leftarrow \hookrightarrow \perp \models "
                       r"\nsim \ncong \nsupseteq \nless \ngtr \nleq \ngeq \nparallel \nmid \nvdash \nvDash := =: \leadsto \triangleq \Vdash "
                       r"\sqsubseteq \sqsupseteq".split()) | frozenset(
    "\\not\\" + sign for sign in ("equiv", "simeq", "approx", "subset", "supset", "ni"))
_JOINS = _RELATIONS | frozenset(r"+ - * / \cdot \times \pm \mp \cup \cap \setminus \otimes \oplus \wedge \vee \circ | \|".split())
# Signs TeX puts together of several, and the sign they are
_DOTS = ((re.compile(r"\\cdot\s*\\cdot\s*\\cdot(?![A-Za-z])"), r"\cdots"), (re.compile(r"\.\s*\.\s*\."), r"\ldots"))
# Signs TeX puts together of two, and how far at most the second begins from the end of the first, in sizes: arrows are pushed into
# each other, so that a minus after an arrow is none of it
_OF_TWO = {("-", r"\to"): (r"\longrightarrow", -0.05), ("=", r"\Rightarrow"): (r"\Longrightarrow", -0.05),
           (r"\leftarrow", "-"): (r"\longleftarrow", -0.05), (r"\Leftarrow", "="): (r"\Longleftarrow", -0.05),
           (r"\leftarrow", r"\to"): (r"\longleftrightarrow", -0.05), (r"\Leftarrow", r"\Rightarrow"): (r"\Longleftrightarrow", -0.05),
           (r"\mapsto", "-"): (r"\longmapsto", 0.05), (r"\longmapsto", r"\to"): (r"\longmapsto", -0.05),
           (r"\mapsto", r"\to"): (r"\mapsto", 0.05), (r"\not", "="): (r"\ne", 0.05), (r"\not", r"\in"): (r"\notin", 0.05),
           (r"\hbar", "h"): (r"\hbar", -0.4),  # MathDesign draws the stroke alone, and the letter over it
           (r"\in", "/"): (r"\notin", -0.05), ("/", r"\in"): (r"\notin", -0.05)}
_INTEGRALS = frozenset((r"\int", r"\oint"))  # their limits stand beside them, on one line
_MATRICES = {"(": "pmatrix", "[": "bmatrix"}
_HALF_HEIGHTS = (0.6, 0.9, 1.16, 1.46)  # of the brackets of one piece, in sizes
_MOST_IN_A_MATRIX = 2000  # letters
_OPEN_AT_ONCE = 7  # high brackets one inside the other that are remembered
_UNKNOWN = "\0"  # stands in a formula for a character nobody can name, and for letters that belong to two lines
_ONE_ALPHABET = re.compile(r"(\\math[a-z]+)\{([A-Za-z]+)\}(?:\1\{([A-Za-z]+)\})")
_WORD = r"\\text\{[^{}]*\}(?![_^])"
_WORDS = re.compile(rf"{_WORD}(?: (?:a )?{_WORD})+")
_AFTER_WORDS = re.compile(r"(\\text\{[^{}]*)\} (?!&|\\\\|\\end)")
_BEFORE_WORDS = re.compile(r"(\\[A-Za-z]+|[^ }&\\]|(?<! )(?<!cases)\}) \\text\{")
_ENDS_IN_A_NAME = re.compile(r"\\[A-Za-z]+$")
# A sign nobody knows, and those that say nothing without what is under them
_NOTHING_ALONE = frozenset(("", _UNKNOWN, r"\sqrt", r"\widehat", r"\widetilde"))
_FOOTNOTE_MARKS = frozenset(("*", r"\dagger", r"\ddagger", r"\|", "'", "\u00a7", "\u00b6", r"\star", r"\natural", r"\flat", r"\sharp",
                            *"\u2660\u2661\u2662\u2663\u2664\u2665\u2666\u2667"))   # paragraph, pilcrow, the suits of cards
_ORCID = re.compile(r"\[(?:\d{4}-){3}\d{3}[\dX]\]")   # raised at the name of an author: '[0009-0008-7024-2888]'
_OPENS, _CLOSES = {"(": ")", "[": "]", r"\{": r"\}", r"\langle": r"\rangle"}, {")": "(", "]": "[", r"\}": r"\{", r"\rangle": r"\langle"}


@dataclass(eq=False)
class _Glyph:
    text: str
    char: dict
    font: str | None  # the font of formulas it is set in
    size: float
    base: float  # up from the foot of the page
    x0: float
    x1: float
    chars: list[dict] = field(default_factory=list)
    scripts: list["_Glyph"] = field(default_factory=list)
    accent: str = ""
    style: str = ""  # a letter in a bold or italic font of text
    parts: list["_Glyph"] = field(default_factory=list)
    drawn_at: float = 0.0  # the base its character is drawn on
    tall: float = 0.0  # half the height of a bracket put together of pieces, in sizes

    @property
    def end(self) -> float:
        """Where the letter ends with what is raised or lowered after it."""
        return max([self.x1, *(script.x1 for script in self.scripts)])


def _glyphs(chars: list[dict], rises: dict[tuple, float]) -> list[_Glyph]:
    """The letters, on the base each is drawn on: the matrix does not hold the rise of a text (`Ts`)."""
    found = []
    for char in chars:
        a, b, c, d, _, y = char["matrix"]
        if b or c or a <= 0 or d <= 0:
            continue
        text, font, style = _read_as(char["text"], str(char["fontname"]))
        if char["text"].isspace() and not text:  # the code of a high `(` is that of the space, and files call it one
            continue
        y += rises.get((char["matrix"], char["y0"]), 0.0) if rises else 0.0
        found.append(_Glyph(text, char, font, char["size"], y, char["x0"], char["x1"], [char], style=style, drawn_at=y))
    return _under_their_accents(_in_one_piece(_hang_with_their_limits(found)))


def _hang_with_their_limits(glyphs: list[_Glyph]) -> list[_Glyph]:
    """The letters with the sums and integrals of a font of all of mathematics (Cambria Math, Latin Modern Math) as large signs where their
    limits stand over and under them, each followed by these: such a font has its signs on the line, where TeX hangs them from over it, and
    Word draws the limits before the sign or after the whole formula. One whose limits are beside it, in a line of text, takes them as any
    letter does (Pinned by: test_pdf_formulas.py::TestLimitsInAFontOfAllOfMathematics)."""
    signs = [place for place, glyph in enumerate(glyphs) if glyph.font == _MORE and glyph.text in _OPERATORS_AS_CHARACTERS]
    lines: dict[int, tuple[range, list[int]]] = {}  # the first letter of a limit → the limit, and the signs it may be of
    for place in signs:
        sign = glyphs[place]
        sign.text = _OPERATORS_AS_CHARACTERS[sign.text]
        around = range(max(0, place - _LIMITS_WITHIN), min(len(glyphs), place + _LIMITS_WITHIN))
        if sign.text in _INTEGRALS:
            if any(_is_a_limit_beside(glyphs[at], sign) for at in around):
                sign.font, sign.base = _LARGE, sign.base + _HANGS_FROM * sign.size
        elif not any(_is_beside(glyphs[at], sign) for at in around):
            for seed in around:
                if _is_a_limit(glyphs[seed], glyphs[seed], sign) and (line := _line_of_a_limit(glyphs, seed, sign.size)):
                    of = lines.setdefault(line[0], (line, []))[1]
                    if place not in of and _is_at_the_middle(glyphs[line[0]], glyphs[line[-1]], sign):
                        of.append(place)
    limits = {at for line, of in lines.values() if of or len(line) > 1 for at in line}
    moved: dict[int, list[_Glyph]] = {}
    for line, of in [part for whole in lines.values() for part in _of_signs_side_by_side(glyphs, *whole, signs)]:
        if of and not _is_of_a_text(glyphs, line, limits):
            middle = (glyphs[line[0]].x0 + glyphs[line[-1]].x1) / 2
            nearest = min(of, key=lambda place, middle=middle, line=line: _away_from(glyphs[place], middle, glyphs[line[0]].base) + (
                min(abs(place - line[0]), 20) * 0.05))  # of two signs as near the one it is drawn with
            moved.setdefault(nearest, []).extend(glyphs[at] for at in line)
    if not moved:
        return glyphs
    for place in moved:
        glyphs[place].font, glyphs[place].base = _LARGE, glyphs[place].base + _HANGS_FROM * glyphs[place].size
    taken = {id(glyph) for its in moved.values() for glyph in its}
    return [one for place, glyph in enumerate(glyphs) if id(glyph) not in taken for one in (glyph, *moved.get(place, ()))]


def _of_signs_side_by_side(glyphs: list[_Glyph], line: range, of: list[int], signs: list[int]) -> list[tuple[range, list[int]]]:
    """The limit with its signs; that of two sums close together parted between them, where each part is right at the middle of its own sum
    (`i=1j=1` under two sums)."""
    first, last = glyphs[line[0]], glyphs[line[-1]]
    over = [place for place in signs if first.x0 < (glyphs[place].x0 + glyphs[place].x1) / 2 < last.x1 and place not in line
            and -1.5 < (first.base - glyphs[place].base) / glyphs[place].size < 1.6]
    over = sorted((place for place in over if abs(glyphs[place].base - glyphs[over[0]].base) < 1), key=lambda place: glyphs[place].x0)
    if len(over) != 2 or len(line) < 2:
        return [(line, of)]
    left, right = (glyphs[place] for place in over)
    between = (left.x0 + left.x1 + right.x0 + right.x1) / 4
    cut = min(line[1:], key=lambda at: abs((glyphs[at - 1].x1 + glyphs[at].x0) / 2 - between))
    parts = [(range(line[0], cut), [over[0]]), (range(cut, line[-1] + 1), [over[1]])]
    if all(abs(glyphs[part[0]].x0 + glyphs[part[-1]].x1 - glyphs[at].x0 - glyphs[at].x1) < 0.4 * glyphs[at].size
           and _is_a_limit(glyphs[part[0]], glyphs[part[-1]], glyphs[at]) for part, (at,) in parts):
        return parts
    return [(line, of)]


def _is_a_limit(first: _Glyph, last: _Glyph, sign: _Glyph) -> bool:
    """Whether the small letters from the first to the last stand over or under the middle of the sign."""
    high = (first.base - sign.base) / sign.size
    return first.size <= _SMALLER * sign.size and (0.95 < high < 1.6 or -1.5 < high < -0.8) and _is_at_the_middle(first, last, sign)


def _is_at_the_middle(first: _Glyph, last: _Glyph, sign: _Glyph) -> bool:
    return abs(first.x0 + last.x1 - sign.x0 - sign.x1) < 1.2 * sign.size


def _is_a_limit_beside(glyph: _Glyph, sign: _Glyph) -> bool:
    """Whether the small letter stands as high beside an integral as no exponent does."""
    size = sign.size
    return glyph.size <= _SMALLER * size and 0 < glyph.x0 + glyph.x1 - sign.x0 - sign.x1 < 2.8 * size and (
        _SHIFT_OF_A_LETTER * size < glyph.base - sign.base < 1.6 * size)


def _is_beside(glyph: _Glyph, sign: _Glyph) -> bool:
    return glyph.size <= _SMALLER * sign.size and -0.1 * sign.size < glyph.x0 - sign.x1 < 0.2 * sign.size and (
        0.2 * sign.size < abs(glyph.base - sign.base) < 0.6 * sign.size)


def _away_from(sign: _Glyph, middle: float, base: float) -> float:
    """How far a limit is from the middle of a sign, in sizes: the one over it stands a little farther from the line than the one under it."""
    return abs(middle - (sign.x0 + sign.x1) / 2) / sign.size + abs((base - sign.base) / sign.size - 0.15)


def _goes_on_at(glyphs: list[_Glyph], place: int, beside: int, gap: float) -> bool:
    """Whether the small letter of that number stands on the line of the one drawn next to it, no farther from it than the gap."""
    if not 0 <= place < len(glyphs):
        return False
    left, right = glyphs[min(place, beside)], glyphs[max(place, beside)]
    size = max(left.size, right.size)
    return min(left.size, right.size) > 0.5 * size and abs(left.base - right.base) < 0.3 * size and -0.1 * size < right.x0 - left.x1 < gap * size


def _line_of_a_limit(glyphs: list[_Glyph], seed: int, size: float) -> range | None:
    """The letters drawn one after the other on the line of a limit, with their own indices; None for what is no limit: a long line, and the
    index or the exponent of a letter of the line over or under the sign."""
    first = last = seed
    while last - first <= _LIMIT_LETTERS_MAX and _goes_on_at(glyphs, first - 1, first, 0.5) and glyphs[first - 1].size <= _SMALLER * size:
        first -= 1
    while last - first <= _LIMIT_LETTERS_MAX and _goes_on_at(glyphs, last + 1, last, 0.5) and glyphs[last + 1].size <= _SMALLER * size:
        last += 1
    start = glyphs[first]
    if last - first > _LIMIT_LETTERS_MAX or any(
            full.size > start.size / _SMALLER and -0.3 * full.size < start.x0 - full.x1 < 0.2 * full.size
            and _SAME_BASE * full.size < abs(start.base - full.base) < 0.7 * full.size for full in glyphs[max(0, first - 8):first]):
        return None
    return range(first, last + 1)


def _is_of_a_text(glyphs: list[_Glyph], line: range, limits: set[int]) -> bool:
    """Whether small letters go on a word gap before or after the line, as in a note under the line of the sign: no limit of another one."""
    return any(at not in limits and _goes_on_at(glyphs, at, beside, 1.5) for at, beside in ((line[0] - 1, line[0]), (line[-1] + 1, line[-1])))


def _in_one_piece(glyphs: list[_Glyph]) -> list[_Glyph]:
    """The letters with each high bracket or bar as one: TeX puts it together of pieces drawn one over the other. It is read when what
    follows it stands at its middle; beside the first line of a matrix it stays a sign nobody knows."""
    found: list[_Glyph] = []
    opened: list[_Glyph] = []  # the brackets before, whose other half the next may be, the innermost last
    index = 0
    while index < len(glyphs):
        first = glyphs[index]
        found.append(first)
        pieces: list[tuple[str, float]] = []
        while first.font == _LARGE and index + len(pieces) < len(glyphs):
            piece = glyphs[index + len(pieces)]
            part = _piece_of(piece.char["text"]) if piece.font == _LARGE and abs(piece.x0 - first.x0) < 0.1 * first.size else None
            if part is None:
                break
            pieces.append(part)
        end = index + max(1, len(pieces))
        if len(pieces) > 1:
            bases = [piece.base for piece in glyphs[index:end]]
            foot = min(base - height * first.size for base, (_, height) in zip(bases, pieces, strict=True))  # a piece hangs from its base
            base = (max(bases) + foot) / 2 - _AXIS * first.size
            sign = next(filter(None, (sign for sign, _ in pieces)), "")
            at = next((at for at in range(len(opened) - 1, -1, -1) if abs(opened[at].base - base - first.size) < 0.1 * first.size), None)
            before = None if at is None else opened[at].text  # the one before beside the same lines; '' when it was not read
            closes = before is not None and sign not in _OPENS and before == _CLOSES.get(sign, sign)
            first.text = sign if closes or before != "" and _stands_at(glyphs[end:end + 12], base, first.size) else ""
            opened = opened[:at] if closes or before == "" else [*opened[-_OPEN_AT_ONCE:], first]
            first.base, first.tall = base + first.size, (max(bases) - foot) / 2 / first.size
            first.chars = [char for piece in glyphs[index:end] for char in piece.chars]
        index = end
    return found


def _stands_at(following: list[_Glyph], base: float, size: float) -> bool:
    """Whether the first letter of full size stands on the base line, past the limits of a large sign."""
    letter = next((glyph for glyph in following if glyph.font != _LARGE and glyph.size > _SMALLER * size), None)
    return letter is None or abs(letter.base - base) < 0.9 * size


@lru_cache(maxsize=8192)
def _read_as(text: str, fontname: str) -> tuple[str, str | None, str]:
    """A character in LaTeX ('' when nobody can say what it is), its font of formulas, and the style of a letter in a font of text."""
    if text == "\u00b0":
        return r"^\circ", None, ""  # it is raised as it is
    font = _ITALIC if _is_a_capital_of_tex(text, fontname) else _formula_font(fontname, text)
    if text == "[" and _WITH_BRACKETS.match(fontname):
        return text, font, ""
    style = None if font or len(text) != 1 or not text.isalpha() else _TEXT_STYLE.search(fontname.rpartition("+")[2])
    return _in_latex(_as_meant(text, fontname) or "", font) or "", font, str(style.lastgroup) if style else ""


def _under_their_accents(glyphs: list[_Glyph]) -> list[_Glyph]:
    """The letters with the accents set over them: TeX draws an accent right before its letter."""
    found: list[_Glyph] = []
    waiting: _Glyph | None = None
    for glyph in glyphs:
        if found and glyph.text == "=" and found[-1].text == r"\sim" and abs(found[-1].x0 - glyph.x0) < 0.2 * glyph.size:
            glyph.text, glyph.font, glyph.chars = r"\cong", found[-1].font, [*found.pop().chars, *glyph.chars]
        accent = _ACCENTS.get(glyph.char["text"]) or (glyph.text if glyph.text in _WIDE else "")
        if waiting is not None:
            middle = (waiting.x0 + waiting.x1) / 2
            if (glyph.font or glyph.style) and glyph.x0 - 0.1 * glyph.size <= middle <= glyph.x1 + 0.25 * glyph.size:
                glyph.accent, glyph.chars = waiting.accent, [*waiting.chars, *glyph.chars]
            else:
                waiting.accent = ""
                found.append(waiting)
            waiting = None
        if accent and not glyph.accent:
            glyph.accent = accent
            waiting = glyph
        else:
            found.append(glyph)
    return found if waiting is None else [*found, waiting]


@dataclass(eq=False)
class _Row:
    """The letters that stand on one base, each with those raised or lowered after it."""

    glyphs: list[_Glyph]
    base: float
    size: float
    x1: float


def _rows(glyphs: list[_Glyph]) -> list[_Row]:
    rows: list[_Row] = []
    row: _Row | None = None
    for glyph in glyphs:
        if row is not None and _goes_on(row, glyph):
            continue
        over = row if row is not None and _stands_over(row, glyph) else None
        row = _Row([glyph], glyph.base, glyph.size, glyph.x1)
        if glyph.font == _LARGE:
            row.base = glyph.base - glyph.size  # until a letter says it
            row.size = 0.0
        if over is not None:
            rows.remove(over)
            glyph.scripts = [each for one in over.glyphs for each in (one, *one.scripts)]
            glyph.x0 = min(glyph.x0, *(each.x0 for each in glyph.scripts))
        rows.append(row)
    return _joined(rows)


def _joined(rows: list[_Row]) -> list[_Row]:
    """The rows with those of one base next to each other as one: some programs draw a page font by font."""
    found: list[_Row] = []
    for row in sorted(rows, key=lambda row: (round(row.base), row.glyphs[0].x0)):
        for other in reversed(found[-_ROWS_BESIDE:]):
            size = max(row.size, other.size)
            if (row.size and other.size and abs(row.base - other.base) <= _SAME_BASE * size and _SMALLER < row.size / other.size < 1 / _SMALLER
                    and row.glyphs[0].x0 - other.x1 < 3 * size and other.glyphs[0].x0 - row.x1 < 3 * size):
                other.glyphs = sorted([*other.glyphs, *row.glyphs], key=lambda glyph: glyph.x0)
                other.x1 = max(other.x1, row.x1)
                break
        else:
            found.append(row)
    return _with_loose_scripts(found)


def _with_loose_scripts(rows: list[_Row]) -> list[_Row]:
    """The rows without those that are small letters right after a letter of another one, raised or lowered: they are its scripts."""
    found: list[_Row] = []
    by_base = sorted(rows, key=lambda row: row.base)
    bases = [row.base for row in by_base]
    tallest = max((row.size for row in rows), default=0.0)
    for row in rows:
        near = by_base[bisect_left(bases, row.base - tallest):bisect_right(bases, row.base + tallest)]
        home = next(filter(None, (_home_of(row, other) for other in near[:_ROWS_NEAR])), None)
        if home is None:
            found.append(row)
        else:
            home.scripts += [each for glyph in row.glyphs for each in (glyph, *glyph.scripts)]
    return found


def _home_of(row: _Row, other: _Row) -> _Glyph | None:
    """The letter of another row that the letters of a row are raised or lowered at."""
    left = row.glyphs[0].x0
    if other is row or (row.size or row.glyphs[0].size) > _SMALLER * other.size:
        return None
    if not _SAME_BASE * other.size < abs(row.base - other.base) < 1.7 * other.size or not other.glyphs[0].x0 < left < other.x1 + other.size:
        return None
    before = [glyph for glyph in other.glyphs if glyph.x0 < left and left - glyph.x1 < 0.35 * other.size]
    home = max(before, key=lambda glyph: glyph.x0, default=None)
    if home is None or abs(row.base - other.base) > _reach_of(home) * other.size:
        return None
    following = min((glyph.x0 for glyph in other.glyphs if glyph.x0 > left), default=row.x1)
    return home if row.x1 <= following + 0.4 * other.size else None  # the letters after it leave it room


def _reach_of(glyph: _Glyph) -> float:
    """How far from the base of the line a letter raised or lowered at this one stands at most, in sizes."""
    if glyph.font == _LARGE:
        return max(1.7, glyph.tall + 0.6)
    if glyph.text.startswith(r"\begin{"):
        return max(1.1, *(part.tall + 0.2 for part in glyph.parts))
    return 0.0 if glyph.text.startswith(r"\frac") else 1.1 if glyph.font == _BUILT else 0.7  # a fraction takes none without brackets


def _goes_on(row: _Row, glyph: _Glyph) -> bool:
    """Whether the letter belongs to the row; it is put into it."""
    last = row.glyphs[-1]
    size = row.size or glyph.size
    if glyph.font == _LARGE:
        if glyph.text in _OPERATORS and last.scripts:
            _take_its_upper_limit(row, last, glyph)
        if not (row.x1 - 0.4 * size <= glyph.x0 <= row.x1 + 3 * size and -0.4 * size <= glyph.base - row.base <= 2.8 * size) and row.size:
            return False
    elif not row.size:
        # In a small fraction the letters after a sum are as small as its limits, and stand between the two
        small = glyph.size <= _SMALLER * last.size and not (
            last.text in _OPERATORS and 0.6 * last.size < last.base - glyph.base < 0.75 * last.size and glyph.size > 0.6 * last.size)
        # A long limit beside the sign (`k \in A(p, d)`) ends farther from it than the letters after a short one
        if not (last.x0 - 2 * size if small else last.x1 - 0.4 * size) <= glyph.x0 <= max(last.x1 + 3 * size, row.x1 + size):
            return False
        if not last.base - 2.6 * last.size <= glyph.base <= last.base + 0.5 * last.size:
            return False
        if small:
            last.scripts.append(glyph)
            row.x1 = max(row.x1, glyph.x1)
            return True
        row.base, row.size = glyph.base, glyph.size
    elif glyph.size <= _SMALLER * size and abs(glyph.base - row.base) <= _SAME_BASE * size and not any(
            glyph.size <= _SMALLER * script.size or abs(glyph.base - script.base) <= _SAME_BASE * size for script in last.scripts):
        return False  # small capitals, or the text of a figure beside a sign: not lowered
    elif abs(glyph.base - row.base) > _SAME_BASE * size or not _SMALLER * size < glyph.size < size / _SMALLER:
        return _is_a_script(row, last, glyph)
    elif not row.x1 - 0.4 * size <= glyph.x0 <= row.x1 + 3 * size:
        return False
    row.glyphs.append(glyph)
    row.x1 = max(row.x1, glyph.x1)
    return True


def _take_its_upper_limit(row: _Row, last: _Glyph, sign: _Glyph) -> None:
    """Move the letters over a large sign to it: drawn before it, they were taken for raised letters of the bracket before both."""
    opens = last.text in _OPENS  # nothing is raised at such a bracket: a wide limit begins right after it
    over = [script for script in last.scripts if script.base > sign.base and (opens or script.x1 > sign.x0 - 0.1 * sign.size)]
    # The index of a letter of the line above, which ends over the sign, stands higher: `S_{d,order}` over `\sum_C w_C`
    if over and (opens or min(script.base for script in over) - sign.base < _OVER_A_SIGN * sign.size):
        last.scripts = [script for script in last.scripts if script not in over]
        sign.scripts = over
        row.x1 = max(last.x1, *(script.x1 for script in last.scripts), sign.x0)


def _is_a_script(row: _Row, last: _Glyph, glyph: _Glyph) -> bool:
    size = row.size
    if glyph.size > _SMALLER * size:
        return False
    under_a_name = -1.1 * size < glyph.base - row.base < -0.5 * size and (start := _start_of_a_name_with_limits(row)) is not None
    before = last.scripts[-1] if last.scripts else None
    at_a_script = before is not None and (glyph.size <= _SMALLER * before.size and abs(glyph.base - before.base) < _reach_of(before) * before.size
                                          and abs(glyph.x0 - before.x1) < 0.35 * before.size)
    if abs(glyph.base - row.base) > _reach_of(last) * size and not under_a_name and not at_a_script:
        return False
    left = last.x0 - size if last.font == _LARGE else last.x1 - 0.35 * size
    if under_a_name:
        left = start - 3 * size
    if not left <= glyph.x0 <= max(row.x1, last.x1) + (0.7 if last.font == _LARGE else 0.35) * size:
        return False
    last.scripts.append(glyph)
    row.x1 = max(row.x1, glyph.x1)
    return True


def _start_of_a_name_with_limits(row: _Row) -> float | None:
    """Where the row's last word begins when it is a name TeX sets limits under, as in 'lim' and 'sup'."""
    word = ""
    for glyph in reversed(row.glyphs[-6:]):
        if glyph.font or not glyph.text.isalpha():
            break
        word = glyph.text + word
        if word in _WITH_LIMITS:
            return glyph.x0
    return None


def _stands_over(row: _Row, glyph: _Glyph) -> bool:
    """Whether the row is the upper limit of a large sign, which TeX draws before it."""
    return (glyph.text in _OPERATORS and 0 < row.size <= _SMALLER * glyph.size and row.base > glyph.base
            and row.base - glyph.base < glyph.size and row.glyphs[0].x0 < glyph.x1 and row.x1 > glyph.x0)


def _put_together(glyphs: list[_Glyph]) -> list[_Glyph]:
    """The letters with each sign drawn as two as one."""
    found: list[_Glyph] = []
    for glyph in glyphs:
        last = found[-1] if found else None
        sign, reach = _OF_TWO.get((last.text, glyph.text), ("", 0.0)) if last is not None else ("", 0.0)
        if last is not None and sign and not last.scripts and glyph.x0 - last.x1 <= reach * glyph.size:
            found[-1] = replace(glyph, text=sign, x0=min(last.x0, glyph.x0), x1=max(last.x1, glyph.x1))
        else:
            found.append(glyph)
    return found


def _latex_of(glyph: _Glyph) -> str:
    if glyph.text in _NOTHING_ALONE:
        return _UNKNOWN
    text = rf"\mathbf{{{glyph.text}}}" if glyph.style == "bold" else glyph.text
    text = f"{glyph.accent}{{{text}}}" if glyph.accent else text
    return text + _scripts_of(glyph) if glyph.scripts else text


def _scripts_of(glyph: _Glyph) -> str:
    """The raised and the lowered letters after a letter, each in the order they are drawn, with those raised and lowered on them."""
    groups: list[_Row] = []
    for script in sorted(glyph.scripts, key=lambda script: script.x0):
        script.scripts = []
        beside = [(abs(script.base - group.base), position) for position, group in enumerate(groups) if _follows(group, script)]
        if not beside:
            groups.append(_Row([script], script.base, script.size, script.x1))
            continue
        group = groups[min(beside)[1]]
        if script.size <= _SMALLER * group.size and abs(script.base - group.base) > _SAME_BASE * group.size:
            group.glyphs[-1].scripts.append(script)
        else:
            group.glyphs.append(script)
    if glyph.font == _LARGE:
        middle = (glyph.char["y0"] + glyph.char["y1"]) / 2 if glyph.text in _OPERATORS else glyph.base - glyph.size
        if glyph.text in _OPERATORS:
            middle = glyph.base - 0.7 * glyph.size
    else:
        middle = glyph.base
    if glyph.font != _LARGE and any(_lie_in_each_other(one, other) and (one.base > middle) == (other.base > middle)
                                    for position, one in enumerate(groups) for other in groups[:position]):
        return _UNKNOWN  # those of two lines
    raised = "".join(_text_of(group.glyphs) for group in groups if group.base > middle)
    lowered = _lowered([group for group in groups if group.base <= middle], glyph.text in _OPERATORS and glyph.text not in _INTEGRALS)
    primes = re.match(r"'*", raised)[0]
    raised = raised[len(primes):]
    return primes + (f"_{_braced(lowered)}" if lowered else "") + (f"^{_braced(raised)}" if raised else "")


def _lowered(groups: list[_Row], under_an_operator: bool) -> str:
    """What is lowered at a letter. The lines of the limit of a large sign go one under the other from the top, as in
    `\\substack{j=1 \\\\ j\\ne k}`: by their left ends the second was read before the first
    (Pinned by: test_pdf_formulas.py::TestLimitsOfTwoLines)."""
    lines: list[list[_Row]] = []
    if under_an_operator and any(_lie_in_each_other(one, other) for position, one in enumerate(groups) for other in groups[:position]):
        for group in sorted(groups, key=lambda group: -group.base):
            if lines and lines[-1][0].base - group.base <= _SAME_BASE * group.size:
                lines[-1].append(group)
            else:
                lines.append([group])
    if len(lines) < 2:
        return "".join(_text_of(group.glyphs) for group in groups)
    texts = ["".join(_text_of(group.glyphs) for group in sorted(line, key=lambda group: group.glyphs[0].x0)) for line in lines]
    return r"\substack{" + r" \\ ".join(texts) + "}"


def _follows(group: _Row, script: _Glyph) -> bool:
    """Whether the letter goes on the raised or lowered line, or is raised or lowered on its last letter."""
    apart = abs(script.base - group.base)
    if script.x0 < group.glyphs[-1].x1 - 0.35 * group.size:
        return False
    if script.size <= _SMALLER * group.size:
        return apart < 0.75 * group.size
    return script.size < group.size / _SMALLER and apart <= _SAME_BASE * group.size


def _lie_in_each_other(one: _Row, other: _Row) -> bool:
    return min(one.x1, other.glyphs[-1].x1) - max(one.glyphs[0].x0, other.glyphs[0].x0) > 0.1 * one.size


def _braced(text: str) -> str:
    return text if len(text) == 1 else f"{{{text}}}"


def _text_of(glyphs: list[_Glyph]) -> str:
    """The letters of a row in LaTeX, names of functions as such, with a space where the page leaves one: TeX does around relations and
    after commas."""
    text = ""
    index = 0
    glyphs = _put_together(glyphs)
    while index < len(glyphs):
        apart = index > 0 and glyphs[index].x0 - glyphs[index - 1].end > _THIN_SPACE * glyphs[index].size
        word, length = _name_at(glyphs, index)
        if word:
            part = f"\\{word}" if word in _FUNCTIONS else rf"\operatorname{{{word}}}" if word in _OTHER_NAMES else rf"\text{{{word}}}"
            index += length
            if glyphs[index - 1].scripts:
                part += _scripts_of(glyphs[index - 1])
        else:
            part = _latex_of(glyphs[index])
            index += 1
        if apart or _ENDS_IN_A_NAME.search(text) and part[:1].isalnum():
            text += " "
        text += part
    for drawn, sign in _DOTS:
        text = drawn.sub(lambda found, sign=sign: sign + " " * text[found.end():found.end() + 1].isalnum(), text)
    while (together := _ONE_ALPHABET.sub(r"\1{\2\3}", text)) != text:  # `\mathfrak{hol}`, not a command for each letter
        text = together
    return _WORDS_APART.sub(lambda words: words[1].replace(r"} \text{", " "), text)


def _name_at(glyphs: list[_Glyph], index: int) -> tuple[str, int]:
    """The word in a font of text that begins here, up to a gap or a letter with a script, and how many letters it is drawn with;
    ('', 1) for a single letter."""
    word, length = "", 0
    for position in range(index, len(glyphs)):
        glyph = glyphs[position]
        if glyph.font or not glyph.text.isalpha() or glyph.accent or word and glyph.x0 - glyphs[position - 1].end > _WORD_GAP * glyph.size:
            break
        if word in _FUNCTIONS and glyph.style != glyphs[position - 1].style:
            break  # `ln y`, whose letter is in the italic of the text
        word += glyph.text
        length += 1
        if glyph.scripts:
            break
    return (word, length) if len(word) > 1 else ("", 1)


def _formulas_of(row: _Row) -> list[list[_Glyph]]:
    """The stretches of a row that are formulas: letters in the fonts of formulas, with the figures, brackets and names of functions
    between them."""
    glyphs, size = row.glyphs, row.size
    _mark_powers_of_ten(glyphs)
    if not size or not any(glyph.font or any(script.font for script in glyph.scripts) for glyph in glyphs):
        return []
    runs: list[list[_Glyph]] = [[]]
    index = 0
    while index < len(glyphs):
        name, length = _name_at(glyphs, index)
        glyph = glyphs[index]
        gap = glyph.x0 - glyphs[index - 1].end if index else 0.0
        taken = glyphs[index:index + length]
        belongs = (name in _FUNCTIONS or name in _OTHER_NAMES or _has_a_formula_at_it(taken[-1])) if name else bool(glyph.text) and (
            glyph.font is not None or glyph.text in _TEXT_IN_FORMULAS and not (glyph.scripts and glyph.text in _STOPS)
            or any(script.font for script in glyph.scripts) and glyph.text not in _STOPS
            or glyph.text == "d" and _is_a_differential(runs[-1], glyphs[index:index + 2])
            or glyph.style == "bold" or glyph.style == "italic" and not _is_a_word_alone(glyphs, index))
        if index and gap > _CELL_GAP * size and _ends_between(glyphs, index, gap / size):
            runs.append([])
        if belongs:
            runs[-1] += taken
        else:
            runs.append([])
        index += len(taken)
    beside_a_dollar = {beside for place, glyph in enumerate(glyphs) if glyph.char["text"] == "$" for beside in glyphs[max(0, place - 1):place + 2]}
    return [run for run in map(_trimmed, (part for run in runs for part in _cut_at_high_brackets(run)))
            if run and run[0] not in beside_a_dollar and run[-1] not in beside_a_dollar and _shows_more_than_text(run)]


def _is_a_differential(run: list[_Glyph], letters: list[_Glyph]) -> bool:
    """Whether the first letter is the upright `d` of an integral: one is open, and a letter of a formula goes right after it."""
    return len(letters) == 2 and letters[1].font is not None and letters[1].x0 - letters[0].end <= _THIN_SPACE * letters[0].size and any(
        glyph.text in _INTEGRALS for glyph in run)


def _is_a_word_alone(glyphs: list[_Glyph], index: int) -> bool:
    """Whether the letter is the article of a sentence in italics, or its `I`: a space and a word go after it. `a_1^2` and the `a` of `a = b`
    are letters of a formula (Pinned by: test_pdf_formulas.py::TestFractionsInTheItalicOfTheText)."""
    glyph = glyphs[index]
    if glyph.text not in _WORDS_OF_ONE_LETTER or glyph.scripts:
        return False
    if 0 < index < len(glyphs) - 1 and glyphs[index - 1].text == "(" and glyphs[index + 1].text == ")":
        before = glyphs[index - 2] if index > 1 else None  # the number of an item, not `f(a)`
        return before is None or before.text.isdigit() or glyphs[index - 1].x0 - before.end > _THIN_SPACE * glyph.size
    left = glyphs[index - 1] if index else None
    if left is not None and left.style == glyph.style and left.text.isalpha() and glyph.x0 - left.end > _WORD_GAP * glyph.size:
        return True  # a word of the sentence goes before it: `Vitamin A`
    following = glyphs[index + 1] if index + 1 < len(glyphs) else None
    return following is None or not (following.text in _JOINS or following.text in _CLOSES or following.x0 - glyph.end <= _THIN_SPACE * glyph.size)


def _cut_at_high_brackets(run: list[_Glyph]) -> list[list[_Glyph]]:
    """The run, or what stands between its brackets of pieces when it holds a letter nobody can name: the whole would be no formula
    (Pinned by: test_pdf_formulas.py::TestHighBrackets)."""
    if not any(glyph.tall for glyph in run) or _UNKNOWN not in _text_of(run):
        return [run]
    parts: list[list[_Glyph]] = [[]]
    for glyph in run:
        if glyph.tall:
            parts.append([])
        else:
            parts[-1].append(glyph)
    return parts


def _mark_powers_of_ten(glyphs: list[_Glyph]) -> None:
    """Take the figures raised at a 10 for those of a formula, though all of it is set in a font of text: in a cell of a table 10^8 was
    108, beside `$10^{-8}$`."""
    for position, glyph in enumerate(glyphs):
        if not (glyph.scripts and glyph.text == "0" and position and glyphs[position - 1].text == "1" and not glyphs[position - 1].scripts):
            continue
        before = glyphs[position - 2] if position > 1 else None
        alone = before is None or not (before.text.isalnum() or before.text in ".,") or glyphs[position - 1].x0 - before.end > _WORD_GAP * glyph.size
        if alone and all(script.base > glyph.base and (script.text.isdigit() or script.text == ".") for script in glyph.scripts):
            for script in glyph.scripts:
                script.font = script.font or _SIGNS


def _ends_between(glyphs: list[_Glyph], index: int, gap: float) -> bool:
    """Whether a formula ends at the wide gap (in sizes) before the letter of that number: one as wide as between two cells of a table,
    with no sign that joins what stands on its two sides. Such a sign has as much room on its other side: the minus of a
    number in the next cell has none."""
    before, after = glyphs[index - 1], glyphs[index]
    if gap > _GAP:
        return True
    if _LARGE in (before.font, after.font):
        return False
    if after.text in _JOINS and index + 1 < len(glyphs) and (glyphs[index + 1].x0 - after.end) / after.size > gap - _ONE_SIDED:
        return False
    return not (before.text in _JOINS and index > 1 and (before.x0 - glyphs[index - 2].end) / before.size > gap - _ONE_SIDED)


def _has_a_formula_at_it(glyph: _Glyph) -> bool:
    """Whether what is raised or lowered at the last letter of a word is a formula, not the mark of a footnote or of an address ('a, b'),
    nor the number of an author (`_ORCID`) (Pinned by: test_pdf_formulas.py::TestNamesWithRaisedMarks)."""
    if _ORCID.search("".join(script.text for script in glyph.scripts)):
        return False
    return any(script.font and script.text not in _FOOTNOTE_MARKS and (script.base < glyph.base or not script.text.isalnum() and script.text != ",")
               for script in glyph.scripts)


def _is_of_formulas(glyph: _Glyph) -> bool:
    return glyph.font is not None or any(script.font for script in glyph.scripts)


def _trimmed(run: list[_Glyph]) -> list[_Glyph]:
    """The run without what belongs to the sentence at its ends: its commas and full stops, figures a word away, and a bracket whose
    other half is not in the run."""
    alone = _without_partner(run)
    while run:
        size = run[0].size
        first, end = 0, len(run)
        while first < end and (run[end - 1] in alone or not run[end - 1].scripts and run[end - 1].text in _STOPS):
            end -= 1
        while first < end and (run[first] in alone or not run[first].font and run[first].text in _STOPS):
            first += 1
        if end - first < len(run):
            run = run[first:end]
        elif (cut := _away(run, size)) is not None:
            run = run[cut:]
        elif (cut := _away(run[::-1], size)) is not None:
            run = run[:len(run) - cut]
        else:
            return run
    return []


def _away(run: list[_Glyph], size: float) -> int | None:
    """How many letters of text begin the run and stand a word away from the first letter of a formula."""
    if _name_at(run, 0)[0] in _FUNCTIONS:
        return None
    for index, glyph in enumerate(run):
        if _is_of_formulas(glyph) or glyph.text in _JOINS or glyph.text in _OPENS or glyph.text in _CLOSES:
            return None
        if index + 1 < len(run):
            following = run[index + 1]
            apart = max(following.x0 - glyph.end, glyph.x0 - following.end)
            if apart > _WORD_GAP * size and following.text not in _JOINS:
                return index + 1
    return len(run)


def _without_partner(run: list[_Glyph]) -> set[_Glyph]:
    opened: list[_Glyph] = []
    bars = [glyph for glyph in run if glyph.text == "|" and not glyph.font]
    alone: set[_Glyph] = set(bars if len(bars) == 1 else ())  # one set as text is the rule between two columns
    for glyph in run:
        if glyph.text in _OPENS:
            opened.append(glyph)
        elif glyph.text in _CLOSES:
            if opened:
                opened.pop()
            else:
                alone.add(glyph)
    return alone | set(opened)


def _shows_more_than_text(run: list[_Glyph]) -> bool:
    """Whether the run says more in LaTeX than its letters do: something raised or lowered, an accent, a letter of another alphabet, a
    large sign, or two sides of a relation. A single sign or letter stays the character it is ('0.11 ± 0.02', 'the angle θ')."""
    if not any(map(_is_of_formulas, run)) or _UNKNOWN in _text_of(run):
        return False
    if any(glyph.accent or glyph.scripts or glyph.font in (_LARGE, _BUILT) or glyph.text.startswith((r"\math", r"\sqrt")) for glyph in run):
        return True
    return any(sign.text in _RELATIONS and not (before.text in _OPENS and after.text in _CLOSES)
               for before, sign, after in zip(run, run[1:], run[2:], strict=False))


class _PageOfFormulas(DerivedPage):
    """A page with each of its formulas as one character."""

    def __init__(self, page: Page, signs: dict[int, list[dict]], formulas: list[tuple[_Row, list[_Glyph]]],
                 figures: list[LTFigure], in_figures: set[tuple]) -> None:
        super().__init__(page)
        self.root_page = page.root_page
        self.on_its_head = getattr(page, "on_its_head", False)
        self.bbox, self.mediabox, self.cropbox = page.bbox, page.mediabox, page.cropbox
        # The signs that are written otherwise than they are drawn: on their line (`_signs_beside_text`), and as what they mean
        self.signs = {id(char): [meant] for char in page.chars
                      if (meant := _with_its_sign(signs.get(id(char), (char,))[0])) is not char}
        instead = dict(self.signs)
        self.written: dict[int, tuple[list[dict], int]] = {}  # the letters a formula is made of → the formula, and how many they are
        spaces: dict[int, list[dict]] = {}  # those drawn as characters: one within a formula goes with it
        for char in page.chars:
            if char["text"].isspace() and abs(char["matrix"][5]) < _FAR:
                spaces.setdefault(round(char["matrix"][5]), []).append(char)
        in_order = _as_drawn(page, page.chars)
        places = {id(char): place for place, char in enumerate(in_order)}
        for row, run in formulas:
            inside = [char for letter in run for glyph in (letter, *letter.scripts) for char in glyph.chars]
            instead |= {id(char): [] for char in inside}
            instead[id(inside[0])] = one = _as_one(
                row, run, inside, _drawn_before(in_order, min((places[id(char)] for char in inside if id(char) in places), default=0)))
            _note_formula(one[-1]["text"])
            drawn = [placed for char in inside for placed in (char, *self.signs.get(id(char), ()))]
            self.written |= {id(char): (one, len(inside)) for char in drawn}
            left, right = min(char["x0"] for char in inside), max(char["x1"] for char in inside)
            instead |= {id(char): [] for level in (-1, 0, 1) for char in spaces.get(round(row.base) + level, ())
                        if left < (char["x0"] + char["x1"]) / 2 < right and abs(char["matrix"][5] - row.base) < _SAME_BASE * row.size}
        chars = [one for char in in_order for one in instead.get(id(char), [char])]
        self._objects = {**page.objects, "char": chars}
        self._layout = LTPage(page.page_number, (0.0, 0.0, float(page.width), float(page.height)))
        left = float(page.mediabox[0])  # which pdfplumber adds to every place pdfminer gives it
        self._layout.extend(_layout_char({**char, "x0": char["x0"] - left, "x1": char["x1"] - left} if left else char)
                            for char in self._objects["char"] if char["matrix"] not in in_figures)
        self._layout.analyze(page.pdf.laparams)
        self._layout.extend(figures)  # laid out already
        self._objects["textlinehorizontal"] = [self.process_object(line) for line in (
            *_page_text_lines(self._layout), *(line for figure in figures for line in _lines_in(figure)))]

    @property
    def layout(self) -> LTPage:
        return self._layout


def _lines_in(container: LTContainer) -> list[LTTextLineHorizontal]:
    found: list[LTTextLineHorizontal] = []
    for item in container:
        found += [item] if isinstance(item, LTTextLineHorizontal) else _lines_in(item) if isinstance(item, LTContainer) else []
    return found


def _figures_beside_text(page: Page) -> tuple[list[LTFigure], set[tuple]]:
    """The Form XObjects of a page that has most of its text outside them, and where their letters stand: the labels of a figure stay
    lines of their own. A page drawn as one is read as any other."""
    figures = [item for item in getattr(page, "root_page", page).layout if isinstance(item, LTFigure)]
    letters: set[tuple] = set()
    waiting: list[LTContainer] = list(figures)
    while waiting:
        for item in waiting.pop():
            if isinstance(item, LTChar):
                letters.add(item.matrix)
            elif isinstance(item, LTContainer):
                waiting.append(item)
    return (figures, letters) if letters and 2 * len(letters) < len(page.chars) else ([], set())


def _with_its_sign(char: dict) -> dict:
    sign = _as_meant(char["text"], char["fontname"])
    sized = _WITH_ITS_SIZE.fullmatch(sign) if sign else None
    if sized and _formula_font(str(char["fontname"])) == _LARGE:
        sign = sized[1]
    return char if sign is None or sign == char["text"] or char["text"].startswith("$") else {**char, "text": sign}


def _signs_beside_text(rows: list[_Row]) -> dict[int, list[dict]]:
    """The signs of the rows, by the character they are drawn with, each as high as the text beside it, when that moves one."""
    signs = {id(glyph.char): (glyph.char, _as_high_as_its_row(row, glyph)) for row in rows if row.size for glyph in row.glyphs
             if glyph.font not in (None, _ITALIC, _LARGE, _BUILT)}
    signs |= {id(glyph.char): (glyph.char, {**_as_high_as_its_row(row, glyph), "text": glyph.text.removeprefix("\\")})
              for row in rows if row.size for glyph in row.glyphs if glyph.tall and (glyph.text in _OPENS or glyph.text in _CLOSES)}
    moved = any(abs(char[side] - placed[side]) > 0.05 * char["size"] for char, placed in signs.values() for side in ("y0", "y1"))
    return {key: [placed] for key, (_, placed) in signs.items()} if moved else {}


def _as_high_as_its_row(row: _Row, glyph: _Glyph) -> dict:
    """The character on the base of its row, as high as the letters of text beside it: the fonts of signs reach far deeper than those
    of text, so that a sign alone was taken for a line of its own."""
    like = min((glyph for glyph in row.glyphs if glyph.font not in (_LARGE, _BUILT)), default=None, key=lambda glyph: (
        abs(glyph.size - row.size) > 0.1, (None, _ITALIC).index(glyph.font) if glyph.font in (None, _ITALIC) else 2))
    char, up = glyph.char, row.base - (like or glyph).drawn_at
    like = (like or glyph).char
    return {**char, "y0": like["y0"] + up, "y1": like["y1"] + up, "top": like["top"] - up, "bottom": like["bottom"] - up,
            "doctop": like["doctop"] - up, "matrix": (*char["matrix"][:5], row.base)}


def _drawn_before(chars: list[dict], place: int) -> dict | None:
    """The last character drawn before the one at that place, but for spaces."""
    return next((char for char in reversed(chars[max(0, place - _SPACES_MAX):place]) if not char["text"].isspace()), None)


def _as_one(row: _Row, run: list[_Glyph], inside: list[dict], previous: dict | None) -> list[dict]:
    """The formula as a character on the base of its row, after a space where it begins a word: pdfminer sees none before a character
    as wide as that. None past more than a size when the character drawn before it (`previous`) ends the line above, far to the right:
    the formula begins a line of the right column, and the space from the end of the left one left no gap between the columns, so that a
    paragraph of the left one was read in the middle of the right one. Right after a smaller letter, which is on no row of its own, it
    has its space too (Pinned by: test_pdf_formulas.py::TestTheSpaceBeforeAFormula)."""
    model = _as_high_as_its_row(row, next((glyph for glyph in (*run, *row.glyphs) if glyph.font not in (_LARGE, _BUILT)), run[0]))
    x0, x1 = min(char["x0"] for char in inside), max(char["x1"] for char in inside)

    def placed(text: str, x0: float, x1: float) -> dict:
        return {**model, "text": text, "x0": x0, "x1": x1, "width": x1 - x0, "adv": x1 - x0,
                "matrix": (*model["matrix"][:4], x0, model["matrix"][5])}

    before = max((glyph.end for glyph in row.glyphs if glyph.x0 < run[0].x0), default=None)
    begins_its_line = False
    if previous is not None:
        if before is None and x0 - row.size < previous["x1"] <= x0 and previous["top"] < model["bottom"] and previous["bottom"] > model["top"]:
            before = previous["x1"]
        begins_its_line = previous["bottom"] <= model["top"] + 0.5 * row.size and previous["x1"] > x0 + _LINE_OF_A_COLUMN * row.size
    gap = x0 - before if before is not None else 0.0
    space = [placed(" ", before, x0)] if _WORD_GAP * row.size < gap < (1 if begins_its_line else 3) * row.size else []
    return [*space, placed(f"${_text_of(run)}$", x0, x1)]


_SPACES_MAX = 20  # the characters looked at for the one before a formula
_LINE_OF_A_COLUMN = 10  # a line this much longer than its first formula, in sizes, is one of a column and no cell of a table

# A thin rule of a formula is no higher than this (pt); a page with more of them is a drawing
_RULE_HEIGHT, _RULES_MAX = 1.3, 300
_CENTRED, _LONGER = 0.4, 0.35  # the parts of a fraction are in the middle of its rule, and the longer one as long as it, in sizes
_OVER_AN_UNDERLINE = 0.36
_OVER_THE_RULE, _UNDER_THE_RULE = 0.75, 1.1  # how far the base of the parts of a fraction lies from its rule at most, in sizes
_UNDER_THE_RULE_IN_A_LINE = 1.16  # and in a small one within a line, where Word sets the lower part 1.10 to 1.13 under it
_SHIFT_AT_A_RULE = 0.55  # `_SCRIPT_SHIFT` for an exponent right under a rule
_FOR_AN_EXPONENT = 0.1  # the lower part hangs this much deeper when it has an exponent
_AXIS = 0.25  # the middle of a formula, where the rule of a fraction stands, in sizes over the base


def _thin_rules_of(page: Page) -> list[tuple[float, float, float]]:
    """(x0, x1, height from the foot of the page) of the thin level rules of a page, the shortest first."""
    foot = float(page.height) + float(page.mediabox[1])
    rules = {(round(shape["x0"], 2), round(shape["x1"], 2), round(foot - (shape["top"] + shape["bottom"]) / 2, 2))
             for kind in ("rect", "line", "image") for shape in page.objects.get(kind, ())
             if shape["bottom"] - shape["top"] <= _RULE_HEIGHT and 2 < shape["x1"] - shape["x0"] < 0.6 * float(page.width)}
    return sorted(rules, key=lambda rule: rule[1] - rule[0]) if len(rules) <= _RULES_MAX else []


def _with_fractions(glyphs: list[_Glyph], rules: list[tuple[float, float, float]]) -> list[_Glyph]:
    """The letters with each fraction, root and overlined part as one letter, the inner ones first."""
    body = Counter(glyph.size for glyph in glyphs).most_common(1)[0][0] if glyphs else 0.0
    for x0, x1, y in rules:
        near = _letters_near(glyphs, x0, x1, y, body)
        root = next((glyph for glyph in glyphs if glyph.text == r"\sqrt" and abs(glyph.x1 - x0) < 0.12 * glyph.size + 0.5
                     and abs(glyph.base - y) < 0.35 * glyph.size), None)
        under = _nearest_row([glyph for glyph in near if _level_of(glyph) < y and glyph is not root], y, over=False)
        over = [] if root else _nearest_row([glyph for glyph in near if _level_of(glyph) >= y], y, over=True)
        if root is not None and under and under[-1].text in _STOPS and not under[-1].scripts:
            under = under[:-1]  # the full stop of the sentence, under the end of the rule
        if root is not None and _line_of(under):
            made = _stand_in(rf"\sqrt{{{_line_of(under)}}}", [root, *under], root.x0, x1, _base_of(under), _size_of(under))
        elif over and under and _is_a_fraction(over, under, x0, x1, y, beside := _size_beside(glyphs, {*over, *under}, x0, x1, y),
                                                   _size_it_is_raised_at(glyphs, x0, x1, y), body,
                                                   _has_a_sign_at_it(glyphs, over, under, x0, x1, y)) and not any(
                _goes_on_past(glyphs, part, x0, x1, [rule for rule in rules if abs(rule[2] - y) < 1]) for part in (over, under)):
            size = beside or max(_size_of(over), _size_of(under))
            made = _stand_in(rf"\frac{{{_line_of(over)}}}{{{_line_of(under)}}}", [*over, *under], x0, x1, y - _AXIS * size, size)
        elif under and _is_overlined(under, x0, x1, y) and not (over and _stands_on(over, x0, x1, y)):
            made = _stand_in(rf"\overline{{{_line_of(under)}}}", under, min(x0, under[0].x0), x1, _base_of(under), _size_of(under))
        else:
            continue
        parts = set(made.parts)
        first = next(index for index, glyph in enumerate(glyphs) if glyph in parts)
        glyphs = [*glyphs[:first], made, *(glyph for glyph in glyphs[first:] if glyph not in parts)]
    return glyphs


def _with_matrices(glyphs: list[_Glyph], rules: list[tuple[float, float, float]]) -> list[_Glyph]:
    """The letters with each pair of brackets around lines of cells as one letter, a matrix or `\\binom`, the inner ones first
    (Pinned by: test_pdf_formulas.py::TestMatrices)."""
    done: list[_Glyph] = []
    opened: list[int] = []
    for glyph in glyphs:
        done.append(glyph)
        sign = _sign_of(glyph) if glyph.font == _LARGE else ""
        if sign in _MATRICES:
            opened.append(len(done) - 1)
        elif sign in _CLOSES and _CLOSES[sign] in _MATRICES and opened:
            place = opened.pop()
            first, inside = done[place], done[place + 1:-1]
            if _sign_of(first) == _CLOSES[sign] and abs(first.base - glyph.base) < 0.1 * first.size and len(inside) < _MOST_IN_A_MATRIX and (
                    made := _matrix_of(first, inside, glyph, rules)):
                done[place:] = [made]
    return done


def _matrix_of(first: _Glyph, inside: list[_Glyph], last: _Glyph, rules: list[tuple[float, float, float]]) -> _Glyph | None:
    """What two brackets and the lines between them are as one letter; nothing when the lines are not set about the middle of the brackets
    as TeX sets rows, or hold a letter nobody can name."""
    inside = _with_dots_in_one(inside)
    full = [glyph for glyph in inside if glyph.font != _LARGE]
    size = max((glyph.size for glyph in full), default=0.0)
    bases = [glyph.base for glyph in full if glyph.size > _SMALLER * size]
    if not bases or max(bases) - min(bases) < size or any(not first.x1 - 0.3 * size < glyph.x0 < last.x0 + 0.1 * size for glyph in full):
        return None
    kept = [glyph.scripts for glyph in inside]
    for glyph in inside:
        glyph.scripts = []
    lines = _lines_of(inside)
    small, text = size < _SMALLER * first.size, ""
    if len(lines) > 1 and _stands_about(first, lines, size):
        between = [(x0, x1) for x0, x1, y in rules if first.x0 < x0 and x1 < last.x1 and min(bases) < y < max(bases) and not any(
            glyph.font == _BUILT and glyph.x0 - 1 < x0 and x1 < glyph.x1 + 1 for glyph in inside)]
        text = _fraction_in(lines, between, _sign_of(first)) if between else _rows_of_cells(lines, size, _sign_of(first), small)
    for glyph, scripts in zip(inside, kept, strict=True):
        glyph.scripts = scripts
    if not text or _UNKNOWN in text:
        return None
    size = first.size if small else size
    middle = first.base - (0.75 if first.tall else _half_height_of(first, lines)) * first.size
    parts = [full[0], first, *(glyph for glyph in inside if glyph is not full[0]), last]
    return _stand_in(text, parts, first.x0, last.x1, middle - _AXIS * size, size)


def _fraction_in(lines: list[list[_Glyph]], rules: list[tuple[float, float]], sign: str) -> str:
    """Two lines between brackets as a fraction when one rule is as long as the longer of them; nothing when rules stand there otherwise."""
    ends = min(line[0].x0 for line in lines), max(glyph.end for line in lines for glyph in line)
    if len(lines) != 2 or len(rules) != 1 or any(abs(one - other) > 1.5 for one, other in zip(rules[0], ends, strict=True)):
        return ""
    return rf"{sign}\frac{{{_text_of(lines[0])}}}{{{_text_of(lines[1])}}}{_OPENS[sign]}"


def _half_height_of(bracket: _Glyph, lines: list[list[_Glyph]]) -> float:
    """Half the height of a bracket of one piece, in sizes, of those there are the one the lines stand about: fonts number them differently."""
    size = _size_of([glyph for line in lines for glyph in line])
    found = (bracket.base - (_base_of(lines[0]) + _base_of(lines[-1])) / 2 - _AXIS * size) / bracket.size
    return min(_HALF_HEIGHTS, key=lambda half: abs(half - found))


def _stands_about(bracket: _Glyph, lines: list[list[_Glyph]], size: float) -> bool:
    """Whether the middle of the lines is the middle of the bracket, and the bracket as high as they are."""
    upper, lower = _base_of(lines[0]), _base_of(lines[-1])
    half = 0.75 if bracket.tall else _half_height_of(bracket, lines)
    high = (bracket.tall or half) * bracket.size > (upper - lower) / 2 + (0.35 if size > _SMALLER * bracket.size else 0.2) * size
    return high and abs(bracket.base - (upper + lower) / 2 - _AXIS * size - half * bracket.size) < 0.15 * bracket.size


def _rows_of_cells(lines: list[list[_Glyph]], size: float, sign: str, small: bool) -> str:
    """The lines as the rows of a matrix. A column ends where no line has a letter for 0.4 of a size (the gaps in a
    formula are 0.3 at most, those between columns 0.45 at least); two lines of one column in round
    brackets, as far apart as TeX sets the parts of a binomial, are one."""
    spans = sorted((glyph.x0, glyph.end) for line in lines for glyph in line)
    starts, end = [], -_FAR
    for x0, x1 in spans:
        if x0 - end > 0.4 * size:
            starts.append(x0)
        end = max(end, x1)
    columns = list(zip(starts, [*starts[1:], _FAR], strict=True))
    rows = [[_text_of([glyph for glyph in line if x0 <= glyph.x0 < x1]) for x0, x1 in columns] for line in lines]
    apart = _base_of(lines[0]) - _base_of(lines[-1])
    of_two = len(rows) == 2 and len(columns) == 1 and sign == "(" and not any(glyph.font == _BUILT for glyph in lines[1])
    if of_two and (small or 1.35 * size < apart < 1.42 * size):
        return rf"\binom{{{rows[0][0]}}}{{{rows[1][0]}}}"
    written = r" \\ ".join(" & ".join(row) for row in rows)
    return rf"\begin{{{_MATRICES[sign]}}} {written} \end{{{_MATRICES[sign]}}}"


def _with_dots_in_one(glyphs: list[_Glyph]) -> list[_Glyph]:
    """The letters with three full stops one under the other, or down a slope, as `\\vdots` and `\\ddots`, on the line of the last."""
    found: list[_Glyph] = []
    for glyph in glyphs:
        found.append(glyph)
        dots = found[-3:]
        if len(dots) == 3 and all(dot.text == "." and dot.font != _BUILT for dot in dots):
            steps = [(after.x0 - before.x0, before.base - after.base) for before, after in zip(dots, dots[1:], strict=False)]
            if all(0.2 * glyph.size < down < 0.6 * glyph.size and -0.05 * glyph.size < right < glyph.size for right, down in steps):
                text = r"\vdots" if steps[0][0] < 0.1 * glyph.size else r"\ddots"
                found[-3:] = [_stand_in(text, dots, dots[0].x0, glyph.x1, glyph.base, glyph.size)]
    return found


def _with_cases(glyphs: list[_Glyph]) -> list[_Glyph]:
    """The letters with each high left brace and the lines after it as one letter, `\\begin{cases}`, the lowest brace first
    (Pinned by: test_pdf_formulas.py::TestCases)."""
    braces = [(height, glyph) for glyph in glyphs if glyph.font == _LARGE and (height := _height_as_a_brace(glyph))]
    for height, brace in sorted(braces, key=lambda found: found[0]):
        place = glyphs.index(brace)
        run = _letters_of_cases(glyphs[place + 1:], brace, height)
        if not run or not (text := _cases_of(run, brace)):
            continue
        size = _size_of(run)
        middle = brace.base - (0.75 if brace.tall else height / 2) * brace.size
        base, before = middle - _AXIS * size, glyphs[place - 1] if place else None
        if before is not None and abs(before.base - base) < 0.3 * size and before.size > _SMALLER * size:
            base, size = before.base, before.size
        like = next(glyph for glyph in run if glyph.font != _LARGE)  # the box of the brace reaches down to the next line of the page
        made = _stand_in(text, [like, brace, *(glyph for glyph in run if glyph is not like)], brace.x0, max(glyph.x1 for glyph in run), base, size)
        glyphs = [*glyphs[:place], made, *glyphs[place + 1 + len(run):]]
    return glyphs


def _sign_of(glyph: _Glyph) -> str:
    """The large sign, also where it is drawn in pieces beside several lines, which leave it a sign nobody knows."""
    return glyph.text or (_piece_of(glyph.char["text"]) or ("",))[0]


def _height_as_a_brace(glyph: _Glyph) -> float:
    """How high the glyph is when it is a left brace that several lines fit beside, in sizes, otherwise 0."""
    if glyph.tall:
        return 2 * glyph.tall if _sign_of(glyph) == r"\{" else 0.0
    return _height_of_a_brace(glyph.char["text"])


def _letters_of_cases(following: list[_Glyph], brace: _Glyph, height: float) -> list[_Glyph]:
    """The letters drawn right after the brace that stand beside it, line under line; none when they are no whole lines. TeX draws one
    line after the other: what comes back up is no part of them, and stands after all of them."""
    top = brace.base + (brace.tall - 0.75 if brace.tall else 0) * brace.size
    foot = top - height * brace.size
    size, base, end = 0.0, top, brace.x1
    for place, glyph in enumerate(following):
        if glyph.x0 < brace.x1 - 0.2 * brace.size or not foot - 0.2 * glyph.size < glyph.base < top + 0.5 * glyph.size:
            return following[:place]
        if glyph.font != _LARGE and glyph.size > _SMALLER * size:
            if size and glyph.base > base + 0.5 * glyph.size:
                return following[:place] if glyph.x0 > end - 0.5 * size else []
            size, base = max(size, glyph.size), glyph.base
        end = max(end, glyph.x1)
    return following


def _cases_of(run: list[_Glyph], brace: _Glyph) -> str:
    """The lines after a brace in LaTeX, each with its value and its condition; nothing when they are none."""
    kept = [glyph.scripts for glyph in run]
    for glyph in run:
        glyph.scripts = []
    lines = [] if _closes_it(run) else _lines_of(run)
    text = ""
    if len(lines) > 1 and min(line[0].x0 for line in lines) - brace.x1 < brace.size:
        split = _start_of_the_conditions(lines) - 1.5
        columns = [([glyph for glyph in line if glyph.x0 < split], [glyph for glyph in line if glyph.x0 >= split]) for line in lines]
        written = [" & ".join(_with_its_words(_text_of(part)) for part in parts if part) for parts in columns]
        text = r"\begin{cases} " + r" \\ ".join(written) + r" \end{cases}"
    for glyph, scripts in zip(run, kept, strict=True):
        glyph.scripts = scripts
    return "" if _UNKNOWN in text else text


def _lines_of(run: list[_Glyph]) -> list[list[_Glyph]]:
    """The letters of each line, from the top; nothing when one is small or stands close under another: the limits of a sign or the
    parts of a fraction that were not read."""
    lines: list[list[_Glyph]] = []
    size, base = max((glyph.size for glyph in run if glyph.font != _LARGE), default=0.0), 0.0
    for row in sorted(_rows(run), key=lambda row: (-round(row.base), row.glyphs[0].x0)):
        if row.size <= _SMALLER * size:
            return []
        if lines and abs(base - row.base) < 0.3 * size:
            lines[-1] += row.glyphs
        elif lines and base - row.base < size:
            return []
        else:
            lines.append([*row.glyphs])
            base = row.base
    return [sorted(line, key=lambda glyph: glyph.x0) for line in lines]


def _closes_it(run: list[_Glyph]) -> bool:
    """Whether a high right brace among the letters has its other half before them: they are a set, not cases."""
    opened = 0
    for glyph in run:
        opened += glyph.font == _LARGE and (glyph.text == r"\{") - (glyph.text == r"\}")
        if opened < 0:
            return True
    return False


def _with_its_words(text: str) -> str:
    """The formula with the words next to each other as one text, and with the spaces around it, which LaTeX leaves out of a formula."""
    text = _WORDS.sub(lambda found: r"\text{" + found[0].replace(r"\text{", "").replace("}", "") + "}", text)
    text = _AFTER_WORDS.sub(r"\1 } ", text)
    return _BEFORE_WORDS.sub(lambda found: found[0] if found[1] in _JOINS and found[1] != "|" else rf"{found[1]} \text{{ ", text)


def _start_of_the_conditions(lines: list[list[_Glyph]]) -> float:
    """Where the conditions begin: after a gap, at one place in most lines and past the end of the others. A place that only one line has
    is none when another line has a gap elsewhere."""
    starts = [[glyph.x0 for before, glyph in zip(line, line[1:], strict=False) if glyph.x0 - before.end > 0.8 * glyph.size] for line in lines]
    best, place = 1 if sum(map(bool, starts)) > 1 else 0, _FAR
    for x in sorted(x for found in starts for x in found):
        begun = [any(abs(x - other) < 1.5 for other in found) for found in starts]
        if sum(begun) > best and all(there or line[-1].end < x for there, line in zip(begun, lines, strict=True)):
            best, place = sum(begun), x
    return place


def _level_of(glyph: _Glyph) -> float:
    """Where the letter is drawn: a sign of a font of all of mathematics on the line, though its limits are taken as if it hung from over it."""
    return glyph.drawn_at if glyph.font == _LARGE else glyph.base


def _letters_near(glyphs: list[_Glyph], x0: float, x1: float, y: float, body: float) -> list[_Glyph]:
    """The letters over and under a rule, each no more than three of its sizes away, and the smaller ones that touch these."""
    near: list[_Glyph] = []
    for glyph in glyphs:
        away = abs(_level_of(glyph) - y)
        if x0 - 1.5 <= (glyph.x0 + glyph.x1) / 2 <= x1 + 1.5 and away < 3 * max(glyph.size, body) and (
                away < 3 * glyph.size or any(_touches(before, glyph) for before in near)):
            near.append(glyph)
    return near


def _touches(before: _Glyph, glyph: _Glyph) -> bool:
    """Whether the letter is the next one of an index, or the index of one: the `min` of `E_{min}` under an integral."""
    return before.font != _LARGE and glyph.size <= before.size and abs(glyph.x0 - before.x1) < 0.15 * before.size and (
        abs(glyph.base - before.base) < _SHIFT_AT_A_RULE * before.size)


def _stand_in(text: str, parts: list[_Glyph], x0: float, x1: float, base: float, size: float) -> _Glyph:
    chars = [char for part in parts for char in part.chars]
    return _Glyph(text, parts[0].char, _BUILT, size, base, x0, x1, chars, parts=parts, drawn_at=parts[0].drawn_at)


def _size_of(glyphs: list[_Glyph]) -> float:
    return max(glyph.size for glyph in glyphs)


def _base_of(glyphs: list[_Glyph]) -> float:
    size = _size_of(glyphs)
    return next(glyph.base for glyph in glyphs if glyph.size == size)


def _nearest_row(glyphs: list[_Glyph], y: float, over: bool) -> list[_Glyph]:
    """The letters of the line right over or right under a rule, with those raised and lowered in it."""
    full = [glyph for glyph in glyphs if glyph.font != _LARGE]
    if not full:
        return []
    nearest = min(full, key=lambda glyph: (glyph.base - y if over else y - glyph.base - glyph.size))
    # The nearest letter may be an exponent, which stands a little higher under a rule than elsewhere
    line = [glyph for glyph in full if abs(glyph.base - nearest.base) < (
        _SCRIPT_SHIFT if nearest.size > _SMALLER * glyph.size else _SHIFT_AT_A_RULE) * glyph.size]
    size = max((glyph.size for glyph in line), default=nearest.size)
    base = next((glyph.base for glyph in line if glyph.size == size), nearest.base)
    if (base - y if over else y - base) > (2 if any(glyph.font == _BUILT for glyph in line) else 1.6) * size:
        return []
    # The limit of a large sign may be nearer to the rule than its line is
    if line := [glyph for glyph in full if glyph.size > size / _SMALLER and abs(glyph.base - base) < 0.8 * size]:
        size, base = line[0].size, line[0].base
    return [glyph for glyph in glyphs if (0 < glyph.base - base < 2.6 * size if glyph.font == _LARGE else abs(glyph.base - base) < 0.8 * size)]


def _is_a_fraction(over: list[_Glyph], under: list[_Glyph], x0: float, x1: float, y: float, beside: float,
                   raised_at: float, body: float, at_a_sign: bool = False) -> bool:
    """Whether the rule is as long as the longer of the two and each is in the middle of it, as TeX sets a fraction: a rule of a
    table has cells over and under it that begin where they like."""
    parts = (*over, *under)
    small = 0 < _size_of(over) <= _SMALLER * (beside or raised_at)
    if not any(map(_is_of_formulas, parts)) and not all(glyph.text.isdigit() for glyph in parts) and not (
            at_a_sign and (_stand_as_tex_sets_them(over, under, y) or small and _may_be_of_a_formula(over) and _may_be_of_a_formula(under))):
        return False
    words = any(map(_has_words, (over, under))) and not ((beside or at_a_sign) and _stand_as_tex_sets_them(over, under, y))
    if words or any(map(_without_partner, (over, under))) or not _stand_close(over, under, y, small):
        return False
    if all(glyph.text.isdigit() for glyph in parts) and not beside and _size_of(over) >= _SMALLER * body:
        return False  # a number of a table underlined, over the next one
    spans = [(min(glyph.x0 for glyph in part), max(glyph.x1 for glyph in part)) for part in (over, under)]
    size = max(_size_of(over), _size_of(under))
    if x1 - x0 - max(right - left for left, right in spans) >= _LONGER * size or any(
            abs(left + right - x0 - x1) > _CENTRED * size for left, right in spans):
        return False
    # With an unknown letter in it the whole line would be written as it is drawn
    return all(line and _UNKNOWN not in line for line in map(_line_of, (over, under)))


def _has_a_sign_at_it(glyphs: list[_Glyph], over: list[_Glyph], under: list[_Glyph], x0: float, x1: float, y: float) -> bool:
    """Whether a letter in a font of formulas, or a fraction, stands right beside the rule with its middle at it. Where the letters of a
    formula are those of the italic of the text (mathdesign, txfonts, kpfonts) nothing in `2L/c` is of such a font but the `=` before it
    (Pinned by: test_pdf_formulas.py::TestFractionsInTheItalicOfTheText)."""
    parts = {*over, *under}
    as_tex = _stand_as_tex_sets_them(over, under, y)
    if all(_AMOUNT.fullmatch("".join(glyph.text for glyph in part)) for part in (over, under)):
        return False  # two values of a table, the upper one underlined
    return any(glyph.font is not None and glyph not in parts and glyph.text not in _NO_SIGN_OF_A_FRACTION and "arrow" not in glyph.text
               and -0.1 * glyph.size < max(glyph.x0 - x1, x0 - glyph.x1) < (3 if as_tex else 1) * glyph.size
               and (abs(y - glyph.base) < 2 * glyph.size if glyph.font == _LARGE else abs(glyph.base + _AXIS * glyph.size - y) < 0.1 * glyph.size)
               for glyph in glyphs)


def _may_be_of_a_formula(part: list[_Glyph]) -> bool:
    """Whether the letters, in fonts of text, are those of a formula: in italics, figures, signs, the name of a function or an index."""
    index, size = 0, _size_of(part)
    while index < len(part):
        name, length = _name_at(part, index)
        glyph = part[index]
        if not (glyph.style or glyph.text in _TEXT_IN_FORMULAS or glyph.size <= _SMALLER * size or name in _FUNCTIONS):
            return False
        index += length
    return True


def _has_words(glyphs: list[_Glyph]) -> bool:
    """Whether two words or more stand among the letters, as in a line of text. A letter and its index (`d_i`) are no word, nor are the
    name of a function and the letter right after it (`ln y`), which is of another font."""
    words = 0
    for _, same in groupby(glyphs, key=lambda glyph: (glyph.size, glyph.style)):
        line, index = list(same), 0
        while index < len(line):
            word, length = _name_at(line, index)
            words += bool(word) and word not in _FUNCTIONS and word not in _OTHER_NAMES
            index += length
    return words > 1


def _stand_close(over: list[_Glyph], under: list[_Glyph], y: float, small: bool) -> bool:
    """Whether the lines over and under a rule are where TeX sets them in a fraction: the upper one 0.43 of its size over the rule, or
    right on it in a `small` one within a line of text, and the lower one 0.94 of its size under it, in a small one of Word 1.13
    (Pinned by: test_pdf_formulas.py::TestFractionsInALineOfWord). The rule that underlines a
    number is nearer to it. A part that is a fraction itself, or holds a large sign, is as high as it is."""
    high, deep = (any(glyph.font in (_LARGE, _BUILT) for glyph in part) for part in (over, under))
    lowest = (_UNDER_THE_RULE_IN_A_LINE if small else _UNDER_THE_RULE) + _has_an_exponent(under) * _FOR_AN_EXPONENT
    return ((small or _base_of(over) - y >= _OVER_AN_UNDERLINE * _size_of(over)) and (
        high or _base_of(over) - y <= _OVER_THE_RULE * _size_of(over)) and (
        deep or y - _base_of(under) <= lowest * _size_of(under)))


def _stand_as_tex_sets_them(over: list[_Glyph], under: list[_Glyph], y: float) -> bool:
    """Whether both parts are as far from the rule as in a fraction of a formula of its own, to a few hundredths of a size: the names
    in it (`Precision + Recall`) are no line of text then. The rows of a table stand farther from its rules. An index in the upper part
    raises it a little, and an exponent in the lower one lowers that."""
    return 0.4 <= (_base_of(over) - y) / _size_of(over) <= (0.58 if _has_an_index(over) else 0.47) and (
        0.88 <= (y - _base_of(under)) / _size_of(under) <= (1.05 if _has_an_exponent(under) else 1))


def _has_an_exponent(glyphs: list[_Glyph]) -> bool:
    size, base = _size_of(glyphs), _base_of(glyphs)
    return any(glyph.size <= _SMALLER * size and glyph.base - base > _SAME_BASE * size for glyph in glyphs)


def _has_an_index(glyphs: list[_Glyph]) -> bool:
    size, base = _size_of(glyphs), _base_of(glyphs)
    return any(glyph.size <= _SMALLER * size and base - glyph.base > _SAME_BASE * size for glyph in glyphs)


def _goes_on_past(glyphs: list[_Glyph], part: list[_Glyph], x0: float, x1: float, rules: list[tuple[float, float, float]]) -> bool:
    """Whether the line of the letters goes on past the rule, as a line of text does over a word with a rule of its own: right before
    or after it stand letters on the same base that have no rule of the same height to themselves."""
    size, base = _size_of(part), _base_of(part)
    return any(abs(glyph.base - base) < 0.1 * size and glyph.font not in (_BUILT, _LARGE) and glyph not in part
               and (0 <= x0 - glyph.x1 + 0.1 * size < 0.7 * size or 0 <= glyph.x0 - x1 + 0.1 * size < 0.7 * size)
               and not any(left - 1.5 <= (glyph.x0 + glyph.x1) / 2 <= right + 1.5 for left, right, _ in rules)
               and not _is_beside_a_larger(glyph, glyphs if glyph.x0 < x1 - 0.1 * size else [larger for larger in glyphs if larger.x0 >= x1 - 1])
               for glyph in glyphs)


def _is_beside_a_larger(small: _Glyph, glyphs: list[_Glyph]) -> bool:
    """Whether the letter is one raised or lowered after a letter of the line, as the one before a small fraction may be, or a limit of
    a large sign: that of an integral stands as high as the lower part of the fraction after it."""
    return any(glyph.size >= small.size / _SMALLER and (
        -small.size <= small.x0 - glyph.x1 < 3 * small.size and abs(small.base - glyph.base) < 3 * glyph.size if glyph.font == _LARGE else
        -0.1 * small.size <= small.x0 - glyph.x1 < 3 * small.size
        and _SAME_BASE * glyph.size < abs(small.base - glyph.base) < _reach_of(glyph) * glyph.size) for glyph in glyphs)


def _is_overlined(under: list[_Glyph], x0: float, x1: float, y: float) -> bool:
    left, right, size = min(glyph.x0 for glyph in under), max(glyph.x1 for glyph in under), _size_of(under)
    if not any(glyph.font for glyph in under) or {glyph.text for glyph in under} & _STOPS or not _line_of(under):
        return False
    if _without_partner(under) or any(_name_at(under, index)[0] for index in range(len(under))):
        return False  # part of a line of text, under the rule of a table
    return (abs(left - x0) < 0.15 * size and abs(right - x1) < 0.15 * size
            and 0.4 * size < y - _base_of(under) < 1.1 * size)


def _stands_on(over: list[_Glyph], x0: float, x1: float, y: float) -> bool:
    """Whether the letters stand right on the rule and in its middle: it is the rule of a fraction, read or not."""
    left, right, size = min(glyph.x0 for glyph in over), max(glyph.x1 for glyph in over), _size_of(over)
    return left >= x0 - 1 and right <= x1 + 1 and abs(left + right - x0 - x1) < 0.4 * size and _base_of(over) - y < _OVER_THE_RULE * size


def _size_beside(glyphs: list[_Glyph], parts: set[_Glyph], x0: float, x1: float, y: float) -> float:
    """The size of the letters of the line a fraction stands in: its rule is at the middle of their signs, and of a bracket of pieces,
    beside which smaller letters are those of another line."""
    beside = [(max(glyph.x0 - x1, x0 - glyph.x1), glyph.size, glyph.tall) for glyph in glyphs
              if glyph not in parts and (glyph.font != _LARGE or glyph.tall) and -1 < max(glyph.x0 - x1, x0 - glyph.x1) < 3 * glyph.size
              and abs(glyph.base + (_AXIS - bool(glyph.tall)) * glyph.size - y) < 0.1 * glyph.size]
    bracket = max((size for _, size, tall in beside if tall), default=0.0)
    return min(((away, size) for away, size, tall in beside if not tall and size > _SMALLER * bracket), default=(0.0, bracket))[1]


def _size_it_is_raised_at(glyphs: list[_Glyph], x0: float, x1: float, y: float) -> float:
    """The size of the letter right before or after a rule that the fraction of it may be an exponent or an index of; 0 when there is none,
    as at a number underlined in a cell, over the one of the next row."""
    return max((glyph.size for glyph in glyphs if -0.2 * glyph.size <= max(x0 - glyph.x1, glyph.x0 - x1) < 0.6 * glyph.size and (
        abs(y - glyph.base) < 3 * glyph.size if glyph.font == _LARGE else -0.5 * glyph.size < y - glyph.base < 1.1 * glyph.size)), default=0.0)


def _line_of(glyphs: list[_Glyph]) -> str:
    """The letters in LaTeX when they are one line, otherwise nothing. They are left as they were: what stands by a rule may be no part of
    a formula after all."""
    kept = [glyph.scripts for glyph in glyphs]
    for glyph in glyphs:
        glyph.scripts = []
    rows = _rows(glyphs)
    text = _text_of(rows[0].glyphs) if len(rows) == 1 else ""
    for glyph, scripts in zip(glyphs, kept, strict=True):
        glyph.scripts = scripts
    return text


def _with_its_formulas(page: Page) -> Page:
    """The page with its formulas in LaTeX when it is set in the fonts of TeX, otherwise the page itself."""
    if len(page.chars) > _GLYPHS_MAX or not any(map(_formula_font, {str(char["fontname"]) for char in page.chars})):
        return page
    figures, in_figures = _figures_beside_text(page)
    chars = [char for char in _as_drawn(page, page.chars) if char["matrix"] not in in_figures]
    rules = _thin_rules_of(page)
    glyphs = _with_fractions(_glyphs(chars, getattr(getattr(page, "root_page", page).layout, _RISES, {})), rules)
    glyphs = _with_cases(_with_matrices(glyphs, rules))
    rows = _rows(glyphs)
    formulas = [(row, run) for row in rows for run in _formulas_of(row)]
    signs = _signs_beside_text(rows)
    return _PageOfFormulas(page, signs, formulas, figures, in_figures) if formulas or signs else page


_WRITTEN = "formulas_written"  # on the page as it is drawn: the page its lines were read from, with its formulas


def _letters_read(page: Page) -> list[dict]:
    """The characters the lines of the page were made of before its formulas were written: without the copies of a text drawn twice,
    and the signs as high as their lines (`_signs_beside_text`)."""
    read = page.__dict__.get(_WRITTEN)
    return [read.signs.get(id(char), (char,))[0] for char in read.parent_page.chars] if read else page.chars


def _as_written(page: Page, chars: list[dict], share: float = 0.0) -> list[dict]:
    """The characters with those of a formula as the formula, whole: a link or a strike is set on the text of the lines, which holds
    formulas as one character. With a `share`, only a formula of which more than that part is among them."""
    read = page.__dict__.get(_WRITTEN)
    if read is None:
        return chars
    written = read.written
    held = Counter(id(written[id(char)][0]) for char in chars if id(char) in written)
    found: list[dict] = []
    for char in chars:
        if id(char) not in written:
            found.append(char)
            continue
        formula, letters = written[id(char)]
        if held.pop(id(formula), 0) > share * letters:
            found += formula
    return found
