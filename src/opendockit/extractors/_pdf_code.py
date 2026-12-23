"""Listings of code on a PDF page: found, and written as code blocks with their indentation.

A PDF has no code blocks. A listing is lines of text in a font of fixed pitch, and read as text it lost what the font shows:
the indentation (which is syntax in Python and YAML), the blank lines, the columns of its comments, and a line that starts
with `#` was a heading or got a backslash.

A fixed pitch alone says little: press releases, forms, receipts, court papers and Japanese prose are set in one too. A
block is taken for code only when its lines read as code as well (`_reads_as_code`), and everything that is not taken goes on as
it did: this module changes nothing on a page where it finds no code.
"""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from itertools import pairwise
import re
import statistics

from opendockit._compat import sum
from opendockit.extractors._code_lines import _CJK, _SENTENCE, _STATEMENT_MAX, _fenced, _is_statement, _mostly_cjk, _read_as_code
from opendockit.extractors._pdf_chars import _drawn_text
from opendockit.extractors._pdf_model import _Line, _Page
from opendockit.extractors._pdf_outline import _squeezed


# How far the widths of the letters of a font of fixed pitch may lie apart, in shares of the character size
_WIDTH_SPREAD = 0.02
# Letters and signs that are narrow in every proportional font. A font is of fixed pitch when some of these and some other
# letters were seen, all equally wide (figures say nothing: they are equally wide in most fonts)
_NARROW = frozenset("ijltfrI.,:;'|()[]!")
_FIGURES = frozenset("0123456789")
_LETTERS_SEEN_MIN = 5
# How far off a whole number of characters a line may start to stand on the grid of its block, in characters
_GRID_TOLERANCE = 0.2
# The largest step from one line of a block to the next, in line heights: two blank lines between functions
_LINE_STEP_MAX = 4.5
# ... and of a line that starts off the grid: LaTeX sets the indentation of a listing in units of its own
_NEXT_LINE_MAX = 1.8
# A line of code is not set larger than the text around it. A command set as a title is
_SIZE_MAX_RATIO = 1.1
# A document whose text itself is set in a font of fixed pitch (a typescript, a memo) shows no code by its font: this share of
# the letters must stand in other fonts
_OTHER_FONTS_MIN = 0.2
# The listings that show which font a document sets its code in
_CODE_BLOCKS_MIN = 3
# The longest indentation written, in characters
_INDENT_MAX = 120
# How far from the code the number of a line may end, in characters, and how far apart the numbers may start or end, in points
_NUMBER_GAP_MAX = 6.0
_NUMBERS_APART_MAX = 1.5
# A second column of text: this share of the width of the page, and this many lines of it beside others
_COLUMN_WIDTH_MIN = 0.2
_COLUMN_LINES_MIN = 3
_COLUMNS_MAX = 6
# How far apart two pieces of a line of code may stand that is no comment, in characters
_PIECE_GAP_MAX = 30
# How often a page is looked at again because a listing on it broke, before it is read without any
_LOOKS_MAX = 3

# What a comment or a text in quotes opens with
_OPENS_TEXT = re.compile(r"#|//|/\*|--|<!--|['\"%;]")
_OPENS_COMMENT = re.compile(r"#|//|/\*|--|<!--|;|%")
_LINE_NUMBER = re.compile(r"\d{1,5}$")
# The marks a line of code may take from the font of its Hangul (`_text_goes_on`)
_QUOTE_MARKS = frozenset("\"'")
# A line begins where the text of a page does when it begins less than this right of it, in points, and a name in the margin
# ends this far or further before it (`_apart_from_names`)
_EDGE_SLACK = 1.0
# Two pieces stand on one line when their middles are no further apart than this share of a height: of the lower of the
# two where the lines are put in order (`_row_by_row`), of the later one where it joins its row (`_blocks`)
_SAME_LINE = 0.3


@dataclass
class _Block:
    """Lines of fixed pitch that stand on one grid, one below the other. `rows` holds the pieces of each line."""
    pitch: float
    left: float
    rows: list[list[_Line]]

    @property
    def bottom(self) -> float:
        return max(line.bottom for line in self.rows[-1])

    @property
    def right(self) -> float:
        return max(line.x1 for row in self.rows for line in row)


class _ByHeight:
    """The lines of a page by their middle, so that a block looks at the lines beside it and not at the whole page, where its
    second column of text begins, and where its text begins (`text_left`, or None)."""

    def __init__(self, lines: list[_Line], width: float) -> None:
        self._lines = sorted(lines, key=lambda line: line.top + line.bottom)
        self._middles = [(line.top + line.bottom) / 2 for line in self._lines]
        self.wide = width * _COLUMN_WIDTH_MIN
        self._columns = self._second_columns(self.wide)
        edges: dict[int, list[float]] = {}
        for line in lines:
            if line.typed is None and line.x1 - line.x0 >= self.wide:
                edges.setdefault(round(line.x0), []).append(line.x0)
        # Where the text of the page begins: the leftmost place, rounded to a point, where three of its wider lines that are
        # not of fixed pitch begin. What ends before it stands in the margin (`_apart_from_names`). None where a line that
        # is not of fixed pitch reaches over that place from the left: the text of such a page begins somewhere else
        # (paragraphs that start set in and go on at the margin, a list whose marks are read with their items), and that
        # place is the edge of nothing
        self.text_left = min((min(found) for found in edges.values() if len(found) >= _COLUMN_LINES_MIN), default=None)
        if self.text_left is not None and any(line.typed is None and line.x0 <= self.text_left - _EDGE_SLACK and line.x1 > self.text_left
                                              for line in lines):
            self.text_left = None

    def _second_columns(self, wide: float) -> list[float]:
        """The left edges of the columns of text to the right of another, from left to right."""
        text = [line for line in self._lines if line.x1 - line.x0 >= wide]
        edges: dict[int, list[float]] = {}
        for at, line in enumerate(text):
            for other in text[at + 1:at + 1 + _COLUMNS_MAX]:
                left, right = (line, other) if line.x0 < other.x0 else (other, line)
                if left.x1 < right.x0 and right.typed is None and min(left.bottom, right.bottom) - max(left.top, right.top) > 0:
                    edges.setdefault(round(right.x0 / 6), []).append(right.x0)
        return sorted(min(found) for found in edges.values() if len(found) >= _COLUMN_LINES_MIN)

    def column(self, line: _Line) -> int:
        return bisect_right(self._columns, line.x0 + 3)

    def at(self, top: float, bottom: float) -> list[_Line]:
        """The lines with their middle between two heights."""
        return self._lines[bisect_left(self._middles, top):bisect_right(self._middles, bottom)]

    def beside(self, block: _Block, below: float = 0.0) -> list[_Line]:
        """The lines at the height of a block, and `below` it, in its column."""
        top, column = min(line.top for line in block.rows[0]), self.column(block.rows[0][0])
        return [line for line in self._lines[bisect_left(self._middles, top):bisect_right(self._middles, block.bottom + below)]
                if self.column(line) == column]


def _fixed_fonts(chars: list[dict]) -> dict[str, float]:
    """The fonts of a page that are of fixed pitch, each with its width in character sizes, by how wide its letters stand on the
    page: a name says it of some fonts only. A proportional font is out at its second letter, so a page pays for one look at
    each character (Pinned by: test_pdf_code.py::TestFixedPitch)."""
    width: dict[str, float] = {}
    seen: dict[str, set[str]] = {}
    out: set[str] = set()
    for char in chars:
        font = char["fontname"]
        if font in out:
            continue
        text = char["text"]
        if len(text) != 1 or not "!" <= text <= "~" or not char["size"] > 0:
            continue
        share = (char["x1"] - char["x0"]) / char["size"]
        if font not in width:
            width[font], seen[font] = share, {text}
        elif abs(share - width[font]) > _WIDTH_SPREAD:
            out.add(font)
        else:
            seen[font].add(text)
    fixed = {font: share for font, share in width.items()
             if font not in out and share > _WIDTH_SPREAD and len(seen[font]) >= _LETTERS_SEEN_MIN
             and seen[font] & _NARROW and seen[font] - _NARROW - _FIGURES}
    # The slanted or bold face of a comment or a keyword shows too few letters on some pages, that of a prompt only `>`: as
    # wide as a fixed one, it is one
    return fixed | {font: share for font, share in width.items() if fixed and font not in out and font not in fixed
                    and any(abs(share - known) <= _WIDTH_SPREAD for known in fixed.values())}


def _after_line_number(ink: list[dict], fixed: dict[str, float]) -> int:
    """How many characters at the start of a line are its number: figures in another font or size than the text a space after
    them; 0 for none."""
    count = 0
    while count < len(ink) and ink[count]["text"] in _FIGURES:
        count += 1
    if not 0 < count <= 5 or count == len(ink):
        return 0
    last, text = ink[count - 1], ink[count]
    other = last["fontname"] != text["fontname"] or abs(last["size"] - text["size"]) > text["size"] * 0.05
    return count if other and text["fontname"] in fixed and text["x0"] - last["x1"] > text["size"] * 0.2 else 0


def _text_goes_on(typed: list[dict], rest: list[dict], fixed: dict[str, float]) -> bool:
    """Whether a line that starts in a font of fixed pitch goes on as text: its first character outside ASCII is a Hangul, kana
    or Han letter, and an ASCII character after it, before the sign of a comment and other than a quote mark, is set in a
    font that is not of the pitch of the line. A font of Hangul whose Latin letters are all as wide as each other is of
    fixed pitch on a page that shows enough of them, and no font of the code: it is as wide as the code or it is text.
    Inside a string that is open where the first of those letters stands, the figures and the full stop of a sentence
    may come with its Hangul.

    Deliberate: what follows the first character outside ASCII was not asked for its font, because the Hangul of a comment
    comes from another font. So a sentence that names a function at its start, `count_coins(n)` with a particle and
    `return` with the words after it, was typed as far as it was looked at: under or over a listing it became a line of it,
    cut out of its paragraph and written inside the fence. Of 68 Korean documents with a code block, 11 held such a line.
    The full stop, the brackets and the figures of a sentence come from a font of the text, often that of its Hangul, and
    those of a line of code from the font of the code, also where the text of the same document takes them from the font
    of its Hangul. In 19 repositories that were read, of the lines that start typed and go on in Hangul, 342 of the 414
    that stand in no listing of their sources hold such a character and none of the 299 that stand in one; in 4 of those
    a quote mark alone is of another font, which is why a quote mark is not asked. Not asked from the sign of a comment
    on, wherever it stands in the line: a comment may be set in another font as a whole. Nor after another first
    character: the `$` of a prompt was drawn in the bold face of the text after a tilde from a font of signs.

    Known gaps: a line of a sentence with no ASCII after its first Hangul, or with none but that of the code, is still
    typed. A particle right after the name said it of 18 more lines of text, and of none of a listing; it was dropped
    because the body of a comment over several lines and of a docstring reads the same, as does a name of the code or of a
    folder that ends in Hangul. And a line of code whose full stop after the Hangul comes from a font of the text, outside
    such a string and a comment, is no line of its listing, which is cut there or lost: none of the 299
    (Pinned by: test_pdf_code.py::TestTextBesideCode)."""
    before = "".join(char["text"] for char in typed)
    if not _CJK.match(rest[0]["text"]) or _OPENS_COMMENT.search(before) or any(before.count(mark) % 2 for mark in _QUOTE_MARKS):
        return False  # the words of a comment, or of a string that is open
    after = "".join(char["text"] for char in rest)
    comment = _OPENS_COMMENT.search(after)
    left, width = comment.start() if comment else len(after), fixed[typed[0]["fontname"]]
    for char in rest:
        if left <= 0:
            break
        left -= len(char["text"])
        if (char["text"].isascii() and char["text"] not in _QUOTE_MARKS
                and abs(fixed.get(char["fontname"], 0.0) - width) > _WIDTH_SPREAD):
            return True
    return False


def _as_typed(chars: list[dict], fixed: dict[str, float]) -> tuple[float, float, str, str] | None:
    """The pitch of a line, where its first character stands, its text with every space it shows and its number, or None for a line that is
    not set in a font of fixed pitch as a whole. A comment in Korean may come from another font: a font of fixed pitch often has
    no such letters; a sentence that starts with a name of the code is no such line (`_text_goes_on`). The number of the line,
    set in another font before it, is no part of the text (`_line_numbers`)."""
    if not fixed:
        return None
    ink = sorted((char if char["text"] != "\xad" else {**char, "text": _drawn_text(char["text"])} for char in chars if char["text"].strip()),
                 key=lambda char: char["x0"])
    start = _after_line_number(ink, fixed)
    number, ink = "".join(char["text"] for char in ink[:start]), ink[start:]
    # From the first character outside ASCII on, a comment may be set in another font as a whole
    other = next((index for index, char in enumerate(ink) if not char["text"].isascii()), len(ink))
    ascii_ink = ink[:other]
    if not ascii_ink or not all(char["fontname"] in fixed and char.get("upright", True) and len(char["text"]) == 1 for char in ascii_ink):
        return None  # `(cid:0)`, a glyph without Unicode, reads as a call
    sizes = [char["size"] for char in ascii_ink]
    if max(sizes) > min(sizes) * 1.05:
        return None  # a raised or lowered sign, small capitals
    pitch = fixed[ascii_ink[0]["fontname"]] * sizes[0]
    if not pitch > 0:
        return None
    if other < len(ink) and _text_goes_on(ascii_ink, ink[other:], fixed):
        return None
    parts = [ink[0]["text"]]
    for before, char in pairwise(ink):
        gap = (char["x0"] - before["x1"]) / pitch
        if gap < -0.5:
            return None  # drawn over each other
        parts.append(" " * min(round(gap), _INDENT_MAX) + char["text"])
    return pitch, ink[0]["x0"], "".join(parts), number


def _mark_code(pages: list[_Page], titles: dict[int, set[str]], body_size: float) -> None:
    """The lines of each listing put together, one `_Line` for each line of code (`_Line.code`), in the place of its first line.

    Before the tables without rules are looked for: the columns of the comments of a listing are none
    (Pinned by: test_pdf_code.py::TestListing::test_comments_in_a_column_are_no_table)."""
    typed = sum(line.letters for page in pages for line in page.lines if line.typed)
    letters = sum(line.letters for page in pages for line in page.lines)
    if not typed or letters - typed < letters * _OTHER_FONTS_MIN:
        return
    found: list[tuple[_Page, list[tuple[_Block, list[_Line], bool]]]] = []
    for page in pages:
        if page.simple or page.values_in_place or page.leftwards:
            continue  # the values of a form are often typed
        lines = [line for line in page.lines if line.typed and not line.gone and not line.marked
                 and _shows_all(line) and (not body_size or line.size <= body_size * _SIZE_MAX_RATIO)
                 and _squeezed(line.text) not in titles.get(page.number, ())]
        if lines:
            by_height = _ByHeight(page.lines, page.width)
            found.append((page, [(block, numbers, _reads_as_code(block)) for block in _blocks(page, lines, by_height)
                                 if (numbers := _line_numbers(by_height, block)) is not None]))
    if not any(sure for _, blocks in found for _, _, sure in blocks):
        return
    may_belong = {id(block): sure or _may_belong_to_code(_rows_of(block)) for _, blocks in found for block, _, sure in blocks}
    code_pitches = _pitches_of_code([(block, sure, may_belong[id(block)]) for _, blocks in found for block, _, sure in blocks])
    number = 0
    for page, blocks in found:
        for block, numbers, sure in blocks:
            if sure or (round(block.pitch, 1) in code_pitches and may_belong[id(block)]):
                number += 1
                page.listings[number] = ([*(line for row in block.rows for line in row), *numbers], _written(block, number))
        if page.listings:
            page.lines_as_read = page.lines
            page.lines = _with_listings(page)


def _may_belong_to_code(texts: list[str]) -> bool:
    """Whether a block in the pitch of the code that does not read as code itself may be a listing: no text of another script, not
    mostly sentences, and more than one line or a statement (Pinned by: test_pdf_code.py::TestListing::test_a_quotation_beside_listings)."""
    if _mostly_cjk(texts) or sum(1 for text in texts if _SENTENCE.search(text[:_STATEMENT_MAX])) * 2 >= len(texts):
        return False
    return len(texts) > 1 or _is_statement(texts[0].strip())


def _shows_all(line: _Line) -> bool:
    """Whether the text of a line as it is typed holds everything its text does: a bullet drawn as a shape, a check box and the mark of
    a raised figure are written into the text alone, and a listing would lose them."""
    return "".join(line.text.split()) == "".join((line.typed[3] + line.typed[2]).split())


def _with_listings(page: _Page) -> list[_Line]:
    """The lines of the page as they were read, those of each of its listings replaced by the lines made of them."""
    place = {id(line): index for index, line in enumerate(page.lines_as_read)}
    made: dict[int, list[_Line]] = {}
    gone: set[int] = set()
    for own, written in page.listings.values():
        made[min(place[id(line)] for line in own)] = written
        gone.update(id(line) for line in own)
    return [line for index, old in enumerate(page.lines_as_read)
            for line in (*made.get(index, ()), *(() if id(old) in gone else (old,)))]


def _drop_broken_listings(page: _Page, looks: int) -> bool:
    """Whether some line of a listing became part of something else (a table, a line joined to the text beside it) or got the
    mark of a note: such a
    listing is none, and the page has to be looked at again without it.

    Deliberate: half a code block is worse than none, and the lines cannot be put back after the fact: the table that took
    one of them was built of the lines made for the listing. After `_LOOKS_MAX` looks none of the listings of the page is
    tried again: a page with a thousand of them would be read a thousand times (Pinned by: test_pdf_code.py::TestBrokenListings)."""
    present = {id(line) for line in page.lines}
    broken = [number for number, (_, written) in page.listings.items()
              if any(id(line) not in present or line.text != " ".join(line.code[1].split()) for line in written)]
    for number in broken if looks < _LOOKS_MAX else list(page.listings) if broken else ():
        del page.listings[number]
    return bool(broken)


def _pitches_of_code(blocks: list[tuple[_Block, bool, bool]]) -> set[float]:
    """The pitches a document sets its code in, from its blocks, each with whether it reads as code and whether it may belong to
    code (`_may_belong_to_code`): `_CODE_BLOCKS_MIN` listings or more that read as code, with at least as many lines as the
    blocks of that pitch that are text, which are those of two lines or more that may not belong to code (sentences, lines
    of another script, lines without a letter). What such a document sets in it beside them is what a program printed or
    a file of settings, which hold no statement (Pinned by: test_pdf_code.py::TestListing::test_output_beside_listings_is_a_listing).

    Deliberate: what may belong to code does not weigh against the pitch. The listings had to hold half of all the lines of
    their pitch, so what the programs printed was counted against itself: a course whose programs print more than they hold
    had none of its tables of output as a listing, and one that stood at the half lost them all when a line of text left a
    listing. No limit is set on how much may stand beside the code: the manuals of LaTeX that gain most hold sixteen such
    lines for each line that reads as code, and before, such a block was a listing only where the listings together held
    as many lines as all the rest. A line of its own that is no statement is a path or a line a paragraph quotes, and does
    not weigh against the pitch (Pinned by: test_pdf_code.py::TestListing::test_more_output_than_code,
    test_pdf_code.py::TestListing::test_more_text_than_code_in_the_pitch)."""
    of_pitch: dict[float, list[int]] = {}
    for block, sure, may_belong in blocks:
        counts = of_pitch.setdefault(round(block.pitch, 1), [0, 0, 0])
        if sure:
            counts[0] += 1
            counts[1] += len(block.rows)
        elif len(block.rows) > 1 and not may_belong:
            counts[2] += len(block.rows)
    return {pitch for pitch, (listings, code, text) in of_pitch.items() if listings >= _CODE_BLOCKS_MIN and code >= text}


def _blocks(page: _Page, lines: list[_Line], by_height: _ByHeight) -> list[_Block]:
    """The blocks the lines of fixed pitch of a page make, from top to bottom. A line belongs to the block above it when it stands
    on its grid not far under it, or right under it, and with no other text, table or picture between. A name in the margin
    is no line of a block (`_apart_from_names`)."""
    others = _others(page, lines)
    tops = [top for top, *_ in others]
    blocks: list[_Block] = []
    open_blocks: list[_Block] = []
    for line in _row_by_row(lines):
        pitch, left, *_ = line.typed
        middle, height = (line.top + line.bottom) / 2, line.height
        for block in reversed(open_blocks):
            row = block.rows[-1]
            steps = (left - block.left) / block.pitch
            if abs(pitch - block.pitch) > block.pitch * _WIDTH_SPREAD or by_height.column(line) != by_height.column(row[0]):
                continue
            on_grid = abs(steps - round(steps)) <= _GRID_TOLERANCE
            if abs(middle - (row[-1].top + row[-1].bottom) / 2) <= height * _SAME_LINE:
                if not on_grid:
                    continue
                gap = (line.x0 - max(piece.x1 for piece in row)) / pitch
                if gap < -0.5 or (gap > _PIECE_GAP_MAX and not _OPENS_COMMENT.match(line.typed[2])):
                    continue
                row.append(line)
                break
            if (middle - (row[-1].top + row[-1].bottom) / 2 <= height * (_LINE_STEP_MAX if on_grid else _NEXT_LINE_MAX)
                    and not _between(others, tops, block.bottom, line.top, min(block.left, left), max(block.right, line.x1))):
                block.rows.append([line])
                block.left = min(block.left, left)
                break
        else:
            blocks.append(_Block(pitch, left, [[line]]))
            open_blocks.append(blocks[-1])
        open_blocks = [block for block in open_blocks if line.top - block.bottom <= height * _LINE_STEP_MAX][-8:]
    blocks = [part for block in blocks for part in _apart_from_names(by_height, block)]
    for block in blocks:
        _take_comments(by_height, block)
    return blocks


def _apart_from_names(by_height: _ByHeight, block: _Block) -> list[_Block]:
    """The block cut over and under each name that stands in the margin beside the text: the name is a block of its own, and
    so is what stands over it and what stands under it. The whole of the block says what a name is. Each of its lines
    ends before the text of the page begins (`_ByHeight.text_left`) or begins in the text, none reaches from the margin
    into the text, and the leftmost of those in the text begins where the text does, to a point. A name is a line of the
    first kind that ends a point or more before the text, with only lines of the second right over it and right under
    it in the block, and with a line of the text beside it: one that is not of fixed pitch, at its height and right of
    it, that stands over or under one of those lines of the block. Beside anything of fixed pitch it is no name. And
    every line of the block that ends before the text is a name, or the block is left as it is: one such line without
    text beside it is a line of the code (a bracket, the key of a file of settings), and so are the others. What stands
    beside one of the names at least is as wide as the lines that say where the text begins: a sentence is, and most
    notes beside a line of code are not.

    Deliberate: a manual sets the name of a command in its margin, in the font of the code, beside the sentence that says
    what follows, and the line of code under that sentence. The name and the line were one block, on one grid and not far
    apart, with the sentence beside the first of its lines and not between the two: as a listing they were written
    before the sentence that leads to the line. Under a listing the name became its last line, and every line of the
    listing was set in by as far as the margin is wide. Asked of the whole block, once it is made, after five forms that
    asked each line as it came and cut listings in two: a note beside `{`, `}` or `try:` in a listing stands over the
    line that follows as the sentence beside a name does, and only the margin tells the two apart. A listing that
    begins with the text or right of it has no line in the margin, and one that begins left of the text has, but for
    the gap below, a line that reaches into it. Where the text of a page begins is asked with the same care
    (`_ByHeight.text_left`): the first lines of paragraphs are set in by a whole number of letters of the code in the
    usual settings, to less than a point (15 points and three letters of 5.25 in a LaTeX article, two letters of Hangul
    and four of a code font half as wide), so that the lines of a listing begin right where such a page seems to begin.

    Known gaps: a name beside a line of the listing itself is still a piece of that line; a name is left in its block,
    as before, over code that is set in from where the text begins, in a block with a line that reaches from the
    margin into the text, right over or under another name, beside a sentence that ends before the code under it
    begins, in a second column, beside words alone and no sentence, and on a page with fewer than three wider lines of
    text or with a line of text that reaches from its margin into the text (a heading, a running head, a name read as
    one line with its sentence). A listing that begins left of the text is cut at each of its short lines there, and
    what follows comes out of its order, where each of them has a note beside it, one of the notes as wide as a
    sentence, no line of the listing reaches from there into the text, and the lines between them are set in to where
    the text begins, to a point: brackets, or the keys of a file of settings, with a note beside every one. A cut
    makes blocks of other lines, and whether a document sets its code in one pitch is counted in blocks
    (`_pitches_of_code`): in a document with just three listings, one of them a name with its line of code, the others
    lose their fences with it
    (Pinned by: test_pdf_code.py::TestListing::test_a_name_in_the_margin_beside_the_text,
    test_pdf_code.py::TestListing::test_what_is_no_name_in_the_margin,
    test_pdf_code.py::TestListing::test_a_note_beside_a_short_line_of_a_listing,
    test_pdf_code.py::TestListing::test_a_short_line_left_of_the_text_with_a_note_beside_it)."""
    edge = by_height.text_left
    spans = [(min(piece.x0 for piece in row), max(piece.x1 for piece in row)) for row in block.rows]
    if edge is None or any(left <= edge - _EDGE_SLACK and right > edge for left, right in spans):
        return [block]
    if min((left for left, right in spans if right > edge), default=edge + _EDGE_SLACK) >= edge + _EDGE_SLACK:
        return [block]
    names: dict[int, float] = {}  # and how wide the text beside each is
    for at, row in enumerate(block.rows):
        if spans[at][1] > edge:
            continue
        around = spans[max(at - 1, 0):at] + spans[at + 1:at + 2]
        if not (spans[at][1] <= edge - _EDGE_SLACK and around and min(right for _, right in around) > edge):
            return [block]
        names[at] = _text_beside(by_height, row, around)
        if not names[at]:
            return [block]
    if max(names.values(), default=0.0) < by_height.wide:
        return [block]
    parts: list[list[list[_Line]]] = [[]]
    for at, row in enumerate(block.rows):
        if at in names:
            parts += [[row], []]
        else:
            parts[-1].append(row)
    return [_Block(block.pitch, min(row[0].typed[1] for row in rows), rows) for rows in parts if rows]


def _text_beside(by_height: _ByHeight, row: list[_Line], around: list[tuple[float, float]]) -> float:
    """How wide the widest line of the text is that stands beside a line in the margin, over or under one of the lines
    `around` it (their left and right ends); 0 when there is none, or something of fixed pitch stands beside it. Such
    a line begins in the text: one that reached there from the margin would leave the page without a margin
    (`_ByHeight.text_left`)."""
    end = max(piece.x1 for piece in row)
    beside = [other for other in by_height.at(min(piece.top for piece in row), max(piece.bottom for piece in row)) if other.x0 >= end]
    if any(other.typed is not None for other in beside):
        return 0.0
    return max((other.x1 - other.x0 for other in beside if any(other.x0 < right and left < other.x1 for left, right in around)), default=0.0)


def _row_by_row(lines: list[_Line]) -> list[_Line]:
    """The lines of fixed pitch of a page from top to bottom, those at one height from left to right. At one height are those
    that `_blocks` takes for pieces of one line in whichever order they come: no further from the highest of them than
    `_SAME_LINE` of the lowest of their heights.

    Deliberate: the middle of a line alone does not say it. A comment whose letters are taller than those of the code
    (Hangul after `#`, a slanted face) has its middle a fraction of a point higher and came before the code of its own
    line: the code was refused as standing left of the row, and the two went on as two blocks, each with the lines of the
    other beside it, so that neither was a listing. A figure in the middle of a row of a table of output came after the
    one at its end, which had begun a block of its own by then
    (Pinned by: test_pdf_code.py::TestListing::test_a_comment_that_comes_before_the_code_of_its_line)."""
    rows: list[list[_Line]] = []
    first = lowest = 0.0  # the middle of the first piece of the row, which is its highest, and the lowest of its heights
    for line in sorted(lines, key=lambda line: (line.top + line.bottom, line.x0)):
        middle = (line.top + line.bottom) / 2
        if rows and middle - first <= min(line.height, lowest) * _SAME_LINE:
            rows[-1].append(line)
            lowest = min(lowest, line.height)
        else:
            rows.append([line])
            first, lowest = middle, line.height
    return [line for row in rows for line in sorted(row, key=lambda line: line.x0)]


def _take_comments(by_height: _ByHeight, block: _Block) -> None:
    """The comments that stand on the lines of a block in a font of their own, because that of the code has no Hangul or
    Han letters, put at the end of their lines (Pinned by: test_pdf_code.py::TestListing::test_a_comment_in_another_script_stays_on_its_line)."""
    middles = [(row[0].top + row[0].bottom) / 2 for row in block.rows]
    for line in by_height.beside(block):
        if line.typed is not None or not _CJK.match(line.text.lstrip()[:1]):
            continue
        middle = (line.top + line.bottom) / 2
        at = min(bisect_left(middles, middle - line.height * 0.3), len(middles) - 1)
        row = block.rows[at]
        if (abs(middles[at] - middle) <= line.height * 0.3 and _OPENS_TEXT.search(row[-1].typed[2])
                and -block.pitch <= line.x0 - row[-1].x1 <= block.pitch * 3):
            line.typed = (block.pitch, line.x0, line.text, "")
            row.append(line)


def _others(page: _Page, lines: list[_Line]) -> list[tuple[float, float, float, float]]:
    """(top, bottom, x0, x1) of everything on the page but `lines`, by height."""
    own = {id(line) for line in lines}
    return sorted([*((line.top, line.bottom, line.x0, line.x1) for line in page.lines if id(line) not in own),
                   *((table.top, table.bottom, table.x0, table.x1) for table in page.tables),
                   *((top, bottom, x0, x1) for x0, top, x1, bottom, _ in page.figures if bottom - top < page.height / 2)])


def _between(others: list[tuple[float, float, float, float]], tops: list[float], upper: float, lower: float, left: float,
             right: float) -> bool:
    """Whether something stands between two heights and over the span of a block."""
    first, last = bisect_left(tops, upper - 1), bisect_right(tops, lower)
    return any(x0 < right and left < x1 and (top + bottom) / 2 < lower for top, bottom, x0, x1 in others[first:last])


def _line_numbers(by_height: _ByHeight, block: _Block) -> list[_Line] | None:
    """The numbers printed to the left of the lines of a listing, which are left out as they are in HTML (`_unwrap_line_numbered_code`);
    none for most. None when other text stands on the lines of the block: names of commands beside what they do are the
    column of a table, or the terms of a list."""
    own = {id(line) for row in block.rows for line in row}
    middles = [statistics.median((line.top + line.bottom) / 2 for line in row) for row in block.rows]
    step, height = _line_step(middles) or block.rows[0][0].height * 1.2, block.rows[0][0].height
    if any(line.typed[3] for row in block.rows for line in row[1:]):
        return None  # a figure between two pieces of a line is no number of it
    beside: set[int] = set()
    numbered = [(middles[at], int(row[0].typed[3])) for at, row in enumerate(block.rows) if row[0].typed[3]]
    joined, alone = len(numbered), []
    for line in by_height.beside(block, below=step * 2.5):
        if id(line) in own:
            continue
        middle = (line.top + line.bottom) / 2
        if 0 <= block.left - line.x1 <= block.pitch * _NUMBER_GAP_MAX and _LINE_NUMBER.match(line.text.strip()):
            numbered.append((middle, int(line.text.strip())))  # that of a blank line stands beside no line of the block
            alone.append(line)
            continue
        at = bisect_left(middles, middle - height * 0.25)
        if at < len(middles) and middles[at] <= middle + height * 0.25:
            beside.add(at)
    numbered.sort()
    counted = len(numbered) > 1 and all(0 < after[1] - before[1] <= round((after[0] - before[0]) / step) for before, after in pairwise(numbered))
    if counted and alone:  # one under the other, as the numbers of lines are
        counted = min(max(ends) - min(ends) for ends in ([line.x0 for line in alone], [line.x1 for line in alone])) <= _NUMBERS_APART_MAX
    if not counted:
        if joined:
            return None  # figures before the lines that number nothing: they are not left out
        for line in alone:
            beside.add(min(bisect_left(middles, (line.top + line.bottom) / 2 - height * 0.25), len(middles) - 1))
    return (alone if counted else []) if len(beside) * 2 <= len(middles) else None


def _line_step(middles: list[float]) -> float:
    """The step from one line of a listing to the next, 0 for a single line: the smallest that is no two lines set closer than the others."""
    steps = [after - before for before, after in pairwise(middles) if after > before]
    return min((step for step in steps if step >= statistics.median(steps) * 0.4), default=0.0)


def _rows_of(block: _Block) -> list[str]:
    """The lines of a block as they are typed, with their indentation and the spaces between their pieces."""
    texts = []
    for row in block.rows:
        text, end = "", block.left
        for piece in row:
            _, left, typed, _ = piece.typed
            text += " " * max(1 if text else 0, min(round((left - end) / block.pitch), _INDENT_MAX)) + typed
            end = piece.x1 if piece.x1 > left else left + len(typed) * block.pitch
        texts.append(text)
    return texts


def _reads_as_code(block: _Block) -> bool:
    """Whether the lines of a block of fixed pitch are code (`_code_lines._read_as_code`): the words of the lines decide, not the font
    (Pinned by: test_pdf_code.py::TestNoListing)."""
    return _read_as_code(_rows_of(block), bold=block.rows[0][0].bold)


def _written(block: _Block, number: int) -> list[_Line]:
    """One line for each line of the listing, with what stands in the code block for it (`_Line.code`): a blank line where the
    listing leaves one."""
    texts = _rows_of(block)
    middles = [statistics.median((line.top + line.bottom) / 2 for line in row) for row in block.rows]
    steps = [after - before for before, after in pairwise(middles)]
    usual = _line_step(middles)
    made = []
    for index, (row, text) in enumerate(zip(block.rows, texts, strict=True)):
        blank = round(steps[index - 1] / usual) - 1 if index and usual else 0
        made.append(replace(row[0], top=min(line.top for line in row), bottom=max(line.bottom for line in row),
                            x0=min(line.x0 for line in row), x1=max(line.x1 for line in row), text=" ".join(text.split()),
                            parts=(), fine_parts=(), letters=sum(line.letters for line in row), digits=sum(line.digits for line in row),
                            bold=False, italic=False, first_word=None, code=(number, "\n" * min(max(blank, 0), 2) + text)))
    return made


def _code_text(lines: list[_Line]) -> str:
    """The code block of a listing."""
    return _fenced("\n".join(line.code[1] for line in lines))
