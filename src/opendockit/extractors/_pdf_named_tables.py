"""Tables between horizontal rules of one width: those the document names (a caption, 'Table 3: ...', beside the rules),
and those without a name that look like one (names of columns between the first two of three rules or more, rows under
them). What stands between those rules is one table, whatever the searches for tables made of it; where they found none, a
part of it or pieces, it is read again as a whole, from where its words stand. Run after every other search for a table
without a grid.
"""

from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from math import inf
import re
from statistics import median

from opendockit._compat import sum
from opendockit.extractors._pdf_banded_tables import (
    _EXTENT_TOLERANCE,
    _PAGE_NUMBER,
    _REGION_MAX_HEIGHT_RATIO,
    _RULES_MAX,
    _SAME_RULE_GAP,
    _begins_again,
    _crossed_by_bars,
    _rule_groups,
)
from opendockit.extractors._pdf_drawings import _FIGURE_NAME, _are_labels_of_a_figure, _is_drawing, _row_boxes
from opendockit.extractors._pdf_group_headers import _put_group_headers_on_top
from opendockit.extractors._pdf_header_bands import _header_cells, _put_on_top
from opendockit.extractors._pdf_model import _LONE_BULLET, _Line, _original_lines_of, _Page, _Table
from opendockit.extractors._pdf_paragraphs import _LEADER_RUN
from opendockit.extractors._pdf_wrapped_rows import _lines_that_go_on
from opendockit.markdown import render_table


# The name of a table at the start of its caption ('Table 3:', 'TABLE II', 'Tab. 2', 'Table A.1'), not the start of a
# sentence about one ('Table 3 shows', 'Tables 3 and 4'), as `_FIGURE_NAME` tells them
_TABLE_NAME = re.compile(r"^\W{0,3}(?:(?i:table|tab\.|tabelle|tableau|tabla|tabela|tabella)|\ud45c|\u8868)\s*"
                         r"(?:(?:[A-Z]\.?)?\s*\d++(?:[.\-]\d++)*+[a-z]?+|[IVX]{1,4}+(?![A-Za-z]))(?!\s+[a-z])")
# The name of a part of a table, on a line of its own between two rules ('(a) Results on the first set')
_PART_NAME = re.compile(r"^\([a-z]\)\s")
# A number alone in its cell ('0.765', '15,063.1', '-2.4 %')
_NUMBER = re.compile(r"[+\-\u2212\u00b1]?\d[\d.,]*\s*%?")
# The name of an algorithm, between the first two of its rules ('Algorithm 1 Bubble sort'); its steps stand under it
_ALGORITHM_NAME = re.compile(r"^\W{0,3}(?i:algorithm)\s*\d")
# A part of a table has this many bands of text between rules at least: its header and its rows
_BANDS_OF_A_PART = 2
# Rules shorter than this (pt) frame no table
_WIDTH_MIN = 60.0
# A page with more names of tables and figures than this is a list of them
_NAMES_MAX = 30
# The first rule lies no further than this many line heights under the caption (which may run over several lines), the
# last no further than this many above it (the notes of a table stand between)
_UNDER_THE_CAPTION, _OVER_THE_CAPTION = 6.0, 4.0
# Two words of a sentence are no further apart than this share of the size
_WORD_SPACE = 0.45
# The first rule beside a caption in the margin is no further than this many of its heights over or under its top
_BESIDE_THE_CAPTION = 1.0
# Rules that begin no further apart than this (pt) begin at one height
_SAME_HEIGHT = 2.0
# How far (pt) the middle of a line may lie outside the ends of the rules, and how far a line may reach past them
_MIDDLE_PAST_THE_RULES, _PAST_THE_RULES = 3.0, 6.0
_LINES_MIN = 3
# The lines no further than this many of their heights past the first or last rule keep the places of their words
_LINES_PAST_THE_RULES = 3.0
# Two rows in turn that are one piece of text over this share of the width, from no further than this (pt, the indent of
# a first line) from the left end of the rules, are the lines of a paragraph: the lines of a long cell begin at its column
_PARAGRAPH_LINE, _PARAGRAPH_START = 0.7, 20.0
# A table of no more rows than this is a part of a larger one where a row in several pieces stands right past its rules
_ROWS_OF_A_PART = 4
# A table that was found alone and holds this share of the characters is the table: it is kept as it was read. A column
# it would show too has this many values under a name, or values in more than this share of its rows
_FOUND_WHOLE, _ROWS_OF_A_COLUMN, _FULL_COLUMN = 0.9, 2, 0.5
# Lines are of one row when their middles lie within this share of a line height
_SAME_ROW = 0.45
# Words no further apart than this share of the size of the text are one piece; no further apart than `_SPACE`, they are
# words with a space between them (columns set close together are further apart than that, and nearer than a piece)
_PIECE_GAP, _SPACE, _SIZE_MIN = 0.5, 0.35, 4.0
# In a font of fixed pitch a space is one pitch wide: words no further apart than this many are not apart
_TYPED_SPACE = 1.5
# A column ends where this share of the rows at most has text, for this share of the size of the text at least; a table of
# fewer rows than `_ROWS_FOR_NARROW_GAPS` needs the wider gap
_ROWS_CROSSING_MAX, _GAP_MIN, _GAP_MIN_FEW_ROWS, _ROWS_FOR_NARROW_GAPS = 0.06, 0.35, 0.9, 4
# A vertical rule between the ends of the rules is a column line when it runs this many sizes of the text between them:
# the height of a row (a tick or the side of a small box drawn in a cell is lower)
_UPRIGHT_REACH = 1.0
# A table of fewer rows than this shows no column by two of its cells
_ROWS_FOR_A_LONE_CELL = 3
# A row without a first cell, nearer than this many sizes of the text, goes on with the cells of the row above. A first
# cell alone nearer than `_BETWEEN_TWO_ROWS` (rows are 1.2 sizes apart) stands between two rows: the name of the rows it
# is set in the middle of (`\multirow`), read with the upper one
_WRAPPED_CELLS, _BETWEEN_TWO_ROWS = 1.6, 1.0
# This many rows over the first rule inside, each with a first cell, are rows of the table, not the lines of its header
_HEADER_ROWS_MAX = 3
# Between the rules of a table no caption names there is no empty stretch higher than this many sizes of the text, and no
# two rules without text between them, but for a rule under its names drawn twice (no further apart than this, pt)
_FREE_HEIGHT, _DOUBLE_RULE = 3.0, 6.0
# A line of this many words or more that fills this share of the width, with gaps between its words that differ by less than
# this share of the size, is a line of a justified paragraph
_JUSTIFIED_WORDS, _JUSTIFIED_WIDTH, _EQUAL_GAPS = 5, 0.85, 0.12
# In a table no caption names this share of the rows begin in the first column and this share is more than half filled; or
# nearly all are, with values in this share of their cells, and the names in the first column stand for several rows each
_ROWS_WITH_A_NAME, _FULL_ROWS, _NEARLY_ALL, _CELLS_WITH_VALUES, _ROWS_OF_A_NAME = 0.7, 0.6, 0.9, 0.5, 4
# A cell goes on over two lines where the upper one has this many words or more in one of the columns
_WORDS_OF_A_LINE = 4
# A grid with fewer of its cells filled than this is no table, nor is one where fewer of the rows than `_ROWS_OF_CELLS_MIN`
# hold two cells: text in a frame
_FILLED_MIN, _ROWS_OF_CELLS_MIN = 0.4, 0.5

_Region = tuple[float, float, list[float]]  # the left and right end of the rules, and their heights from the top down
_Side = bool | None  # whether the caption of a region stands under it; None for a region without one
_Piece = tuple[float, float, str]


@dataclass(frozen=True, slots=True)
class _Named:
    """What a page holds before the searches for tables take lines out of it: the regions between rules that are tables
    (named by the document, or with three rules or more), each with its lines, and the tables with rules."""
    # the rules, where the caption is, the lines between them, whether rows stand right past them
    regions: tuple[tuple[_Region, _Side, tuple[_Line, ...], bool], ...] = ()
    ruled: tuple[_Table, ...] = ()


def _heights_of_named_tables(rules: list[tuple[float, float, float]], texts: Sequence[str], height: float) -> list[tuple[float, float]]:
    """From where to where down a page a table between rules can stand: between the first and the last rule of a run of
    rules of one width (`_regions`), of three or more on a page no line of which names a table. The lines there are read with the
    places of their words (`_may_be_of_a_named_table`); those of every line of such a page are several MB in a long
    document."""
    if not 2 <= len(rules) <= _RULES_MAX:
        return []
    named = any(_TABLE_NAME.match(text) for text in texts)
    return [(tops[0], tops[-1]) for left, right, tops in _rule_groups(rules)
            if right - left >= _WIDTH_MIN and (named or len(tops) > 2) and not _are_the_frame_of_the_page(rules, left, tops, height)]


def _are_the_frame_of_the_page(rules: list[tuple[float, float, float]], left: float, tops: list[float], height: float) -> bool:
    """Whether two rules alone, that far apart, are no table: one under the running title of the page, one over its foot.
    Those begin where the text of the page does; with a rule that begins further left they are of a table beside its name."""
    return (len(tops) == 2 and tops[1] - tops[0] > height * _REGION_MAX_HEIGHT_RATIO
            and all(left - other < _WIDTH_MIN for _, other, _ in rules))


def _may_be_of_a_named_table(heights: list[tuple[float, float]], top: float, bottom: float) -> bool:
    """Whether a line stands where a named table can (`_heights_of_named_tables`), or right past its first or last rule
    (`_has_rows_past_the_rules` asks for the pieces of the row there)."""
    reach = _LINES_PAST_THE_RULES * (bottom - top)
    return any(first - reach <= top and bottom <= last + reach for first, last in heights)


def _named_regions(page: _Page) -> _Named:
    """The regions of the page between rules of one width that may be tables (`_regions`)."""
    if page.simple or not 2 <= len(page.rules) <= _RULES_MAX:
        return _Named()
    regions = []
    for (left, right, tops), below in _regions(page):
        # a line that is not written with its page (`_Line.gone`) is no row of a table
        inside = tuple(line for line in page.lines if tops[0] < (line.top + line.bottom) / 2 < tops[-1] and not line.gone
                       and left - _MIDDLE_PAST_THE_RULES <= (line.x0 + line.x1) / 2 <= right + _MIDDLE_PAST_THE_RULES)
        regions.append(((left, right, tops), below, inside, _has_rows_past_the_rules(page.lines, inside, left, right, tops)))
    return _Named(tuple(regions), tuple(page.tables))


def _has_rows_past_the_rules(lines: list[_Line], inside: tuple[_Line, ...], left: float, right: float, tops: list[float]) -> bool:
    """Whether a row in several pieces stands right over the first rule of a region or right under its last one, nearer
    than the size of its text: a row of the table, which these rules do not frame whole (its names over a rule with none
    above them, its rows under the rule of its header). A caption is no row."""
    if not inside:
        return False
    size = median(line.size for line in inside)
    for rule, side in ((tops[0], -1), (tops[-1], 1)):
        row = [line for line in lines if not line.gone and side * ((line.top + line.bottom) / 2 - rule) > 0
               and side * ((line.top if side > 0 else line.bottom) - rule) < size
               and left - _MIDDLE_PAST_THE_RULES <= (line.x0 + line.x1) / 2 <= right + _MIDDLE_PAST_THE_RULES]
        if (sum(len(_pieces_of(line)) for line in row) > 1
                and not any(_TABLE_NAME.match(line.text) or _FIGURE_NAME.match(line.text) for line in row)):
            return True
    return False


def _regions(page: _Page) -> list[tuple[_Region, _Side]]:
    """Each run of rules a caption names, and whether the caption stands under it; then the runs without one
    (`_runs_without_a_caption`)."""
    names = [line for line in page.lines if _TABLE_NAME.match(line.text) or _FIGURE_NAME.match(line.text)]
    if len(names) > _NAMES_MAX:
        return []
    names += [line for line in page.lines if _ALGORITHM_NAME.match(line.text)]
    groups = [group for group in _rule_groups(page.rules) if group[1] - group[0] >= _WIDTH_MIN]
    lines = sorted(page.lines, key=lambda line: line.top + line.bottom)
    found: dict[tuple[int, int], tuple[_Region, _Side]] = {}
    for caption in names:
        if not _TABLE_NAME.match(caption.text) or _LEADER_RUN.search(caption.text):  # a line of a list of tables names none here
            continue
        for left, right, tops in _rules_beside(caption, groups):
            # (for a caption in the margin the next one there ends its table too)
            others = [line for line in names if line is not caption and (
                min(right, line.x1) - max(left, line.x0) > 0 or max(caption.x1, line.x1) <= left)]
            for part in _parts(lines, left, right, tops, others):
                if len(part) > 1 and not _are_the_frame_of_the_page(page.rules, left, part, page.height):
                    found.setdefault((round(left), round(part[0])), ((left, right, part), tops[0] > tops[-1]))
    for left, right, tops in groups:
        for part in _runs_without_a_caption(lines, left, right, tops, names, groups):
            if not any(min(right, other) > max(left, start) and min(part[-1], own[-1]) > max(part[0], own[0])
                       for (start, other, own), _ in found.values()):
                found[round(left), round(part[0])] = ((left, right, part), None)
    return list(found.values())


def _runs_without_a_caption(lines: list[_Line], left: float, right: float, tops: list[float], names: list[_Line],
                            groups: list[_Region]) -> list[list[float]]:
    """The rules of one width cut wherever what stands between two of them is no part of a table: each run of three rules
    or more. Nothing says where such a table ends, and the tables and the prose of a column share the ends of their rules."""
    runs = [[tops[0]]]
    between: list[list[list[_Line]]] = []
    middles = [(line.top + line.bottom) / 2 for line in lines]
    for upper, lower in pairwise(tops):
        between.append(_rows_of([line for line in lines[bisect_right(middles, upper):bisect_left(middles, lower)]
                                 if left <= (line.x0 + line.x1) / 2 <= right]))
    for (upper, lower), rows, after, body in zip(pairwise(tops), between, [*between[1:], []], [*between[2:], [], []], strict=False):
        if not rows and lower - upper <= _DOUBLE_RULE and len(runs[-1]) < 3:
            continue  # drawn twice, under the names
        if (not rows or _has_a_free_stretch(rows, upper, lower) or _is_prose(rows, left, right) or any(line in names for row in rows for line in row)
                or len(runs[-1]) > 2 and _is_a_title_of_a_table(rows, after, body)
                # the rules of another table: two or more of one width, narrower than these
                or any(left <= start and end <= right and sum(upper < top < lower for top in others) > 1 for start, end, others in groups)):
            runs.append([lower])
        else:
            runs[-1].append(lower)
    return [run for run in runs if len(run) > 2]


def _is_a_title_of_a_table(rows: list[list[_Line]], after: list[list[_Line]], body: list[list[_Line]]) -> bool:
    """Whether one piece of text alone between two rules stands over the names of another table: what follows it under the
    next rule is one row of cells without a digit, and under those several rows with no rule between them (`body`; a form has
    one under every row). Under the title of a group of rows its rows follow, with their values."""
    return (len(body) > 1 and len(rows) == 1 and _is_one_piece(rows[0]) and len(after) == 1 and not _is_one_piece(after[0])
            and not any(character.isdigit() for line in after[0] for character in line.text))


def _has_a_free_stretch(rows: list[list[_Line]], upper: float, lower: float) -> bool:
    """Whether there is more free space between two rules than a table has."""
    ends = [upper, *(max(line.bottom for line in row) for row in rows)]
    starts = [*(min(line.top for line in row) for row in rows), lower]
    return max(start - end for end, start in zip(ends, starts, strict=True)) > _FREE_HEIGHT * rows[0][0].size


def _is_prose(rows: list[list[_Line]], left: float, right: float) -> bool:
    """Whether the lines between two rules are text and no rows of a table: one piece each, or justified."""
    return (len(rows) > 1 and all(_is_one_piece(row) for row in rows) or _are_lines_of_a_paragraph(rows, left, right)
            or any(_is_justified(row, left, right) for row in rows))


def _is_justified(row: list[_Line], left: float, right: float) -> bool:
    """Whether a row is a line of a justified paragraph: its words are as far apart as the cells of a table can be, all of
    them alike. The space after a mark at the end of a clause may be wider and is not looked at."""
    words = sorted(word for line in row for word in _words_of(line))
    if len(words) < _JUSTIFIED_WORDS or words[-1][1] - words[0][0] < _JUSTIFIED_WIDTH * (right - left):
        return False
    gaps = [after[0] - before[1] for before, after in pairwise(words) if before[2][-1:] not in ".,:;?!"]
    return len(gaps) > 2 and max(gaps) - min(gaps) < _EQUAL_GAPS * row[0].size


def _rules_beside(caption: _Line, groups: list[_Region]) -> list[_Region]:
    """The rules of one width right under the caption or right over it, from the caption on: the nearer of the two, and
    with them those that begin at their height (the parts of a table set side by side under one caption)."""
    beside: list[tuple[float, bool, _Region]] = []
    for left, right, tops in groups:
        if min(right, caption.x1) - max(left, caption.x0) <= 0:
            continue
        under = [top for top in tops if top >= caption.bottom - 2]
        over = [top for top in tops if top <= caption.top + 2]
        if len(under) > 1 and under[0] - caption.bottom <= _UNDER_THE_CAPTION * caption.height:
            beside.append((under[0] - caption.bottom, False, (left, right, under)))
        if len(over) > 1 and caption.top - over[-1] <= _OVER_THE_CAPTION * caption.height:
            beside.append((caption.top - over[-1], True, (left, right, over[::-1])))
    if not beside:
        return [(left, right, tops) for left, right, tops in groups if caption.x1 <= left and _begin_beside(caption, tops)]
    nearest, side, _ = min(beside, key=lambda found: found[0])
    return [region for apart, below, region in beside if below == side and apart <= nearest + _SAME_HEIGHT]


def _begin_beside(caption: _Line, tops: list[float]) -> bool:
    """Whether the first of some rules stands at the first line of a caption in the margin: a journal sets the name of a
    narrow table beside it. Asked only of a caption with no rules of its own over or under it: in a paper of two columns
    the table of the other column begins at any height."""
    return len(tops) > 1 and abs(tops[0] - caption.top) <= _BESIDE_THE_CAPTION * caption.height


def _parts(lines: list[_Line], left: float, right: float, tops: list[float], others: list[_Line]) -> list[list[float]]:
    """The rules from the caption on, as far as the next caption, cut where a line between two of them names a part
    ('(a) ...'): each run of rules, from the top down. `lines` are those of the page from the top down. An algorithm is
    named between its first two rules: read from a caption under it, the rules before its name are its own too.

    A part has rules of its own, around its header and around its rows: the line is a cut with two bands of text at least
    before it and after it. '(a) ...' between two rules right under the header is the title of a group of rows."""
    middles = [(line.top + line.bottom) / 2 for line in lines]
    bands: list[tuple[float, int, bool]] = []  # the rule that ends it, its rows, whether it names a part
    for first, second in pairwise(tops):
        upper, lower = min(first, second), max(first, second)
        named = [line for line in others if upper < (line.top + line.bottom) / 2 < lower]
        if named:
            if bands and first > second and any(_ALGORITHM_NAME.match(line.text) for line in named):
                bands.pop()
            break
        between = _rows_of([line for line in lines[bisect_right(middles, upper):bisect_left(middles, lower)]
                            if left <= (line.x0 + line.x1) / 2 <= right])
        part = bool(between) and len(between) <= 2 and len(between[0]) == 1 and any(_PART_NAME.match(line.text) for row in between for line in row)
        bands.append((second, len(between), part))
    parts = [[tops[0]]]
    behind = 0
    for index, (rule, rows, named) in enumerate(bands):
        ahead = 0
        for _, further, other in bands[index + 1:]:
            if other:
                break
            ahead += bool(further)
        if named and behind >= _BANDS_OF_A_PART and ahead >= _BANDS_OF_A_PART:
            parts.append([rule])
            behind = 0
        else:
            parts[-1].append(rule)
            behind += bool(rows)
    return [sorted(part) for part in parts]


def _named_tables(page: _Page, named: _Named) -> list[tuple[_Table, tuple[_Line, ...]]]:
    """Each region between rules that the searches did not find as it is, read again from its lines as they were before
    the searches: the table, and the lines it is made of. One without a caption is read only where it has the looks of a
    table (`_has_names_and_rows`) and no row stands past its rules.

    Pinned by: test_pdf_named_tables.py (docs/decisions/pdf-tables.md).
    """
    read = []
    for (left, right, rules), below, inside, goes_on in named.regions:
        if (len(inside) < _LINES_MIN or any(line.x0 < left - _PAST_THE_RULES or line.x1 > right + _PAST_THE_RULES for line in inside)
                or any(line.code is not None for line in inside)):
            continue  # a listing between rules is a listing (`_pdf_code`)
        tops, rows = _rows_of_the_table(_rows_of(list(inside)), rules, left, right, bool(below))
        if sum(map(len, rows)) < _LINES_MIN or _are_lines_of_a_paragraph(rows, left, right):
            continue
        # the cells of a table with rules are not among the lines: with one anywhere between its rules, the region is left
        if any(table.cells or any(table is other for other in named.ruled) for table in _tables_between(page, left, right, rules)):
            continue
        table, rows, header = _table_of(page, left, right, tops, rows)
        own = tuple(line for row in rows for line in row)
        if table is None or _are_labels_of_a_figure(page.named_figures, own, table.rows):
            continue
        if below is None and (not _has_names_and_rows(table, own, tops, header) or _crossed_by_bars(page, left, right, tops)
                              or _is_drawing(_row_boxes(table.spans, table.top, table.bottom, len(table.rows)), page.strokes)):
            continue
        if goes_on and (below is None or len(table.rows) <= _ROWS_OF_A_PART):
            continue  # the few rows between two rules of a table that has more of them: not the whole of it
        if _goes_on_past_the_rules(page.tables, own, tops):
            continue
        found = _tables_between(page, left, right, tops)
        if below is None and _is_left_to_the_searches(page, left, right, tops, found):
            continue
        if _was_found_whole(found, own) and _was_found_right(found[0], table, left, right, by_its_name=below is None):
            continue
        if len(found) == 1 and _joins_numbers(table, found[0]):
            continue
        read.append((table, own))
    return read


def _is_left_to_the_searches(page: _Page, left: float, right: float, tops: list[float], found: list[_Table]) -> bool:
    """Whether a region no caption names is more than one table, or less than one: `found` are two tables or more, each
    with a header of its own (a rule of both stands between them), a vertical line at an end of the rules makes it a box of
    a form, which is for the search for ruled tables, or a table that was found goes on between rules beside these, drawn
    at the same heights: the halves of a form, whose rules leave a space between them."""
    if any(_begins_again(upper.rows, lower.rows) for upper, lower in pairwise(sorted(found, key=lambda table: table.top))):
        return True
    if any(min(abs(x - left), abs(x - right)) <= _EXTENT_TOLERANCE and top < tops[-1] - _SAME_RULE_GAP and bottom > tops[0] + _SAME_RULE_GAP
           for x, top, bottom in page.uprights):
        return True
    beside = [(start, end, {height for height in tops if any(abs(height - top) <= _SAME_RULE_GAP for top in others)})
              for start, end, others in _rule_groups(page.rules) if end <= left or start >= right]
    return any(len(heights) > 2 and min(table.x1, end) - max(table.x0, start) > 0 for start, end, heights in beside for table in found)


def _has_names_and_rows(table: _Table, own: tuple[_Line, ...], tops: list[float], named: bool) -> bool:
    """Whether a table no caption names has the looks of one: names over its columns between the first two rules, and rows
    under them that hold cells. The lines of the grid of a chart, a list in a frame and the boxes of a form do not.
    `named`: the names were read as the header of the table; rows over the first rule that were not are its names where
    one of them has a cell in every column but the first."""
    rows = _rows_of(list(own))
    names = [row for row in rows if _middle_of(row) < tops[1]]
    header, *body = table.rows
    if len(tops) < 3 or len(body) < 2 or not any(character.isalpha() for row in names for line in row for character in line.text):
        return False
    # names on several lines each are one row of the table; the lines are else rows of their own
    if len(names) > (2 * _HEADER_ROWS_MAX if len(body) <= len(rows) - len(names) else _HEADER_ROWS_MAX):
        return False
    under = [row for row in rows if tops[1] < _middle_of(row) < tops[2]]
    if header[0] and not all(header) and len(under) == 1 and all(body[0]) and not any(map(str.isdigit, "".join(body[0]))):
        return False  # the last row of the table above, over the names of this one
    if not named and not any(all(row[1:]) for row in table.rows[:len(names)]):
        return False
    if sum(len(parts := cell.split()) > 1 and all(map(_NUMBER.fullmatch, parts)) for row in table.rows for cell in row) > 1:
        return False  # several numbers in a cell: the labels of a chart between the lines of its grid
    last = [row[-1] for row in table.rows]
    if all(map(_PAGE_NUMBER.match, last)) and all(int(lower) >= int(upper) for upper, lower in pairwise(last)):
        return False  # a list of contents
    full = sum(sum(map(bool, row)) > len(row) / 2 for row in body)
    values = [any(character.isdigit() for character in cell) for row in body for cell in row[1:] if cell]
    of_values = full >= _NEARLY_ALL * len(body) and sum(values) >= _CELLS_WITH_VALUES * len(values)
    if sum(map(bool, header)) < 2 and not (of_values and len(header) == 2 and header[1]):
        return False  # (of two columns the first may go without a name)
    begun = sum(bool(row[0]) for row in body)
    if begun >= _ROWS_WITH_A_NAME * len(body):
        return full >= _FULL_ROWS * len(body)
    return (of_values and all(header[1:]) and begun * _ROWS_OF_A_NAME >= len(body)
            and sum(bool(row[1]) for row in body) >= _NEARLY_ALL * len(body))


def _found_beside(page: _Page, before: list[_Table], lines: list[_Line],
                  regions: list[tuple[_Line, ...]]) -> tuple[list[_Table], set[int]]:
    """The tables without a grid that the searches found clear of some regions, each given by its lines, and the `id` of
    the lines they are made of. `before` and `lines` are the tables and the lines of the page before the searches; a line
    that stands among the cells of such a table and is still on the page is none of its own."""
    boxes = [(min(line.x0 for line in own) - _MIDDLE_PAST_THE_RULES, min(line.top for line in own) - _MIDDLE_PAST_THE_RULES,
              max(line.x1 for line in own) + _MIDDLE_PAST_THE_RULES, max(line.bottom for line in own) + _MIDDLE_PAST_THE_RULES)
             for own in regions]
    found = [table for table in page.tables if not table.cells and not any(table is other for other in before)
             and not any(min(table.x1, right) > max(table.x0, left) and min(table.bottom, bottom) > max(table.top, top)
                         for left, top, right, bottom in boxes)]
    left_over = {id(line) for line in page.lines}
    # the box of a row with a cell of several lines may be that of its middle line
    of_cells = {id(original) for table in found for row in table.lines for line in row for original in _original_lines_of(line)}
    return found, {id(line) for line in lines if id(line) not in left_over and (id(line) in of_cells or any(
        table.x0 - 1 <= (line.x0 + line.x1) / 2 <= table.x1 + 1 and table.top - 1 <= (line.top + line.bottom) / 2 <= table.bottom + 1
        for table in found))}


def _still_on_the_page(named: _Named, page: _Page) -> _Named:
    """The regions whose lines are all on the page: those set apart as columns of text are read as such, and not again."""
    left = {id(line) for line in page.lines}
    return replace(named, regions=tuple(region for region in named.regions if all(id(line) in left for line in region[2])))


def _from_the_left(tables: list[_Table], read: Collection[int]) -> None:
    """Put the tables in the order they are written in where one of two set side by side was read from its region
    (`read`, the `id` of those tables): a table is written where it begins, the first of the list first of two that begin
    at one height, and the right one can begin a hair over the left one (a taller letter in its first row). The left one
    comes first in the list, and the right one begins where it does when it began less than a row higher."""
    tables.sort(key=lambda table: table.x0)
    for index, table in enumerate(tables):
        for left in tables[:index]:
            if ((id(table) in read or id(left) in read) and left.x1 <= table.x0
                    and 0 < left.top - table.top < (left.bottom - left.top) / len(left.rows)):
                table.top = left.top


def _goes_on_past_the_rules(tables: list[_Table], inside: tuple[_Line, ...], tops: list[float]) -> bool:
    """Whether the searches made a table of the region that goes on past its first or its last rule: these rules are
    not the whole of its frame (the two around the header of a table that runs on to the next page, with no rule at
    the foot of this one). It is kept whatever it shows; the rows between the rules alone would be its header without
    the table."""
    size = median(line.size for line in inside)
    return any((table.top < tops[0] - size or table.bottom > tops[-1] + size) and _holds(table, inside) for table in tables)


def _was_found_right(found: _Table, read: _Table, left: float, right: float, by_its_name: bool = False) -> bool:
    """Whether the one table the searches made of the region is kept, and not the one read from its rules (`read`).

    It is, unless it shows what it missed: it reaches past the ends of the rules (it holds what stands beside the table
    too), it holds several rows in one (`_is_several_rows`), the space between the lines tells the rows of the one read
    (`_Table.rows_by_space`), it has fewer columns for as many rows (it joined columns: '94.63 11.76' in one cell), or it
    is the table without its header. A column it missed has a name and two values, or values in more than half of the
    rows under the first: the three counts of a last row, each set under two columns, are none, nor is what stands in
    brackets after two of the names of the rows. Where no caption names the table it has a name (`by_its_name`): two words
    of a label set far apart to fill its cell are no columns."""
    if found.x0 < left - _PAST_THE_RULES or found.x1 > right + _PAST_THE_RULES:
        return False
    if any(map(_is_several_rows, found.rows)) and not any(map(_is_several_rows, read.rows)):
        return False
    columns = len(found.rows[0])
    if read.rows_by_space and len(read.rows[0]) == columns:
        return False
    under = len(read.rows) - 1
    filled = [(bool(name), sum(map(bool, values))) for name, *values in zip(*read.rows, strict=True)]
    full = sum((count > _FULL_COLUMN * under and (named or not by_its_name)) or (named and count >= _ROWS_OF_A_COLUMN)
               for named, count in filled)
    if full > columns and len(read.rows) <= len(found.rows) + 1:
        return False
    return not (len(read.rows[0]) == columns and read.rows[1:] == found.rows)


def _is_several_rows(row: list[str]) -> bool:
    """Whether the cells of a row hold the lines of several rows: as many in two cells, in one of them numbers alone."""
    stacks = [lines for cell in row if len(lines := cell.split("<br>")) > 1]
    return any(len(lines) == len(others) and all(map(_NUMBER.fullmatch, " ".join(lines).split()))
               for lines in stacks for others in stacks if others is not lines)


def _joins_numbers(read: _Table, found: _Table) -> bool:
    """Whether the table read from the rules has fewer columns than the one the searches found there, with two numbers
    in one cell ('983.6 0.765') that most rows of that one show in two: columns that the reading joined (names set over
    the gap between them, in rows no rule parts from the others). The one found is kept, though it is not the whole."""
    if len(read.rows[0]) >= len(found.rows[0]):
        return False
    cells = "".join(f" {cell} \n" for row in read.rows for cell in row)
    joined = sum(any(_NUMBER.fullmatch(first) and _NUMBER.fullmatch(second) and f" {first} {second} " in cells
                     for first, second in pairwise(row))
                 for row in found.rows)
    return joined > len(found.rows) / 2


def _tables_between(page: _Page, left: float, right: float, tops: list[float]) -> list[_Table]:
    return [table for table in page.tables
            if min(table.bottom, tops[-1]) - max(table.top, tops[0]) > 0.5 * (table.bottom - table.top)
            and min(table.x1, right) - max(table.x0, left) > 0]


def _rows_of_the_table(rows: list[list[_Line]], tops: list[float], left: float, right: float,
                       below: bool) -> tuple[list[float], list[list[_Line]]]:
    """The rows between the rules that are rows of the table, and the rules around them. The table stands at its caption;
    what follows it as far as another rule of its width is not of it: the rows from a paragraph between two rules on, and
    before them those between the last rules that hold one piece of text each (a note under the table, a heading, a line
    of text). With the caption under the table (`below`) that is what stands over it, but for the rows right over the
    first rule inside, which may be its header: the names of its columns set as close together as words
    (`_table_of` says whether they are)."""
    between: dict[int, list[list[_Line]]] = {}
    for row in rows:
        between.setdefault(bisect_left(tops, _middle_of(row)), []).append(row)
    kept: list[int] = []
    for band in sorted(between, reverse=below):
        if kept and _are_lines_of_a_paragraph(between[band], left, right):
            break
        kept.append(band)
    while len(kept) > (2 if below else 0) and all(_is_one_piece(row) for row in between[kept[-1]]):
        kept.pop()
    if not kept:
        return tops, []
    return tops[min(kept) - 1:max(kept) + 1], [row for band in sorted(kept) for row in between[band]]


def _is_one_piece(row: list[_Line]) -> bool:
    return len(row) == 1 and len(_pieces_of(row[0])) == 1


def _middle_of(row: list[_Line]) -> float:
    return median((line.top + line.bottom) / 2 for line in row)


def _are_lines_of_a_paragraph(rows: list[list[_Line]], left: float, right: float) -> bool:
    full = [_is_one_piece(row) and row[0].x0 - left < _PARAGRAPH_START and row[0].x1 - row[0].x0 > _PARAGRAPH_LINE * (right - left)
            for row in rows]
    return any(first and second for first, second in pairwise(full))


def _was_found_whole(found: list[_Table], inside: tuple[_Line, ...]) -> bool:
    """Whether the region was read as one table that holds nearly all of its text."""
    return len(found) == 1 and _holds(found[0], inside)


def _holds(table: _Table, inside: tuple[_Line, ...]) -> bool:
    """Whether a table of two rows or more holds nearly all of the text of a region."""
    held = sum(len(line.text) for line in inside if table.top - 1 <= (line.top + line.bottom) / 2 <= table.bottom + 1
               and table.x0 - 1 <= (line.x0 + line.x1) / 2 <= table.x1 + 1)
    return len(table.rows) > 1 and held >= _FOUND_WHOLE * max(1, sum(len(line.text) for line in inside))


def _rows_of(lines: list[_Line]) -> list[list[_Line]]:
    """The lines by row, from the top down and from the left."""
    rows: list[tuple[float, list[_Line]]] = []
    for line in sorted(lines, key=lambda line: (line.top + line.bottom) / 2):
        middle = (line.top + line.bottom) / 2
        if rows and middle - rows[-1][0] < _SAME_ROW * line.height:
            rows[-1][1].append(line)
        else:
            rows.append((middle, [line]))
    return [sorted(row, key=lambda line: line.x0) for _, row in rows]


def _words_of(line: _Line) -> list[_Piece]:
    return list(line.words or line.parts or ((line.x0, line.x1, line.text),))


def _pieces_of(line: _Line, gap: float = _PIECE_GAP) -> list[_Piece]:
    """The words of a line, those that stand close together as one piece."""
    pieces: list[_Piece] = []
    reach = gap * max(line.size, _SIZE_MIN)
    if line.typed is not None:
        reach = max(reach, _TYPED_SPACE * line.typed[0])
    for start, end, text in _words_of(line):
        if pieces and start - pieces[-1][1] <= reach:
            pieces[-1] = (pieces[-1][0], max(end, pieces[-1][1]), f"{pieces[-1][2]} {text}")
        else:
            pieces.append((start, end, text))
    return pieces


_Row = tuple[list[str], float, float]  # the cells of a row, its top and its bottom


def _table_of(page: _Page, left: float, right: float, tops: list[float],
              lines: list[list[_Line]]) -> tuple[_Table | None, list[list[_Line]], bool]:
    """The table the rows between the rules make, and those of the rows that are in it: the rows over its first inner
    rule are its header (`_pdf_header_bands` reads them, as it does for a table found without it), a column ends where
    next to no row has text.

    Rows over the first inner rule that are no header (values, text of one cell) are rows before the others; one piece
    of text alone there is a line over the table (a title, a heading) and stays out of it."""
    bands = [bisect_left(tops, _middle_of(row)) for row in lines]
    body = [index for index in range(len(lines)) if bands[index] > min(bands)]
    if not body or (len(body) < 2 and len(lines) - len(body) > 2):
        body = list(range(len(lines)))  # a rule over the last row alone sets that row apart, not a header
    over, header = lines[:len(lines) - len(body)], False
    table = _rows_as_a_table(page, left, right, tops, lines[len(over):], bands[len(over):], over)
    if table is not None and _is_a_list(table.rows):
        return None, lines, False
    if table is not None and over:
        band = [line for row in over for line in row]
        rows_of_their_own = len(over) >= _HEADER_ROWS_MAX and all(_pieces_of(row[0])[0][0] < table.spans[0][1] for row in over)
        if not rows_of_their_own and _put_group_headers_on_top(page, table, over):
            header = True  # written with the names of its groups over their columns
        elif not rows_of_their_own and (names := _header_cells(page, table, band, False)) is not None:
            _put_on_top(table, names, band, False)
            header = True
        elif len(over) == 1 and _is_one_piece(over[0]):
            lines = lines[1:]
        else:
            _put_rows_on_top(table, over)
    if table is None or len(table.rows) < 2:
        return None, lines, False
    filled = [sum(map(bool, row)) for row in table.rows]
    if sum(filled) < _FILLED_MIN * len(filled) * len(table.spans) or sum(cells > 1 for cells in filled) < _ROWS_OF_CELLS_MIN * len(filled):
        return None, lines, False
    own = [line for row in lines for line in row]
    table.top, table.bottom = min(line.top for line in own), max(line.bottom for line in own)
    table.x0, table.x1 = min(line.x0 for line in own), max(line.x1 for line in own)
    return table, lines, header


def _is_a_list(rows: list[list[str]]) -> bool:
    """Whether the rows are the items of a list between two rules, or in a box: a column of bullets and nothing else, and
    one of items. A column of marks beside columns of values (a tick for each setting that is on) is one of a table."""
    marks = [mark for mark, *items in rows if mark and any(items)]  # a line alone in its row is the title of the list
    return len(rows[0]) == 2 and bool(marks) and all(_LONE_BULLET.match(mark) for mark in marks)


def _rows_as_a_table(page: _Page, left: float, right: float, tops: list[float], lines: list[list[_Line]], bands: list[int],
                     over: list[list[_Line]]) -> _Table | None:
    """The rows as a table without a grid: its cells, where its columns stand and the pieces of its rows (`_Table.lines`,
    by which one that goes on over the page is fitted to its columns). `over` are the rows over its first rule."""
    size = median(line.size for row in lines for line in row) or 8.0
    pieces = [[piece for line in row for piece in _pieces_of(line)] for row in lines]
    words = [sorted((word for line in row for word in _pieces_of(line, _SPACE)), key=lambda word: word[0]) for row in lines]
    # a row that is one piece of text over a gap of the rows of several pieces, and over their text beside it, says
    # nothing about the columns: the title of a group of rows, set over several columns. One that stands in the gap is
    # a column of its own, of cells written between the rows
    gaps = _wide_gaps_of([row for row, of_row in zip(words, pieces, strict=True) if len(of_row) > 1] or words, size)
    telling = [row for row, of_row in zip(words, pieces, strict=True)
               if len(of_row) > 1 or not any(of_row[0][0] < (start + end) / 2 < of_row[0][1] and (of_row[0][0] < start or end < of_row[0][1])
                                             for start, end in gaps)] or words
    names = [name for row in over for line in row for name in _pieces_of(line, _SPACE)]
    columns = _columns_of(page, left, right, tops, telling, size, names)
    if len(columns) < 2:
        return None
    extents = _extents_of(columns, telling)
    by_column = [_cells_by_word(row, columns) for row in lines]
    goes_on = _lines_that_go_on(by_column, [_middle_of(row) for row in lines], bands, size)
    rows = _body_of(lines, bands, columns, size, by_column, goes_on)
    cells = [cells for cells, _, _ in rows]
    return _Table(top=rows[0][1], text=render_table(cells), bottom=rows[-1][2], x0=extents[0][0], x1=extents[-1][1], rows=cells,
                  spans=tuple(extents), lines=[_cells_as_lines(row, top, bottom, extents, size) for row, top, bottom in rows],
                  rows_by_space=bool(goes_on) and not _part_a_phrase(
                      [sorted(word for line in row for word in _words_of(line)) for row in lines], columns, size))


def _part_a_phrase(rows: list[list[tuple]], columns: list[tuple[float, float]], size: float) -> bool:
    """Whether two words no further apart than those of a sentence stand in two columns: a cell that reaches to the next
    column was cut in the wrong place, and a table that was found with that cell whole is the better one."""
    lows = [low for low, _ in columns]
    return any(before[1] <= after[0] < before[1] + _WORD_SPACE * size and bisect_right(lows, (before[0] + before[1]) / 2)
               != bisect_right(lows, (after[0] + after[1]) / 2)
               for row in rows if any(after[0] - before[1] > size for before, after in pairwise(row)) for before, after in pairwise(row))


def _cells_as_lines(cells: list[str], top: float, bottom: float, extents: Sequence[tuple[float, float]], size: float) -> list[_Line]:
    return [_Line(top=top, bottom=bottom, x0=low, x1=high, text=cell, size=size) for cell, (low, high) in zip(cells, extents, strict=True) if cell]


def _put_rows_on_top(table: _Table, over: list[list[_Line]]) -> None:
    """Put the rows over the first rule that are no header before the rows of the table: what stands a space apart is of
    one cell (a name over several columns is not cut at them), in the column it stands in, or the nearest."""
    rows, lines = [], []
    for row in over:
        cells = [""] * len(table.spans)
        for line in row:
            for start, end, text in _pieces_of(line, _SPACE):
                middle = (start + end) / 2
                column = min(range(len(cells)), key=lambda column: max(table.spans[column][0] - middle, middle - table.spans[column][1], 0.0))
                cells[column] = f"{cells[column]} {text}".strip()
        rows.append(cells)
        lines.append(_cells_as_lines(cells, min(line.top for line in row), max(line.bottom for line in row), table.spans,
                                     median(line.size for line in row)))
    table.rows, table.lines = [*rows, *table.rows], [*lines, *table.lines]
    table.text = render_table(table.rows)


def _body_of(lines: list[list[_Line]], bands: list[int], columns: list[tuple[float, float]], size: float,
             by_column: list[list[str]], goes_on: set[int]) -> list[_Row]:
    """The rows of the body: each word in its column, the title of a group of rows (one piece of text that stands over
    several columns) whole in the first, and a row that goes on with the cells of the row above joined to it: one of
    `goes_on` (`_lines_that_go_on`) or, in a table whose rows no space tells, one without a first cell and with few others
    or one whose cells had no room above (`_had_no_room_above`)."""
    grid: list[_Row] = []
    last = None
    ends = [end for _, end in _extents_of(columns, [_words_of(line) for row in lines for line in row])]
    for index, (row, cells) in enumerate(zip(lines, by_column, strict=True)):
        if _is_one_piece(row) and (sum(map(bool, cells)) > 1 or _stands_over_several(row[0], columns)):
            cells = [_pieces_of(row[0])[0][2]] + [""] * (len(columns) - 1)
        top, bottom = min(line.top for line in row), max(line.bottom for line in row)
        same_band = grid and last is not None and bands[last] == bands[index]
        apart = _middle_of(row) - _middle_of(lines[last]) if last is not None else 0.0
        if index in goes_on or not goes_on and same_band and apart < _WRAPPED_CELLS * size and (
                not cells[0] and sum(map(bool, cells)) <= max(1, len(columns) // 2) or _had_no_room_above(lines[last], row, columns, ends, size)):
            joined = [f"{upper}<br>{lower}" if upper and lower else upper or lower for upper, lower in zip(grid[-1][0], cells, strict=True)]
            grid[-1] = (joined, grid[-1][1], bottom)
        elif same_band and cells[0] and not any(cells[1:]) and apart < _BETWEEN_TWO_ROWS * size:
            grid[-1] = ([f"{grid[-1][0][0]} {cells[0]}".strip(), *grid[-1][0][1:]], grid[-1][1], bottom)
        else:
            grid.append((cells, top, bottom))
        last = index
    return grid


def _had_no_room_above(upper: list[_Line], lower: list[_Line], columns: list[tuple[float, float]], ends: list[float], size: float) -> bool:
    """Whether the cells of a line go on with those of the line above: each stands under text that its first word would
    not have fitted behind (`ends`: where the text of each column ends), and they begin with small letters: half of them,
    or all where one is in the first column, under a name of more than one word. Names and values of one line each fill
    their columns too, but do not begin so; where they do (the names of variables), each row fills every column, and a line
    with a first cell that does is a row of its own."""
    lows = [low for low, _ in columns]
    above, below = ([[word for line in row for word in _words_of(line) if bisect_right(lows, (word[0] + word[1]) / 2) - 1 == column]
                     for column in range(len(columns))] for row in (upper, lower))
    for first, second, end in zip(above, below, ends, strict=True):
        if second and (not first or max(word[1] for word in first) + _SPACE * size + second[0][1] - second[0][0] <= end):
            return False
    small = [cell[0][2][:1].islower() for cell in below if cell]
    if all(below):
        return False  # a row of a list of names and what they mean, or a title over all of its columns
    return ((all(small) and len(above[0]) > 1 if below[0] else sum(small) >= len(small) / 2)
            and any(second and len(first) >= _WORDS_OF_A_LINE for first, second in zip(above, below, strict=True)))


def _stands_over_several(line: _Line, columns: list[tuple[float, float]]) -> bool:
    """Whether a line stands over the middles of two columns or more: one whose words have no places of their own (a
    line of glyphs without a code) is else put, whole, in the column where its middle is, as the rest of the row above."""
    return sum(line.x0 < (low + high) / 2 < line.x1 for low, high in columns) > 1


def _columns_of(page: _Page, left: float, right: float, tops: list[float], rows: list[list[_Piece]], size: float,
                names: Sequence[_Piece] = ()) -> list[tuple[float, float]]:
    """The columns of the rows: the width is cut where next to no row has text, and at the vertical rules. The rows are
    given as their words with a space between them joined (`_SPACE`), not as their pieces: columns set close together are
    nearer than `_PIECE_GAP`. `names` are the pieces of the rows over the table (`_without_lone_cells`)."""
    cuts = [(start + end) / 2 for start, end in _wide_gaps_of(rows, size)]
    uprights = [x for x, top, bottom in page.uprights if left < x < right and min(bottom, tops[-1]) - max(top, tops[0]) > _UPRIGHT_REACH * size]
    # a rule drawn where the text leaves a gap is that cut
    drawn = ({cut for cut in cuts if any(abs(x - cut) <= size for x in uprights)}
             | {x for x in uprights if all(abs(x - cut) > size for cut in cuts)})
    # no word of the table stands further out than `_PAST_THE_RULES`; a column without text (beside a rule at the side) is none
    edges = _without_lone_cells([left - _PAST_THE_RULES, *sorted({*cuts, *drawn}), right + _PAST_THE_RULES], drawn, rows, names, size)
    filled = {bisect_right(edges, (start + end) / 2) for row in rows for start, end, _ in row}
    return [(low, high) for column, (low, high) in enumerate(pairwise(edges), 1) if column in filled]


def _wide_gaps_of(rows: list[list[_Piece]], size: float) -> list[tuple[float, float]]:
    """The stretches wide enough to part two columns where next to no row has text."""
    least = (_GAP_MIN if len(rows) >= _ROWS_FOR_NARROW_GAPS else _GAP_MIN_FEW_ROWS) * size
    return [(start, end) for start, end in _gaps_of(rows, int(_ROWS_CROSSING_MAX * len(rows))) if end - start >= least]


def _without_lone_cells(edges: list[float], drawn: set[float], rows: list[list[_Piece]], names: Sequence[_Piece],
                        size: float) -> list[float]:
    """The edges of the columns without those that set one cell apart from the text beside it: where a single row has text
    in a column, next to other text of that row, and no name stands over it, that text is of the cell beside it (the end
    of a long cell that reaches further than the others, a word after a wide space) and no column; nor is the text of a
    few rows of many, each a space from the text on the same side. It goes with the nearer side, unless a rule is drawn
    between them. A name that reaches past the column on both sides is that of a group of columns. A
    table of two rows shows no column by two cells."""
    if len(rows) < _ROWS_FOR_A_LONE_CELL:
        return edges
    edges = list(edges)
    held: list[list[tuple[int, _Piece]]] = [[] for _ in pairwise(edges)]  # the pieces of each column, with their rows
    for number, row in enumerate(rows):
        for piece in row:
            held[min(max(bisect_right(edges, (piece[0] + piece[1]) / 2), 1), len(held)) - 1].append((number, piece))
    named, grouped = set(), set()
    for start, end, _ in names:
        column = min(max(bisect_right(edges, (start + end) / 2), 1), len(held)) - 1
        if start >= edges[column] or end <= edges[column + 1]:
            named.add(column)
        else:
            grouped.add(column)
    few = max(1, int(_ROWS_CROSSING_MAX * len(rows)))
    kept = [index not in named for index in range(len(held))]  # whether no name stands over the column
    far = [index not in grouped for index in range(len(held))]  # whether its text may be further off than a space
    column = 0
    while column < len(held):
        pieces = held[column]
        side = _side_it_is_of(pieces, rows, few, size, far[column]) if pieces and kept[column] else None
        if side is None or not 0 < column + side < len(edges) - 1 or edges[column + side] in drawn:
            column += 1
            continue
        side += column  # the edge between the cell and the nearer text
        held[side - 1] += held[side]
        kept[side - 1] = kept[side - 1] and kept[side]
        far[side - 1] = far[side - 1] and far[side]
        del held[side], kept[side], far[side], edges[side]
        column = side - 1  # the two as one may be a cell alone again, beside a column without text
    return edges


def _side_it_is_of(pieces: list[tuple[int, _Piece]], rows: list[list[_Piece]], few: int, size: float, far: bool) -> int | None:
    """With which side the text of a column goes that few rows have text in: 0 for the left, 1 for the right, None where
    it is a column. It stands a space from the text of that side; that of one row alone may stand further off (`far`)."""
    numbers = {number for number, _ in pieces}
    if len(numbers) > few:
        return None
    sides = set()
    for number in numbers:
        start, end = min(piece[0] for of, piece in pieces if of == number), max(piece[1] for of, piece in pieces if of == number)
        before = min((start - other[1] for other in rows[number] if other[1] <= start), default=inf)
        after = min((other[0] - end for other in rows[number] if other[0] >= end), default=inf)
        if min(before, after) == inf or (len(numbers) > 1 or not far) and min(before, after) > _PIECE_GAP * size:
            return None
        sides.add(0 if before <= after else 1)
    return sides.pop() if len(sides) == 1 else None


def _gaps_of(rows: list[list[_Piece]], allowed: int) -> list[tuple[float, float]]:
    """The stretches of the width where no row has text, but for `allowed` of them at most: the same ones over the whole
    stretch."""
    starts, ends = sorted((start, row) for row, spans in enumerate(rows) for start, _, _ in spans), sorted(
        (end, row) for row, spans in enumerate(rows) for _, end, _ in spans)
    marks = sorted({mark for mark, _ in starts} | {mark for mark, _ in ends})
    crossing: Counter[int] = Counter()  # the rows with text right of the mark, and how many of their pieces stand there
    opened = closed = 0
    gaps: list[tuple[float, float, set[int]]] = []
    for start, end in pairwise(marks):
        while opened < len(starts) and starts[opened][0] <= start:
            crossing[starts[opened][1]] += 1
            opened += 1
        while closed < len(ends) and ends[closed][0] <= start:  # after those that begin here: a piece without width ends here too
            crossing[ends[closed][1]] -= 1
            if not crossing[ends[closed][1]]:
                del crossing[ends[closed][1]]
            closed += 1
        if len(crossing) > allowed:
            continue
        if gaps and gaps[-1][1] == start and len(gaps[-1][2] | crossing.keys()) <= allowed:
            gaps[-1] = (gaps[-1][0], end, gaps[-1][2] | crossing.keys())
        else:
            gaps.append((start, end, set(crossing)))
    return [(start, end) for start, end, _ in gaps]


def _extents_of(columns: list[tuple[float, float]], rows: list[list[_Piece]]) -> list[tuple[float, float]]:
    """From where to where the text of each column stands."""
    lows = [low for low, _ in columns]
    extents: list[tuple[float, float] | None] = [None] * len(columns)
    for row in rows:
        for start, end, _ in row:
            column = bisect_right(lows, (start + end) / 2) - 1
            if column >= 0 and (start + end) / 2 < columns[column][1]:
                old = extents[column]
                extents[column] = (start, end) if old is None else (min(old[0], start), max(old[1], end))
    return [extent or column for extent, column in zip(extents, columns, strict=True)]


def _cells_by_word(row: list[_Line], columns: list[tuple[float, float]]) -> list[str]:
    """The words of a row, each in the column it stands in, or the nearest."""
    lows = [low for low, _ in columns]
    cells = [""] * len(columns)
    for line in row:
        for start, end, text in _words_of(line):
            column = bisect_right(lows, (start + end) / 2) - 1
            if column < 0 or (start + end) / 2 > columns[column][1]:  # between two columns, where a column without text was left out
                column = min(range(len(columns)), key=lambda column: abs(sum(columns[column]) - start - end))
            cells[column] = f"{cells[column]} {text}".strip()
    return cells
