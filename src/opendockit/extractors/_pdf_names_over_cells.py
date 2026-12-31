"""The names of the columns that stand over a table with drawn cells which begins with a row of values: a statement that shades every other
row leaves its names without a fill, often its first row too, and they came out as text over the table.
"""

from collections.abc import Collection
from dataclasses import replace
import statistics

from opendockit.extractors._pdf_model import _Line, _Page, _Table
from opendockit.extractors._pdf_names_above import _is_of_values, _is_under_names, _names_over, _names_over_the_rows_above, _take
from opendockit.extractors._pdf_row_joins import _put_raised_numbers_back
from opendockit.extractors._pdf_stacked_names import _stacked_names_over
from opendockit.markdown import render_table


# What stands for no amount: a column that holds nothing else is one of values, and none of signs.
_DASHES = "-\u2013\u2014"
# The lines this near (pt) over a table tell the size of its text: names on two lines or more, and what stands between them and the table.
_NEAR = 60.0
# The rows without a value at most that stand between the names and the first row of values.
_EMPTY_ROWS = 2
# An empty column this wide against the others is a column of its own, narrower it is the space between two.
_AS_WIDE = 0.8


def _join_names_over_cells(page: _Page, stated: Collection[str] = (), of: Collection[int] | None = None) -> None:
    """Put the names that stand over the columns of a table with drawn cells into it, where it begins with a row of values, with the
    rows of the table that stand between the two. The titles of the outline on the page (`stated`) stay headings.
    With `of`, only the tables of these ids are looked at.
    Pinned by: test_pdf_names_over_cells.py
    """
    tables = [table for table in page.tables if (of is None or id(table) in of) and _may_lack_names(table)]
    if tables:
        _put_raised_numbers_back(page)  # 'Volume^1', before the mark is a text of its own in a name
    for table in tables:
        # a column nobody filled in may have a name as the others have ('120-Ult' in a triangle of years), or be the space between two
        for groups in dict.fromkeys((_value_columns(table, whole=True), _value_columns(table))):
            if len(groups) > 2 and _join_names_of(page, table, groups, stated):
                break


def _join_names_of(page: _Page, table: _Table, groups: tuple[tuple[int, ...], ...], stated: Collection[str]) -> bool:
    """Put the names over these columns into the table; whether every one has a name."""
    view = _as_aligned(page, table, groups)
    # a row whose values are all missing may come first
    values = next((row for row in view.rows[:_EMPTY_ROWS + 1] if any(row[1:])), None) if view is not None and view.rows[0][0] else None
    if view is None or values is None or not values[0] or not _is_of_values(values):
        return False
    rows = len(view.rows)
    found = _names_over(page, view, stated)
    if found is not None and not _is_under_names(values, found[1]):
        return False
    found = found or _names_over_the_rows_above(page, view, stated) or _stacked_names_over(page, view)
    if found is None:
        return False
    header, band, titles = found
    more = len(view.rows) - rows  # the rows of values, and the titles among them, that were left over the table
    _put_on_top(table, groups, [header, *([line.text.strip()] for line in titles), *view.rows[:more]],
                [band, *([line] for line in titles), *view.lines[:more]])
    _take(page, [*band, *titles])
    return True


def _may_lack_names(table: _Table) -> bool:
    """Whether a table has drawn cells, as many in every row, and none that holds something is over several rows or columns.
    Pinned by: test_pdf_names_over_cells.py::test_empty_cells_drawn_as_one_do_not_keep_the_names_out
    """
    return (bool(table.cells) and not table.unmerged_header and len(table.spans) > 2 and all(len(row) == len(table.spans) for row in table.rows)
            and not any(table.rows[row][column] for row, column, _, _ in table.merges))


def _value_columns(table: _Table, whole: bool = False) -> tuple[tuple[int, ...], ...]:
    """The columns of the table, those that hold nothing but signs or nothing at all with the next column that holds more; with `whole`
    an empty one as wide as the others is a column too."""
    groups: list[list[int]] = [[0]]
    before: list[int] = []
    width = statistics.median(end - start for start, end in table.spans[1:]) * _AS_WIDE
    for column in range(1, len(table.spans)):
        before.append(column)
        empty = not any(row[column] for row in table.rows) and table.spans[column][1] - table.spans[column][0] >= width
        if whole and empty or any(char.isalnum() or char in _DASHES for row in table.rows for char in row[column]):
            groups.append(before)
            before = []
    return tuple(map(tuple, groups))


def _as_aligned(page: _Page, table: _Table, groups: tuple[tuple[int, ...], ...]) -> _Table | None:
    """The table as the search for aligned rows would have found it; None when nothing stands over it."""
    rows = [["".join(row[column] for column in group) for group in groups] for row in table.rows]
    spans = tuple((table.spans[group[0]][0], table.spans[group[-1]][1]) for group in groups)
    over = [line for line in page.lines if table.top - _NEAR <= line.bottom <= table.top + 2 and line.x0 < table.x1 and line.x1 > table.x0]
    if not over:
        return None
    size = statistics.median(line.size for line in over)  # not that of the last line, which may be a heading under the names
    # the name of the first column may be wider than what stands in it, where nothing is drawn around that
    left = min([table.x0, *(line.x0 for line in over if line.x1 < spans[1][0] and line.x0 + line.x1 > 2 * spans[0][0])])
    spans = ((left, spans[0][1]), *spans[1:])
    lines = [[_Line(top=table.top, bottom=table.top + size, x0=left, x1=table.x1, text=row[0], size=size)] for row in rows]
    return replace(table, rows=rows, spans=spans, x0=left, lines=lines, cells=(), bands=(), text="")


def _put_on_top(table: _Table, groups: tuple[tuple[int, ...], ...], rows: list[list[str]], lines: list[list[_Line]]) -> None:
    """Put rows with a text for each group of columns, or for the first alone, over those of the table."""
    more = [[""] * len(table.spans) for _ in rows]
    for row, texts in zip(more, rows, strict=True):
        for text, group in zip(texts, groups, strict=False):
            row[group[-1]] = text
    heights = [(min(line.top for line in row), max(line.bottom for line in row)) for row in lines]
    table.rows, table.merges = [*more, *table.rows], ()  # those of empty cells say nothing
    if table.bands:
        table.bands = (*heights, *table.bands)
    table.top = min(table.top, heights[0][0])
    table.names_from_over_it = True
    table.text = render_table(table.rows)
