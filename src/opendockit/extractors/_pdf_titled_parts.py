"""Ruled tables that are one: its rows are drawn as cells, and the title between two of its sections has no borders of its own, so
each section was found as a table and all but the first had a row of values for a header.
"""

from collections.abc import Collection
from itertools import pairwise
import re

from opendockit.extractors._pdf_header_bands import _names_of
from opendockit.extractors._pdf_model import _Line, _Page, _Table
from opendockit.extractors._pdf_names_above import _is_amount, _is_stated, _says_of_rows, _steps_up, _take
from opendockit.extractors._pdf_ruled_tables import _merged_cells
from opendockit.markdown import render_table


# The columns of two parts lie this near to each other.
_SAME_COLUMNS = 2.0
# The gap between two parts is one row of the table at most, in heights of the line in it.
_ROW_OF_A_TITLE = 2.7
# What differs between the titles of tables that are counted ('Heat 1' and 'Heat 2', 'Group A' and 'Group B').
_COUNT = re.compile(r"[\d\u2160-\u217f]+|\b(?:[A-Z]|[IVX]+)\b")
_NEAR = 4.0   # how far over a table its title stands, in heights of the line
_ALIGNED = 6.0   # how far the left sides or the middles of two titles set alike lie apart
_LARGER = 1.0   # a title this much larger than the text of the cells is a heading of the page
# A small whole number, with a unit or a letter: a value, or the name of a column ('110 V', '1A')
_SMALL_NUMBER = re.compile(r"[^\w\s]?(\d{1,3})\s?([^\d\s]{0,3})")


def _join_ruled_parts_under_titles(page: _Page, stated: Collection[str] = ()) -> None:
    """Join a ruled table with the one right under it when one line stands between them, in a gap that is no more than a row, both
    have the same columns, and the lower begins with values and not with names of its own. The line becomes a row over all columns,
    as it is where the row is drawn with its borders. A title of the outline (`stated`) stays a heading.
    Pinned by: test_pdf_titled_parts.py
    """
    if len(page.tables) < 2:
        return
    tables = sorted((table for table in page.tables if table.cells), key=lambda table: table.top)
    gone: set[int] = set()
    farthest = max((line.height for line in page.lines), default=0.0) * _ROW_OF_A_TITLE
    size = max(page.cell_sizes, key=page.cell_sizes.__getitem__, default=0.0)   # of most of the text in cells
    for lower in tables[1:]:
        for upper in tables:
            if upper is lower or id(upper) in gone or lower.top - upper.bottom > farthest or not _have_the_same_columns(upper, lower):
                continue
            title = _title_between(page, upper, lower)
            if (title is None or _is_stated(title.text.strip(), stated) or size and title.size > size + _LARGER
                    or _has_its_own_title(page, upper, title)):
                continue
            _join(upper, lower, title)
            _take(page, [title])
            gone.add(id(lower))
            break
    if gone:
        page.tables = [table for table in page.tables if id(table) not in gone]


def _have_the_same_columns(upper: _Table, lower: _Table) -> bool:
    if (len(upper.spans) != len(lower.spans) or len(upper.spans) < 3 or lower.top < upper.bottom
            or any(table.stated or table.from_the_right or len(table.bands) != len(table.rows) for table in (upper, lower))
            or lower.unmerged_header or upper.unmerged_header or lower.continued):
        return False
    return (all(abs(mine - other) <= _SAME_COLUMNS for span, under in zip(upper.spans, lower.spans, strict=True)
                for mine, other in zip(span, under, strict=True))
            and not _begins_with_values(upper.rows[0]) and _begins_with_values(lower.rows[0]))


def _begins_with_values(row: list[str]) -> bool:
    """Whether a row has a text or a number in its first column and an amount in another (a year is none), and is not one of
    numbers that name columns: small ones that only rise or only fall ('Voltage | 110 | 220 | 380', 'Item | 1 | 2 | Total')."""
    values = [cell.strip() for cell in row[1:] if _is_amount(cell) and any(map(str.isdigit, cell))]
    if not row[0] or not values or _steps_up(row):
        return False
    small = [(int(match[1]), match[2]) for match in map(_SMALL_NUMBER.fullmatch, values) if match]
    if len(small) < max(len(values), 2):
        return True
    return not (all(one < other for one, other in pairwise(small)) or all(one > other for one, other in pairwise(small)))


def _title_between(page: _Page, upper: _Table, lower: _Table) -> _Line | None:
    between = [line for line in page.lines if line.bottom > upper.bottom - 1 and line.top < lower.top + 1
               and line.x1 > upper.x0 and line.x0 < upper.x1]
    if len(between) != 1:
        return None
    title = between[0]
    inside = title.x0 >= upper.x0 - _SAME_COLUMNS and title.x1 <= upper.x1 + _SAME_COLUMNS
    return title if (inside and lower.top - upper.bottom <= title.height * _ROW_OF_A_TITLE and not title.gone and not title.code
                     and _says_of_rows(title.text.strip()) and len(_names_of(title)) == 1
                     and not any(map(_is_amount, title.text.split()))) else None   # a row between two shaded ones has values


def _has_its_own_title(page: _Page, upper: _Table, title: _Line) -> bool:
    """Whether a line close over the upper table is a title as the one between the two is: set alike and at the same side or in the
    same middle ('Men' and 'Women'), or the same but for its number ('Heat 1' and 'Heat 2'). The two are then tables of their own,
    and as one the first title would stand over both. A sentence, a unit or the caption of a numbered table is no such title."""
    name = _COUNT.sub("", title.text).strip()
    for line in page.lines:
        if not -1 <= upper.top - line.bottom < title.height * _NEAR or line.x1 <= upper.x0 or line.x0 >= upper.x1:
            continue
        aligned = min(abs(line.x0 - title.x0), abs(line.x0 + line.x1 - title.x0 - title.x1) / 2) < _ALIGNED
        if aligned and line.bold == title.bold and abs(line.size - title.size) < 0.5 and _says_of_rows(line.text.strip()):
            return True
        if name != title.text.strip() and _COUNT.sub("", line.text).strip() == name:
            return True
    return False


def _join(upper: _Table, lower: _Table, title: _Line) -> None:
    rows, cells = len(upper.rows) + 1, len(upper.cells) + 1
    merges = (*upper.merges, (rows - 1, 0, 1, len(upper.spans)),
              *((row + rows, column, down, across) for row, column, down, across in lower.merges))
    upper.rows = [*upper.rows, [title.text.strip(), *[""] * (len(upper.spans) - 1)], *lower.rows]
    upper.cells = (*upper.cells, (upper.x0, upper.bottom, upper.x1, lower.top), *lower.cells)
    upper.bands = (*upper.bands, (upper.bottom, lower.top), *lower.bands)
    # A part keeps its cells over rows alone only where another cell is over columns: searched again, now that the title is one.
    upper.merges = _merged_cells(upper.rows, upper.cells, upper.spans, upper.bands) or merges
    upper.cell_lines |= {cell + cells: tops for cell, tops in lower.cell_lines.items()}
    upper.bottom, upper.open_below = lower.bottom, lower.open_below
    upper.text = render_table(upper.rows)
