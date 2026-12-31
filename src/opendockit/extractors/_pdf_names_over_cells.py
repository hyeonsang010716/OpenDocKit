"""The names of the columns that stand over a table with drawn cells which begins with a row of values: a statement that shades every other
row leaves its names without a fill, often its first row too, and they came out as text over the table.
"""

from collections.abc import Collection
from dataclasses import replace
import statistics

from opendockit.extractors._pdf_model import _Line, _Page, _Table
from opendockit.extractors._pdf_names_above import _is_of_values, _is_under_names, _names_over, _names_over_the_rows_above, _take
from opendockit.extractors._pdf_row_joins import _put_raised_numbers_back
from opendockit.markdown import render_table


# What stands for no amount: a column that holds nothing else is one of values, and none of signs.
_DASHES = "-\u2013\u2014"
# The lines this near (pt) over a table tell the size of its text: names on two lines or more, and what stands between them and the table.
_NEAR = 60.0


def _join_names_over_cells(page: _Page, stated: Collection[str] = ()) -> None:
    """Put the names that stand over the columns of a table with drawn cells into it, where it begins with a row of values, with the
    rows of the table that stand between the two. The titles of the outline on the page (`stated`) stay headings.
    Pinned by: test_pdf_names_over_cells.py
    """
    tables = [table for table in page.tables if _may_lack_names(table)]
    if tables:
        _put_raised_numbers_back(page)  # 'Volume^1', before the mark is a text of its own in a name
    for table in tables:
        groups = _value_columns(table)
        view = _as_aligned(page, table, groups) if len(groups) > 2 else None
        if view is None or not view.rows[0][0] or not _is_of_values(view.rows[0]):
            continue
        rows = len(view.rows)
        found = _names_over(page, view, stated)
        if found is not None and not _is_under_names(view.rows[0], found[1]):
            continue
        found = found or _names_over_the_rows_above(page, view, stated)
        if found is None:
            continue
        header, band, titles = found
        more = len(view.rows) - rows  # the rows of values, and the titles among them, that were left over the table
        _put_on_top(table, groups, [header, *([line.text.strip()] for line in titles), *view.rows[:more]],
                    [band, *([line] for line in titles), *view.lines[:more]])
        _take(page, [*band, *titles])


def _may_lack_names(table: _Table) -> bool:
    """Whether a table has drawn cells, none of them over several rows or columns, and as many in every row."""
    return bool(table.cells) and not table.merges and len(table.spans) > 2 and all(len(row) == len(table.spans) for row in table.rows)


def _value_columns(table: _Table) -> list[list[int]]:
    """The columns of the table, those that hold nothing but signs or nothing at all with the next column that holds more."""
    groups: list[list[int]] = [[0]]
    before: list[int] = []
    for column in range(1, len(table.spans)):
        before.append(column)
        if any(char.isalnum() or char in _DASHES for row in table.rows for char in row[column]):
            groups.append(before)
            before = []
    return groups


def _as_aligned(page: _Page, table: _Table, groups: list[list[int]]) -> _Table | None:
    """The table as the search for aligned rows would have found it; None when nothing stands over it."""
    rows = [["".join(row[column] for column in group) for group in groups] for row in table.rows]
    spans = tuple((table.spans[group[0]][0], table.spans[group[-1]][1]) for group in groups)
    sizes = [line.size for line in page.lines if table.top - _NEAR <= line.bottom <= table.top + 2 and line.x0 < table.x1 and line.x1 > table.x0]
    if not sizes:
        return None
    size = statistics.median(sizes)  # not that of the last line, which may be a heading under the names
    lines = [[_Line(top=table.top, bottom=table.top + size, x0=table.x0, x1=table.x1, text=row[0], size=size)] for row in rows]
    return replace(table, rows=rows, spans=spans, lines=lines, cells=(), bands=(), text="")


def _put_on_top(table: _Table, groups: list[list[int]], rows: list[list[str]], lines: list[list[_Line]]) -> None:
    """Put rows with a text for each group of columns, or for the first alone, over those of the table."""
    more = [[""] * len(table.spans) for _ in rows]
    for row, texts in zip(more, rows, strict=True):
        for text, group in zip(texts, groups, strict=False):
            row[group[-1]] = text
    heights = [(min(line.top for line in row), max(line.bottom for line in row)) for row in lines]
    table.rows = [*more, *table.rows]
    if table.bands:
        table.bands = (*heights, *table.bands)
    table.top = min(table.top, heights[0][0])
    table.names_from_over_it = True
    table.text = render_table(table.rows)
