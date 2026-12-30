"""Tables without a grid that are one: the rows of the lower go on where those of the upper ended, as far apart as they are within
a table and with the same kind of cell in every column.
"""

from collections.abc import Collection
from itertools import pairwise
import statistics

from opendockit.extractors._pdf_banded_tables import _append_rows
from opendockit.extractors._pdf_continued_tables import _same_columns
from opendockit.extractors._pdf_model import _Line, _Page, _Table
from opendockit.extractors._pdf_names_above import _goes_on_in_kind, _is_plain, _put_titles_on_top, _take, _titles_between_parts
from opendockit.markdown import render_table


# With titles between two parts, the first row of the lower stands at most this many of the largest steps between two rows under
# the last of the upper. With nothing between them it is no further down than rows are from each other: a wider gap with nothing in
# it parts tables as often as groups of rows (`_pdf_banded_tables._are_one_table`).
_STEP_OVER_TITLES = 1.6
_STEP_OF_ROWS = 1.05


def _join_parts_in_step(page: _Page, stated: Collection[str]) -> None:
    """Join a table with the one right above it that has the same columns when its first row goes on in the rows of that one: the
    same kind of cell in each column (`_goes_on_in_kind`), no further down than rows are from each other, with nothing but
    titles of rows between them. The search for aligned rows ends at a title, a row with an empty cell or a wrapped name, and
    the part under it had a row of values for a header.
    Pinned by: test_pdf_parts_in_step.py
    """
    if page.simple or len(page.tables) < 2:
        return
    kept: list[_Table] = []
    joined: dict[int, _Table] = {}
    taken: list[_Line] = []
    for table in sorted(page.tables, key=lambda table: table.top):
        upper = max((other for other in kept if other.bottom <= table.top + 1 and other.x0 < table.x1 and other.x1 > table.x0),
                    key=lambda other: other.bottom, default=None)
        titles = _titles_in_step(page, upper, table, stated) if upper is not None else None
        if upper is None or titles is None:
            kept.append(table)
            continue
        _put_titles_on_top(table, titles)
        _append_rows(upper, table)
        joined[id(upper)] = upper
        taken += titles
    if joined:
        for table in joined.values():  # written once, however many parts it had
            table.text = render_table(table.rows)
        whole = {id(table) for table in kept}
        page.tables = [table for table in page.tables if id(table) in whole]
        _take(page, taken)


def _titles_in_step(page: _Page, upper: _Table, lower: _Table, stated: Collection[str]) -> list[_Line] | None:
    """The titles between two parts of one table, which may be none; None when the lower does not go on in the upper."""
    if (not _is_plain(upper) or not _is_plain(lower) or upper.merges and not upper.unmerged_header or lower.merges
            or len(upper.spans) != len(lower.spans) or not _goes_on_in_kind(upper.rows, lower.rows[0])
            or not _same_columns(upper.spans, lower.spans)):
        return None
    titles = _titles_between_parts(page, upper, lower, stated)
    if titles is None:
        return None
    steps = [step for table in (upper, lower) for step in map(_step, pairwise(table.lines))]
    usual = statistics.median(steps)
    farthest = max(max(steps), usual * (1 + len(titles))) * _STEP_OVER_TITLES if titles else usual * _STEP_OF_ROWS
    return titles if _step((upper.lines[-1], lower.lines[0])) <= farthest else None


def _step(rows: tuple[list[_Line], list[_Line]]) -> float:
    return min(line.top for line in rows[1]) - min(line.top for line in rows[0])
