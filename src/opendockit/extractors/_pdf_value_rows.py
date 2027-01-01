"""Rows of a ruled table that nothing drawn parts, read from its values: figures that stand side by side in two columns or
more, line for line, are the rows of a price list, a rate table or a statistic ruled only between its columns.
"""

from bisect import bisect_left, bisect_right
from itertools import pairwise
import math
import re
import statistics

from pdfplumber.table import Table

from opendockit._compat import sum
from opendockit.extractors._pdf_artifacts import _is_sideways
from opendockit.extractors._pdf_broken_rules import _has_rows_of_its_own, _is_value, _rows_of_cells
from opendockit.extractors._pdf_cell_text import _char_lines, _soft_wrapped
from opendockit.extractors._pdf_chars import _text_from_chars
from opendockit.extractors._pdf_model import _BoxIndex, _text_by_middle


# Lines of values side by side, at least, to be rows. Two are as well an amount over its share, or an estimate over its error.
_ROWS_MIN = 3
# Columns of values, at least, or one at the right of the names of its rows (`_are_named`).
_VALUE_COLUMNS_MIN = 2
# Share of the lines of a cell that hold a value at least, for it to be one of these columns.
_VALUES_SHARE = 0.8
# Lines stand side by side when their middles lie within this share of the height of a line.
_IN_STEP = 0.35
# Two lines are one when they share more than this share of the height of the lower one: a raised mark beside its word.
_SAME_LINE = 0.4
# Cells a row may be parted into for each line of text in it: a grid of hundreds of empty columns beside two of values is none.
_CELLS_FOR_A_LINE = 10
# Share of the names, at most, that may be the end of the one above as well as a title: with more the row is left whole.
_DOUBTFUL = 0.1
# How far (pt) a picture or a merged cell may reach past the cells it belongs to.
_BESIDE = 2.0
# A line whose middle is this near (pt) to the end of a row stands across it.
_LINE_AT_AN_EDGE = 1.5
# Lines of a text in the first cell at most: where every one of more is as long as the column, they are names of one length.
_LINES_OF_A_TEXT = 6
# Words a name goes on after: articles, prepositions and conjunctions.
_GOES_ON = frozenset("an and at by for from in of on or the to with & und der die das des den von für la le les du et del di da".split())
# What ends a line of a text that goes on in the next one: a comma, and the comma and full stop of Chinese and Japanese.
_GOES_ON_BEHIND = frozenset(",\u3001\u3002\uff0c")
_ITEM = re.compile(r"[-\u2013\u2022\u00b7\u30fb*]\s*[^\W\d]")
# The full stop of Chinese and Japanese, or one behind a Korean word, with more of the text behind it.
_SENTENCE_ENDS = re.compile(r"\u3002[^\s\u3002)\uff09]|[\uac00-\ud7a3]\.\s*[\uac00-\ud7a3]")
_STOP = re.compile(r"[a-z]{2}\.[A-Z][a-z]")  # the letters of a line, without its spaces
# What is written for a value that is not there.
_NO_VALUE = re.compile(r"n/?a|n\.a\.|nil|none|all", re.IGNORECASE)


def _with_rows_of_values(page: object, table: object, stacked: bool = False) -> object:
    """The table with the rows of its cells that nothing drawn parts, or `table` itself when there are none. `stacked`: its
    columns were read from the figures too (`_with_stacked_columns`), and a text beside them has to show that it is none.

    A rate table or a statistic is often ruled between its columns only, or under every fifth row: its rows became one row
    whose cells held a list of figures each, joined with spaces where the column is narrow, and nothing said any more which
    figure goes with which name. As many lines in every cell is no sign of rows (lists and forms have it everywhere): figures
    side by side at one height, three times or more, with nothing in the row out of step with them, are.

    The names of these rows may stand in one cell with those of the rows above and below, where the rules begin at the figures
    (the balance sheets of Japanese associations). It is parted at the same heights when the part of it beside the figures holds
    their names, line for line. A cell beside a column of names is the title of a group, however many lines it has.

    Pinned by: test_pdf_value_rows.py."""
    if not getattr(table, "rows", None) or len(table.columns) < _VALUE_COLUMNS_MIN:
        return table
    parted: dict[tuple, list[float]] = {}
    nearby = _BoxIndex(table.cells)
    lines_over: dict[tuple, float] = {}  # of the cells over several rows, read once each
    rows = _rows_of_cells(table)
    ends = [row[0] for row, _ in rows] + [row[1] for row, _ in rows[-1:]]
    # where cells of several rows run past each other: no cell is as high as what lies between their ends
    broken = [(row[0] + row[1]) / 2 for row, cells in rows if not cells and row[1] - row[0] > _BESIDE * 2]
    texts: set[tuple] = set()
    names: dict[tuple, set[float]] = {}  # the edges of the rows in a cell that holds the names of several rows of the table
    for (upper, lower), cells in rows:
        if len(cells) < _VALUE_COLUMNS_MIN or not (edges := _edges_between_values(page, cells, upper, lower, stacked)):
            continue
        named = []
        for cell in _cells_over(nearby, cells, upper, lower):
            if cell not in lines_over:
                lines_over[cell] = _lines_of_names(page, cell)
            at_the_left = cell[2] <= cells[0][0] + _BESIDE
            if at_the_left and lines_over[cell] == math.inf and bisect_left(broken, cell[1]) == bisect_left(broken, cell[3]):
                named.append(cell)
            # names at the left, for half of the rows or more, or text from the top to the bottom: the values would be parted from them
            elif lines_over[cell] == math.inf or at_the_left and lines_over[cell] * 2 > max(len(edges) - 1, _ROWS_MIN):
                edges = []
                break
        if edges and named:
            edges = _edges_with_names(page, sorted(named), cells, (upper, lower), ends)
            texts.update(cell for cell in named if not edges and _is_a_text_beside(page, cell, cells[0], upper, lower))
        if edges:
            parted.update(dict.fromkeys(cells, edges))
            for cell in named:
                names.setdefault(cell, {cell[1], cell[3], *_between(ends, cell)}).update(edges[1:-1])
    for cell in texts & names.keys():  # beside some of the rows its lines are those of a text: so they are beside the others
        for other in [other for other in parted if cell[1] - 1 <= other[1] and other[3] <= cell[3] + 1]:
            del parted[other]
        del names[cell]
    if not parted:
        return table
    parted.update((cell, sorted(edges)) for cell, edges in names.items())
    return Table(table.page, [(cell[0], upper, cell[2], lower) for cell in table.cells
                              for upper, lower in pairwise(parted.get(cell, (cell[1], cell[3])))])


def _edges_with_names(page: object, named: list[tuple], cells: list[tuple], row: tuple[float, float], ends: list[float]) -> list[float]:
    """The edges of the rows of values in the `cells` of one row of the table and in the parts beside them of the cells `named`,
    which hold the names of several rows of the table; [] when they are not names of these values, line for line, or when a line
    of theirs stands across one of the `ends` of the rows of the table."""
    if not _are_values(_lines_in(page, cells[0])):
        return []
    middles, ordered = _text_by_middle(page)
    pieces = [(cell[0], row[0], cell[2], row[1]) for cell in named]
    for cell, piece in zip(named, pieces, strict=True):
        if _is_a_text(_lines_in(page, piece)):
            return []
        for edge in _between(ends, cell):
            near = ordered[bisect_left(middles, edge - _LINE_AT_AN_EDGE):bisect_right(middles, edge + _LINE_AT_AN_EDGE)]
            if any(cell[0] <= _centre(char) <= cell[2] and char["text"].strip() for char in near):
                return []
    return _edges_between_values(page, [*pieces, *cells], *row)


def _lines_in(page: object, cell: tuple) -> list[list[dict]]:
    middles, ordered = _text_by_middle(page)
    return _lines([char for char in ordered[bisect_left(middles, cell[1]):bisect_right(middles, cell[3])]
                   if cell[0] <= _centre(char) <= cell[2] and char["text"].strip()])


def _is_a_text_beside(page: object, cell: tuple, values: tuple, upper: float, lower: float) -> bool:
    """Whether the lines of a cell from `upper` to `lower`, beside a cell of `values`, are those of a text: one goes on in the
    next (`_long_lines`), or they have the marks of one. A Japanese name as long as its cell is none ('（うち基本財産への充当額）')."""
    piece = (cell[0], upper, cell[2], lower)
    lines, rows = _lines_in(page, piece), _lines_in(page, values)
    if not lines or not rows:
        return False
    height = statistics.median(line[0]["bottom"] - line[0]["top"] for line in rows)
    return _is_a_text(lines) or _reads_on(_long_lines(piece, lines), [_middle(line) for line in rows], height * _IN_STEP)


def _is_no_column(lines: list[list[dict]]) -> bool:
    """Whether lines beside rows of figures are none of their columns: a text, or a list with its marks; or some begin with a
    small letter and some with a capital, for they are one text ('Shake the bottle' over 'before use.')."""
    starts = [line[0]["text"][:1] for line in lines]
    return (_is_a_text(lines) or any(map(str.islower, starts[1:])) and any(map(str.isupper, starts))
            or sum(bool(_ITEM.match("".join(char["text"] for char in line))) for line in lines) > 1)


def _is_a_text(lines: list[list[dict]]) -> bool:
    """Whether two lines or more end in a comma or hold the end of a sentence ('Misc. Income' is one line of its kind); one is
    enough where no abbreviation ends in a full stop."""
    texts = ["".join(char["text"] for char in line).strip() for line in lines]
    return (sum(text[-1:] in _GOES_ON_BEHIND for text in texts[:-1]) > 1 or any(map(_SENTENCE_ENDS.search, texts))
            or sum(bool(_STOP.search(text)) for text in texts) > 1)


def _between(ends: list[float], cell: tuple) -> list[float]:
    """Those of the ends of the rows of the table that lie within a cell."""
    return ends[bisect_right(ends, cell[1] + _BESIDE):bisect_left(ends, cell[3] - _BESIDE)]


def _cells_over(nearby: _BoxIndex, cells: list[tuple], upper: float, lower: float) -> list[tuple]:
    """The cells over several rows that reach over the row of `cells`."""
    left, right = min(cell[0] for cell in cells), max(cell[2] for cell in cells)
    return [cell for cell in nearby.near((left - _BESIDE, upper, right + _BESIDE, lower))
            if cell[1] < upper + 1 and cell[3] > lower - 1 and cell[3] - cell[1] > lower - upper + 2]


def _lines_of_names(page: object, cell: tuple) -> float:
    """The number of lines in a cell over several rows of the table: infinite when they fill it from its top to its bottom, as
    the names of all these rows do, and 0 when they are turned on their side."""
    if _has_rows_of_its_own(page, cell):
        return math.inf
    middles, ordered = _text_by_middle(page)
    inside = [char for char in ordered[bisect_left(middles, cell[1]):bisect_right(middles, cell[3])]
              if cell[0] <= _centre(char) <= cell[2] and char["text"].strip()]
    return 0 if any(map(_is_sideways, inside)) else len(_lines(inside))


def _edges_between_values(page: object, cells: list[tuple], upper: float, lower: float, stacked: bool = False) -> list[float]:
    """The edges of the rows of values in the `cells` of one row of the table from `upper` to `lower`, or []."""
    middles, ordered = _text_by_middle(page)
    first, last = bisect_left(middles, upper), bisect_right(middles, lower)
    # most rows of most tables hold one line or two
    if last - first < _ROWS_MIN or middles[last - 1] - middles[first] < (_ROWS_MIN - 1) * 2 * _IN_STEP * min(
            char["bottom"] - char["top"] for char in ordered[first:last]):
        return []
    chars = sorted((char for char in ordered[first:last] if char["text"].strip() and math.isfinite(_centre(char))), key=_centre)
    centres = [_centre(char) for char in chars]
    columns: list[tuple[tuple, list[list[dict]]]] = []
    for cell in cells:
        inside = chars[bisect_left(centres, cell[0]):bisect_right(centres, cell[2])]
        if any(map(_is_sideways, inside)):
            return []
        if inside:
            columns.append((cell, _lines(inside)))
    values = [lines for _, lines in columns if len(lines) >= _ROWS_MIN and _are_values(lines)]
    if len(values) < _VALUE_COLUMNS_MIN and not (values and _are_named(columns, values[0])):
        return []
    if sum(len(lines) >= _ROWS_MIN for _, lines in columns) * 2 <= len(columns):
        return []  # most cells hold one line: one entry, with several lines in some of its cells
    rows = max(values, key=len)
    heights = [_middle(line) for line in rows]
    height = statistics.median(line[0]["bottom"] - line[0]["top"] for line in rows)
    slack = height * _IN_STEP
    if any(below - above < slack * 2 for above, below in pairwise(heights)):
        return []
    # the names of the rows stand in the first cell: a line of them may have no value (the title of the rows under it), or go
    # on in the next line
    named = columns[0][1] is not rows and not _are_values(columns[0][1])
    said = {row for line in columns[0][1] if (row := _row_at(heights, _middle(line), slack)) >= 0}
    if len(said) * 2 <= len(heights) or named and len(heights) - 1 not in said:
        return []  # one name beside its count, its share and its error: the names end before the values
    if any(_runs_on(cell, lines, heights, slack) for cell, lines in columns if not _are_values(lines)) or _holds_a_picture(page, cells, upper, lower):
        return []
    if any(not _in_step(lines, heights, slack) for _, lines in columns[1 if named else 0:]):
        return []
    if stacked and (_is_a_text(columns[0][1]) or any(_is_no_column(lines) for _, lines in columns[1:] if not _are_values(lines))):
        return []
    tops = [(line[0]["top"], line[0]["bottom"]) for line in rows]
    if named:
        entries = _entries(*columns[0], heights, slack)
        if entries is None or any(row < 0 and _is_beside(tops, top, bottom) for top, bottom, row in entries):
            return []  # out of step with the values: the two sides of a balance sheet
        tops = _with_entries(tops, entries)
    if len(tops) * len(cells) > sum(len(lines) for _, lines in columns) * _CELLS_FOR_A_LINE:
        return []
    edges = [upper, *((above[1] + below[0]) / 2 for above, below in pairwise(tops)), lower]
    return edges if all(above < below for above, below in pairwise(edges)) else []


def _lines(chars: list[dict]) -> list[list[dict]]:
    """The lines of a cell, a raised or lowered mark in the line it stands beside."""
    lines: list[list[dict]] = []
    top = bottom = 0.0
    for line in _char_lines(chars):
        own_top, own_bottom = _extent(line)
        if lines and min(bottom, own_bottom) - max(top, own_top) > min(bottom - top, own_bottom - own_top) * _SAME_LINE:
            lines[-1].extend(line)
            top, bottom = min(top, own_top), max(bottom, own_bottom)
        else:
            lines.append(line)
            top, bottom = own_top, own_bottom
    for line in lines:
        line.sort(key=lambda char: char["x0"])
    return lines


def _extent(line: list[dict]) -> tuple[float, float]:
    return min(char["top"] for char in line), max(char["bottom"] for char in line)


def _runs_on(cell: tuple, lines: list[list[dict]], heights: list[float], slack: float) -> bool:
    """Whether a line of a cell goes on in the next one, with values beside both: it leaves no room for the next word
    (`_soft_wrapped`), which begins with a small letter. In a script without capitals every line has to be as long."""
    long = _long_lines(cell, lines)
    if _reads_on(long, heights, slack):
        return True
    return len(long) == len(lines) - 1 > 0 and len(lines) <= _LINES_OF_A_TEXT and all(map(_has_no_capitals, lines))


def _long_lines(cell: tuple, lines: list[list[dict]]) -> list[tuple[list[dict], list[dict]]]:
    """The lines that leave no room for the first word of the next one, each with that one."""
    right = _right_end(cell, lines)
    return [(line, following) for line, following in pairwise(lines) if _soft_wrapped(line, following, right, _text_from_chars(following))]


def _reads_on(long: list[tuple[list[dict], list[dict]]], heights: list[float], slack: float) -> bool:
    """Whether one of the long lines goes on in the next one by its words, with values beside both."""
    return any((following[0]["text"][:1].islower() or _ends_open(line)) and _row_at(heights, _middle(line), slack) >= 0
               and _row_at(heights, _middle(following), slack) >= 0 for line, following in long)


def _has_no_capitals(line: list[dict]) -> bool:
    """Whether a line is written in a script without capitals (Korean, Japanese, Chinese, Hebrew), numbers and Latin names aside."""
    return any(char["text"].isalpha() and char["text"].lower() == char["text"].upper() for char in line)


def _ends_open(line: list[dict]) -> bool:
    """Whether a line ends in a word no name ends in: 'Loans to the Bank of'."""
    words = _text_from_chars(line).lower().split()
    return len(words) > 1 and words[-1] in _GOES_ON


def _right_end(cell: tuple, lines: list[list[dict]]) -> float:
    return cell[2] - max(0.0, min(line[0]["x0"] for line in lines) - cell[0])


def _holds_a_picture(page: object, cells: list[tuple], upper: float, lower: float) -> bool:
    """Whether a picture stands in one of the cells: nothing says to which of the rows it belongs."""
    return any(upper <= (picture["top"] + picture["bottom"]) / 2 <= lower
               and any(cell[0] - _BESIDE <= picture["x0"] and picture["x1"] <= cell[2] + _BESIDE for cell in cells)
               for picture in page.images)


def _entries(cell: tuple, lines: list[list[dict]], heights: list[float], slack: float) -> list[tuple[float, float, int]] | None:
    """The names in the first cell, each as (top, bottom, the number of its row of values or -1 when it has
    none); None when too many of them are in doubt. A line that wrapped goes on in the next one (`_soft_wrapped`). Before one that
    begins with a capital that is in doubt, unless it ends in an article or the like, or the next in a colon: the longest name of a column leaves no
    room either, and the title of the next rows would be taken for its end."""
    right = _right_end(cell, lines)
    found: list[tuple[float, float, int]] = []
    wrapped, doubtful = False, 0
    for number, line in enumerate(lines):
        middle, (top, bottom) = _middle(line), _extent(line)
        row = _row_at(heights, middle, slack)
        if wrapped and (row < 0 or found[-1][2] < 0):
            found[-1] = (found[-1][0], bottom, max(row, found[-1][2]))
        else:
            found.append((top, bottom, row))
        following = lines[number + 1] if number + 1 < len(lines) else None
        wrapped = (following is not None and line[-1]["text"] != ":"
                   and _soft_wrapped(line, following, right, _text_from_chars(following)))
        if wrapped and following[0]["text"][:1].isupper() and not _ends_open(line):
            doubtful += following[-1]["text"] != ":" and (row < 0) != (_row_at(heights, _middle(following), slack) < 0)
            wrapped = False
    if doubtful > len(lines) * _DOUBTFUL:
        return None
    # the values of a name of several lines may stand at its middle
    return [(top, bottom, row if row >= 0 else _row_at(heights, (top + bottom) / 2, slack)) for top, bottom, row in found]


def _is_beside(rows: list[tuple[float, float]], top: float, bottom: float) -> bool:
    """Whether a text from `top` to `bottom` stands beside one of the rows of values, more than touching it."""
    index = bisect_left(rows, (top, bottom))
    return any(min(rows[near][1], bottom) - max(rows[near][0], top) > (rows[near][1] - rows[near][0]) * _SAME_LINE
               for near in (index - 1, index) if 0 <= near < len(rows))


def _with_entries(rows: list[tuple[float, float]], entries: list[tuple[float, float, int]]) -> list[tuple[float, float]]:
    """The top and the bottom of every row: those of values, as high as their names, and the names without a value."""
    reach = list(rows)
    for top, bottom, row in entries:
        if row >= 0:
            reach[row] = min(reach[row][0], top), max(reach[row][1], bottom)
    return sorted([*reach, *((top, bottom) for top, bottom, row in entries if row < 0)])


def _are_named(columns: list[tuple[tuple, list[list[dict]]]], values: list[list[dict]]) -> bool:
    """Whether the cells with text are two, names and one column of `values` at their right: each line of the first has a
    word, and there are as many as values at least. Numbers at the left of words are those of the lines of a text."""
    return (len(columns) == 2 and columns[1][1] is values and len(columns[0][1]) >= len(values)
            and all(any(char["text"].isalpha() for char in line) for line in columns[0][1]))


def _are_values(lines: list[list[dict]]) -> bool:
    texts = ["".join(char["text"] for char in line) for line in lines]
    return sum(_is_value(text) or bool(_NO_VALUE.fullmatch(text)) for text in texts) >= len(texts) * _VALUES_SHARE


def _centre(char: dict) -> float:
    return (char["x0"] + char["x1"]) / 2


def _middle(line: list[dict]) -> float:
    return statistics.median((char["top"] + char["bottom"]) / 2 for char in line)


def _in_step(lines: list[list[dict]], heights: list[float], slack: float) -> bool:
    """Whether every one of the lines stands at one of the ascending `heights`."""
    return all(_row_at(heights, _middle(line), slack) >= 0 for line in lines)


def _row_at(heights: list[float], middle: float, slack: float) -> int:
    """The number of the height nearest to `middle`, -1 when none lies within `slack` of it."""
    index = bisect_left(heights, middle)
    near = [at for at in (index - 1, index) if 0 <= at < len(heights) and abs(heights[at] - middle) <= slack]
    return min(near, key=lambda at: abs(heights[at] - middle), default=-1)
