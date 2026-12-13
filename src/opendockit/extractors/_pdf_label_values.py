"""Lines that are a label and its value (forms, specification sheets): label and value columns, wrapped values,
right-aligned numbers, and the visual rows of a line.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Container
from itertools import islice
import math
import re

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _FAR_VALUE, _HEADER_CELL_MAX_CHARS, _TABLE_CELL_MAX_RATIO, _TABLE_ROW_TOLERANCE, _Line


# Upper bound on the gap (ratio of the page width) between the label column (the end of the longest label) and the value column
# that are joined as a two-column '항목  값' (item, value) layout. Two columns further apart are two side-by-side text columns
# (Pinned by: test_quality.py::test_pdf_side_by_side_form_xobjects_are_not_interleaved).
_LABEL_GAP_RATIO = 0.2
# Width of a value piece (relative to the maximum table cell width; half the page width). A wider value is accepted only when such
# rows are fewer in the group than the rows with narrower values (`_label_value_rows`).
_VALUE_MAX_RATIO = 2.0
# Upper bound on the gap (relative to the line height) between a wrapped line in the value column (`_wraps_value`) and the value
# line above it. This is the line spacing inside a cell.
_VALUE_WRAP_GAP_RATIO = 1.0
# Lower bound on how much smaller a wrapped value line may be than the value line above (relative to the size of the line above).
# The second line of a schedule (speaker, affiliation) is written smaller at 9/11 (`_wraps_value`). A larger line is not accepted —
# it is the next section's heading.
_VALUE_WRAP_MIN_SIZE_RATIO = 0.75
_WRAP_LABEL_RATIO = 0.6  # upper bound on the label width of a group that accepts wrapped value lines (vs. max table cell width; 15% of page width)
_LABEL_MAX_WORDS = 2  # word count of a label that accepts wrapped value lines even beyond the width bound ('총 연구개발기간')
# Rows of a group whose values are all numbers, at least, for a short line in its value column above or below to be no
# sign of a column of text going on (`_stands_apart`)
_NUMBER_ROWS_MIN = 3


# Upper bound on the item indentation (relative to the character size, `_pairs_with`) accepted into the same group in a table of
# contents without dot leaders. Up to three levels (20pt each).
_TOC_INDENT_RATIO = 4.0
_WORD = re.compile(r"[^\W\d_]{2}|[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3]")  # as `_pdf_gutter_tables._WORD`
_LINE_NUMBER_LABEL = re.compile(r"^\s*\d+\s*$")  # label taken as a line number (`_sectioned_values`)
# A line of a group of 'label value' bands (`_banded_label_rows`) starts a new cell of its column when its gap to the
# line above it is wider than the narrowest gap between two lines of the group (the line spacing inside a cell) by
# more than this share of the type size. LibreOffice leaves 2.1pt between the lines of a 12pt cell and 4.8pt between
# two rows.
_BAND_CELL_GAP_RATIO = 0.1


def _label_value_rows(rows: list[list[_Line]], page_width: float, prose: Container[int] = frozenset()) -> list[list[_Line]]:
    """The rows to treat as a 'label  value' two-column layout (conditions in `_join_row_fragments`). Wrapped value
    lines are returned attached to the row above them. A row of lines of columns of prose (ids in `prose`,
    `_reads_as_prose_columns`) starts no group: every such row of a page of three aligned prose columns paired its two
    right lines down to the end of the columns before the group was turned down for its wide values, which took time with
    the square of the rows (8,000 lines: 25 seconds against 12 when the rows were a table) (Pinned by:
    test_pdf.py::test_prose_columns_take_linear_time_in_label_value_rows).

    Where the pairs break off, the rows are checked once more without the lines of another column that ends to the
    left of the label column (`_without_left_block`) — the company information block on the left of an invoice head
    and the '청구번호 INV-…' (invoice number) block on the right have different line spacing and are out of step, so a
    left line became a row in between or mixed into the same row, the pairs broke off, and the group of labels and the
    group of values were split (Pinned by: test_pdf_label_value_rows.py::TestLabelValueRowsBesideAnotherBlock).
    """
    max_label = page_width * _TABLE_CELL_MAX_RATIO
    found: list[list[_Line]] = []
    index = 0
    reach: dict = {}  # what `_centered_label_rows` worked out about the rows below each place (`_may_hold_labels`)
    # The row where the last walk of `_banded_label_rows` ended. The rows before it hold lines of the two columns of that
    # walk only, and are not walked again: a walk from each of them took time with the square of the rows. Rows of a
    # walk that gave no group are read by the rules below, as before the bands were looked for.
    walked = 0
    # The row of each line, when no line is in two rows (as `_visual_rows` gives them): `_without_left_block` then reads
    # only the rows around its group
    places = {id(line): position for position, row in enumerate(rows) for line in row}
    if len(places) != sum(len(row) for row in rows):
        places = None

    while index < len(rows):
        if prose and all(id(line) in prose for line in rows[index]):
            index += 1
            continue
        centered, taken = _centered_label_rows(rows, index, max_label, reach)
        if centered:
            found.extend(centered)
            index += taken
            continue
        paired = _pairs_with([], rows[index], max_label)
        if paired and index >= walked:
            banded, taken, walked = _banded_label_rows(rows, index, max_label, page_width, found[-1] if found else [])
            if banded:
                found.extend(banded)
                index += taken
                continue
        run = _label_value_run(rows, index, max_label) if paired else []
        if len(run) < 2 and (paired or len(rows[index]) > 2):
            beside = _without_left_block(rows, index, max_label, page_width, distinct=places is not None)
            if beside is not None:
                found.extend(beside)
                if places is not None:
                    index = max(places[id(line)] for row in beside for line in row) + 1
                    continue
                taken = {id(line) for row in beside for line in row}
                index = max(position for position, row in enumerate(rows) if any(id(line) in taken for line in row)) + 1
                continue
        if not paired:
            index += 1
            continue
        widths = [row[1].x1 - row[1].x0 for row in run if len(row) == 2]
        narrow = sum(1 for width in widths if width <= max_label * _VALUE_MAX_RATIO)
        if (narrow < 2 or narrow <= len(widths) - narrow) and not _sectioned_values(run, max_label):
            index += 1
            continue

        if _stands_apart(rows, index, run, page_width):
            found.extend(_with_wrapped_values(run))
        index += len(run)
    return found


def _centered_label_rows(rows: list[list[_Line]], index: int, max_label: float,
                         reach: dict | None = None) -> tuple[list[list[_Line]], int]:
    """If, starting at `rows[index]` (one line of the value column), there is a 'label value' group whose labels sit at
    the vertical centre of multi-line value blocks: (rows of a label + its value lines, number of rows consumed).
    Otherwise ([], 0).

    When the labels of a borderless two-column table are vertically centred in their cells (valign=middle), a label
    does not sit in the same row as the first line of its value, so no pairs formed, and either all labels were read
    before all values (Chrome) or one value was placed after the wrong label (LibreOffice) (Pinned by:
    test_pdf_label_value_rows.py::TestLabelsCenteredOnTheirValues). Accepted narrowly: the value lines all share the
    left edge and size; the labels are short lines of the same size to the left of the value column, share a left edge
    and are further apart than the line spacing (two touching lines are one wrapped label); two or more labels each sit
    at the centre of one value block; the gaps between blocks are clearly wider than between the lines inside a block;
    and the rows right above and below do not continue the value column. Margin notes beside evenly spaced body text
    have no gaps between blocks, and with left-column headings of a two-column layout the type is larger or the right
    column continues outside the group. The first row is a single value line, or a pair of a one-line value and its
    label at the same height — when it could not start with a pair, a group whose first item has a one-line value was
    rejected on the grounds that the pair right above continues the value column (Pinned by:
    test_pdf_label_value_rows.py::
    TestLabelsCenteredOnTheirValues::test_value_of_one_line_at_any_place_keeps_each_label_before_its_value).
    """
    first = rows[index]
    if len(first) == 2 and first[0].x1 < first[1].x0 and abs(first[0].top - first[1].top) <= _TABLE_ROW_TOLERANCE:
        first = first[1:]  # 'label value' pair of a one-line value — the label is picked up by the loop below
    elif len(first) != 1:
        return [], 0
    column, size = first[0].x0, first[0].size
    if index and _continues_column(rows[index - 1], lambda row: first[0].top - max(line.bottom for line in row), first[0].height, column):
        return [], 0  # The value column continues above the group (right column of a two-column layout)
    if reach is not None and not _may_hold_labels(rows, index, column, size, max_label, reach):
        return [], 0  # the walk and the first label tests below would find no group
    run = _centred_run(rows, index, column, size, max_label, reach)
    values, labels, end = run.values, run.labels, run.end
    first_value, first_label = bisect_left(run.value_rows, index), bisect_left(run.label_rows, index)
    if len(labels) - first_label < 2 or not run.aligned_from(first_label):
        return [], 0
    if run.touching_from[first_label]:
        return [], 0  # Label lines touching at line spacing are one label wrapped onto two lines ('정성 / 효과')
    if end < len(rows) and _continues_column(rows[end], lambda row: row[0].top - values[-1].bottom, first[0].height, column):
        return [], 0  # The value column continues below the group
    blocks = _centred_blocks(run, first_value, first_label, size)
    if blocks is None:
        return [], 0
    if all(abs(label.top - block[0].top) <= _TABLE_ROW_TOLERANCE for label, block in zip(labels[first_label:], blocks, strict=True)):
        return [], 0  # Every label sits on the first line of its value — the ordinary 'label value' group handles it
    return [[label, *block] for label, block in zip(labels[first_label:], blocks, strict=True)], end - index


class _CentredRun:
    """The value and label lines of the walk of `_centered_label_rows` down the rows `rows[start:end]` (value column and
    size given), with the row of each, and what is asked of every later start inside it. The walk from any row of it
    takes the same rows to the same end: a row is taken or stops the walk whatever row the walk started from. It is
    worked out once and kept (`reach`): the walk from each row of a table of thousands of rows to its end, and the
    tests of all its labels after it, took time with the square of the rows (6,000 rows: 2.5 seconds, 70 before the
    splits were looked for by halving) (Pinned by: test_pdf_label_value_rows.py::TestLongRunsOfLinesForCentredLabels).
    It is kept by the exact left edge and size of the first value line, as `_may_hold_labels` keeps its walks: value
    lines whose left edges differ by less than `_TABLE_ROW_TOLERANCE` each walk a run of their own, which still takes
    time with the square of the rows (as before it, a tenth of the time)."""

    __slots__ = ("start", "end", "values", "value_rows", "labels", "label_rows", "tops", "last_fall", "touching_from",
                 "low_from", "high_from")

    def __init__(self, rows: list[list[_Line]], start: int, column: float, size: float, max_label: float) -> None:
        self.start, self.end = start, start
        self.values: list[_Line] = []
        self.value_rows: list[int] = []
        self.labels: list[_Line] = []
        self.label_rows: list[int] = []
        while self.end < len(rows):
            row = rows[self.end]
            if self.end > start and row[0].top - max(line.bottom for line in rows[self.end - 1]) > row[0].height * 2.5:
                break
            value, label = _row_split(row, column, size, max_label)
            if len(value) > 1 or len(label) > 1 or len(value) + len(label) != len(row):
                break
            self.values += value
            self.value_rows += [self.end] * len(value)
            self.labels += label
            self.label_rows += [self.end] * len(label)
            self.end += 1
        # The tops halved for a split. A top that is not a number is never at or above the centre of a label, so its
        # value is never a split, and it is put at the top before it: a single such top turned the halving off for every
        # start above it
        self.tops: list[float] = []
        for line in self.values:
            self.tops.append(line.top if not math.isnan(line.top) else self.tops[-1] if self.tops else -math.inf)
        # the last value whose top is above the one before it
        self.last_fall = max((at for at in range(1, len(self.tops)) if not self.tops[at - 1] <= self.tops[at]), default=0)
        # from each label on: whether two labels after it touch, and the smallest and largest left edge that is a number
        count = len(self.labels)
        self.touching_from = [False] * (count + 1)
        self.low_from, self.high_from = [math.inf] * (count + 1), [-math.inf] * (count + 1)
        for at in range(count - 1, -1, -1):
            upper, x0 = self.labels[at], self.labels[at].x0
            lower = self.labels[at + 1] if at + 1 < count else None
            self.touching_from[at] = self.touching_from[at + 1] or (lower is not None and lower.top - upper.bottom < upper.height)
            known = not math.isnan(x0)
            self.low_from[at] = min(self.low_from[at + 1], x0) if known else self.low_from[at + 1]
            self.high_from[at] = max(self.high_from[at + 1], x0) if known else self.high_from[at + 1]

    def aligned_from(self, at: int) -> bool:
        """Whether no label from `labels[at]` on has its left edge more than `_TABLE_ROW_TOLERANCE` from that label's.
        `x - edge` grows with `x`, so the smallest and the largest edge after it tell; an edge that is not a number is
        far from none, and the differences of infinite edges come out as measuring each label does (an infinite edge is
        far from every other that is a number and not the same infinity)."""
        edge = self.labels[at].x0
        return not (self.high_from[at] - edge > _TABLE_ROW_TOLERANCE or edge - self.low_from[at] > _TABLE_ROW_TOLERANCE)


def _centred_run(rows: list[list[_Line]], index: int, column: float, size: float, max_label: float,
                 reach: dict | None) -> _CentredRun:
    """The run of `_centered_label_rows` walked from `rows[index]`: the one kept in `reach` for this value column and size
    when it holds that row, otherwise walked now (and kept). A `reach` is for one list of rows and one `max_label`, as
    `_label_value_rows` keeps it."""
    if reach is None:
        return _CentredRun(rows, index, column, size, max_label)
    key = ("run", column, size)
    run = reach.get(key)
    if run is None or not run.start <= index < run.end:
        run = reach[key] = _CentredRun(rows, index, column, size, max_label)
    return run


def _centred_blocks(run: _CentredRun, first_value: int, first_label: int, size: float) -> list[list[_Line]] | None:
    """The value block of each label of `run` from `labels[first_label]` on (values from `values[first_value]` on), split
    at the widest gap between the centres of two neighbouring labels; None when there is no such split, the gaps between
    blocks are not clearly wider than those inside a block, or a label is neither at the centre of its block nor level
    with its first line.

    Where the value tops rise down the page, a split is looked for only in the values above the centre of the lower
    label (found by halving), not in every value to the end of the group. A test that fails stays failed whatever
    blocks follow (the smallest gap between blocks only falls and the largest inside one only grows), so the blocks are
    not split further once one fails: a walk from a row in the middle of a table fails at its first blocks."""
    values, labels = run.values, run.labels
    rising = run.last_fall <= first_value
    blocks: list[list[_Line]] = []
    narrowest = widest = None  # the smallest gap between blocks, the largest inside one (as `min` and `max` take them)
    start = first_value

    def taken(block: list[_Line], label: _Line) -> bool:  # the block added; False when a test fails
        nonlocal widest
        blocks.append(block)
        for upper, lower in zip(block, block[1:], strict=False):
            gap = lower.top - upper.bottom
            widest = gap if widest is None or gap > widest else widest
        if narrowest is not None and widest is not None and narrowest < widest + size * 0.2:
            return False
        middle = (block[0].top + block[-1].bottom) / 2
        return not (abs((label.top + label.bottom) / 2 - middle) > label.height * 0.6
                    and abs(label.top - block[0].top) > _TABLE_ROW_TOLERANCE)

    for upper, lower in zip(islice(labels, first_label, None), islice(labels, first_label + 1, None), strict=False):
        middle, below = (upper.top + upper.bottom) / 2, (lower.top + lower.bottom) / 2
        splits = [at for at in range(start + 1, bisect_right(run.tops, below + _TABLE_ROW_TOLERANCE, first_value) if rising else len(values))
                  if values[at - 1].bottom >= middle - _TABLE_ROW_TOLERANCE and values[at].top <= below + _TABLE_ROW_TOLERANCE]
        if not splits:
            return None
        at = max(splits, key=lambda at: values[at].top - values[at - 1].bottom)
        gap = values[at].top - values[at - 1].bottom
        narrowest = gap if narrowest is None or gap < narrowest else narrowest
        if not taken(values[start:at], upper):
            return None
        start = at
    if not taken(values[start:], labels[-1]):
        return None
    return blocks if not narrowest < (widest if widest is not None else 0.0) + size * 0.2 else None


def _continues_column(neighbor: list[_Line], gap: Callable[[list[_Line]], float], height: float, column: float) -> bool:
    """Whether the row `neighbor`, `gap(neighbor)` away from a group of `_centered_label_rows` whose first line is `height` tall,
    has a line at its value column `column`. The row above is looked at before the walk down the rows, which it does not
    need: the walk from each row of a table under such a row went to the table's end only to be turned down here."""
    return bool(neighbor) and gap(neighbor) <= height * 2.5 and any(abs(line.x0 - column) <= _TABLE_ROW_TOLERANCE for line in neighbor)


def _banded_label_rows(rows: list[list[_Line]], index: int, max_label: float, page_width: float,
                       before: list[_Line]) -> tuple[list[list[_Line]], int, int]:
    """If a 'label value' pair at `rows[index]` starts a borderless two-column table whose rows are out of step: (the
    rows of the table, each its label cell and the value cells beside it, number of rows consumed, row where the walk
    ended). Otherwise ([], 0, row where the walk ended).

    Word and LibreOffice set a cell vertically centred beside a taller cell, and a label cell over two rows beside two
    values ('Embeddings' beside 'all-MiniLM-L6-v2' and 'E5-base-v2'). Its label then sits between two value lines, or a
    value line has no label beside it, and the group of pairs broke into pieces of one to three rows, each turned down
    because the value column went on above or below it; pdfminer had read the whole label column before the value
    column, so every label came before every value (txtai's document.pdf). The lines of each column are taken into cells
    at the line spacing inside a cell (`_BAND_CELL_GAP_RATIO`), and a label cell takes the value cells beside it, top to
    bottom; a value cell with no label beside it belongs to the row above, as the cell of a label over two rows, unless
    the label under it is in the middle of a run of values starting at it (a centred label over several rows,
    `_centred_from`), when the group is not taken and the lines are read as before it (Pinned by:
    test_pdf_label_value_rows.py::TestRowsOutOfStep).

    Taken only where the ordinary pairs cannot read it: two or more pairs at one height and at least one row out of
    step, or a label at the top of a cell over two rows (every row in step, the second value a cell of its own beside no
    label: the pairs give it to a short label only), or a label cell of two lines or more beside a value (the pairs took
    its second line for a label with no value), so that a group of pairs at one height is read as before. The first
    label holds a word (a column of numbers beside text numbers its lines). Every line of the walk is in one of the two
    columns at one size; the two lines of each pair at one height start their cells (evenly spaced lines, or rows set
    without space between them, do not); a value cell is beside one label cell at most, and a label takes one value cell
    with no label beside it at most (a label over two rows; a list of points beside paragraphs gave each point the
    paragraphs under it); value cells under the last label are not of the table; most value lines are at most half the
    page wide and the columns are close (as `_label_value_rows`, `_stands_apart`); and the value column does not go on
    right above or below the group (two columns of text, or a note under a form). A row right above whose two lines sit
    over the two columns is the header of the table (`_band_header`)."""
    label, value = rows[index]
    # The label ends before the value column, apart from it: lines of no width at one place (text drawn hidden, where a
    # pair's two lines both start at the value column) are not two columns
    if not _has_word(label.text) or label.x1 >= value.x0 or value.x0 - label.x0 <= _TABLE_ROW_TOLERANCE:
        return [], 0, index + 1
    end = _band_walk(rows, index, label, value, max_label)
    lines = [line for row in islice(rows, index, end) for line in row]
    cells = _band_cells(rows, index, end, lines, value.x0)
    if cells is None:
        return [], 0, end
    group = [[*left, *(line for cell in beside for line in cell)] for left, beside in cells]
    values = [line for line in lines if abs(line.x0 - value.x0) <= _TABLE_ROW_TOLERANCE]
    narrow = sum(1 for line in values if line.x1 - line.x0 <= max_label * _VALUE_MAX_RATIO)
    labels = [line for line in lines if abs(line.x0 - value.x0) > _TABLE_ROW_TOLERANCE]
    if narrow < 2 or narrow <= len(values) - narrow or value.x0 - max(line.x1 for line in labels) > page_width * _LABEL_GAP_RATIO:
        return [], 0, end
    header = _band_header(rows, index, label, value, before)
    whole = [header, *group] if header else group
    taken = {id(line) for row in group for line in row}
    last = max(position for position in range(index, end) if any(id(line) in taken for line in rows[position]))
    top, bottom = min(line.top for line in whole[0]), max(line.top for line in whole[-1]) + label.size
    if _column_goes_on(rows, (top, bottom, label.size), index - (2 if header else 1), last + 1, value.x0):
        return [], 0, end
    return whole, last + 1 - index, end


def _column_goes_on(rows: list[list[_Line]], span: tuple[float, float, float], above: int, below: int, column: float) -> bool:
    """Whether a row near the group (`span`: its top, its bottom and the size of its lines; a row is near when it is at
    most 2.5 lines away, as `_near`), going up from `rows[above]` or down from `rows[below]`, has a line at the value
    column `column`: the value column goes on above or below the group, a column of text beside a column of short lines.
    The rows passed on the way may hold only labels: a list of points on the left of a flyer, whose next point stood
    between the group and the heading over the text on the right (Pinned by:
    test_pdf_label_value_rows.py::TestRowsOutOfStep::test_a_column_of_text_beside_a_list_of_points_is_not_a_table).

    Rows are measured by their tops, which rise down the page, and the bottom of the group by the top of its last line:
    a bottom far below its line (a glyph box of no sense) made every row under the group near, and each group scanned
    the page to its end."""
    top, bottom, size = span
    for position, step in ((above, -1), (below, 1)):
        # the space between the row and the group, a row's bottom taken one line under its top
        while 0 <= position < len(rows) and (top - rows[position][0].top - size if step < 0 else rows[position][0].top - bottom) <= size * 2.5:
            if any(abs(line.x0 - column) <= _TABLE_ROW_TOLERANCE for line in rows[position]):
                return True
            position += step
    return False


def _band_walk(rows: list[list[_Line]], index: int, label: _Line, value: _Line, max_label: float) -> int:
    """The row where the walk of `_banded_label_rows` down from the pair `label value` ends: the first row more than 2.5
    lines below the one above it, or with a line that is not of the two columns at the size of the pair (a label line
    starts at the label's left edge, ends before the value column and is no wider than a table cell; a value line
    starts at the value column; a line whose bottom is above its top, a glyph box of no sense, is of neither)."""
    def of_the_columns(line: _Line) -> bool:
        return abs(line.size - label.size) <= 0.5 and line.bottom >= line.top and (
            abs(line.x0 - value.x0) <= _TABLE_ROW_TOLERANCE
            or (abs(line.x0 - label.x0) <= _TABLE_ROW_TOLERANCE and line.x1 < value.x0 and line.x1 - line.x0 <= max_label))

    end = index
    while end < len(rows):
        row = rows[end]
        if end > index and row[0].top - max(line.bottom for line in rows[end - 1]) > row[0].height * 2.5:
            break
        if not all(of_the_columns(line) for line in row):
            break
        end += 1
    return end


def _band_cells(rows: list[list[_Line]], index: int, end: int, lines: list[_Line],
                column: float) -> list[tuple[list[_Line], list[list[_Line]]]] | None:
    """The rows of `_banded_label_rows` from the lines of its walk (`rows[index:end]`, value column at `column`): each
    label cell with the value cells beside it, or None when the lines are not such a table. Label cells after the last
    value are left out of it."""
    labels = sorted((line for line in lines if abs(line.x0 - column) > _TABLE_ROW_TOLERANCE), key=lambda line: line.top)
    values = sorted((line for line in lines if abs(line.x0 - column) <= _TABLE_ROW_TOLERANCE), key=lambda line: line.top)
    gaps = [lower.top - upper.bottom for side in (labels, values) for upper, lower in zip(side, side[1:], strict=False)]
    if not labels or not values or not gaps:
        return None
    split = max(min(gaps), 0.0) + labels[0].size * _BAND_CELL_GAP_RATIO
    label_cells, value_cells = _cells_at(labels, split), _cells_at(values, split)
    # A label and a value at one height start their row: a line of such a pair inside a cell means the cells are not
    # those of the table — evenly spaced lines, where one cell would hold two pairs, or rows set without space between
    # them, where the last line of a value went into the cell of the next row's value (a safety data sheet: 'The
    # Hazardous Waste Regulations 2005' under 'Approved Codes of Practice'). A table with no value of two lines, its label
    # over two rows centred between its values, is lost so too: taking each line as a cell of its own read it, and read
    # as well a list at one and a half times the spacing of the text beside it, and notes in a margin (Pinned by:
    # test_pdf_label_value_rows.py::TestRowsOutOfStep::test_evenly_spaced_lines_beside_lines_between_them_are_not_a_table)
    starts = {id(cell[0]) for cell in [*label_cells, *value_cells]}
    if any(len(row) == 2 and abs(row[0].top - row[1].top) <= _TABLE_ROW_TOLERANCE and not all(id(line) in starts for line in row)
           for row in islice(rows, index, end)):
        return None
    beside: list[list[list[_Line]]] = [[] for _ in label_cells]
    # The cells of a column follow one another down the page, their tops and bottoms rising: the label cells beside a
    # value cell are found by halving, not by trying each (a table of thousands of rows). Each label cell starts under
    # the last line of the one above (`_cells_at`), and no line of the walk has its bottom above its top (`_band_walk`),
    # so the bottom of each cell's last line is under that of the cell above
    tops, bottoms = [left[0].top for left in label_cells], [left[-1].bottom for left in label_cells]
    spanned = set()  # the label cells that took a value with no label beside it
    ends = [cell[-1].bottom for cell in value_cells]
    for number, cell in enumerate(value_cells):
        if cell[0].top > bottoms[-1]:
            break  # under the last label: not of the table, and `_column_goes_on` sees the column going on
        first = bisect_right(bottoms, cell[0].top)  # the first label cell reaching below the value cell's top
        over = [place for place in range(first, min(first + 2, len(label_cells))) if tops[place] < cell[-1].bottom]
        if not over:  # the second value of a label over two rows: the row above, only once (a label over two rows)
            over = [place for place in [bisect_left(tops, cell[0].top) - 1] if place >= 0 and place not in spanned]
            if over and _centred_from(label_cells, over[0] + 1, ends, number, cell[0].top):
                return None
            spanned.update(over)
        if len(over) != 1:
            return None  # beside two labels, above every label, or a third value beside a label over two rows
        beside[over[0]].append(cell)
    while label_cells and not beside[len(label_cells) - 1]:
        label_cells.pop()
    in_step = [abs(left[0].top - cells[0][0].top) <= _TABLE_ROW_TOLERANCE for left, cells in zip(label_cells, beside, strict=False) if cells]
    # Not two pairs at one height, or nothing out of step and no label over two rows: the ordinary pairs read it. A label
    # at the top of a cell over two rows, every row in step, they read only when the label is short (`_short_label`):
    # the second value is a cell of its own and broke their group, and every label came before every value. Nor do they
    # read a label of two lines beside a value of fewer (`_wrapped_label`)
    rows_found = list(zip(label_cells, beside, strict=False))
    if sum(in_step) < 2 or (all(in_step) and not spanned and not _wrapped_label(rows_found)):
        return None
    return rows_found


def _wrapped_label(rows: list[tuple[list[_Line], list[list[_Line]]]]) -> bool:
    """Whether a group of 'label value' cells, every row in step, holds a label of two lines or more beside one value cell
    of fewer lines, other than in its last row, and no label beside more than two value cells. The ordinary pairs took the
    second line of such a label, alone in its row, for a label with no value, and the value stood between the two lines
    ('Large Language Flan T5 XL' over 'Model'; 'Responsible for Uwe Knieß' over 'the content:').

    Not the last row: a note at line spacing under the last label ('* Required fields' under 'Phone') is the same lines
    as a label of two lines there, and its value went after the note. Not a label beside several value cells: two
    columns of short lines whose left paragraphs each start level with a right line gave labels of up to ten lines
    (Pinned by: test_pdf_label_value_rows.py::TestRowsOutOfStep::test_a_label_of_two_lines_is_taken_with_every_row_in_step)."""
    return (any(len(left) >= 2 and len(cells) == 1 and len(cells[0]) < len(left) for left, cells in rows[:-1])
            and not any(len(cells) > 2 for _, cells in rows))


def _centred_from(label_cells: list[list[_Line]], place: int, ends: list[float], number: int, top: float) -> bool:
    """Whether the label cell `label_cells[place]` is in the middle of a run of value cells that starts at the value cell
    `number` (its top `top`; `ends`, the bottoms of the value cells, rising) and reaches beside no label under it: the
    value is then as well the first of a label cell over several rows set vertically centred as the second row of
    the label above, and `_band_cells` takes no group.

    A label over three rows, centred, stands level with its middle value, and its first value went to the label above
    ('Summarization DistilBART / Flan T5 XL'), a row that is not in the document. The lines are those of a label level
    with that value under a row whose label cell is empty (txtai's document.pdf has such rows): no rule on the lines
    tells the two apart, so the lines are read as they were before `_banded_label_rows` (Pinned by:
    test_pdf_label_value_rows.py::TestCentredLabelsOverManyRows)."""
    if place >= len(label_cells):
        return False
    label = label_cells[place]
    need = label[0].top + label[-1].bottom - top  # the bottom of a run from `top` whose middle is the label's
    end = bisect_left(ends, need - 2 * _TABLE_ROW_TOLERANCE, number)
    if end == len(ends) or ends[end] > need + 2 * _TABLE_ROW_TOLERANCE:
        return False
    return place + 1 == len(label_cells) or ends[end] <= label_cells[place + 1][0].top + _TABLE_ROW_TOLERANCE


def _cells_at(lines: list[_Line], split: float) -> list[list[_Line]]:
    """The lines of one column (top to bottom) taken into cells: a line more than `split` below the one above starts a cell."""
    cells: list[list[_Line]] = []
    for line in lines:
        if cells and line.top - cells[-1][-1].bottom <= split:
            cells[-1].append(line)
        else:
            cells.append([line])
    return cells


def _band_header(rows: list[list[_Line]], index: int, label: _Line, value: _Line, before: list[_Line]) -> list[_Line]:
    """The header row right above a group of `_banded_label_rows` whose first pair is `label value`, or []: two lines at
    one height and the size of the pair, the first over the label column (between its left edge and the value column),
    the second at or right of the value column's left edge, and neither taken already (`before`, the last row found). The heads
    'Component' and 'Model(s)' are centred over their columns, and stood alone as two headings."""
    if index == 0:
        return []
    row = rows[index - 1]
    if len(row) != 2 or any(line is found for line in row for found in before) or not _near([[label, value]], row):
        return []
    first, second = row
    return row if (abs(first.top - second.top) <= _TABLE_ROW_TOLERANCE
                   and all(abs(line.size - label.size) <= 0.5 for line in row)
                   and first.x0 >= label.x0 - _TABLE_ROW_TOLERANCE and first.x1 < value.x0
                   and value.x0 - _TABLE_ROW_TOLERANCE <= second.x0) else []


def _row_split(row: list[_Line], column: float, size: float, max_label: float) -> tuple[list[_Line], list[_Line]]:
    """The value lines (at the value column `column`, of size `size`) and the label lines of a row, as
    `_centered_label_rows` takes them."""
    value = [line for line in row if abs(line.x0 - column) <= _TABLE_ROW_TOLERANCE and abs(line.size - size) <= 0.5]
    label = [line for line in row if line.x1 < column and len(line.text.replace(" ", "")) >= 2 and abs(line.size - size) <= 0.5
             and _short_label([line], max_label) and not _LINE_NUMBER_LABEL.match(line.text)]
    return value, label


# What the walk of `_centered_label_rows` collects from a place on: (number of labels, first label, smallest and largest
# label left edge, whether every label left edge is finite, whether two consecutive labels touch)
_NO_LABELS = (0, None, math.inf, -math.inf, True, False)


def _may_hold_labels(rows: list[list[_Line]], index: int, column: float, size: float, max_label: float, reach: dict) -> bool:
    """False when the walk of `_centered_label_rows` down from `rows[index]` (value column `column`, size `size`) is sure
    to end in no group: it collects fewer than two labels, labels whose left edges differ by more than
    `_TABLE_ROW_TOLERANCE`, or two labels touching at line spacing — the first tests after the walk, which return no group.
    True otherwise (the walk is then done in full).

    The walk from each row of a long paragraph (one value column) or of a column of short lines went on to its end, so
    the rows were walked again for every row: 15 seconds of own time for a paragraph of 6,000 lines (Pinned by:
    test_pdf_label_value_rows.py::TestLongRunsOfLinesForCentredLabels). What is collected from each place on is kept in
    `reach` per (column, size, place) — the walk reaches a place from the row above the same way whatever row it started
    from — so the rows are walked once per value column."""
    def split(position: int) -> tuple[bool, list[_Line]]:  # whether the walk stops at this row, and its label
        value, label = _row_split(rows[position], column, size, max_label)
        return len(value) > 1 or len(label) > 1 or len(value) + len(label) != len(rows[position]), label

    def joined(label: list[_Line], after: tuple) -> tuple:  # a row's label in front of what follows it
        if not label:
            return after
        line = label[0]
        count, first, low, high, finite, touching = after
        return (count + 1, line, min(low, line.x0), max(high, line.x0), finite and math.isfinite(line.x0),
                touching or (first is not None and first.top - line.bottom < line.height))

    stops, label = split(index)
    if stops:
        return False
    known = reach.setdefault((column, size), {})
    path: list[tuple[int, list[_Line]]] = []
    position, after = index + 1, _NO_LABELS
    while position < len(rows):
        if position in known:
            after = known[position]
            break
        row = rows[position]
        if row[0].top - max(line.bottom for line in rows[position - 1]) > row[0].height * 2.5:
            break
        stops, row_label = split(position)
        if stops:
            break
        path.append((position, row_label))
        position += 1
    for place, row_label in reversed(path):
        after = joined(row_label, after)
        known[place] = after
    count, first, low, high, finite, touching = joined(label, after)
    if count < 2 or touching:
        return False
    return not finite or (high - first.x0 <= _TABLE_ROW_TOLERANCE and first.x0 - low <= _TABLE_ROW_TOLERANCE)


def _without_left_block(rows: list[list[_Line]], index: int, max_label: float, page_width: float,
                        distinct: bool = False) -> list[list[_Line]] | None:
    """The group of 'label value' rows found again from the rows with the lines of another column removed — lines that
    end to the left of the label column of the last two fragments (a label-value pair) of `rows[index]` (wrapped value
    lines attached). None if neither this row nor the row right below has such a line, or no group forms.

    When the first line of the left block is at the same height as the first pair, that row has three fragments and
    could not start as a pair (Pinned by: test_pdf_label_value_rows.py::
    TestLabelValueRowsBesideAnotherBlock::test_pairs_whose_first_rows_line_up_with_the_left_block_stay_paired). In that
    case, if every row of the group has a left line, it is a three-column layout rather than a left block, so the
    result is None (test_rows_of_three_short_columns_are_not_split_into_a_pair_and_a_left_line in the same class).

    With `distinct` (no line is in two rows) only the rows the group and the tests around it read are taken without the
    other column's lines (`_rows_kept_around`), with the same result as taking every row of the page: taken for every row
    where the pairs break off, a page of 8,000 rows of three short lines took 12 seconds here (Pinned by:
    test_pdf_label_value_rows.py::TestLabelValueRowsBesideAnotherBlock::test_rows_around_the_group_give_the_same_groups).
    """
    if len(rows[index]) < 2:
        return None
    label = rows[index][-2]

    def kept(row: list[_Line]) -> list[_Line]:
        return [line for line in row if line.x1 > label.x0 - _TABLE_ROW_TOLERANCE]

    if len(kept(rows[index])) != 2 or index + 1 >= len(rows):
        return None
    if len(kept(rows[index])) == len(rows[index]) and len(kept(rows[index + 1])) == len(rows[index + 1]):
        return None
    if distinct:
        return _rows_kept_around(rows, index, kept, max_label, page_width)
    view = [row for row in map(kept, rows) if row]
    # The label is not always the first line left in its row: an edge that is not a number (NaN) drops it from its own row, and
    # `next` without a default raised StopIteration (Pinned by: test_pdf_label_value_rows.py::TestLabelWithAnEdgeThatIsNotANumber)
    start = next((position for position, row in enumerate(view) if row[0] is label), None)
    if start is None or not _pairs_with([], view[start], max_label):
        return None
    run = _label_value_run(view, start, max_label)
    widths = [row[1].x1 - row[1].x0 for row in run if len(row) == 2]
    narrow = sum(1 for width in widths if width <= max_label * _VALUE_MAX_RATIO)
    if narrow < 2 or narrow <= len(widths) - narrow or not _stands_apart(view, start, run, page_width):
        return None
    sides = {id(line): len(row) > len(kept(row)) for row in rows for line in row}  # Line → whether its row has a left line
    if len(rows[index]) > 2 and all(sides[id(row[0])] for row in run):
        return None
    return _with_wrapped_values(run)


def _rows_kept_around(rows: list[list[_Line]], index: int, kept: Callable[[list[_Line]], list[_Line]], max_label: float,
                      page_width: float) -> list[list[_Line]] | None:
    """`_without_left_block` from the point where it takes the other column's lines out of the rows, when no line is in
    two rows: the label then starts no other row, and its group and the tests around it read only the nearest row above
    that keeps a line, the rows of the group and two more, and down to the first row overlapping the value column when the
    group ends in a wrapped value line. Those rows are taken (`kept`), twice as many again until they reach that far."""
    own = kept(rows[index])
    if own[0] is not rows[index][-2] or not _pairs_with([], own, max_label):
        return None
    view: list[list[_Line]] = []
    sources: list[int] = []  # the place in `rows` of each row of `view`
    for position in range(index - 1, -1, -1):
        row = kept(rows[position])
        if row:
            view, sources = [row], [position]
            break
    start = len(view)
    view.append(own)
    sources.append(index)
    following = index + 1  # the next row of `rows` to take

    def take() -> None:
        nonlocal following
        row = kept(rows[following])
        if row:
            view.append(row)
            sources.append(following)
        following += 1

    wanted = 16
    while True:
        while following < len(rows) and len(view) - start < wanted:
            take()
        run = _label_value_run(view, start, max_label)
        if following >= len(rows) or start + len(run) + 1 < len(view):  # the group's last tests read rows that are there
            break
        wanted *= 2
    widths = [row[1].x1 - row[1].x0 for row in run if len(row) == 2]
    narrow = sum(1 for width in widths if width <= max_label * _VALUE_MAX_RATIO)
    if narrow < 2 or narrow <= len(widths) - narrow:
        return None
    if len(run[-1]) == 1 and run[-1][0].x0 > run[0][1].x0 - _TABLE_ROW_TOLERANCE:  # `_stands_apart` looks further down
        overlaps = _overlaps_value_column(run)
        checked = start + len(run)
        while True:
            if checked < len(view):
                if overlaps(view[checked]):
                    break
                checked += 1
            elif following < len(rows):
                take()
            else:
                break
    if not _stands_apart(view, start, run, page_width):
        return None
    if len(rows[index]) > 2 and all(len(rows[sources[start + offset]]) > len(row) for offset, row in enumerate(run)):
        return None
    return _with_wrapped_values(run)


def _overlaps_value_column(run: list[list[_Line]]) -> Callable[[list[_Line]], bool]:
    """Whether a row has a line overlapping the value column of a group of 'label value' rows horizontally, from the
    column's left edge to the widest value end (`_stands_apart`)."""
    column = run[0][1]
    right = max(row[1].x1 for row in run if len(row) == 2)
    return lambda row: any(line.x0 < right and column.x0 < line.x1 for line in row)


def _label_value_run(rows: list[list[_Line]], index: int, max_label: float) -> list[list[_Line]]:
    """The group of 'label value' rows continuing downwards from `rows[index]` (a label-value pair): pairs in the same
    two columns (`_pairs_with`), wrapped value lines (`_wraps_value`), and label rows without a value between pairs
    (`_is_empty_value_row`). A group that has accepted a wrapped value line accepts further pairs only with a short label."""
    def pairs(run: list[list[_Line]], row: list[_Line], wrapped: bool) -> bool:
        return _pairs_with(run, row, max_label, indented=numeric) and (_short_label(row, max_label) or not wrapped)

    def wraps(row: list[_Line]) -> bool:  # what `row` adds to `_has_wrapped_value` of the group (judged against the first row)
        return _has_wrapped_value([run[0], row])

    run = [rows[index]]
    # Whether every value taken so far is a number: only then are indented items taken (`_pairs_with`). A group that took
    # indented items and then wide values was refused for them and searched again from each of its rows, which took time
    # with the square of the rows (Pinned by: test_pdf_label_value_rows.py::TestIndentedItemsOfAStatement::
    # test_indented_items_among_wide_values_take_linear_time)
    numeric = _is_number(rows[index][1].text)
    # What `_wraps_value` needs of the pairs of the group (whether all labels are short, the first value, the widest value
    # end), carried along as rows are added like `wrapped` below — gathered from the whole group for every line, a group
    # of thousands of wrapped value lines took time with the square of its rows (Pinned by:
    # test_pdf_label_value_rows.py::TestLongRunsOfLinesForCentredLabels)
    summary = (_short_label(run[0], max_label), run[0][1], run[0][1].x1)

    def added(row: list[_Line]) -> None:
        nonlocal summary, numeric
        if len(row) == 2:
            numeric = numeric and _is_number(row[1].text)
            short, first, widest = summary
            summary = (short and _short_label(row, max_label), first, row[1].x1 if row[1].x1 > widest else widest)

    # `_has_wrapped_value(run)`, carried along as rows are added. Asked of the whole group again for every pair with a long
    # label, a group of many such pairs took time with the square of its rows, and with the cube when it is then discarded
    # for its wide values and built again from each of its rows (Pinned by: test_audit_pdf_tail.py::
    # TestManyPairsWithLongLabels).
    wrapped = _has_wrapped_value(run)

    while index + len(run) < len(rows):
        row = rows[index + len(run)]
        if pairs(run, row, wrapped) or _wraps_value(run, row, max_label, summary):
            run.append(row)
            added(row)
            wrapped = wrapped or wraps(row)
        elif (index + len(run) + 1 < len(rows) and _is_empty_value_row(run, row, max_label)
              and pairs([run[0], row], rows[index + len(run) + 1], wrapped or wraps(row))):  # (only the first and last rows count)
            wrapped = wrapped or wraps(row) or wraps(rows[index + len(run) + 1])
            following = rows[index + len(run) + 1]
            run += [row, following]
            added(row)
            added(following)
        else:
            break
    return run


def _stands_apart(rows: list[list[_Line]], index: int, run: list[list[_Line]], page_width: float) -> bool:
    """Whether the group of 'label value' rows from `rows[index]` (`run`) stands alone, with no value column continuing
    above or below, and its two columns are close (a column of right-aligned numeric values, or a group where a pair
    follows again after a wrapped value line, may be far apart)."""
    neighbors = [rows[position] for position in (index - 1, index + len(run)) if 0 <= position < len(rows)]
    column = run[0][1]
    if len(run[-1]) == 1 and run[-1][0].x0 > column.x0 - _TABLE_ROW_TOLERANCE:
        # A group ending in a wrapped value line looks at the next line that overlaps the value column horizontally. In
        # a two-column layout a right-column line, where the left-column paragraph has ended, comes in as a wrapped
        # value line, and the right column continues below it too (left-column subheading rows are skipped).
        overlaps = _overlaps_value_column(run)
        below = next((row for row in islice(rows, index + len(run), None) if overlaps(row)), None)
        neighbors += [below] if below is not None else []
    # A column of numbers is not the right column of two columns of text: a short line above or below it in the value
    # column is its header or its unit ('cmolc/kg' under 'CEC of pure colloid'), not the text going on (Pinned by:
    # test_pdf_label_value_rows.py::TestNumbersUnderAHeader)
    # Labels that are words: the tick labels of a chart's two axes are numbers beside numbers
    pairs = [row for row in run if len(row) == 2]
    numbers = len(pairs) >= _NUMBER_ROWS_MIN and all(
        _FAR_VALUE.match(value.text.replace(" ", "")) and _has_word(label.text) for label, value in pairs)
    short = page_width * _TABLE_CELL_MAX_RATIO
    if any(_near(run, row) and any(abs(line.x0 - column.x0) <= _TABLE_ROW_TOLERANCE and not (numbers and line.x1 - line.x0 <= short)
                                   for line in row) for row in neighbors):
        return False

    # If a 'label value' row follows again after a line where only the value wrapped, it is a table with row structure
    # (in two side-by-side text boxes the left line is never empty). Joined even when the columns are far apart —
    # LibreOffice splits the column widths of a borderless two-column table in half, leaving label and value 30% of
    # the page width apart.
    wrapped = any(len(row) == 1 and len(later) == 2 and abs(later[1].x0 - row[0].x0) <= _TABLE_ROW_TOLERANCE
                  for position, row in enumerate(run) for later in run[position + 1:position + 2])
    return (column.x0 - max(row[0].x1 for row in run if len(row) == 2) <= page_width * _LABEL_GAP_RATIO
            or _right_aligned_numbers(run) or wrapped)


def _wraps_value(run: list[list[_Line]], row: list[_Line], max_label: float,
                 pairs: tuple[bool, _Line, float] | None = None) -> bool:
    """Whether `row` is a line wrapped from the last value of a group of 'label value' rows (`run`): a single fragment
    shares the left edge of the value column, is attached to the value line right above at the line spacing inside a
    cell (`_VALUE_WRAP_GAP_RATIO`), has the same size, and does not reach further right than the group's value column.
    The labels of the group must all be short (`_WRAP_LABEL_RATIO`) — in two-column text made of short lines, a
    right-column line where the left-column paragraph had ended came in as a wrapped value line and the two columns
    were joined row by row (generated two-column document).

    A line smaller than the value line above (down to `_VALUE_WRAP_MIN_SIZE_RATIO`) is also accepted, and such a line
    may reach further right than the value column — in a programme schedule the small print '한국제조혁신협회 회장
    김혁신' under '개회사' was not accepted as a wrapped line, so all the times were read before all the sessions
    (Pinned by: test_pdf_label_value_rows.py::TestShortLabelsWithLongerValues::
    test_program_schedule_with_a_smaller_second_line_keeps_each_time_with_its_session). Right-column lines of two
    columns have the same size.

    In a borderless two-column table from LibreOffice or Word, the next line of a value wrapped at the cell width sat
    alone in the value column and cut the group, and the cut group was discarded because of the value-column fragment
    in the neighbouring row, so the group of labels and the group of values were split wholesale (Pinned by:
    test_pdf.py::TestFlowJoins::test_wrapped_value_lines_stay_under_their_label). A wrapped line is accepted only
    inside a group, so a right column continuing above and below (two-column layout) is still filtered out by the
    neighbouring-row condition outside the group (`_stands_apart`).
    """
    if len(row) != 1:
        return False
    line, above = row[0], run[-1][-1]
    if pairs is None:
        values = [pair[1] for pair in run if len(pair) == 2]
        pairs = (all(_short_label(pair, max_label) for pair in run if len(pair) == 2), values[0],
                 max(value.x1 for value in values))
    short, first, widest = pairs
    return (short
            and abs(line.x0 - first.x0) <= _TABLE_ROW_TOLERANCE
            and above.size * _VALUE_WRAP_MIN_SIZE_RATIO - 0.5 <= line.size <= above.size + 0.5
            and line.top - above.bottom <= above.height * _VALUE_WRAP_GAP_RATIO and line.top > above.top + above.height / 2
            and (line.x1 <= widest + line.size * 2 or line.size < above.size - 0.5))


def _short_label(row: list[_Line], max_label: float) -> bool:
    """Whether the label of a 'label value' row is short enough to accept a wrapped value line (`_WRAP_LABEL_RATIO`).
    A wider label with two words or fewer (`_LABEL_MAX_WORDS`) is accepted as well.

    '정부지원연구개발비' and '총 연구개발기간' in an R&D form exceed 15% of the page width, so when the value wrapped,
    the group of labels and the group of values were split wholesale (Pinned by:
    test_pdf_label_value_rows.py::TestLongLabelsWithWrappedValues). The left-column lines of two columns of short
    lines, which the 15% cap used to block, are body text of several words (Pinned by: test_pdf.py::TestFlowJoins::
    test_two_columns_of_short_lines_are_not_joined_through_a_line_only_on_the_right). Known accepted gap: two columns
    made of wide body lines of two words or fewer cannot be told apart.
    """
    label = row[0]
    return label.x1 - label.x0 <= max_label * _WRAP_LABEL_RATIO or len(label.text.split()) <= _LABEL_MAX_WORDS


def _has_wrapped_value(run: list[list[_Line]]) -> bool:
    """Whether a group of 'label value' rows has a wrapped value line (a fragment alone in the value column)."""
    return any(len(row) == 1 and row[0].x0 > run[0][1].x0 - _TABLE_ROW_TOLERANCE for row in run)


def _sectioned_values(run: list[list[_Line]], max_label: float) -> bool:
    """Whether the shape counts as a 'label value' group even with many wide values: there are two or more labels, all
    short (`_short_label`) and not digits only, and a pair follows again right after a line where the value wrapped —
    the label column is empty for the several lines of a value and starts again at the next item.

    In a history (date | multi-line content) or side headings (section title | body paragraph), half or more of the
    rows have a value over half the page width, so the group was discarded and all labels were read before all values
    (Pinned by: test_pdf_label_value_rows.py::TestShortLabelsWithLongerValues). A document with line numbers has
    digit-only labels and is discarded as before (test_line_numbers_beside_wide_lines_are_not_label_value_rows in the
    same class). In two columns where the lines of a narrow side column sit beside the body lines line by line, no pair
    follows again after a wrapped line.
    """
    pairs = [row for row in run if len(row) == 2]
    if len(pairs) < 2 or any(not _short_label(row, max_label) or _LINE_NUMBER_LABEL.match(row[0].text) for row in pairs):
        return False
    return any(len(row) == 1 and len(later) == 2 for row, later in zip(run, run[1:], strict=False))


def _with_wrapped_values(run: list[list[_Line]]) -> list[list[_Line]]:
    """Attach wrapped value lines (single-fragment rows) to the 'label value' row right above. Label rows without a
    value (`_is_empty_value_row`) are left as they are."""
    rows: list[list[_Line]] = []

    for row in run:
        if len(row) == 1 and rows and len(rows[-1]) >= 2 and row[0].x0 >= rows[-1][1].x0 - _TABLE_ROW_TOLERANCE:
            rows[-1] = [*rows[-1], row[0]]
        else:
            rows.append(row)
    return rows


def _right_aligned_numbers(run: list[list[_Line]]) -> bool:
    """Whether the values of a group of 'label value' rows are all numeric values (`_FAR_VALUE`: amounts, ratios,
    dates, page numbers; units such as '원' allowed) with matching right edges.

    Right-aligned amounts in a payslip, receipt or invoice are more than 20% of the page width (`_LABEL_GAP_RATIO`)
    away from the items, so the items bunched together and the amounts bunched together
    (Pinned by: test_pdf_forms_and_amounts.py::TestFarRightAmounts). The right column of two side-by-side forms or text
    boxes is not numeric values only, so it does not qualify (Deliberate — the distance condition is left as is and
    only this shape is additionally accepted, test_quality.py::
    test_pdf_side_by_side_form_xobjects_are_not_interleaved).

    The first row may be a non-numeric header ('항목 | 금액(원)') — when there are two or more numeric values below
    with the same right edge. Because of the header the whole amount column fell after the next section (Pinned by:
    test_pdf_forms_and_amounts.py::TestFarRightAmounts::
    test_amount_column_with_a_header_word_stays_beside_its_items).
    """
    values = [row[1] for row in run if len(row) == 2]
    header = (len(run[0]) == 2 and len(values) >= 3 and len(run[0][1].text) <= _HEADER_CELL_MAX_CHARS
              and not _FAR_VALUE.match(run[0][1].text.replace(" ", "")))
    numbers = values[1:] if header else values
    return all(abs(value.x1 - values[0].x1) <= _TABLE_ROW_TOLERANCE for value in values) and all(
        _FAR_VALUE.match(value.text.replace(" ", "")) for value in numbers)


def _pairs_with(run: list[list[_Line]], row: list[_Line], max_label: float, *, indented: bool = True) -> bool:
    """Whether `row` is a label-value pair and fits the same two columns right below the last row of `run` (if `run`
    is empty, only whether it is a pair).

    The label is at least two characters. An identifier printed vertically in the left margin of a paper ('arXiv:…')
    or a drop cap came out as one-character lines and was joined with the body line beside it (public paper PDF). The
    value width is not checked here but over the whole group (`_label_value_rows`) — when one long value cut the
    group, both cut halves were discarded because of the value-column fragment in the neighbouring row (Pinned by:
    test_pdf.py::TestFlowJoins::
    test_label_value_rows_with_one_value_longer_than_half_the_page_keep_the_pairs).
    """
    if len(row) != 2:
        return False
    label, value = row
    if label.x1 - label.x0 > max_label or len(label.text.replace(" ", "")) < 2 or value.x0 < label.x1:
        return False
    if not run:
        return True

    first_label, first_value = run[0]
    # Table of contents without leaders: items indented per level also belong to the same group if they have a
    # right-aligned page number. All the items were read first and then the page numbers came out bunched together
    # (Pinned by: test_pdf_toc_and_checkboxes.py::TestTableOfContentsWithoutLeaders).
    # The same holds for the amounts of a statement, whose items are indented by level too ('Income', 'Event
    # Registration', 'Total Income' over one right-aligned column of '$3,724.00'; Pinned by:
    # test_pdf_label_value_rows.py::TestIndentedItemsOfAStatement)
    indented = (indented and _is_number(value.text) and _is_number(first_value.text) and _has_word(label.text) and _has_word(first_label.text)
                and abs(value.x1 - first_value.x1) <= _TABLE_ROW_TOLERANCE
                and abs(label.x0 - first_label.x0) <= max(label.size, first_label.size) * _TOC_INDENT_RATIO)
    return (_near(run, row) and (abs(label.x0 - first_label.x0) <= _TABLE_ROW_TOLERANCE or indented)
            and (abs(value.x0 - first_value.x0) <= _TABLE_ROW_TOLERANCE
                 or abs(value.x1 - first_value.x1) <= _TABLE_ROW_TOLERANCE))


def _has_word(text: str) -> bool:
    """Whether a label holds a word: two letters, or one letter of a script that writes a word with one. Counted
    anywhere in the label, so that a word of a script whose vowel signs stand between its letters ('सारांश') counts."""
    return sum(1 for character in text if character.isalpha()) >= 2 or bool(_WORD.search(text))


def _is_number(text: str) -> bool:
    """Whether a value is a page number or an amount (`_BARE_NUMBER`, `_FAR_VALUE`)."""
    return bool(_FAR_VALUE.match(text.replace(" ", "")))  # a bare page number ('12') is one too


def _is_empty_value_row(run: list[list[_Line]], row: list[_Line], max_label: float) -> bool:
    """Whether `row` is a label row without a value right below a group of 'label value' rows (`run`): a single
    fragment shares the left edge of the label column, is at least two characters, and ends before the value column
    starts. The caller adds it to the group only when the next row is a pair again.

    The valueless '(경유)' row in the head of an official letter, '수신 / (경유) / 제목', cut the group, the pairs fell
    short of 2 rows, and the labels and values came out grouped separately
    (Pinned by: test_pdf.py::TestFlowJoins::test_label_row_with_an_empty_value_between_label_value_rows_keeps_the_pairs).
    """
    label, value = run[0]
    line = row[0]
    return (len(row) == 1 and _near(run, row) and abs(line.x0 - label.x0) <= _TABLE_ROW_TOLERANCE
            and line.x1 - line.x0 <= max_label and len(line.text.replace(" ", "")) >= 2 and line.x1 < value.x0)


def _near(run: list[list[_Line]], row: list[_Line]) -> bool:
    """Whether `row` is the row right above or below `run` (by the row spacing criterion of borderless tables)."""
    top, bottom = min(line.top for line in run[0]), max(line.bottom for line in run[-1])
    height = run[0][0].height
    return row[0].top - bottom <= height * 2.5 and top - max(line.bottom for line in row) <= height * 2.5
