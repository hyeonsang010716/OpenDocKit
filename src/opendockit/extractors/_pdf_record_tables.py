"""Tables set without any rule whose rows stand apart by more than a line: the cells of a row are wrapped over several
lines, a row header may sit at the height of the middle of its row, and only the white between the rows and the white
between the columns says where a cell ends. Slides saved as PDF set their tables so, often over a picture of the grid.
"""

from itertools import pairwise
from statistics import median

from opendockit._compat import sum
from opendockit.extractors._pdf_aligned_tables import _is_formula
from opendockit.extractors._pdf_banded_tables import _GUTTER_MIN, _pieces
from opendockit.extractors._pdf_drawings import _are_labels_of_a_figure
from opendockit.extractors._pdf_gutter_tables import _WORD
from opendockit.extractors._pdf_model import _Line, _original_lines_of, _Page, _runs_on, _Table, _visual_rows
from opendockit.markdown import render_table


# A gap between columns is this many character sizes wide at least: the space between two words is not one.
_GUTTER_SIZES = 1.0
# Two rows of text of a block are this many line heights apart at most: farther, and the block has ended.
_ROW_GAP_MAX = 3.0
# Within a cell the lines of its text are this many line heights apart at most; a band of white taller than this across
# every column starts a new row.
_CELL_LEADING = 0.4
# A gap between the lines of a column this many times the usual gap inside a cell, at least, is a gap between rows
_ROW_GAP_RATIO = 1.6
# The tops of two cells that start one row are this many line heights apart at most
_SAME_TOP = 0.5
# The cells of one row start within this many line heights of its top: a slide sets each cell at its own vertical
# alignment
_ROW_START_TOP = 1.0
# A column that the row borders cut between two lines of text at this share of the borders is running text
_RUNNING_CUTS = 0.5
# Cells under the header that start with a bullet, or end a sentence, in these shares at least: lists or prose
_BULLETS = frozenset("•·▪‣◦●■□○◆◇-–*")
_BULLET_CELLS = 0.5
_SENTENCE_CELLS = 0.8
# A header cell holds this many words at most
_HEADER_WORDS_MAX = 4
# A table of this many columns, and of this many rows with its header row, at least.
_MIN_COLUMNS = 3
_MIN_ROWS = 4
# The rows of a block that are no table from its first row are tried as its start, this many at most.
_STARTS_TRIED = 3
_PAGE_LINES_MAX = 1500
# Blocks judged on one page, at most
_CALLS_MAX = 200


def _extract_record_tables(page: _Page) -> None:
    """Make tables of blocks of rows of text whose columns stay apart from the first row to the last and whose rows are
    set apart by white across every column, and take their lines out of the body flow.

    A block starts at a row of three pieces or more and goes on while its rows follow within `_ROW_GAP_MAX` line heights
    and leave enough of the gaps of its first row empty (`_block_end`, `_narrowed`). Its columns are those gaps. Its rows
    are where the columns start a cell together (all of three, all but one of four or more, `_anchored_rows`), or the
    stretches of its height apart by a band of white across every column wider than the leading of a cell (`_leading`,
    from the table's own line gaps) — so a cell wrapped over several lines stays one cell, and a row header set at the
    middle of its row joins it. The first row is the header.

    Deliberate: the other searches go first, and this one needs positive evidence of a table — a header of one line of
    short cells, three rows under it, every row starting together (`_starting_columns`), cells that are no bulleted
    items and no sentences, and no running text the row borders cut (`_is_header`, `_rows_start_together`,
    `_reads_as_lists_or_prose`, `_cuts_running_text`). A note in one column under the last row stays text. A block with a cell holding
    two pieces side by side, or with running text, is left whole: a table of its lower rows was worse than its lines.
    Pinned by: test_pdf_record_tables.py; judged on the scorecards (`evals/README.md`).
    """
    if page.simple or not _MIN_ROWS * 2 <= len(page.lines) <= _PAGE_LINES_MAX:
        return
    rows = _visual_rows(page.lines)
    used: set[int] = set()
    # A start further down a block that is no table is tried a few times only, counted until the search passes the end of
    # that block: counted afresh at every short block, a page of prose with a short line between its rows tried every
    # row as a start, each running to the end of the page
    start = tried = frontier = calls = 0
    while start < len(rows) and calls < _CALLS_MAX:
        end = _block_end(rows, start)
        found = None
        if end - start >= _MIN_ROWS:
            calls += 1
            found = _record_table(rows[start:end])
        if found is _MISSED_COLUMN:
            # Columns this search cannot tell apart: no part of the block is tried again, which would make a table of
            # its lower rows under a wrapped line taken for a header
            start, tried = end, 0
        elif found is not None and _are_labels_of_a_figure(page.named_figures, found[1], found[0].rows):
            start, tried = end, 0  # the labels of a drawing the document calls a figure (Pinned by: test_pdf_named_figures.py)
        elif found is not None:
            table, taken = found
            page.tables.append(table)
            used.update(id(original) for line in taken for original in _original_lines_of(line))
            start, tried = end, 0
        elif end - start >= _MIN_ROWS and tried < _STARTS_TRIED:
            frontier = max(frontier, end)
            start, tried = start + 1, tried + 1
        else:
            start = max(end, start + 1)
            if start >= frontier:
                tried = 0
    if used:
        page.lines = [line for line in page.lines if id(line) not in used]


def _gaps(row: list[_Line]) -> list[tuple[float, float]]:
    """The gaps between the pieces of a row of text wide enough to be gutters between columns."""
    pieces = sorted((start, end) for line in row for start, end, _ in _pieces(line))
    width = _gutter_width(row)
    return [(left[1], right[0]) for left, right in pairwise(pieces) if right[0] - left[1] >= width]


def _narrowed(gaps: list[tuple[float, float]], row: list[_Line], width: float) -> list[tuple[float, float]]:
    """What the pieces of `row` leave of `gaps`: the part before a piece, the part after it, or both, kept while it is
    `width` wide at least. A short header cell leaves a wide gap that the longer cells under it narrow."""
    for line in row:
        for start, end, _ in _pieces(line):
            narrowed = []
            for low, high in gaps:
                for part in ((low, min(high, start)), (max(low, end), high)):
                    if part[1] - part[0] >= width:
                        narrowed.append(part)
            gaps = narrowed
    return gaps


def _block_end(rows: list[list[_Line]], start: int) -> int:
    """The row after the last one of the block that starts at `rows[start]`: the rows that follow within `_ROW_GAP_MAX`
    line heights and leave enough of the gaps of the first row empty."""
    gaps = _gaps(rows[start])
    if len(gaps) < _MIN_COLUMNS - 1:
        return start + 1
    width = _gutter_width(rows[start])
    end = start + 1
    while end < len(rows):
        row, above = rows[end], rows[end - 1]
        height = max(line.height for line in above)
        if min(line.top for line in row) - max(line.bottom for line in above) > height * _ROW_GAP_MAX:
            break
        left = _narrowed(gaps, row, width)
        if len(left) < _MIN_COLUMNS - 1:
            break
        gaps = left
        end += 1
    return end


def _gutter_width(row: list[_Line]) -> float:
    return max(_GUTTER_MIN, median(line.size for line in row) * _GUTTER_SIZES)


# What `_record_table` gives for a block with two pieces side by side in one cell
_MISSED_COLUMN = _Table(top=0.0, text="", bottom=0.0, x0=0.0, x1=0.0)


def _record_table(block: list[list[_Line]]) -> tuple[_Table, list[_Line]] | _Table | None:
    """The table a block makes and the lines it takes (a note under the table is not one of them), `_MISSED_COLUMN`
    for a block that hides a column or holds running text, or None."""
    lines = [line for row in block for line in row]
    gaps, width = _gaps(block[0]), _gutter_width(block[0])
    for row in block[1:]:
        gaps = _narrowed(gaps, row, width)
    if len(gaps) < _MIN_COLUMNS - 1 or _is_formula(block):
        return None
    bounds = [(low + high) / 2 for low, high in gaps]
    columns = len(bounds) + 1

    # The rows: the stretches of the height that hold text, apart from each other by a band of white taller than the
    # leading of a cell
    leading = _leading(lines, bounds)
    records: list[list[_Line]] = []
    bottom = None
    for line in sorted(lines, key=lambda line: (line.top, line.x0)):
        if bottom is None or line.top - bottom > leading:
            records.append([])
        records[-1].append(line)
        bottom = line.bottom if bottom is None else max(bottom, line.bottom)
    anchored = _anchored_rows(lines, bounds, leading)
    if len(anchored) > len(records):
        records = anchored
    # A band in one column under the last row is a note under the table ('Source: …', '(unit: hours)'): it stays text
    while records and len(_columns_in(records[-1], bounds)) < 2:
        records.pop()
    records = _with_lone_bands_joined(records, bounds)
    if len(records) < _MIN_ROWS:
        return None
    height = max(line.bottom for line in lines) - min(line.top for line in lines)
    if any(max(line.bottom for line in record) - min(line.top for line in record) > height / 2 for record in records):
        return None

    # Two pieces side by side in one cell are two columns this search did not see (a gap narrower than a character):
    # their lines would be read in turn, one of each, and the table is left
    if any(_side_by_side_in_a_cell(record, bounds) for record in records):
        return _MISSED_COLUMN
    grid = [_cells(record, bounds, columns) for record in records]
    if any(sum(1 for cell in row if cell) < 2 for row in grid):
        return None
    if not _is_header(records[0], grid[0], columns) or not _rows_start_together(records[1:], bounds, columns):
        return None
    if _reads_as_lists_or_prose(grid[1:]):
        return None
    if _cuts_running_text(records, bounds, leading):
        return _MISSED_COLUMN
    taken = [line for record in records for line in record]
    table = _Table(top=min(line.top for line in taken), bottom=max(line.bottom for line in taken),
                   x0=min(line.x0 for line in taken), x1=max(line.x1 for line in taken),
                   text=render_table(grid), rows=grid, spans=())
    return table, taken


def _is_header(record: list[_Line], cells: list[str], columns: int) -> bool:
    """Whether the first row is the header of a table: one line of short cells side by side, a word in every one but
    one at most. The cards and columns of a slide or a page start with a title of many words, or with prose."""
    tolerance = median(line.height for line in record) * _SAME_TOP
    if max(line.top for line in record) - min(line.top for line in record) > tolerance:
        return False
    return (sum(1 for cell in cells if _WORD.search(cell)) >= columns - 1
            and all(len(cell.split()) <= _HEADER_WORDS_MAX and not cell.endswith(":") for cell in cells))


def _rows_start_together(records: list[list[_Line]], bounds: list[float], columns: int) -> bool:
    """Whether every row starts a cell at its top in all its columns but one at most: the cells of a table row are set
    from one top line (a row header set at the middle of its row is the one), the paragraphs of columns side by side
    are not. The top of a row is where its second column starts, so that a mark joined to the row above it does not
    move it."""
    for record in records:
        firsts = sorted({column: min(line.top for line in record if _in_column(line, column, bounds))
                         for column in range(columns) if any(_in_column(line, column, bounds) for line in record)}.values())
        needed = _starting_columns(columns)
        if len(firsts) < needed:
            return False
        tolerance = median(line.height for line in record) * _ROW_START_TOP
        top = firsts[1] if len(firsts) > 2 else firsts[0]
        if sum(1 for first in firsts if abs(first - top) <= tolerance) < needed:
            return False
    return True


def _reads_as_lists_or_prose(rows: list[list[str]]) -> bool:
    """Whether the cells under the header are the items of lists side by side (half of them start with a bullet) or
    sentences (nearly all end with a full stop): the cards or columns of a page under one-line titles, whose paragraphs
    happen to start together. The cells of a table are values, names and phrases."""
    cells = [cell for row in rows for cell in row if cell]
    if not cells:
        return True
    bullets = sum(1 for cell in cells if cell[0] in _BULLETS)
    sentences = sum(1 for cell in cells if cell[-1] in ".!?")
    return bullets >= len(cells) * _BULLET_CELLS or sentences >= len(cells) * _SENTENCE_CELLS


def _starting_columns(columns: int) -> int:
    """The columns a row must start a cell in: all of three (with three, two is any pair of paragraphs that happen to
    start together), all but one of four or more (a row header over several rows leaves its column empty)."""
    return columns if columns <= _MIN_COLUMNS else columns - 1


def _cuts_running_text(records: list[list[_Line]], bounds: list[float], leading: float) -> bool:
    """Whether the borders between the rows fall between two lines of one column that follow each other at the leading of
    a cell, or in the middle of a sentence, at half of the borders or more over all the columns together: that is running
    text the borders cut where no cell ends — in one column beside a table, or in a different column at each border when
    columns of prose are taken for a table. A slide may set two cells of one column that close at a border or two."""
    borders = len(records) - 1
    cut = 0
    for upper, lower in pairwise(records):
        for column in range(len(bounds) + 1):
            above = [line for line in upper if _in_column(line, column, bounds)]
            below = [line for line in lower if _in_column(line, column, bounds)]
            if not above or not below:
                continue
            last = max(above, key=lambda line: line.top)
            first = min(below, key=lambda line: line.top)
            cut += (first.top - max(line.bottom for line in above) <= leading
                    or _sentence_goes_on(_text_in(last, column, bounds), _text_in(first, column, bounds)))
    return cut >= max(2, borders * _RUNNING_CUTS)


def _text_in(line: _Line, column: int, bounds: list[float]) -> str:
    return " ".join(text.strip() for start, end, text in _pieces(line) if _column_at((start + end) / 2, bounds) == column)


def _sentence_goes_on(above: str, below: str) -> bool:
    """Whether the text under a row border goes on with the sentence above it: the line above breaks a word or ends
    without a full stop, and the line below starts with a small letter."""
    return bool(above) and bool(below) and (above.endswith("-") or above[-1] not in ".!?:;)") and below[0].islower()


def _in_column(line: _Line, column: int, bounds: list[float]) -> bool:
    return any(_column_at((start + end) / 2, bounds) == column for start, end, text in _pieces(line) if text.strip())


def _leading(lines: list[_Line], bounds: list[float]) -> float:
    """The widest gap between two lines of one cell: the gaps between lines that follow each other in a column are
    those inside a cell and those between rows; the smaller half of them is inside cells, and a gap clearly wider than
    those (`_ROW_GAP_RATIO`) is between rows. Never less than `_CELL_LEADING` of a line height."""
    gaps = []
    for column in range(len(bounds) + 1):
        tops = sorted((line.top, line.bottom) for line in lines if any(
            _column_at((start + end) / 2, bounds) == column for start, end, text in _pieces(line) if text.strip()))
        gaps += [max(0.0, below[0] - above[1]) for above, below in pairwise(tops)]
    floor = median(line.height for line in lines) * _CELL_LEADING
    if not gaps:
        return floor
    gaps.sort()
    inside = median(gaps[:max(1, len(gaps) // 2)])
    return max(floor, inside * _ROW_GAP_RATIO)


def _anchored_rows(lines: list[_Line], bounds: list[float], leading: float) -> list[list[_Line]]:
    """The rows as the heights at which two columns or more start a cell together: a cell starts at the first line of
    its column, or under a gap wider than the leading of a cell. The cells of a row are set from one top line, so where
    the white between two rows is too narrow to tell, their tops still are."""
    starts: list[tuple[float, int]] = []
    for column in range(len(bounds) + 1):
        bottom = None
        for line in sorted((line for line in lines if any(_column_at((start + end) / 2, bounds) == column
                                                          for start, end, text in _pieces(line) if text.strip())),
                           key=lambda line: line.top):
            if bottom is None or line.top - bottom > leading:
                starts.append((line.top, column))
            bottom = line.bottom if bottom is None else max(bottom, line.bottom)
    tolerance = median(line.height for line in lines) * _ROW_START_TOP
    tops: list[float] = []
    group: list[tuple[float, int]] = []
    for top, column in sorted(starts) + [(float("inf"), -1)]:
        if group and top - group[0][0] > tolerance:
            if len({column for _, column in group}) >= _starting_columns(len(bounds) + 1):
                tops.append(group[0][0] - tolerance)
            group = []
        group.append((top, column))
    if not tops:
        return []
    rows: list[list[_Line]] = [[] for _ in tops]
    for line in lines:
        rows[max(0, sum(1 for top in tops if line.top >= top) - 1)].append(line)
    return [sorted(row, key=lambda line: (line.top, line.x0)) for row in rows if row]


def _column_at(middle: float, bounds: list[float]) -> int:
    return sum(1 for bound in bounds if middle > bound)


def _columns_in(record: list[_Line], bounds: list[float]) -> set[int]:
    return {_column_at((start + end) / 2, bounds) for line in record for start, end, text in _pieces(line) if text.strip()}


def _with_lone_bands_joined(records: list[list[_Line]], bounds: list[float]) -> list[list[_Line]]:
    """The rows, a band whose text stands in one column only joined to the row nearer to it: the last line of a cell
    set a little apart, or a mark drawn between two rows, is no row of its own."""
    joined = list(records)
    index = 0
    while len(joined) > 1 and index < len(joined):
        if len(_columns_in(joined[index], bounds)) > 1:
            index += 1
            continue
        top = min(line.top for line in joined[index])
        bottom = max(line.bottom for line in joined[index])
        above = top - max(line.bottom for line in joined[index - 1]) if index > 0 else float("inf")
        below = min(line.top for line in joined[index + 1]) - bottom if index + 1 < len(joined) else float("inf")
        target = index - 1 if above <= below else index + 1
        joined[target] = sorted(joined[target] + joined[index], key=lambda line: (line.top, line.x0))
        del joined[index]
        index = max(target, 0) if target < index else index
    return joined


def _side_by_side_in_a_cell(record: list[_Line], bounds: list[float]) -> bool:
    """Whether two pieces of one row that overlap in height fall into one column."""
    placed: dict[int, list[tuple[float, float, float, float]]] = {}
    for line in record:
        for start, end, text in _pieces(line):
            if not text.strip():
                continue
            column = _column_at((start + end) / 2, bounds)
            for top, bottom, left, right in placed.get(column, []):
                if line.top < bottom and line.bottom > top and (start >= right or end <= left):
                    return True
            placed.setdefault(column, []).append((line.top, line.bottom, start, end))
    return False


def _cells(record: list[_Line], bounds: list[float], columns: int) -> list[str]:
    """The cells of one row: the pieces of its lines by column, top to bottom, the lines of a cell joined as one text."""
    parts: list[list[tuple[float, float, str]]] = [[] for _ in range(columns)]
    for line in record:
        for start, end, text in _pieces(line):
            if text.strip():
                middle = (start + end) / 2
                parts[_column_at(middle, bounds)].append((line.top, start, text.strip()))
    cells = []
    for column in parts:
        text = ""
        for _, _, part in sorted(column):
            text += ("" if not text or _runs_on(text, part) else " ") + part
        cells.append(text)
    return cells
