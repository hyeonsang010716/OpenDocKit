"""Characters of a page that are not its text: undecodable or unmeasured text, watermarks, shadow copies, tilted text,
text drawn outside the page view, and sideways text set apart to be read in its own direction.
"""

from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Iterator, Set
import math
import re
import statistics

from pdfminer.layout import LTContainer, LTFigure, LTTextLineHorizontal
from pdfminer.pdftypes import (
    PDFStream,
    resolve1,
)

from opendockit._compat import sum
from opendockit.extractors._pdf_bidi import _logical
from opendockit.extractors._pdf_chars import _text_from_chars
from opendockit.extractors._pdf_model import _fill_colour, _inside_any
from opendockit.extractors._pdf_pdfminer import _LAPARAMS


# The same character drawn again within this distance (pt, at most _DUPLICATE_RATIO × the character size) is one character. 'Fake
# bold' draws the same text twice, shifted by 0.3–0.4pt. Kept smaller than the distance at which the same character normally follows
# itself (even the narrowest 'l' is 0.22 × the character size).
_DUPLICATE_DISTANCE = 1.0
_DUPLICATE_RATIO = 0.15
# ... and no farther across than this fraction of the character's own width: under tight character spacing (Tc of -10% of the
# size, LibreOffice's 'condensed by 1.5pt' at 8pt) or condensed scaling (Tz 60) the real successor of a narrow letter ('ll' of
# 'will') starts closer than 1pt, but still a third of its width or more on, while fake bold shifts a copy by 0.3–0.4pt, within it
# for an 'l' of 6pt and more.
_DUPLICATE_WIDTH_RATIO = 0.3
# A copy in a different colour (shadow effect) is looked for beyond 1pt, up to _DUPLICATE_RATIO × the character size. It is searched
# with this grid (pt) (shadows are within 3–4pt).
_SHADOW_GRID = 4.0
# When the slope (sin) of the writing direction is larger than this, the text is taken as slanted rather than horizontal or
# vertical and removed from the body lines (about 6 degrees). In table cells only large characters (watermarks) above
# _WATERMARK_SIZE_RATIO × the page's median character size are removed — the slanted tick labels of a chart axis ('36m 24m',
# 'Pre Post') vanished from chart cells caught as a table (public paper PDF).
_TILT_RATIO = 0.1
# A character smaller than this size (pt) is taken as invisible and removed (text hidden with `0 Tf`). Even the smallest characters
# in real documents are above 2pt.
_MIN_VISIBLE_SIZE = 0.1


_WATERMARK_SIZE_RATIO = 2.0
# Horizontally written watermark: a line at least this multiple of the page's median character size whose colour components are all
# at least _WATERMARK_LIGHT_MIN (light grey) and which overlaps other characters (`_faint_watermark`). Horizontal text may be a
# heading, so it is judged more narrowly than slanted text (_WATERMARK_SIZE_RATIO).
_WATERMARK_FLAT_RATIO = 3.0
_WATERMARK_LIGHT_MIN = 0.7
_WHITE = 0.97
# A watermark is over other text when the two overlap above their baselines: the box of a character is as tall as its font
# size and reaches under the baseline by the room of the descenders, this share of it (`_above_baseline`). With the whole
# boxes compared, a caption right under a large light figure, or a subtitle under a large light title, was 'over' it by the
# room of the descenders alone, and the figure or the title was dropped as a watermark: the white headline of a dark
# slide, the white figures of dark tiles (Pinned by:
# test_pdf.py::TestHorizontalWatermark::test_large_light_text_with_a_line_right_under_it_is_kept).
_BOX_UNDER_BASELINE = 0.2


# A page where at least this share of the visible characters has zero width is read with pdfium's simple extraction (`_unmeasured`).
_UNMEASURED_RATIO = 0.5
# When the raw length of a content stream is longer than this but the decoded result is empty, decoding failed (an empty Flate
# stream is 8 bytes, 12 bytes even when wrapped in ASCII85).
_MIN_CONTENT_LENGTH = 16


def _has_undecodable_contents(page: object) -> bool:
    """Whether the page has a content stream that failed to decode. Called only for a page with no text, pictures or vectors at
    all.

    pdfminer only logs a stream with broken compression and returns it as empty data (not strict mode), so a broken page dropped
    out silently, looking the same as an empty page — a real file in which all 30 pages were like that gave nothing but the 'no
    text was extracted' message. It is a failure when the raw length (`/Length`) exceeds `_MIN_CONTENT_LENGTH` but the decoded
    result is empty, or when decoding raises an exception. A stream of unknown length is not judged
    (Pinned by: test_pdf.py::TestUndecodableContentStreams).
    """
    contents = resolve1(page.page_obj.attrs.get("Contents"))
    for stream in (contents if isinstance(contents, list) else [contents]):
        stream = resolve1(stream)
        if not isinstance(stream, PDFStream):
            continue
        length = resolve1(stream.attrs.get("Length"))
        try:
            data = stream.get_data()
        except Exception:  # noqa: BLE001 — pdfminer raises a different exception for each kind of filter
            return True
        if not data and isinstance(length, int | float) and length > _MIN_CONTENT_LENGTH:
            return True
    return False


def _chars_at_line_level(line: dict, chars: list[dict], tops: list[float]) -> list[dict]:
    """The characters among `chars` (sorted by top coordinate; `tops` are those top coordinates) whose vertical centre lies within
    the line's top and bottom.

    A line box contains all of its own characters, so none of the line's characters is missed. Picking characters whose top
    coordinate is within ±1pt of the line's top and bottom mixed in characters of the next line at 100% line spacing (less than
    1pt between the bottom of one line and the top of the next, the LibreOffice default), so the script check gave up and a
    footnote number stuck to the number ('135^1%' → '1351%'), and for lines placed word by word the characters of two lines were
    woven into one line (Pinned by: test_pdf.py::
    TestSuperscriptByPosition::test_footnote_mark_on_a_tightly_spaced_line_is_marked_not_merged_into_the_number,
    test_words_placed_separately_on_lines_as_tall_as_the_font_keep_their_lines).
    """
    height = line["bottom"] - line["top"]
    start, end = bisect_left(tops, line["top"] - height), bisect_right(tops, line["bottom"])
    return [char for char in chars[start:end] if line["top"] <= (char["top"] + char["bottom"]) / 2 <= line["bottom"]]


class _CopyIndex:
    """The removed characters of a page (`dropped`, copies and other drawing artifacts), indexed to tell for a layout line
    whether there is a removed character at its level under it and whether one of them is a shadow copy (`at`) — the same as
    `_chars_at_line_level(line, dropped, tops)` filtered to left edges between the line's left edge - 1 and right edge + 1,
    which is all `_read_page` asks of that list. Exactly the same when no removed character has a NaN top; with one, sorting the
    list by top left it unsorted and the scan's slice could miss copies on other lines, which the index still finds.

    The characters go into columns of `_COLUMN` pt by left edge, each sorted by vertical middle; a line looks only at the
    columns under its x-range and the middles within its height, and stops at the first character found (a second index holds
    the shadow copies only). Characters whose left edge or middle is not a finite number are at no line's level and are left
    out. A line spanning more than `_MAX_COLUMNS` columns is answered by the scan. Scanning the removed characters at each
    line's height took 54 seconds for a 4.5KB page of 1,500 stacked characters drawn 30 times (3 copies of each kept, the rest
    removed, every line its own box) (Pinned by: test_audit_pdf_text.py::TestCopiesOfStackedText)."""

    _COLUMN = 32.0
    _MAX_COLUMNS = 4_096

    def __init__(self, dropped: list[dict], tops: list[float]) -> None:
        self._dropped, self._tops = dropped, tops
        self._all = self._columns(dropped)
        self._shadows = self._columns([char for char in dropped if char.get("shadow")])

    def _columns(self, chars: list[dict]) -> dict[int, tuple[list[float], list[dict]]]:
        columns: dict[int, list[tuple[float, int, dict]]] = {}
        for order, char in enumerate(chars):
            middle = (char["top"] + char["bottom"]) / 2
            if math.isfinite(char["x0"]) and math.isfinite(middle):
                columns.setdefault(math.floor(char["x0"] / self._COLUMN), []).append((middle, order, char))
        for members in columns.values():
            members.sort(key=lambda member: (member[0], member[1]))
        return {column: ([middle for middle, _, _ in members], [char for _, _, char in members])
                for column, members in columns.items()}

    def at(self, line: dict) -> tuple[bool, bool]:
        """(whether a removed character lies at the line's level under it, whether one of those is a shadow copy)."""
        left, right = line["x0"] - 1, line["x1"] + 1
        first, last = math.floor(left / self._COLUMN), math.floor(right / self._COLUMN)
        if last - first + 1 > self._MAX_COLUMNS:
            copies = [char for char in _chars_at_line_level(line, self._dropped, self._tops) if left <= char["x0"] <= right]
            return bool(copies), any(char.get("shadow") for char in copies)
        found = self._any(self._all, line, first, last)
        return found, found and self._any(self._shadows, line, first, last)

    def _any(self, columns: dict[int, tuple[list[float], list[dict]]], line: dict, first: int, last: int) -> bool:
        top, bottom = line["top"], line["bottom"]
        lowest = top - (bottom - top)  # `_chars_at_line_level` also takes only characters whose top is at most a height above
        left, right = line["x0"] - 1, line["x1"] + 1
        for column in range(first, last + 1):
            entry = columns.get(column)
            if entry is None:
                continue
            middles, members = entry
            for char in members[bisect_left(middles, top):bisect_right(middles, bottom)]:
                if left <= char["x0"] <= right and lowest <= char["top"] <= bottom:
                    return True
        return False


def _text_chars_by_middle(chars: list[dict]) -> tuple[list[float], list[tuple[int, dict]]]:
    """The non-blank characters of `chars` in order of their vertical middle, each with its place in `chars`, as (list of
    middles, list of (place, character)) for `_part_outside_cells`. A character whose middle is not a number is inside no box
    and is left out."""
    placed = [((char["top"] + char["bottom"]) / 2, order, char) for order, char in enumerate(chars) if char["text"].strip()]
    ordered = sorted((item for item in placed if item[0] == item[0]), key=lambda item: (item[0], item[1]))
    return [middle for middle, _, _ in ordered], [(order, char) for _, order, char in ordered]


def _part_outside_cells(line: dict, chars: list[dict],
                        page_chars: tuple[list[float], list[tuple[int, dict]]]) -> dict | None:
    """Line holding only the characters outside the cells, for a layout line whose centre lies inside a table cell. None if there are
    no characters outside the cells (most cases).

    `chars` are the characters outside the cells around the line's height (characters inside table cells are already removed). The
    characters outside are accepted only when they are at least a word gap (same criterion as `_text_from_chars`) away from the
    characters inside (deliberate): in a chart mistaken for a table the cell border runs through the middle of a word, and accepting
    them produced word fragments such as 'Figur' and 'lative to' as body text and headings (public paper PDF). Such lines are dropped
    as before. A character shorter than half the line height does not belong to that line — a horizontal watermark line lying across
    a table (`_faint_watermark`) was rebuilt from the body characters inside its box and the end of a body line ('계획이다.') came out
    once more (multipage.pdf sample from review round 32; it could not be reproduced with a small fixture, so there is no pinning
    test — same criterion as `_text_without_artifacts`).

    `page_chars` are the page's non-blank characters by vertical middle (`_text_chars_by_middle`, built once per page), so only
    those at the line's height are looked at, and they are taken in order of left edge, page order where it is the same — the
    order of sorting all of the page's characters. Going through every character of the page for every such line (with
    pdfplumber doing the same for every table row, `_extracted`) took 54 seconds for a 9.5 KB page: a ruled table of 600
    rows, each with 100 characters and an 'X' 1.5pt right of the outer border
    (Pinned by: test_pdf_resource_limits.py::TestManyLinesReachingOutOfTheirCells).
    """
    box = [(line["x0"], line["top"], line["x1"], line["bottom"])]
    half = (line["bottom"] - line["top"]) / 2
    outside = {id(char) for char in chars if _inside_any(char, box) and char["bottom"] - char["top"] >= half}
    if not any(char["text"].strip() for char in chars if id(char) in outside):
        return None

    middles, placed = page_chars
    band = placed[bisect_left(middles, line["top"]):bisect_right(middles, line["bottom"])]
    whole = [char for _, _, char in sorted(((char["x0"], order, char) for order, char in band if _inside_any(char, box)),
                                           key=lambda item: (item[0], item[1]))]
    for left, right in zip(whole, whole[1:], strict=False):
        is_boundary = (id(left) in outside) != (id(right) in outside)
        if is_boundary and right["x0"] - left["x1"] <= _LAPARAMS["word_margin"] * max(right["width"], right["height"]):
            return None
    own = [char for char in whole if id(char) in outside]
    # With the space characters outside the cells: from the gaps alone, a note with tight character spacing lost its spaces
    # ('k won' → 'kwon') (Pinned by: test_pdf.py::TestRuledTables::
    # test_text_outside_a_cell_with_tight_spacing_keeps_its_space_characters)
    spaces = [char for char in chars if id(char) in outside and not char["text"].strip()]
    return {**line, "x0": min(char["x0"] for char in own), "x1": max(char["x1"] for char in own),
            "text": _text_from_chars([*own, *spaces])}


def _is_sideways(char: dict) -> bool:
    """Whether the character's writing direction is vertical (up or down) — text drawn rotated 90 degrees within the page. Text on a
    rotated page (/Rotate) has already been set upright by pdfminer, so it is not caught here."""
    a, b = (char.get("matrix") or (1.0, 0.0))[:2]
    norm = (a * a + b * b) ** 0.5
    return norm > 0 and abs(a) <= norm * _TILT_RATIO


def _sideways_paragraphs(chars: list[dict]) -> list[str]:
    """Read characters drawn rotated 90 degrees in their own direction and build paragraph text (lines are joined with newlines).

    pdfminer builds horizontal lines only, so in such text every character became its own line and the order was reversed. An
    identifier in a paper's margin was inserted into the middle of the abstract as '6\n2\n0\n2', and a table laid sideways on a
    portrait page became a table of single characters. The characters are moved to coordinates of the reading direction (u) and the
    line-advance direction (v), and lines, words and paragraphs are split the same way as for horizontal text (Pinned by:
    test_pdf.py::TestSidewaysText).
    - Text read bottom to top (90 degrees counter-clockwise): the next line is to the right.
    - Text read top to bottom (90 degrees clockwise): the next line is to the left.
    """
    paragraphs: list[str] = []
    for upward in (True, False):
        # (u start, u end, v start, v end, char)
        placed = [(-char["bottom"], -char["top"], char["x0"], char["x1"], char["text"]) if upward
                  else (char["top"], char["bottom"], -char["x1"], -char["x0"], char["text"])
                  for char in chars if ((char.get("matrix") or (1.0, 0.0))[1] > 0) == upward]
        placed.sort(key=lambda item: (item[2] + item[3]) / 2)

        lines: list[list[tuple]] = []
        for item in placed:
            center, thickness = (item[2] + item[3]) / 2, max(item[3] - item[2], 1.0)
            if lines and center - (lines[-1][-1][2] + lines[-1][-1][3]) / 2 <= thickness * 0.5:
                lines[-1].append(item)
            else:
                lines.append([item])

        texts: list[str] = []
        previous_end = None
        for line in lines:
            text = _sideways_line_text(line)
            start, end = min(item[2] for item in line), max(item[3] for item in line)
            if text:
                if previous_end is not None and texts and start - previous_end <= (end - start) * 0.8:
                    texts[-1] = f"{texts[-1]}\n{text}"
                else:
                    texts.append(text)
                previous_end = end
        paragraphs.extend(texts)
    return paragraphs


def _sideways_line_text(line: list[tuple]) -> str:
    """Text of one line read in its rotated direction. Whitespace characters and wide gaps (same criterion as `_text_from_chars`)
    are the word spacing."""
    parts: list[str] = []
    previous = None
    for start, end, low, high, text in sorted(line, key=lambda item: item[0]):
        if not text.strip():
            parts.append(" ")
            previous = None
            continue
        if previous is not None and start - previous > _LAPARAMS["word_margin"] * max(end - start, high - low):
            parts.append(" ")
        parts.append(text)
        previous = end
    return " ".join("".join(parts).split())


# Text set at an angle (`_tilted_paragraphs`): characters whose directions lie within this many degrees are of one
# direction (from the first of them: the labels of a map stand at every angle, and taken neighbour by neighbour they
# were all one direction); a line holds the characters whose middles lie within this share of their size of each other across
# the direction of writing, and ends where the next character starts more than this many sizes on. A piece of fewer
# characters than `_TILTED_MIN_CHARS` is not written: the letters of a text set along a curve each have a direction of
# their own, and came out as lines of one letter. A page with more tilted characters than `_TILTED_MAX_CHARS` is a
# drawing (a map of ten thousand street names) and is left as before.
_TILTED_ANGLE = 1.5
_TILTED_LINE = 0.4
_TILTED_GAP = 3.0
_TILTED_MIN_CHARS = 3
_TILTED_WORD = re.compile(r"[^\W\d_]{2}")  # two letters together: the heights of a map and the measures of a drawing say nothing alone
_TILTED_MAX_CHARS = 20_000
# A line belongs to the paragraph before it when it lies no more than this many sizes on across the direction and
# starts within this share of the size of where the line before starts; text within this many
# degrees of the page's own direction is ordered as a page turned straight (`_paragraphs_of_one_direction`).
_TILTED_LEADING = 2.0
_TILTED_ALIGNED = 0.5
_TILTED_FLAT = 20.0
# A paragraph that stands this often on one page is a stamp set all over it and is written once; a line is tried against
# this many paragraphs at most (the loop over them cost the square of the pieces of a page of short labels); the gaps of
# a piece are its character spacing without more ado when they are no wider than this share of the size.
_TILTED_TILES = 5
_TILTED_OPEN = 32
_TILTED_SPACING = 0.5
# A character removed from the page is the copy of one that stays when that one is the same character no farther along
# than this share of the size (the shadow of `_is_shadow_copy` is within 0.15)
_TILTED_COPY = 0.2
# A text set along a curve: each letter turned against the one drawn before it by less than this many degrees, and
# no farther from it than this many sizes. Its letters share a direction only by twos and threes, and those pieces
# (`ndell`, `cent Dr` of a street on a real map) are not written.
_CURVE_TURN = 30.0
_CURVE_REACH = 2.0


def _is_pale(char: dict) -> bool:
    """Whether the character is as pale as a watermark, its transparency blended in."""
    colour = _fill_colour(char.get("non_stroking_color"))
    return colour is not None and min(colour) >= _WATERMARK_LIGHT_MIN


def _stamped(tilted: list[dict]) -> str:
    """The letters of a stamp set twice or more over a page, where its slanted text is nothing else: all of it pale, and one text again
    and again. A pale text that stands there once may be a title on a dark ground, and a white one is no stamp on white paper."""
    letters = [char for char in tilted if char["text"].strip()]
    if not letters or not all(map(_is_pale, letters)) or min(_fill_colour(letters[0]["non_stroking_color"])) > _WHITE:
        return ""
    # Letters of stamps over each other come mixed, so their order does not say it: each letter stands there as often as there are stamps
    text = "".join("".join(char["text"].split()) for char in letters)
    times = Counter(text)
    return text if len(times) > 1 and math.gcd(*times.values()) > 1 else ""


def _tilted_paragraphs(chars: list[dict], held: list[dict] | tuple[dict, ...] = ()) -> list[str]:
    """The text of the characters set at an angle (`_is_tilted`), read along their own direction: one paragraph for
    each run of lines of one direction that follow each other, each paragraph once.

    Such text was dropped from the page: the column heads of a table set aslant (27 words of a real table, one of them
    in the output), the names of the streets of a map, a slogan across the corner of a leaflet. It is read as text
    turned a quarter is (`_sideways_paragraphs`): each character is given its place along the direction of writing and
    across it, lines are the characters at one place across, words end at a space or a gap. The direction of writing
    is the way the glyphs advance: against the text matrix when the size or the scaling is negative.
    Not read: a watermark (large ones never reach this function, `_without_drawing_artifacts`; a pale one is left out
    here, by the measure of `_faint_watermark`), pieces shorter than `_TILTED_MIN_CHARS` or without two letters
    together (`_TILTED_WORD`: 180 heights of the contours of a real map) — counting only glyphs with an advance: a font
    without widths draws a whole string on one spot, while a mark with none stands on its letter and is read with it —,
    characters at no place, and a piece one of whose characters is not the page's to write (`held`): the tilted
    characters inside table cells, which stay the text of their cells — of a name a grid cut through only the end
    outside the cells would be read — and those removed from the page before, one by one: the box of a turned glyph
    is as high as the glyph is wide, so of a slogan one and a half times the size of the text the wide letters went
    as a watermark's and the rest was written, `elco e to the Su er arket`. (A character removed as the copy of one
    that stays, the second drawing of a bold label, holds nothing.) Neither is a piece that begins or ends amid a text set along a curve
    (`_on_a_curve`).
    Pinned by: test_pdf_tilted_text.py"""
    placed = []
    in_cells = {id(char) for char in held}
    for char in (*chars, *held):
        a, b = (char.get("matrix") or (1.0, 0.0))[:2]
        advance = char.get("adv") or 0.0
        size, x, y = char["size"], (char["x0"] + char["x1"]) / 2, -(char["top"] + char["bottom"]) / 2
        if not (math.isfinite(a) and math.isfinite(b) and math.isfinite(x) and math.isfinite(y) and math.isfinite(size) and size > 0
                and math.isfinite(advance)):
            continue
        if _is_pale(char):
            continue
        if advance < 0:
            a, b = -a, -b
        placed.append((math.degrees(math.atan2(b, a)), x, y, char))
    if len(placed) == sum(1 for item in placed if id(item[3]) in in_cells) or len(placed) > _TILTED_MAX_CHARS:
        return []
    # The characters as they were drawn: a letter drawn right before or after another, beside it and turned a little
    # against it, is the next letter of a text set along a curve (`_on_a_curve`)
    drawn = {id(item[3]): number for number, item in enumerate(placed)}
    in_order = list(placed)
    placed.sort(key=lambda item: item[0])
    groups: list[tuple[float, list[str]]] = []  # (how far down the page it starts, its paragraphs in order) of each direction
    start = 0
    for index in range(1, len(placed) + 1):
        if index == len(placed) or placed[index][0] - placed[start][0] > _TILTED_ANGLE:
            found = _paragraphs_of_one_direction(placed[start:index], in_cells, drawn, in_order)
            if found:
                groups.append((min(top for top, _ in found), [text for _, text in found]))
            start = index
    groups.sort(key=lambda group: group[0])
    texts = [text for _, found in groups for text in found]
    often = {text for text, count in Counter(texts).items() if count >= _TILTED_TILES}  # a stamp set all over a page is one stamp
    return [text for number, text in enumerate(texts) if text not in often or text not in texts[:number]]


def _on_a_curve(char: dict, drawn: dict[int, int], in_order: list[tuple[float, float, float, dict]]) -> bool:
    """Whether the character drawn right before or right after `char` stands beside it, turned against it by more
    than `_TILTED_ANGLE` and less than `_CURVE_TURN`: the two are letters of one text set along a curve (the name of
    a street along its bend, of a river along its course)."""
    number = drawn[id(char)]
    angle, x, y, _ = in_order[number]
    for other in (number - 1, number + 1):
        if 0 <= other < len(in_order):
            turned, beside_x, beside_y, neighbour = in_order[other]
            turn = abs((turned - angle + 180) % 360 - 180)
            if (_TILTED_ANGLE < turn < _CURVE_TURN and neighbour["text"].strip()
                    and math.hypot(beside_x - x, beside_y - y) <= _CURVE_REACH * max(char["size"], neighbour["size"])):
                return True
    return False


def _tilted_line_text(piece: list[tuple]) -> str:
    """The text of a piece of a tilted line, its characters (across, along, half the advance, character) in the
    order they stand along it. A space is a space; a gap is one when it is wider than the gaps of the piece by the
    measure of `_sideways_line_text`: of a label set with wide character spacing every gap is wide, and it read
    `Wo rds read in o rde r` or, wider still, not at all. A piece with letters written from right to left is put into
    the order of reading (`_logical`), as a line along the page is."""
    glyphs = [item for item in piece if item[3]["text"].strip() and item[2]]
    gaps = sorted(right[1] - right[2] - (left[1] + left[2]) for left, right in zip(glyphs, glyphs[1:], strict=False))
    spacing = 0.0
    if len(gaps) >= _TILTED_MIN_CHARS:
        middle = gaps[len(gaps) // 2]
        # every gap wide is character spacing when the gaps are small against the letters, or when the piece shows
        # where its words end besides (a space, a gap clearly wider): letters set apart one by one are not one word
        size = glyphs[0][3]["size"]
        if 0 < middle <= size * _TILTED_SPACING or (middle > 0 and (len(glyphs) < len([item for item in piece if item[2]])
                                                                       or gaps[-1] >= 1.8 * middle)):
            spacing = middle
    units: list[str] = []
    previous = None
    for _, along, half, char in piece:
        if not char["text"].strip():
            if units and units[-1] != " ":
                units.append(" ")
            previous = None
            continue
        if not half:  # a mark set on the letter before it
            units.append(char["text"])
            continue
        if previous is not None and along - half - previous - spacing > _LAPARAMS["word_margin"] * max(2 * half, char["size"]):
            units.append(" ")
        units.append(char["text"])
        previous = along + half
    return " ".join(_logical(units).split())


def _paragraphs_of_one_direction(placed: list[tuple[float, float, float, dict]], in_cells: set[int], drawn: dict[int, int],
                                 in_order: list[tuple[float, float, float, dict]]) -> list[tuple[float, str]]:
    """(how far down the page it starts, text) of the paragraphs the characters of one direction make, in the order
    they are written (`_tilted_paragraphs`).

    A line joins the paragraph whose last line lies right before it across the direction and overlaps it along it:
    two blocks of lines set side by side are two paragraphs. Of steep text it must also start where that line starts
    (`_TILTED_ALIGNED`): the heads of the columns of a table, each starting a little further on than the one before,
    are one each (two of four heads that happened to end at one place were one paragraph, in the wrong order), and so
    are the lines of a steep paragraph set centred. The order: of text set nearly along the page (within `_TILTED_FLAT` degrees: a page laid a little
    askew, a note across a corner) as on a page turned straight, from its top down and at one height from left to
    right; of steeper text by where each paragraph starts on the page, from the top down and at one height from left
    to right (the heads of columns, rising or falling)."""
    angle_in_degrees = placed[len(placed) // 2][0]
    angle = math.radians(angle_in_degrees)
    flat = abs((angle_in_degrees + 90) % 180 - 90) <= _TILTED_FLAT
    cos, sin = math.cos(angle), math.sin(angle)
    turned = []  # (across from the first line down, along, half the advance, character)
    for _, x, y, char in placed:
        a, b = (char.get("matrix") or (1.0, 0.0))[:2]
        turned.append((x * sin - y * cos, x * cos + y * sin, abs(char.get("adv") or 0.0) * math.hypot(a, b) / 2, char))
    turned.sort(key=lambda item: item[0])
    lines: list[list[tuple]] = []
    for item in turned:
        if lines and item[0] - lines[-1][-1][0] <= item[3]["size"] * _TILTED_LINE:
            lines[-1].append(item)
        else:
            lines.append([item])
    # [across and along of its start, of its first character on the page (top, left), size, its lines, the last line's
    #  across, start and end]
    paragraphs: list[list] = []
    open_from = 0  # paragraphs before this one end too far back to be joined
    for line in lines:
        line.sort(key=lambda item: item[1])
        pieces = [[line[0]]]
        for item in line[1:]:
            before = pieces[-1][-1]
            if item[1] - item[2] - (before[1] + before[2]) > _TILTED_GAP * item[3]["size"]:
                pieces.append([])
            pieces[-1].append(item)
        for piece in pieces:
            apart = [item for item in piece if id(item[3]) in in_cells]
            if apart:
                # A character removed as the copy of one that stays (a label made bold by drawing it twice, a shadow) holds
                # nothing: it goes, and the piece is read from the characters that stay
                piece = [item for item in piece if id(item[3]) not in in_cells]
                if not all(any(other[3]["text"] == item[3]["text"] and abs(other[1] - item[1]) <= _TILTED_COPY * item[3]["size"]
                               for other in piece) for item in apart):
                    continue
            if (sum(1 for item in piece if item[2] and item[3]["text"].strip()) < _TILTED_MIN_CHARS
                    or _on_a_curve(piece[0][3], drawn, in_order) or _on_a_curve(piece[-1][3], drawn, in_order)):
                continue
            text = _tilted_line_text(piece)
            if not _TILTED_WORD.search(text):
                continue
            first = piece[0][3]
            across, begin, end, size = piece[0][0], piece[0][1] - piece[0][2], piece[-1][1] + piece[-1][2], first["size"]
            while open_from < len(paragraphs) and across - paragraphs[open_from][6] > size * _TILTED_LEADING:
                open_from += 1
            near = size * _TILTED_ALIGNED
            for paragraph in reversed(paragraphs[max(open_from, len(paragraphs) - _TILTED_OPEN):]):
                last, last_begin, last_end = paragraph[6:9]
                if (across - last > size * _TILTED_LINE and across - last <= size * _TILTED_LEADING and begin < last_end and last_begin < end
                        and (flat or abs(begin - last_begin) <= near)):
                    paragraph[5].append(text)
                    paragraph[6:9] = across, begin, end
                    break
            else:
                paragraphs.append([across, begin, (first["top"] + first["bottom"]) / 2, (first["x0"] + first["x1"]) / 2, size,
                                   [text], across, begin, end])
    key = (lambda paragraph: (paragraph[0], paragraph[1])) if flat else (lambda paragraph: (paragraph[2], paragraph[3]))
    paragraphs.sort(key=lambda paragraph: key(paragraph)[0])
    ordered: list[tuple[float, str]] = []
    row: list[list] = []
    for paragraph in [*paragraphs, None]:
        if row and (paragraph is None or key(paragraph)[0] - key(row[0])[0] > row[0][4]):
            ordered.extend((item[2], "\n".join(item[5])) for item in sorted(row, key=lambda item: key(item)[1]))
            row = []
        if paragraph is not None:
            row.append(paragraph)
    return ordered


# Filled shapes of the size of a letter standing in the lines of text of a page, where no character stands: from this many
# on, the page draws part of its text as shapes (`_letter_shapes`). A page of more curves than `_LETTER_SHAPES_CURVES` is
# a drawing and is not looked at.
_LETTER_SHAPES_MIN = 5
_LETTER_SHAPES_CURVES = 20_000
# A shape of the size of a letter: at least this share of the height of the line it stands in, no wider than that many
# heights, and reaching past the line by no more than this share of its height
_LETTER_SHAPE_MIN_HEIGHT = 0.3
_LETTER_SHAPE_MAX_WIDTH = 1.5
_LETTER_SHAPE_OVERHANG = 0.15


def _letter_shapes(curves: list[dict], lines: list[tuple[float, float, float, float]], chars: list[dict],
                   char_tops: list[float]) -> int:
    """How many filled shapes of the size of a letter stand inside the lines of text of a page (`lines`: top, bottom, x0, x1,
    from the top down) at a place where none of its characters (`chars`, sorted by `char_tops`) stands.

    Some programs write part of a text as outlines and not as text — the digits and Latin letters of a Korean page
    (a cairo PDF: '제 조' for '제3조', with '3' a filled path between the two syllables), the formulas inside a sentence.
    Nothing reads those back without recognising the shapes, but the page shows that they are there: a shape as tall as
    the line, in the line, with letters of the line before it and after it. A bullet drawn as a shape stands before the
    letters of its line (the 19 bullets of a brochure were the first form's false alarm), and a rule or an underline is
    no curve. Not counted: the parts of a formula set on a line of its own, which reach past the height of a line.
    Pinned by: test_pdf_letter_shapes.py.
    """
    if not lines or not curves or len(curves) > _LETTER_SHAPES_CURVES:
        return 0
    tops = [line[0] for line in lines]
    found = 0
    for curve in curves:
        if not curve.get("fill"):
            continue
        middle_x, middle_y = (curve["x0"] + curve["x1"]) / 2, (curve["top"] + curve["bottom"]) / 2
        place = bisect_right(tops, middle_y)
        for top, bottom, x0, x1 in lines[max(place - 3, 0):place]:
            height = bottom - top
            if not (top - height * _LETTER_SHAPE_OVERHANG <= curve["top"] and curve["bottom"] <= bottom + height * _LETTER_SHAPE_OVERHANG
                    and curve["bottom"] - curve["top"] >= height * _LETTER_SHAPE_MIN_HEIGHT
                    and curve["x1"] - curve["x0"] <= height * _LETTER_SHAPE_MAX_WIDTH and x0 < middle_x < x1):
                continue
            # the letters of this line: a shape counts between two of them, where none stands
            letters = [char for char in chars[bisect_left(char_tops, top - height):bisect_right(char_tops, bottom)]
                       if char["top"] < bottom and char["bottom"] > top and x0 - 0.5 <= char["x0"] and char["x1"] <= x1 + 0.5
                       and char["text"].strip()]
            if (any(char["x1"] <= middle_x for char in letters) and any(char["x0"] >= middle_x for char in letters)
                    and not any(char["x0"] - 0.5 <= middle_x <= char["x1"] + 0.5 for char in letters)):
                found += 1
            break
    return found


def _unmeasured(chars: list[dict]) -> bool:
    """Whether at least `_UNMEASURED_RATIO` of the visible characters have zero width.

    A font without /Widths whose standard glyph widths pdfminer does not know either (a non-embedded TimesNewRomanPSMT, an embedded
    font that omits /Widths) has a zero advance width, so all characters of a line pile up at the same x. Removing copies at the same
    position (`_render_char_few_copies`, `_without_drawing_artifacts`) deleted real characters, turning '2024' into '204', and the
    spacing disappeared too. Excluding only zero-width characters from the copy check would no longer stop pages that use the same
    font for fake bold or repeated drawing, so the page as a whole is handed to pdfium (which reads with the font's own widths)
    (Pinned by: test_pdf_fonts.py::TestFontWithoutWidths). Known accepted gap: such a page comes out as plain lines without table or
    heading structure, and on a page where the zero-width font is less than half of the page's characters, characters of that font
    can still be lost as before.
    """
    visible = [char for char in chars if char["text"].strip() and char["size"] >= _MIN_VISIBLE_SIZE]
    narrow = sum(1 for char in visible if char["x1"] - char["x0"] < 0.01 and char.get("upright", True))
    return bool(visible) and narrow >= len(visible) * _UNMEASURED_RATIO


def _without_drawing_artifacts(page: object, unseen: Set[int] = frozenset()) -> tuple[object, list[dict]]:
    """Page without the copies of characters drawn twice, tilted characters, zero-size characters, characters outside the visible
    area and those nobody sees (`unseen`, their ids: `_pdf_unseen`), or the page itself when there is nothing to remove, and the
    removed characters.

    - Fake bold: instead of a bold font the same text is drawn twice, shifted by 0.3–0.4pt. Left as is, headings came out twice and
      table cells became '항항목목' (every character doubled). When the same character, font and size appears again within
      `_DUPLICATE_DISTANCE`, only the first is kept. pdfplumber's `dedupe_chars` is not used because it looks up positions in the
      character list with `list.index`, which costs the square of the character count (Pinned by:
      test_pdf.py::TestDrawingArtifacts::test_fake_bold_drawn_twice_is_read_once). Across, the copy must also lie within
      `_DUPLICATE_WIDTH_RATIO` of the character's width: small text with tight character spacing (Tc of -10% of the size, Tz 60)
      has the second 'l' of 'will' start 0.98pt after the first, and it was removed as a copy ('Al staff wil folow the ful bil')
      although nothing was drawn twice. A character of zero width keeps the distance alone (`_unmeasured`). Known accepted gap:
      spacing tighter than about -0.7 × a glyph's width still loses its repeat ('...' at -19%) (Pinned by:
      test_pdf.py::TestDrawingArtifacts::test_doubled_narrow_letters_under_tight_spacing_are_both_kept,
      test_fake_bold_under_tight_spacing_is_read_once).
    - Diagonal watermarks ('대외비', 'CONFIDENTIAL'): on every page they were inserted character by character at the end of the body
      and, being large, took first place in the heading levels. Large characters (`_WATERMARK_SIZE_RATIO`) whose writing direction is
      neither horizontal nor vertical are removed from the page. Small tilted characters (chart tick labels) are kept for table cells
      and removed from body lines only (`_read_page`). Vertical writing (90 degrees) and flipped text are left alone (Pinned by:
      test_pdf.py::TestDrawingArtifacts::test_diagonal_watermark_is_not_body_text_or_heading,
      test_small_tilted_labels_inside_a_ruled_table_are_kept).
    - Zero-size characters (`0 Tf`, a text matrix that makes the size 0): they are not on screen, yet they were inserted character by
      character into the visible line at the same position, giving 'Htzerosix ello world' (Pinned by:
      test_pdf.py::TestDrawingArtifacts::test_text_drawn_at_zero_size_is_not_read).
      Characters with only a zero width (`0 Tz`) are not removed (deliberate) — a font without /Widths also has zero width in
      pdfminer, but a viewer draws it with the font's own widths, so it is visible text. When such characters make up half the page
      or more, the page is read with pdfium (`_unmeasured`).
    - Characters outside the visible area (`_view_box`): print PDFs put printer's marks outside the trim lines ('….qxd 2/10/04 3:46 PM
      Page 7', proof line numbers). They are not visible on screen, yet they were inserted into the body on every page and became
      broken tables. A character whose centre is outside the area is removed (Pinned by:
      test_pdf.py::TestDrawingArtifacts::test_text_outside_the_crop_box_is_not_read).
    """
    sizes = [char["size"] for char in page.chars if char["text"].strip() and not _is_tilted(char)]
    watermark_size = statistics.median(sizes) * _WATERMARK_SIZE_RATIO if sizes else float("inf")
    faint = _faint_watermark(page.chars, statistics.median(sizes) * _WATERMARK_FLAT_RATIO) if sizes else set()
    view = _text_view(page)

    kept_ids: set[int] = set()
    dropped: list[dict] = []
    # (char, font, size) → the cell of a 1pt grid (`_cell`) → chars kept
    cells: dict[tuple, dict[int, list[dict]]] = {}
    coarse: dict[tuple, dict[int, list[dict]]] = {}  # the same on the `_SHADOW_GRID` grid (for finding shadows)
    for char in page.chars:
        if (char["size"] < _MIN_VISIBLE_SIZE or (_is_tilted(char) and char["size"] > watermark_size) or id(char) in faint or id(char) in unseen
                or (view and not _inside_any(char, view)) or not (math.isfinite(char["x0"]) and math.isfinite(char["top"]))):
            # The last condition: a character at a position that is not a finite number is drawn nowhere. The view drops it
            # on an upright page; a rotated page has no view (`_text_view`), and rounding its position for the cells below
            # raised ValueError, so the whole document was reported corrupted (Pinned by:
            # test_audit_pdf_text.py::TestCharactersAtNonFinitePositions::test_a_rotated_page_is_read_too).
            dropped.append(char)
            continue
        if char["text"].strip():
            key = (char["text"], char["fontname"], round(char["size"], 1))
            alike, cell = cells.setdefault(key, {}), _cell(char, _DUPLICATE_DISTANCE)
            tolerance = min(_DUPLICATE_DISTANCE, char["size"] * _DUPLICATE_RATIO)
            width = abs(char["x1"] - char["x0"])
            across = min(tolerance, width * _DUPLICATE_WIDTH_RATIO) if width > 0 else tolerance
            if any(abs(other["x0"] - char["x0"]) <= across and abs(other["top"] - char["top"]) <= tolerance
                   for around in _AROUND if cell + around in alike for other in alike[cell + around]):
                dropped.append(char)
                continue
            others = coarse.setdefault(key, {})
            if _is_shadow_copy(char, others):
                char["shadow"] = True  # the copy-line search (`_text_without_artifacts`) looks as far as the shadow distance
                dropped.append(char)
                continue
            alike.setdefault(cell, []).append(char)
            others.setdefault(_cell(char, _SHADOW_GRID), []).append(char)
        kept_ids.add(id(char))
    if not dropped:
        return page, []

    return page.filter(lambda obj: obj.get("object_type") != "char" or id(obj) in kept_ids), dropped


def _faint_watermark(chars: list[dict], min_size: float) -> set[int]:
    """ids of the characters of a faint, large watermark written horizontally: characters of size `min_size` or more whose colour
    components are all `_WATERMARK_LIGHT_MIN` or more are grouped by line (top, size, colour), and only the groups whose bounding box
    overlaps other characters are returned.

    A page with 'DRAFT' written horizontally (6 times the body size, grey 0.85) is not caught by the tilted-text condition
    (`_is_tilted`), so it was inserted as a paragraph between table cells and body text (Pinned by:
    test_pdf.py::TestHorizontalWatermark). Faint large text that does not overlap other text (decorative numbers on covers and
    slides) is kept.

    'Overlaps' is above the baselines (`_above_baseline`), not of the whole boxes: a line right under a large light line
    touches only the room of its descenders.
    """
    groups: dict[tuple, list[dict]] = {}
    for char in chars:
        # A top edge or size that is not a finite number cannot be rounded into a group key (`round` raises): a character
        # 1.5e308pt tall, whose height overflows to infinity, failed the whole document as corrupted (Pinned by:
        # test_audit_pdf_text.py::TestCharactersAtNonFinitePositions::test_a_faint_character_of_infinite_size_is_no_watermark)
        if (char["text"].strip() and char["size"] >= min_size and not _is_tilted(char)
                and math.isfinite(char["top"]) and math.isfinite(char["size"])):
            colour = _fill_colour(char.get("non_stroking_color"))
            if colour is not None and min(colour) >= _WATERMARK_LIGHT_MIN:
                groups.setdefault((round(char["top"]), round(char["size"]), colour), []).append(char)

    faint: set[int] = set()
    nearby = _CharGrid([char for char in chars if char["text"].strip()]) if groups else None
    for group in groups.values():
        ids = {id(char) for char in group}
        x0, x1 = min(char["x0"] for char in group), max(char["x1"] for char in group)
        top, bottom = min(_above_baseline(char)[0] for char in group), max(_above_baseline(char)[1] for char in group)
        if any(id(char) not in ids and char["x0"] < x1 and x0 < char["x1"] and _bands_overlap(_above_baseline(char), top, bottom)
               for char in nearby.overlapping(x0, top, x1, bottom)):
            faint |= ids
    return faint


def _above_baseline(char: dict) -> tuple[float, float]:
    """The box of a character less the room of the descenders under its baseline (`_BOX_UNDER_BASELINE`): top, baseline."""
    return char["top"], char["bottom"] - (char["bottom"] - char["top"]) * _BOX_UNDER_BASELINE


def _bands_overlap(band: tuple[float, float], top: float, bottom: float) -> bool:
    return band[0] < bottom and top < band[1]


class _CharGrid:
    """Characters indexed for 'which can overlap this box' (`overlapping`, the caller checks the overlap exactly).

    A character goes to the level whose cell side `_CELL` × 8^k is the first at least its larger side, and there into every
    row of cells its height touches; each row keeps its characters sorted by left edge. A character overlapping a box then
    lies in a row the box's height touches, with its left edge between the box's left edge minus the widest character of its
    level and the box's right edge — found by binary search over the rows that exist and over the row's left edges. The
    candidates come lazily, in order of level and row, so the first overlapping one ends the caller's `any`. Boxes are taken
    with their corners in order (an inverted box overlaps only within its own span). Characters with a NaN coordinate are left
    out — they fail every comparison of the overlap test — and only characters with an infinite coordinate are kept aside and
    always given; a box that is not finite gets every character.

    Every group of faint large characters scanned every character of the page, and the groups are keyed by exact colour, so a
    41KB page of 5,000 faint characters in slightly different greys took 13 seconds; with one 64pt-only grid, characters as
    large as watermarks (70pt, 300pt) were all kept aside and an 85KB page of 12,000 such characters still took 12.5 seconds,
    and characters far off the page (x = 2e9 + 20i, distinct, so the overprint cap does not catch them) were kept aside too:
    6,000 of them took 1.8 seconds, 12,000 7.2 seconds (Pinned by: test_audit_pdf_text.py::TestManyFaintCharacters)."""

    _CELL = 64.0
    _GROWTH = 8.0

    def __init__(self, chars: list[dict]) -> None:
        self._chars = chars
        self._other: list[dict] = []
        rows: dict[tuple[int, int], list[tuple[float, dict]]] = {}
        cells: dict[int, float] = {}
        widest: dict[int, float] = {}
        for char in chars:
            box = (char["x0"], char["top"], char["x1"], char["bottom"])
            if any(value != value for value in box):
                continue  # NaN: never overlaps anything
            if not all(math.isfinite(value) for value in box):
                self._other.append(char)
                continue
            left, right = min(box[0], box[2]), max(box[0], box[2])
            low, high = min(box[1], box[3]), max(box[1], box[3])
            level, cell = 0, self._CELL
            while max(right - left, high - low) > cell:
                level, cell = level + 1, cell * self._GROWTH
            cells[level] = cell
            widest[level] = max(widest.get(level, 0.0), right - left)
            for row in range(math.floor(low / cell), math.floor(high / cell) + 1):
                rows.setdefault((level, row), []).append((left, char))
        # level → (cell side, widest character, sorted row numbers, row number → (left edges, characters by left edge))
        self._levels: dict[int, tuple[float, float, list[int], dict[int, tuple[list[float], list[dict]]]]] = {}
        for (level, row), members in sorted(rows.items(), key=lambda item: item[0]):
            members.sort(key=lambda member: member[0])
            _, _, numbers, by_row = self._levels.setdefault(level, (cells[level], widest[level], [], {}))
            numbers.append(row)
            by_row[row] = ([left for left, _ in members], [char for _, char in members])

    def overlapping(self, x0: float, top: float, x1: float, bottom: float) -> Iterator[dict]:
        if not (all(math.isfinite(value) for value in (x0, top, x1, bottom)) and x0 <= x1 and top <= bottom):
            yield from self._chars
            return
        yield from self._other
        for cell, widest, numbers, by_row in self._levels.values():
            first, last = bisect_left(numbers, math.floor(top / cell)), bisect_right(numbers, math.floor(bottom / cell))
            # Slack for rounding: at large magnitudes a difference of floats is off by a few units in the last place
            low = x0 - widest - (1.0 + (abs(x0) + widest) * 1e-12)
            for row in numbers[first:last]:
                lefts, members = by_row[row]
                yield from members[bisect_left(lefts, low):bisect_left(lefts, x1)]


# The rows of a grid lie this many numbers apart (`_cell`), so that a cell and those around it are found by adding
_CELLS_IN_A_ROW = 1 << 24
_AROUND = tuple(down * _CELLS_IN_A_ROW + right for right in (-1, 0, 1) for down in (-1, 0, 1))


def _cell(char: dict, pitch: float) -> int:
    """The number of the cell of a grid of `pitch` points that a character stands in."""
    return round(char["top"] / pitch) * _CELLS_IN_A_ROW + round(char["x0"] / pitch)


def _is_shadow_copy(char: dict, others: dict[int, list[dict]]) -> bool:
    """Whether `char` is a copy (shadow effect) of the same character kept earlier (`others`: those of its letter, font and
    size by their `_cell`), drawn again in a
    different fill colour within `_DUPLICATE_RATIO` times the character size.

    A page that first draws a grey shadow of the heading shifted by 1.2–3pt exceeds the fake-bold criterion (1pt), so every line came
    out twice (Pinned by: test_pdf.py::
    TestDrawingArtifacts::test_shadow_drawn_in_another_colour_slightly_offset_is_read_once). The overlap is closer than the distance
    at which the same character follows itself in running text (even the narrowest 'l' is 0.22 times the character size), so it
    cannot be read as text. Characters of the same colour are not considered (deliberate, conservative).
    """
    tolerance = char["size"] * _DUPLICATE_RATIO
    cell = _cell(char, _SHADOW_GRID)
    colour = char.get("non_stroking_color")
    return any(abs(other["x0"] - char["x0"]) <= tolerance and abs(other["top"] - char["top"]) <= tolerance
               and other.get("non_stroking_color") != colour
               for around in _AROUND if cell + around in others for other in others[cell + around])


def _is_tilted(char: dict) -> bool:
    """Whether the character's writing direction (a, b of the text matrix) is tilted by `_TILT_RATIO` or more from both the horizontal
    and the vertical. Italics (the c component) do not matter."""
    a, b = (char.get("matrix") or (1.0, 0.0))[:2]
    if not a or not b:
        return False  # level or upright, as nearly every character is
    norm = (a * a + b * b) ** 0.5
    return norm > 0 and abs(a) > norm * _TILT_RATIO and abs(b) > norm * _TILT_RATIO


def _text_without_artifacts(line: dict, text: str, inside: list[dict], kept_lines: dict[str, list[dict]],
                            shadowed: bool = False) -> str | None:
    """Text of a layout line that overlaps removed characters (copies, tilted characters). None if the whole line must be dropped.

    pdfminer's lines still contain the removed characters: a line made of watermark characters only, or a copy line with the same
    text at the same position as a line kept earlier, is dropped, and when the line text is longer than the remaining characters
    (a copy is mixed into the same line) it is rebuilt from the remaining characters. When the removed characters include a shadow
    copy (`shadowed`, `_is_shadow_copy`), "the same position" extends to `_DUPLICATE_RATIO` times the line height.

    A character shorter than half the line height is not counted as a character of that line — a large watermark written
    horizontally over the body (`_faint_watermark`) forms a line whose box contains characters of several body lines, so it looked
    like a line with remaining characters (Pinned by: test_pdf.py::TestHorizontalWatermark).
    """
    half = (line["bottom"] - line["top"]) / 2
    held = [char for char in inside if line["top"] <= (char["top"] + char["bottom"]) / 2 <= line["bottom"]
            and char["bottom"] - char["top"] >= half]
    own = [char for char in held if char["text"].strip()]
    if not own:
        return None
    reach = max(_DUPLICATE_DISTANCE, (line["bottom"] - line["top"]) * _DUPLICATE_RATIO) if shadowed else _DUPLICATE_DISTANCE
    if any(abs(other["x0"] - line["x0"]) <= reach and abs(other["top"] - line["top"]) <= reach
           for other in kept_lines.get(text, ())):
        return None
    if len(text.replace(" ", "")) > len(own):
        # With the line's space characters: from the gaps alone, a line with tight character spacing (each glyph advanced by
        # its width minus 10% of the size) lost every space ('Theplanisimportantforthewholeteamthisyear.') (Pinned by:
        # test_pdf.py::TestDrawingArtifacts::test_a_line_rebuilt_around_fake_bold_keeps_its_space_characters)
        return _text_from_chars(held) or text
    return text


_Prepared = tuple[dict, int | None, str, list[dict]]  # (layout line, XObject number, text, kept characters around it)


def _held_chars(line: dict, inside: list[dict]) -> list[dict]:
    """The visible kept characters that make up a layout line: centred inside its box both ways and at least half its height (the
    characters `_text_without_artifacts` counts as the line's own). A character touching the line's end is not counted — its
    centre lies beyond it."""
    half = (line["bottom"] - line["top"]) / 2
    return [char for char in inside if char["text"].strip() and char["bottom"] - char["top"] >= half
            and line["top"] <= (char["top"] + char["bottom"]) / 2 <= line["bottom"]
            and line["x0"] <= (char["x0"] + char["x1"]) / 2 <= line["x1"]]


# Lines recorded as holding one character (`_rejoined_copy_lines`). A word in fake bold is in two or three lines; a crafted page of
# many lines over the same characters would otherwise compare every pair of them. A line past the bound is not joined, as before.
_MAX_CHAR_HOLDERS = 8


def _same_row(line: dict, other: dict) -> bool:
    """Whether two layout lines lie on one row: their vertical centres are no more than half the height of the smaller one apart. The
    copies of a word in fake bold are on the line they belong to; a line on the row below is not, however far its box
    reaches (`_rejoined_copy_lines`)."""
    height = min(line["bottom"] - line["top"], other["bottom"] - other["top"])
    return abs((line["top"] + line["bottom"]) - (other["top"] + other["bottom"])) / 2 <= height / 2


def _rejoined_copy_lines(prepared: list[_Prepared], has_copies: Callable[[dict], bool]) -> list[_Prepared]:
    """`prepared` with the layout lines that hold the same kept characters made into one line, when every one of them lies over
    removed copies (`has_copies`) and is drawn in the same place (page or XObject).

    A word in fake bold on part of a line (drawn twice 0.3pt apart, the rest of the line drawn as its own run) is two layout
    lines in pdfminer: one copy of the word alone, and the other copy joined to the rest of the line. The copy is removed, but
    each line picks the kept characters around it, so both held the word, and the copy check (`_text_without_artifacts`) drops
    only a line with exactly the same text: the word came out again as a paragraph of its own ('Area:' after 'Area: the floor
    is large in total.'), and a word in the middle split its line ('The plan is important' / 'important for the whole team')
    (Pinned by: test_pdf.py::TestDrawingArtifacts::test_a_word_in_fake_bold_on_part_of_a_line_is_read_once). Of such a group,
    a line holding all of the group's characters is kept as it is and the others are dropped; otherwise the lines become one
    line over all their characters, its text rebuilt from them. Lines holding the same characters (a whole line drawn twice)
    are left to the copy check as before. Text printed twice is two sets of characters, so it never shares one (Pinned by:
    test_text_repeated_beside_a_word_in_fake_bold_is_kept). Lines with the same kept-character list (lines at the same place,
    `in_place` of `_read_page`) are looked at once and share the fate of the first.

    Only lines on the same row are one line (`_same_row`), and the line kept for a group must have text for every character of
    the group: the line under a word in fake bold that holds one character about twice the body size has a box reaching over
    the centres of the line above, so it held all of that line's characters and was kept for the group, and the line above was
    dropped without a trace (Pinned by: test_pdf.py::TestDrawingArtifacts::
    test_line_with_a_tall_character_under_a_word_in_fake_bold_keeps_the_line_above)."""
    first_of: dict[int, int] = {}  # id(kept-character list) → the first line with it
    holders: dict[int, list[int]] = {}  # id(character) → the lines looked at that hold it
    held: dict[int, list[dict]] = {}
    parent: dict[int, int] = {}

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    copies: dict[tuple[float, float, float, float], bool] = {}  # by box: lines at the same place have the same copies
    for index, (line, owner, _, inside) in enumerate(prepared):
        if first_of.setdefault(id(inside), index) != index:
            continue
        box = (line["x0"], line["x1"], line["top"], line["bottom"])
        if box not in copies:
            copies[box] = has_copies(line)
        if not copies[box]:
            continue
        held[index] = _held_chars(line, inside)
        parent[index] = index
        for char in held[index]:
            others = holders.setdefault(id(char), [])
            for other in others:
                if prepared[other][1] == owner and _same_row(prepared[other][0], line):
                    parent[root(other)] = root(index)
            if len(others) < _MAX_CHAR_HOLDERS:
                others.append(index)

    groups: dict[int, list[int]] = {}
    for index in parent:
        groups.setdefault(root(index), []).append(index)
    replaced: dict[int, _Prepared | None] = {}  # first line of a kept-character list → its replacement (None: dropped)
    for group in groups.values():
        if len(group) < 2:
            continue
        sets = [{id(char) for char in held[index]} for index in group]
        if all(chars == sets[0] for chars in sets):
            continue
        union = set().union(*sets)
        whole = next((index for index, chars in zip(group, sets, strict=True)
                      if chars == union and len("".join(prepared[index][2].split())) >= len(union)), None)
        if whole is None:
            whole = min(group)
            seen: set[int] = set()
            inside = [char for index in sorted(group) for char in prepared[index][3]
                      if id(char) not in seen and not seen.add(id(char))]
            lines = [prepared[index][0] for index in group]
            line = {**prepared[whole][0], "x0": min(line["x0"] for line in lines), "x1": max(line["x1"] for line in lines),
                    "top": min(line["top"] for line in lines), "bottom": max(line["bottom"] for line in lines)}
            text = _text_from_chars(inside)
            line["text"] = text
            replaced[whole] = (line, prepared[whole][1], text, inside)
        for index in group:
            if index != whole:
                replaced[index] = None
    if not replaced:
        return prepared
    result = []
    for index, entry in enumerate(prepared):
        first = first_of[id(entry[3])]
        if first not in replaced:
            result.append(entry)
        elif first == index and replaced[first] is not None:
            result.append(replaced[first])
    return result


def _xobject_owners(page: object) -> list[int | None]:
    """For each line of `page.objects["textlinehorizontal"]`, the number of the outermost Form XObject (LTFigure) that contains it.
    None for page content.

    The order in which pdfplumber walks the layout (the container itself → its children) must be followed exactly so that the order
    matches the line list.
    """
    owners: list[int | None] = []
    figures = 0

    def walk(objects: list, owner: int | None) -> None:
        nonlocal figures
        for obj in objects:
            if isinstance(obj, LTTextLineHorizontal):
                owners.append(owner)  # a line holds only characters, so do not descend further
            elif isinstance(obj, LTContainer):
                if owner is None and isinstance(obj, LTFigure):
                    figures += 1
                    walk(obj._objs, figures)
                else:
                    walk(obj._objs, owner)

    walk(page.layout._objs, None)
    return owners


def _text_view(page: object) -> list[tuple[float, float, float, float]]:
    """Visible area used to filter characters ([area], or [] when not filtering). For a rotated page (/Rotate) pdfplumber flips the
    CropBox by the pre-rotation height, so visible characters were judged to be outside the trim lines and deleted — rotated pages
    are not filtered (the previous behaviour. Pinned by:
    test_pdf.py::TestDrawingArtifacts::test_rotated_page_with_an_off_centre_crop_box_keeps_its_visible_text)."""
    return [] if getattr(page, "rotation", 0) % 360 else [_view_box(page)]


def _view_box(page: object) -> tuple[float, float, float, float]:
    """Return the area of the page that is actually visible (MediaBox ∩ CropBox) in the same coordinate system as characters and
    pictures.

    In print PDFs the CropBox is smaller than the MediaBox, or the MediaBox does not start at 0. pdfplumber's coordinates are relative
    to the MediaBox and pdfium draws only the visible area, so when cropping a picture the top-left of this area must be moved to the
    origin. Without that, the blank paper and body text beside the picture were cropped instead of the picture
    (Pinned by: test_image.py::test_figure_is_cropped_where_it_is_shown_when_page_boxes_are_offset).

    For a page turned by /Rotate pdfplumber swaps the axes of the boxes but does not turn them: what the CropBox cuts off one side
    of the MediaBox is stated on the opposite side. A picture was cropped beside its place, and a scan with a stamp on it did not
    seem to cover its page (Pinned by: test_pdf_rotated_pages.py::TestVisibleAreaOffTheMiddle).
    """
    media, crop = page.mediabox, page.cropbox
    rotation = getattr(page, "rotation", 0) % 360
    if rotation in (180, 270):  # left and right
        crop = (media[0] + media[2] - crop[2], crop[1], media[0] + media[2] - crop[0], crop[3])
    if rotation in (90, 180):  # top and bottom
        crop = (crop[0], media[1] + media[3] - crop[3], crop[2], media[1] + media[3] - crop[1])
    view = (max(media[0], crop[0]), max(media[1], crop[1]), min(media[2], crop[2]), min(media[3], crop[3]))
    return tuple(float(value) for value in (view if view[0] < view[2] and view[1] < view[3] else media))
