"""The names of the rows that stand beside a table with drawn cells: a writer that draws cells around the values alone leaves them
outside, and the table came out as bare numbers, with the names as lines of text before it.
"""

from collections.abc import Collection, Sequence
from itertools import pairwise
import re
import statistics

from opendockit._compat import sum
from opendockit.extractors._pdf_header_bands import _OVER_A_TABLE
from opendockit.extractors._pdf_model import _BULLET_START, _Line, _Page, _Table
from opendockit.extractors._pdf_names_above import _is_stated, _take
from opendockit.extractors._pdf_rows_above import _NOT_MEANINGFUL
from opendockit.markdown import render_table


# The rows of values a table has at least, and the share of them that has a name beside it.
_ROWS_MIN = 3
_WITH_A_NAME = 0.9
# How far (pt) the middle of a name is from where it stands in the other rows at most.
_OUT_OF_STEP = 1.5
# How far (pt) a text reaches over the side of the table at most and still stands beside it.
_OVER_THE_SIDE = 2.0
# The columns beside a table on one side at most, and how far apart (line heights) two of them are.
_COLUMNS_MAX = 3
_COLUMNS_OF_VALUES_MAX = 20
_GUTTER = 0.5
# Lines wider than this (line heights) of which this share ends at one place (pt) are the lines of a paragraph.
_WIDE, _FLUSH, _SAME_END = 12.0, 0.5, 1.0
# Two texts and this share of them that begin with a small letter, end like a sentence or a part of one or have the mark of an item
# are lines of running text or of a list.
_RUNNING = 0.2
_RUNS_ON = re.compile(r"[^\W\d_A-Z]*[a-z].*|.*[.,;:]|\(?\d{1,2}[.)]\s.*|.*(?:@\w|www\.).*", re.DOTALL)
# A date as the first cell of a row.
_DATE = re.compile(r"\d{1,4}([./-])\d{1,2}\1\d{1,4}|\d{1,2}/\d{1,2}")
# The part of the page (of its height) at its top and at its foot that holds what is said on every page.
_MARGIN = 0.12

_Column = list[list[_Line]]


def _join_labels_beside_cells(page: _Page, stated: Collection[str] = ()) -> set[int]:
    """Put the names that stand beside the rows of a table with drawn cells into it as its first column, where it has none, with
    the columns that stand between the two or at its other side. Returns the ids of the tables that got them. `stated`: the titles
    of the outline on the page.
    Pinned by: test_pdf_labels_beside_cells.py
    """
    named: set[int] = set()
    for table in page.tables:
        if not _may_lack_labels(table, 1 if _may_go_on(page, table) else _ROWS_MIN):
            continue
        beside = [line for line in page.lines if table.bands[0][0] < (line.top + line.bottom) / 2 < table.bands[-1][1]
                  and not (line.x0 >= table.x0 - _OVER_THE_SIDE and line.x1 <= table.x1 + _OVER_THE_SIDE)]
        left = [line for line in beside if line.x1 <= table.x0 + _OVER_THE_SIDE]
        right = [line for line in beside if line.x0 >= table.x1 - _OVER_THE_SIDE]
        if not left or len(left) + len(right) < len(beside) or _is_beside_another(page, table):
            continue
        first = _columns_of(table, left, _COLUMNS_MAX)
        last = _columns_of(table, right, _COLUMNS_OF_VALUES_MAX) if right else []
        if (not first or last is None or not _are_names(table, first[0]) or not all(_goes_on_in_values(table, column) for column in last)
                or _is_running_text(first, stated) or _goes_on_past_the_table(page, table, first)):
            continue
        _put_beside(table, first, last)
        _take(page, beside)
        named.add(id(table))
    return named


def _may_go_on(page: _Page, table: _Table) -> bool:
    """Whether a table is the first or the last thing on its page: the rest of one on the page before, or the begin of one that goes
    on, may have a row or two, and its columns are to be those of the other part."""
    return (all(line.bottom < page.height * _MARGIN for line in page.lines if line.bottom < table.top)
            or all(line.top > page.height * (1 - _MARGIN) for line in page.lines if line.top > table.bottom))


def _may_lack_labels(table: _Table, least: int) -> bool:
    """Whether a table has drawn cells and rows of values, `least` of them at least, that begin in its first column, and no more than
    one that begins with a text. One whose rows are counted or dated in the first column has its names, and a calendar needs none."""
    if (not table.cells or len(table.bands) != len(table.rows) or len(table.spans) < 2 or table.unmerged_header or table.open_below
            or table.stated or table.continued or any(len(row) != len(table.spans) for row in table.rows)):
        return False
    named = [row for row in table.rows if not _is_a_value(row[0]) and any(cell and _is_a_value(cell) for cell in row[1:])]
    # a grid with fewer is a part of a table that the search for aligned rows reads whole
    rows = [row for row in table.rows if _is_of_values(row)]
    return len(named) <= 1 and len(rows) >= least and not _are_counted(rows)


def _are_counted(rows: Sequence[Sequence[str]]) -> bool:
    """Whether the first cells of the rows are their numbers, years or dates, or the days of a month run on from row to row."""
    first = [row[0].strip() for row in rows]
    if len(rows) > 1 and all(_DATE.fullmatch(cell) for cell in first):
        return True
    counted = [int(cell) for cell in first if cell.isdecimal()]
    runs_on = [row[0].isdecimal() and before[-1].isdecimal() and int(row[0]) == int(before[-1]) + 1 for before, row in pairwise(rows)]
    return len(rows) >= _ROWS_MIN and (len(counted) == len(rows) and {after - before for before, after in pairwise(counted)} in ({1}, {-1})
                                       or sum(runs_on) >= len(runs_on) - 1)


def _is_a_value(text: str) -> bool:
    return (any(map(str.isdigit, text)) and not any(map(str.isalpha, text)) or not any(map(str.isalnum, text))
            or bool(_NOT_MEANINGFUL.fullmatch(text.strip())))


def _is_of_values(cells: Sequence[str]) -> bool:
    """Whether the cells of a row are values and nothing else, two of them at least."""
    return sum(map(bool, cells)) > 1 and all(_is_a_value(cell) for cell in cells if cell)


def _is_beside_another(page: _Page, table: _Table) -> bool:
    """Whether another table stands level with the rows of this one: what is between the two may be of either."""
    return any(other is not table and other.top < table.bottom and other.bottom > table.top for other in page.tables)


def _columns_of(table: _Table, lines: Sequence[_Line], most: int) -> list[_Column] | None:
    """The columns the lines at one side of a table make, from the left, each with the lines of every row; None when they do not
    stand in step with the rows."""
    height = statistics.median(line.height for line in lines)
    groups: list[list[_Line]] = []
    end = float("-inf")
    for line in sorted(lines, key=lambda line: line.x0):
        if line.x0 - end > height * _GUTTER:
            groups.append([])
        groups[-1].append(line)
        end = max(end, line.x1)
    if len(groups) > most or any(line.code or line.gone for line in lines):
        return None
    columns = [[[line for line in group if top <= (line.top + line.bottom) / 2 < bottom] for top, bottom in table.bands] for group in groups]
    return columns if all(sum(map(len, column)) == len(group) and _is_in_step(table, column)
                          for column, group in zip(columns, groups, strict=True)) else None


def _is_in_step(table: _Table, column: _Column) -> bool:
    """Whether the lines of a column stand at one height within the rows, but for names on several lines."""
    off = [(row[0].top + row[0].bottom - top - bottom) / 2 for row, (top, bottom) in zip(column, table.bands, strict=True) if len(row) == 1]
    if not off or len(off) * 2 < sum(map(bool, column)):
        return False
    middle = statistics.median(off)
    return sum(abs(value - middle) <= _OUT_OF_STEP for value in off) >= len(off) * _WITH_A_NAME


def _goes_on_in_values(table: _Table, column: _Column) -> bool:
    """Whether a column at the other side holds values where the table does, on one line each: a text there is of something else."""
    return all(len(row) <= 1 and all(_is_a_value(line.text) for line in row)
               for row, cells in zip(column, table.rows, strict=True) if all(_is_a_value(cell) for cell in cells if cell))


def _are_names(table: _Table, column: _Column) -> bool:
    """Whether the lines of a column are the names of the rows: nearly every row of values has one, and they are no paragraph. Beside a
    row or two a number says too little ('1-10' beside a scale), and each has a letter."""
    values = [bool(names) for names, row in zip(column, table.rows, strict=True) if _is_of_values(row)]
    lines = [line for row in column for line in row]
    if len(values) < _ROWS_MIN and any(map(_is_a_value, (line.text for line in lines))):
        return False
    end = statistics.median_high(line.x1 for line in lines)
    wide = [line for line in lines if line.x1 - line.x0 > line.height * _WIDE]
    return (sum(values) >= len(values) * _WITH_A_NAME
            and sum(abs(line.x1 - end) <= _SAME_END for line in wide) < len(lines) * _FLUSH)


def _is_running_text(columns: Sequence[_Column], stated: Collection[str]) -> bool:
    """Whether the texts beside a table are the lines of a paragraph, a list, a caption, an address or the numbers of the lines, or one
    of them is a heading: they stand in step with the rows as often as they are set in the size of the table."""
    names = [" ".join(line.text.strip() for line in sorted(row, key=lambda line: line.top)) for column in columns for row in column if row]
    running = sum(bool(_RUNS_ON.fullmatch(name) or _BULLET_START.match(name)) for name in names)
    numbers = [int(name) for name in names if name.isdecimal() and len(name) < 4]
    return (running > 1 and running >= len(names) * _RUNNING or any(_OVER_A_TABLE.match(name) or _is_stated(name, stated) for name in names)
            or len(numbers) == len(names) and len(names) >= _ROWS_MIN and {after - before for before, after in pairwise(numbers)} == {1})


def _goes_on_past_the_table(page: _Page, table: _Table, columns: Sequence[_Column]) -> bool:
    """Whether the texts beside a table go on over or under it from the same side and in the same step: they are a text of their own.
    What stands level with a text over the columns of the table is the name of the names."""
    for column in columns:
        lines = [line for row in column for line in row]
        side = min(line.x0 for line in lines)
        first, last = min(lines, key=lambda line: line.top), max(lines, key=lambda line: line.top)
        for line in page.lines:
            for end, (top, bottom), off in ((first, table.bands[0], first.top - line.top), (last, table.bands[-1], line.top - last.top)):
                if (abs(line.x0 - side) <= _SAME_END and end.height * _GUTTER < off and abs(off - bottom + top) <= _OUT_OF_STEP
                        and not any(other.x1 > table.x0 and other.x0 < table.x1 and abs(other.top - line.top) < line.height
                                    for other in page.lines if other is not line)):
                    return True
    return False


def _put_beside(table: _Table, first: list[_Column], last: list[_Column]) -> None:
    def texts(column: _Column) -> list[str]:
        return ["\n".join(line.text.strip() for line in sorted(row, key=lambda line: line.top)) for row in column]

    def side(column: _Column) -> tuple[float, float]:
        return min(line.x0 for row in column for line in row), max(line.x1 for row in column for line in row)

    before, after = [texts(column) for column in first], [texts(column) for column in last]
    table.rows = [[*(column[index] for column in before), *row, *(column[index] for column in after)] for index, row in enumerate(table.rows)]
    table.spans = (*map(side, first), *table.spans, *map(side, last))
    table.merges = tuple((row, column + len(first), rows, columns) for row, column, rows, columns in table.merges)
    # at the end: the places in `cells` are kept elsewhere
    table.cells = (*table.cells, *((left, top, right, bottom) for left, right in map(side, (*first, *last)) for top, bottom in table.bands))
    table.x0, table.x1 = min(table.x0, table.spans[0][0]), max(table.x1, table.spans[-1][1])
    table.text = render_table(table.rows)
