"""Tables drawn with ruling lines or shading: which found tables are real, cells and merged cells, shaded rows without
rules, tables open at the sides, text wrapped inside a cell, and the highlights and glyph outlines that look like rules.
"""

from bisect import bisect_left, bisect_right, insort
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Sequence
from itertools import pairwise
import math
import re
import statistics

from pdfplumber.table import Table, TableFinder, TableSettings

from opendockit._compat import sum
from opendockit.extractors._pdf_broken_rules import _with_rows_between_breaks
from opendockit.extractors._pdf_cell_text import _cell_rows, _text_outside
from opendockit.extractors._pdf_centred_names import _with_names_on_their_rows
from opendockit.extractors._pdf_chars import _drawn_text
from opendockit.extractors._pdf_clip_tables import _clip_tables
from opendockit.extractors._pdf_drawings import _is_drawing, _is_written_grid, _stands_in, _Stroke
from opendockit.extractors._pdf_model import (
    _CAPTION_LABEL,
    _CHECKBOX_SIDE,
    _TABLE_ROW_TOLERANCE,
    _TABLE_SETTINGS,
    _BoxIndex,
    _cropped,
    _encloses,
    _inside_any,
    _page_index,
    _PointGrid,
    _region_on_page,
    _Table,
    _text_by_middle,
)
from opendockit.extractors._pdf_open_tables import _merge_split_header, _open_sided_tables, _without_parts_between_rules
from opendockit.extractors._pdf_overlapping_tables import _one_table_for_each_text
from opendockit.extractors._pdf_pdfminer import _CELL_CLIPS, _INFLATE_BUDGET
from opendockit.extractors._pdf_shaded_tables import _column_edges, _is_inner_part, _mark_filled_cells, _rule_line, _with_shaded_rows
from opendockit.extractors._pdf_striped_tables import _striped_tables
from opendockit.extractors._pdf_table_filters import _dropping_page_indexes
from opendockit.extractors._pdf_typed_ticks import _without_drawn_boxes
from opendockit.extractors._pdf_value_columns import _with_columns_of_values
from opendockit.extractors._pdf_value_rows import _with_rows_of_values
from opendockit.markdown import TableGrid, render_table
from opendockit.models import IMAGE_MARKER


# Share of the page area for a table to count as a page frame. In slide PDFs the whole page is often a frame box. A table this
# large is dropped as a frame (layout box) only when it has at most _FRAME_MAX_ROWS rows or a single column. When only the area was
# considered, a requirements table filling the page (29 rows × 6 columns) was dropped and its cell text scattered column by column
# (Pinned by: test_pdf.py::TestRuledTables::
# test_grid_filling_the_whole_page_is_a_table_not_a_page_frame, test_page_frame_split_into_two_boxes_is_still_layout).
_PAGE_FRAME_RATIO = 0.8
# In an outer table taken as a form that contains tables within a table, the maximum text length of the label cell in the same row
# as the cell holding the inner table (`_with_inner_tables`).
_NESTED_LABEL_MAX = 20
_SAME_CELL = 2.0  # points the sides of one cell may differ by in two tables found over it
_OWN_CELLS_OF_A_PART = 0.75  # of the cells of a part of a table: cells of the whole too. Of a table in a cell it is none
_LINES_ACROSS = 2  # lines of text that run over the side of a cell: one alone may be a cell too full


_FRAME_MAX_ROWS = 2


# Most crossings of horizontal and vertical ruling lines (after pdfplumber's snapping) and most pairs of them a page may have for
# its ruled tables to be looked for (`_too_many_rules`). A table of R rows × C columns has (R + 1) × (C + 1) crossings, summed
# over the tables of the page. The table finder's time grows with the square of the crossings and with how the cells are
# merged: just under the bound an empty 91 × 91 grid takes about 1 second, a filled sheet 2-3 seconds, and the costliest pages
# found (every cell merged over two rows, 1,400 rows of five cells on one page, 280 separate tables) 5-7 seconds; at 12,000
# crossings those take 8-13 seconds and an empty 150 × 150 grid (22,801) 14 seconds. The bound is the lowest round number
# that keeps the sheets seen in practice: a Gantt chart of 100 tasks × 52 weeks has 5,406 crossings and a year planner of
# 20 people × 366 days 8,096 — at 5,000 they lost their tables. A page of 800 small separate tables has 7,200 crossings and
# 5.8 million pairs (Pinned by: test_pdf_resource_limits.py::TestTooManyRules).
_MAX_RULE_CROSSINGS = 8_500
_MAX_RULE_PAIRS = 4_000_000


# Number of rows that must continue with the same boundaries in each group when splitting touching ruled tables at column
# boundaries (`_split_column_sections`).
_SECTION_MIN_ROWS = 2


# Width (pt, `_place_images_in_cells`) a picture may spill outside the cell box and still count as inside a ruled table cell. About
# the cell border thickness plus rounding.
_CELL_IMAGE_SLACK = 2.0


def _column_spans(cells: list[tuple], columns: int) -> tuple[tuple[float, float], ...]:
    """Horizontal range of each column, split at the vertical boundaries of a ruled table's cell boxes (`cells`). An empty tuple if
    the number of boundaries does not match the number of columns (`columns`)."""
    edges: list[float] = []
    for x in sorted(edge for cell in cells if cell for edge in (cell[0], cell[2])):
        if not edges or x - edges[-1] > 1.0:
            edges.append(x)
    spans = tuple(zip(edges, edges[1:], strict=False))
    return spans if len(spans) == columns else ()


class _TableLookups:
    """What `_ruled_table` and `_with_open_below` look up on the page for each table: the non-blank characters by the grid cell
    of their centre and the pictures by the grid cell of their top-left corner (`_PointGrid`), and the horizontal edges by
    their top, each built once per page the first time a table asks. Every cell holding a picture scanned all the characters
    of the page, and every cell all the pictures: a ruled grid with a picture and a label in each of 3,600 cells took 30
    seconds (Pinned by: test_pdf_images.py::TestManyPicturesInRuledCells). Every column of every table listed the page's
    horizontal edges again (pdfplumber filters them at every access of `page.horizontal_edges`) (Pinned by:
    test_pdf_shaded_tables.py::TestManySeparateShadedTables::test_open_columns_are_those_of_scanning_the_edges)."""

    def __init__(self, page: object, figures: list[tuple[float, float, float, float, float]]) -> None:
        self._page, self._figures = page, figures
        self._char_grid: _PointGrid | None = None
        self._figure_grid: _PointGrid | None = None
        self._edges: tuple[list[float], list[tuple[int, dict]]] | None = None

    def holds_figure(self, box: tuple[float, float, float, float]) -> bool:
        """Whether a picture lies in the cell box (`_in_cell`). A picture whose sides are turned inside out is always tested:
        only for the others does lying in the cell put the corner in the cell widened by `_CELL_IMAGE_SLACK`."""
        if self._figure_grid is None:
            self._figure_grid = _PointGrid(list(self._figures), lambda figure: (
                (figure[0], figure[1]) if figure[0] <= figure[2] and figure[1] <= figure[3] else (math.nan, math.nan)))
        near = self._figure_grid.within(box[0] - _CELL_IMAGE_SLACK, box[1] - _CELL_IMAGE_SLACK, box[2] + _CELL_IMAGE_SLACK,
                                        box[3] + _CELL_IMAGE_SLACK)
        return any(_in_cell(figure[:4], box) for figure in near)

    def tops(self, box: tuple[float, float, float, float]) -> list[float]:
        """The top edges of the non-blank characters whose centre lies in the cell box (`_inside_any`), sorted."""
        if self._char_grid is None:
            self._char_grid = _PointGrid([char for char in self._page.chars if char["text"].strip()], lambda char: (
                (char["x0"] + char["x1"]) / 2, (char["top"] + char["bottom"]) / 2))
        return sorted(char["top"] for char in self._char_grid.within(*box[:4]) if _inside_any(char, [box]))

    def edges_at(self, y: float) -> list[dict]:
        """The page's horizontal edges whose top lies within 1.5pt of `y`, in page order. Those are found among the edges
        with a finite top within 4pt of it: an edge that is no number away passes no such test."""
        if self._edges is None:
            ordered = sorted(((edge["top"], position, edge) for position, edge in enumerate(self._page.horizontal_edges)
                              if math.isfinite(edge["top"])), key=lambda item: item[0])
            self._edges = [top for top, _, _ in ordered], [(position, edge) for _, position, edge in ordered]
        tops, edges = self._edges
        near = edges[bisect_left(tops, y - 4.0):bisect_right(tops, y + 4.0)] if math.isfinite(y) else []
        return [edge for _, edge in sorted(near, key=lambda item: item[0]) if abs(edge["top"] - y) <= 1.5]


def _ruled_table(bbox: tuple[float, float, float, float], rows: list[list[str | None]], boxes: list[tuple],
                 text: _TableLookups, header: tuple[list[str], list[str]] | None = None) -> _Table:
    """Turns one ruled table (a result of `_real_tables`) into a `_Table`. For a cell holding a picture the line heights of the cell
    text are stored as well (`_place_images_in_cells`), from the page's characters and pictures in `text`. `header` holds
    the two rows of a two-level header merged into the top row of `rows` (`_merge_split_header`), as they were found."""
    cells = [[cell and _drawn_text(cell) for cell in row] for row in rows]
    boxes = tuple(box for box in boxes if box)
    cell_lines = {}

    for index, box in enumerate(boxes):
        if text.holds_figure(box):
            tops: list[float] = []

            for top in text.tops(box):
                if not tops or top - tops[-1] > _TABLE_ROW_TOLERANCE:
                    tops.append(top)

            cell_lines[index] = tuple(tops)
    spans, bands = _column_spans(boxes, len(cells[0])), _row_bands(boxes, len(cells))
    merges, unmerged = _merged_cells(cells, boxes, spans, bands), ()
    if header is not None and not merges:
        unmerged = (tuple(cells[0]), *(tuple(_drawn_text(cell) for cell in row) for row in header))
        whole = [list(unmerged[1]), list(unmerged[2]), *cells[1:]]
        merges = _merged_cells(whole, boxes, spans, _row_bands(boxes, len(whole)))
    return _Table(top=bbox[1], text=render_table(cells), bottom=bbox[3], x0=bbox[0], x1=bbox[2], rows=cells, spans=spans,
                  cells=boxes, bands=bands, cell_lines=cell_lines, merges=merges, unmerged_header=unmerged)


def _merged_cells(rows: list[list[str]], boxes: tuple[tuple, ...], spans: tuple[tuple[float, float], ...],
                  bands: tuple[tuple[float, float], ...]) -> tuple[tuple[int, int, int, int], ...]:
    """The cell boxes of a ruled table that cover more than one row or column, as (row, column, rows, columns) in `rows`:
    a box covers the rows and columns whose middle lies strictly inside it. Nothing when no box covers more than one
    column, and nothing when a place is covered by two boxes (a cell that holds the cells of a table inside it, a box laid
    over others), when a box covers no row or column, or when the rows are not the rows of the bands (a two-level
    header merged into one row, `_merge_split_header`, which `_ruled_table` searches again in the two rows as they were
    found; a row of a cell holding a table left out, `_cell_rows`). A place
    no box covers is written as a cell of its own.

    pdfplumber states each cell box and gives None for the places a merged cell hides, and those were written as empty
    cells: the text of a cell over three columns stood in the column its middle falls in, between empty ones, and no reader
    could tell which columns it covers ('| 15:00~15:05 | | 오프닝 영상 | |'), where DOCX, HWPX, ODF and HTML write such a
    table as HTML with its spans (Pinned by: test_pdf_table_spans.py::TestMergedCells). The places are found by bisection
    over the middles, and a place is visited once: a box over a place already taken ends the search."""
    if not spans or not bands or len(bands) != len(rows) or any(len(row) != len(spans) for row in rows):
        return ()
    row_middles = [(top + bottom) / 2 for top, bottom in bands]
    column_middles = [(left + right) / 2 for left, right in spans]
    if not all(map(math.isfinite, [*row_middles, *column_middles])):
        return ()
    taken: set[tuple[int, int]] = set()
    merged: list[tuple[int, int, int, int]] = []
    for x0, top, x1, bottom in boxes:
        first_row, end_row = bisect_right(row_middles, top), bisect_left(row_middles, bottom)
        first_column, end_column = bisect_right(column_middles, x0), bisect_left(column_middles, x1)
        if first_row >= end_row or first_column >= end_column:
            return ()  # a box over no middle, or one that is no number
        for row in range(first_row, end_row):
            for column in range(first_column, end_column):
                if (row, column) in taken:
                    return ()
                taken.add((row, column))
        if end_row - first_row > 1 or end_column - first_column > 1:
            merged.append((first_row, first_column, end_row - first_row, end_column - first_column))
    return tuple(merged) if any(columns > 1 for _, _, _, columns in merged) else ()


def _spanned_text(table: _Table) -> str:
    """The text of the table as it is written: with the spans of its merged cells (`merges`) when one still covers more
    than one column once the empty rows and columns are left out — HTML, as `TableGrid` writes a table of any format with
    such a cell — and otherwise `text`, the table as it was written before.

    The spans are kept only while the rows are the rows they were found in: same count, same width, and every place a
    merged cell covers empty or, in the first column of a cell over several rows, the copy of its text `_cell_rows` put
    there (its text from before a picture was put in its first place, `_without_pictures`). Any other text there would
    be hidden by the span, so the table is written as before; and so it is when a step after the search wrote the rows
    again — a header carried over to a table continued from the previous page, which
    clears `merges`, one read from the right (`from_the_right`) — and when the rows are no longer as many as the bands
    found with them. A table continued from the previous page with the same columns (`continued`) keeps its spans: the
    text of an open cell carried into its top rows (`_carry_open_cells`) is, where a cell over rows covers them, that
    cell's copy, which the check above takes, and its top row is a title only by the rule its Markdown follows
    (`_merged_title`). A table read from the tags of a tagged PDF (`stated`) has the spans its tree states
    (`_pdf_tagged_tables._trusted_cells`), and no cell boxes or bands to hold them to: its rows are as wide as each other
    as they were built. The table is written as before too when the drawing would leave out rows for the
    conversion's grid budget (`TableGrid.omitted_rows`): `text` holds them, and nothing would say they are gone. A
    table whose two-level header was merged into one row (`unmerged_header`) is written from the two rows as they were
    found, while its top row is still the one merged and it is not continued from the previous page: '문의 1월 | 문의 2월'
    stood for a header the other formats write with '문의' over the two columns of '1월' and '2월', and the merged row
    stays its Markdown (Pinned by: test_pdf_table_spans.py::TestTwoLevelHeaders). The header of a table without a grid
    that names groups of columns is written the same way (`_pdf_group_headers`). Known accepted gaps: those ruled tables,
    and the rows under the header of a borderless table, keep the place of a merged cell's text in the column its middle
    falls in."""
    rows, bands = table.rows, table.bands
    # a table without a grid whose header was read with its groups (`_pdf_group_headers`): no boxes to hold the spans to
    free = bool(table.unmerged_header) and not table.cells
    if not table.merges or table.from_the_right or not rows:
        return table.text
    if table.unmerged_header:
        if table.continued or tuple(rows[0]) != table.unmerged_header[0]:
            return table.text
        rows = [list(row) for row in table.unmerged_header[1:]] + rows[1:]
        bands = _row_bands(table.cells, len(rows))
    width = len(rows[0]) if table.stated else len(table.spans)
    if any(len(row) != width for row in rows):
        return table.text
    if not free and not table.stated and (len(bands) != len(rows) or not all(math.isfinite(edge) for band in bands for edge in band)):
        return table.text
    starts: dict[tuple[int, int], tuple[int, int]] = {}
    covered: set[tuple[int, int]] = set()
    for row, column, row_span, column_span in table.merges:
        if row + row_span > len(rows) or column + column_span > width:
            return table.text
        first = rows[row][column] or ""
        copied = _without_pictures(first)
        for below in range(row, row + row_span):
            for right in range(column, column + column_span):
                if (below, right) == (row, column):
                    continue
                text = rows[below][right] or ""
                if text.strip() and not (right == column and text in (first, copied)):
                    return table.text
                covered.add((below, right))
        starts[row, column] = (row_span, column_span)
    grid = TableGrid()
    for row, cells in enumerate(rows):
        for column, text in enumerate(cells):
            if (row, column) not in covered:
                row_span, column_span = starts.get((row, column), (1, 1))
                # the lines of a cell of a table without a grid were joined with <br>, which the grid would write as text
                text = (text or "").replace("<br>", "\n") if free else text or ""
                grid.place(row, column, text, row_span=row_span, col_span=column_span)
    html = grid.spanning_html(titles=(1 if _merged_title(rows, table.merges) else 0) if table.continued else None)
    return html if html is not None and not grid.omitted_rows() else table.text


def _without_pictures(text: str) -> str:
    """Cell text without the lines a picture placeholder was put in as (`_pdf_paragraphs._with_pictures`): the text the
    rows under the first of a cell over rows hold, copied there before its picture went into the first (`_cell_rows`).
    With them taken for text of their own, a table holding a picture in a cell over rows was written without its spans
    (Pinned by: test_pdf_table_spans.py::TestPicturesInMergedCells)."""
    return "\n".join(line for line in text.split("\n") if not IMAGE_MARKER.fullmatch(line))


def _merged_title(rows: list[list[str]], merges: tuple[tuple[int, int, int, int], ...]) -> bool:
    """Whether the top row of a table continued from the previous page is a title: one cell holds text, and every other
    column that holds text anywhere is covered there by a merged cell — the rule `_pdf_paragraphs._table_text` writes such a
    table by (`merged_titles_only`), which takes no row under it for a title. The piece of a row split at the end of the
    page is one cell with text among empty ones, and taken for a title it became a paragraph above the table (Pinned by:
    test_pdf_table_spans.py::TestContinuedTables::test_the_piece_of_a_row_split_at_the_page_end_is_no_title)."""
    filled = [column for column, text in enumerate(rows[0]) if (text or "").strip()]
    if len(filled) != 1:
        return False
    covered = {column for row, start, height, width in merges if row == 0
               for column in range(start, start + width) if column != start}
    used = {column for row in rows for column, text in enumerate(row) if (text or "").strip()}
    return all(column in covered for column in used - set(filled))


def _with_open_below(table: _Table, lookups: _TableLookups) -> _Table:
    """The table with those of its columns put in `open_below` whose bottom cell has, at its bottom edge, a horizontal ruling line
    over less than 80% of the cell width (modified in place). Measuring at each column's own bottom cell keeps the other columns
    from being seen as open in a table that `_closed_at_the_bottom` closed by extending only the merged-cell column down to the end
    of its text (if every column is open it is a split row, `_carry_open_cells`). The page's horizontal edges come from
    `lookups`."""
    open_columns = []

    for column, (x0, x1) in enumerate(table.spans):
        bottom = max((box[3] for box in table.cells if box[0] < (x0 + x1) / 2 < box[2]), default=table.bottom)
        edges = lookups.edges_at(bottom)
        covered = sum(max(0.0, min(edge["x1"], x1) - max(edge["x0"], x0)) for edge in edges)
        if x1 > x0 and covered < (x1 - x0) * 0.8:
            open_columns.append(column)
    table.open_below = tuple(open_columns)
    return table


def _in_cell(box: tuple[float, float, float, float], cell: tuple[float, float, float, float]) -> bool:
    """Whether the box (x0, top, x1, bottom) lies inside the cell box (it may spill out by `_CELL_IMAGE_SLACK`)."""
    return (cell[0] - _CELL_IMAGE_SLACK <= box[0] and box[2] <= cell[2] + _CELL_IMAGE_SLACK
            and cell[1] - _CELL_IMAGE_SLACK <= box[1] and box[3] <= cell[3] + _CELL_IMAGE_SLACK)


def _row_bands(cells: list[tuple], rows: int) -> tuple[tuple[float, float], ...]:
    """Vertical range of each row, split at the horizontal boundaries of a ruled table's cell boxes (`cells`). An empty tuple if the
    number of boundaries does not match the number of rows (`rows`)."""
    edges: list[float] = []
    for y in sorted(edge for cell in cells if cell for edge in (cell[1], cell[3])):
        if not edges or y - edges[-1] > 1.0:
            edges.append(y)
    bands = tuple(zip(edges, edges[1:], strict=False))
    return bands if len(bands) == rows else ()


def _is_caption_box(cells: list[list[str | None]]) -> bool:
    """Whether a ruled 'table' is a caption set in a box: one row of two cells, the first a figure label ('Diagram 4',
    'Figure 6', `_CAPTION_LABEL`) and nothing more.

    Deliberate: a report that sets each figure's label in a coloured badge beside its title gave a table
    '| Diagram 4 | Distribution of Instagram Content |' under every chart (4 of 200 pages of a pdf corpus). As a line the
    label stays with its title (Pinned by: test_pdf_highlights.py::TestBarCharts::test_a_figure_label_in_a_box_is_its_caption).
    Known accepted gap: a one-row box of two cells after a table label ('| 표 1 | 사업비 총액 … |') is read as lines, its text kept.
    """
    if len(cells) != 1 or len(cells[0]) != 2:
        return False
    label = (cells[0][0] or "").strip()
    return bool(_CAPTION_LABEL.fullmatch(label)) and bool((cells[0][1] or "").strip())


def _not_ruled_beyond(page: object, tables: list) -> list:
    """The clip tables with no row the rules show and the clips leave out: no horizontal rule as wide as the table lies
    outside it, within the height of one of its rows, with text between them in two of its columns or more, or in one
    where a rule runs along the table's own edge there too (a header Word drew without a clip, read between rules
    across only by `_pdf_banded_tables`). A heading's bottom border, a
    heavy or double border of the table, a ruled table just above, a shaded paragraph below: no row of the table, and
    the table is kept. The edges of the page are sorted once and each table looks at those in its two bands; past
    `_CLIP_RULES_MAX` rules in a band the rules are read. (Pinned by: test_pdf_clip_tables.py::TestWordClips)"""
    if not tables:
        return tables
    narrowest = min(table.bbox[2] - table.bbox[0] for table in tables) - 2 * _CLIP_RULE_SLACK   # the slack on each side
    rules: dict[float, list[tuple[float, float]]] = {}
    for edge in page.horizontal_edges:
        if edge["x1"] - edge["x0"] >= narrowest:
            rules.setdefault(float(edge["top"]), []).append((float(edge["x0"]), float(edge["x1"])))
    if not rules:
        return tables
    heights = sorted(rules)
    placed = sorted(((char["top"] + char["bottom"]) / 2, (char["x0"] + char["x1"]) / 2)
                    for char in page.chars if char["text"].strip())
    middles = [place[0] for place in placed]

    def across(height: float, x0: float, x1: float) -> bool:
        return any(start <= x0 + _CLIP_RULE_SLACK and end >= x1 - _CLIP_RULE_SLACK for start, end in rules[height])

    def as_wide(height: float, x0: float, x1: float) -> bool:
        """A rule across the table and no wider: a rule of the table, not a shaded paragraph's edge or a heading's
        border, which run across the text column."""
        return any(x0 - _CLIP_RULE_SLACK <= start <= x0 + _CLIP_RULE_SLACK and x1 - _CLIP_RULE_SLACK <= end <= x1 + _CLIP_RULE_SLACK
                   for start, end in rules[height])

    def beyond(table: object) -> bool:
        x0, top, x1, bottom = table.bbox
        reach = max(row.bbox[3] - row.bbox[1] for row in table.rows) + _CLIP_RULE_SLACK
        # the columns between the cells' edges: a merged cell is not a column of its own over the others
        edges = sorted({value for cell in table.cells for value in (cell[0], cell[2])})
        spans = list(pairwise(edges))
        for low, high, edge in ((top - reach, top - _CLIP_RULE_SLACK, top), (bottom + _CLIP_RULE_SLACK, bottom + reach, bottom)):
            band = heights[bisect_left(heights, low):bisect_right(heights, high)]
            if len(band) > _CLIP_RULES_MAX:
                return True
            # ruled along its own edge too, and by a rule as wide as it beyond, the row between is a row of it with text
            # in one column (a header over one column or across all); a heading's border or a shaded paragraph, wider
            # or without the table's own rule, is told by text in one column only
            ruled_along = any(across(height, x0, x1) for height in
                              heights[bisect_left(heights, edge - _CLIP_RULE_SLACK):bisect_right(heights, edge + _CLIP_RULE_SLACK)])
            for height in band:
                if not across(height, x0, x1):
                    continue
                upper, lower = min(height, edge), max(height, edge)
                filled = {index for _, middle in placed[bisect_right(middles, upper):bisect_left(middles, lower)]
                          for index, (start, end) in enumerate(spans) if start <= middle < end}
                if len(filled) >= 2 or (filled and ruled_along and as_wide(height, x0, x1)):
                    return True
        return False

    return [table for table in tables if not beyond(table)]


# So many rows of a ruled table have text in two cells or more that no clip shows: the clipped cells are a part of it. A title box
# joined to a table is a row with one cell
_ROWS_PAST_THE_CLIPS = 3


def _with_ruled_cells_around(page: object, stated: list, ruled: list, read: Callable[[object], tuple[list, list] | None]) -> list:
    """The clip tables, those that are a part of a table of the rules (`ruled`, those that lie over one; `read` gives the rows of
    a table, None for a box of the layout) completed with its other cells: every clipped cell is a cell of it or some of its
    cells together (`_cells_around`), and `_ROWS_PAST_THE_CLIPS` of its rows have two written cells or more that no clip shows.

    Deliberate: Hangul clips some tables in their shaded cells alone. The header, or the header and the names of the rows, was
    the whole table, and the other cells were other tables or loose text (Pinned by: test_pdf_clip_tables.py::TestClipsOfSomeCells).
    """
    left = list(stated)
    for whole in ruled:
        over = [table for table in left if _overlapping(table.bbox, whole.bbox)]
        cells = _cells_around(list(whole.cells), [cell for table in over for cell in table.cells]) if over else None
        if cells is None or (rows := read(whole)) is None:
            continue
        if _rows_written_in(whole, rows[0], set(cells[1])) >= _ROWS_PAST_THE_CLIPS:
            clipped, around = cells
            left = [table for table in left if not any(table is part for part in over)] + [Table(page, clipped + around)]
    return left


def _lies_over_cells(box: tuple, table: object) -> bool:
    """Whether a box lies over cells of a table and not inside one of them: another reading of its rows. A table inside one cell, or
    beside the cells in a notch of the table, is a table of its own."""
    over = [cell for cell in table.cells if _overlapping(box, cell)]
    return bool(over) and not any(_encloses(cell, box) for cell in over)


def _read_unless_drawn(table: object, read: tuple[list, list] | None, strokes: Sequence[_Stroke]) -> tuple[list, list] | None:
    """The rows `read` of a table, None when its grid is the field of a chart (as `_real_tables` asks)."""
    return None if read is None or (not _is_written_grid(read[0]) and _is_drawing(list(table.cells), strokes)) else read


def _has_one_in_a_notch(table: object, others: list) -> bool:
    """Whether another table stands in the box around a table and over none of its cells. The table would be a box around it and be
    left out (`_with_inner_tables`), with the clipped cells it was to complete."""
    return any(_overlapping(other.bbox, table.bbox) and not any(_overlapping(other.bbox, cell) for cell in table.cells) for other in others)


def _cells_around(ruled: list[tuple], clipped: list[tuple]) -> tuple[list[tuple], list[tuple]] | None:
    """The `clipped` cells at the edges the rules give them, and the cells of `ruled` that lie in none of them; None when one of
    the clipped cells is not, within `_SAME_CELL`, the box around the ruled cells in it, or a ruled cell lies over its side."""
    inside: list[list[tuple]] = [[] for _ in clipped]
    around = []
    for cell in ruled:
        x, y = (cell[0] + cell[2]) / 2, (cell[1] + cell[3]) / 2
        home = next((index for index, box in enumerate(clipped) if box[0] < x < box[2] and box[1] < y < box[3]), None)
        if home is not None:
            inside[home].append(cell)
        else:
            around.append(cell)
    placed = []
    for box, held in zip(clipped, inside, strict=True):
        if not held:
            return None
        joined = (min(cell[0] for cell in held), min(cell[1] for cell in held), max(cell[2] for cell in held), max(cell[3] for cell in held))
        if any(abs(a - b) > _SAME_CELL for a, b in zip(joined, box, strict=True)):
            return None
        placed.append(joined)
    if any(min(cell[2], box[2]) - max(cell[0], box[0]) > _SAME_CELL and min(cell[3], box[3]) - max(cell[1], box[1]) > _SAME_CELL
           for cell in around for box in placed):
        return None
    return placed, around


def _rows_written_in(table: object, rows: list[list[str | None]], cells: set[tuple]) -> int:
    """How many rows of a ruled table (cell text `rows`) have text in two or more of `cells`."""
    # from the last row up: a first row can have been dropped (`_cell_rows`)
    return sum(sum(bool(cell in cells and text and text.strip()) for cell, text in zip(row.cells, texts, strict=False)) >= 2
               for row, texts in zip(reversed(table.rows), reversed(rows), strict=False))


# How far (pt) a rule may lie from the edge of a clip table and still be its edge, and how many rules in one band are
# looked at before the rules are read instead
_CLIP_RULE_SLACK = 1.0
_CLIP_RULES_MAX = 50


def _read_as_a_table(page: object, table: object, page_area: float) -> tuple[list, list] | None:
    """The rows of a found table and those rows with a split header merged, or None for a box of the layout: a page
    frame (a box over most of the page with hardly any cells), a border through running text, a box whose content is a
    single column, a caption box."""
    x0, top, x1, bottom = table.bbox
    is_grid = len(table.rows) > _FRAME_MAX_ROWS and len(table.columns) >= 2
    if (x1 - x0) * (bottom - top) >= page_area * _PAGE_FRAME_RATIO and not is_grid:
        return None
    if _border_through_running_text(page, table) or _frames_columns_of_text(page, table):
        return None
    cells = _cell_rows(table)
    merged = _merge_split_header(cells)
    filled_columns = {index for row in _without_drawn_boxes(page, merged) for index, cell in enumerate(row) if cell and cell.strip()}
    if len(filled_columns) >= 2 and not _is_caption_box(cells):
        return cells, merged
    return None


@_dropping_page_indexes
def _real_tables(page: object, strokes: Sequence[_Stroke] = (),
                 drawings: list[tuple[float, float, float, float]] | None = None,
                 figures: Sequence[tuple[float, float, float, float]] = (),
                 label_grids: list[tuple[float, float, float, float]] | None = None) -> list[
        tuple[tuple[float, float, float, float], list[list[str]], list[tuple], tuple[list[str], list[str]] | None]]:
    """Filter layout boxes out of the ruled tables: page frames (a box that covers the page but has hardly any cells), outer boxes
    that enclose another table, and boxes whose content is a single column.

    A grid that is the field of a chart or a diagram (`_pdf_drawings._is_drawing`, asked with the `strokes` of the page), or
    that stands in a drawing the document calls a figure (`figures`, `_pdf_drawings._named_figures`), is no table either; its
    cells are put in `drawings`, and the box of one in a figure in `label_grids`. The characters of a filtered-out box are read
    as body flow. Returns (bbox, cell
    matrix, list of cell boxes, the two rows of a two-level header merged into the top row of the matrix as they were found, or
    None).
    """
    if _too_many_rules(page):
        budget = _INFLATE_BUDGET.get()
        if budget is not None:
            budget.unruled_pages.add(page.page_number)
        return []
    page_area = max(float(page.width) * float(page.height), 1.0)
    try:
        stated = _clip_tables(page)
    except Exception:  # noqa: BLE001 — boxes that cannot be put into tables state none; the page is read from its rules
        stated = []

    def left_out(table: object) -> bool:
        """A table found by the rules of the page where its writer clipped the cells of one (`_pdf_clip_tables`): the
        clipped cells are the table, and the rules drawn there show only some of them."""
        return any(_overlapping(table.bbox, other.bbox) for other in stated)

    ruled = page.find_tables(_TABLE_SETTINGS)
    clipped = stated
    if stated and _CELL_CLIPS.get() == "word":
        # Word's clips are no more than the cells it drew something in: where the rules show a table, the rules are
        # read; the rules are read to the end first (an open-sided table too), and a box of them that is a frame of the
        # layout, no table, does not count (Pinned by: test_pdf_clip_tables.py::TestWordClips)
        stated = []
    regular = [_closed_at_open_ends(page, _closed_at_the_bottom(page, table)) for table in ruled]
    open_sided = [table for table in _open_sided_tables(page)
                  if not any(_is_inner_part(table.bbox, closed.bbox) for closed in regular)]
    regular = [_with_short_rules_through(page, table) for table in regular]
    open_sided = [_with_short_rules_through(page, table) for table in open_sided]
    found = _with_shaded_rows(page, open_sided + [table for table in regular
                                                  if not any(_encloses(other.bbox, table.bbox) for other in open_sided)])
    # after the shaded rows, which find a shaded table again from the page's own rules
    found = _striped_tables(page, found, left_out)
    found = _one_table_for_each_text(page, found, lambda table: _read_as_a_table(page, table, page_area) is not None)
    found = [_closed_above_open_header(page, table) for table in found]
    found = [_with_rows_between_breaks(page, table, lambda: _verticals_by_x(page)[1]) for table in found]
    found = [_with_columns_of_values(page, _with_rows_of_values(page, table)) for table in found]
    found = [_with_names_on_their_rows(page, table) for table in found]
    found = _without_parts_between_rules(page, found)
    if clipped is not stated:
        read = [table for table in found if _read_as_a_table(page, table, page_area) is not None]
        stated = _not_ruled_beyond(page, [table for table in clipped
                                          if not any(_overlapping(table.bbox, other.bbox) for other in read)])
    if stated:
        clips, beside = stated, [table for table in found if not left_out(table)]
        stated = _with_ruled_cells_around(page, clips, [table for table in found if left_out(table)],
                                          lambda table: None if _has_one_in_a_notch(table, beside) else _read_unless_drawn(
                                              table, _read_as_a_table(page, table, page_area), strokes))
        joined = [table for table in stated if not any(table is clip for clip in clips)]
        found = stated + [table for table in beside if not any(_lies_over_cells(table.bbox, whole) for whole in joined)]
    candidates, labels = [], set()
    for table in found:
        read = _read_as_a_table(page, table, page_area)
        may_be_drawn = read is not None and not _is_written_grid(read[0]) and not any(table is other for other in stated)
        if may_be_drawn and _is_drawing(list(table.cells), strokes):
            # The grid lines of a chart make cells of the field its curves run through, and the boxes of a diagram those its
            # connectors do: the labels are read as text (Pinned by: test_pdf_drawings.py)
            if drawings is not None:
                drawings.extend(table.cells)
        elif read is not None:
            cells, merged = read
            header_rows = len(cells) - len(merged) + 1  # 2 if a two-level header was merged
            _mark_filled_cells(table, cells, header_rows)
            rows = [[cell or "" for cell in row] for row in (*merged[:1], *cells[header_rows:])]
            header = tuple([cell or "" for cell in row] for row in cells[:2]) if header_rows == 2 else None
            candidates.append((table.bbox, rows, list(table.cells), table, header))
            if may_be_drawn and _stands_in(candidates[-1][0], figures):
                labels.add(id(candidates[-1][0]))  # (the box of a table is made anew each time it is asked for)

    candidates = _found_once(_without_grounds(page, candidates, found))
    kept, absorbed = [], set()
    for bbox, rows, boxes, table, header in candidates:
        inner = [other for other in candidates if other[0] is not bbox and _encloses(bbox, other[0])]
        parts = _parts_of(boxes, inner)
        if parts and (any(_cross(bbox, other[0]) for other in candidates) or _is_crossed_by_text(page, boxes)):
            parts = set()
        inner = [other for other in inner if id(other[0]) not in parts]
        if id(bbox) in labels:
            # The labels of a drawing the document calls a figure are read as text too, and the rows in its boxes are
            # labels as those in the field of a chart are. Asked only here: a box that is drawn around this table from
            # beyond the figure is still judged by the table it holds, and left out for it
            # (Pinned by: test_pdf_named_figures.py)
            if drawings is not None:
                drawings.extend(boxes)
            if label_grids is not None:
                label_grids.append(bbox)
            continue
        if inner:
            rows, header = _with_inner_tables(table, rows, inner), None
            if rows is None:
                continue
        absorbed.update(parts, (id(other[0]) for other in inner))
        if not inner and len(rows) == len(table.rows):
            kept.append((bbox, [(*piece, None) for piece in _split_column_sections(table, bbox, rows)]))
        else:
            kept.append((bbox, [(bbox, rows, boxes, header)]))
    return [piece for bbox, pieces in kept if id(bbox) not in absorbed for piece in pieces]


# A letter lies across a column border when the border passes this far (pt) inside its box, and a border is no border of a
# table when this many lines have a letter across it, and this share of the lines that have text on both of its sides.
_ACROSS = 0.5
_READS_ON_LINES_MIN = 5
_READS_ON_SHARE_MIN = 0.5
# The ground of a slide: a table that takes this share of the page, one cell of which takes this share of the table
_PAGE_SHARE, _GROUND_SHARE = 0.9, 0.5
_NEXT_LETTER = 0.25  # of the height of a line: the next letter of a line that goes on over a side is no further from the one on it
_SAME_WORD = 0.05  # of the height of a line, more than its letters usually are apart: the letters beside a border that cuts a title
_CUT_SHARE = 0.25  # of a letter, on both sides of a border: more than a cell a hair too full has over it
_RULE_WIDTH = 3.0  # a filled box no wider than this is a line
_RULE_SHARE = 0.5  # of the height of a side, drawn as a line: the side of a table and not of a ground
_RULES_END_LEAST = 3  # so many lines that end at a side which is not drawn itself: a table that is open there


def _border_through_running_text(page: object, table: object) -> bool:
    """Whether a column border of the found table runs through lines of running text: no table, but a frame.

    Deliberate: a page made in a layout program is a stack of filled boxes — a coloured band down the side of the page,
    then a white box for the text over most of it, with a frame of thin fills around. The side of the band that lies
    under the white box is seen by nobody, but it is an edge like any other to the table search, and with the frame it
    made the whole page a table of two columns: every line of the text was cut where the hidden edge crosses it ('it was
    strongly' in one cell and 'suggested that fa-' in the next, twelve pages of a bulletin), and each column was written
    as one cell of fifty lines. The cells of a table keep their text between their borders, however tightly it is set
    (a list of addresses in Japanese has no more than a hair between a cell's last letter and the next cell's first):
    what tells running text is a letter across the border (`_ACROSS`), which a line of prose has wherever the border
    does not fall into a space. A border with `_READS_ON_LINES_MIN` such lines, `_READS_ON_SHARE_MIN` of the lines with
    text on both of its sides, is no border, and the box is left to the body flow like a page frame. A cell too full,
    whose text runs over its border on a few rows, stays the cell of a table. The outer sides are borders too
    (`_runs_over_the_outside`), and a table of which every line is cut is the ground of a title, made of several boxes
    (Pinned by: test_pdf_table_frames.py::TestBorderThroughRunningText)."""
    x0, top, x1, bottom = table.bbox
    # A border stands where a cell begins, and only as high as that cell: a cell over several columns has none inside it
    borders: dict[float, list[tuple[float, float]]] = {}
    for cell in table.cells:
        if cell is not None and x0 + 1 < cell[0] < x1 - 1:
            borders.setdefault(round(cell[0], 1), []).append((cell[1], cell[3]))
    chars = _text_between(page, top, bottom)
    if _goes_over_its_sides(page, table, chars):
        return True
    if not borders:
        return False
    within = _by_line(char for char in chars if x0 <= char["x0"] and char["x1"] <= x1)
    for border, heights in borders.items():
        on, both = 0, 0
        for middle, chars in within.items():
            if not any(above <= middle <= below for above, below in heights):
                continue
            left = [char for char in chars if (char["x0"] + char["x1"]) / 2 < border]
            right = [char for char in chars if (char["x0"] + char["x1"]) / 2 >= border]
            if not left or not right:
                continue
            both += 1
            on += _is_across(chars, border)
        if on >= _READS_ON_LINES_MIN and on >= both * _READS_ON_SHARE_MIN or (
                on and on == len(within) and _is_a_title(within.values(), border) and not _is_ruled(page, border, top, bottom)):
            return True
    return False


# A frame around a part of the page: so many cells at most, and two columns of text in one of them, each of so many lines so wide (pt)
_FRAME_CELLS_MAX = 30
_TEXT_COLUMN_WIDTH = 90.0
_TEXT_COLUMN_LINES = 8
_WORDS_APART = 0.6  # of the height of a line: letters further apart are in two columns
_LETTERS_SHARE = 0.8  # of the signs of a line of text
_BESIDE_SHARE = 0.9  # of the lines beside a column, that end before it begins
_SENTENCE_END = re.compile(r"[^\W\d_]{2}[.!?][\u201d\u2019\"')]*[^\W\d_]{2}")  # within the letters of a line, without its spaces


def _frames_columns_of_text(page: object, table: object) -> bool:
    """Whether one cell holds most of the text of the found table, and that text is set in columns: a frame, no table.

    Deliberate: a box of a report with two columns of text, a photograph and a title makes a few cells, and the largest was
    read across both columns, every line of one followed by a line of the other. Two columns in one cell are a table too, ruled
    around its body alone ('Oak board' beside 'Two metres long'), and there the lines do belong together: only lines of
    sentences are columns of text (`_are_sentences`).
    Pinned by: test_pdf_table_frames.py::TestColumnsOfTextInAFrame."""
    cells = [cell for cell in table.cells if cell is not None]
    if len(cells) > _FRAME_CELLS_MAX:
        return False
    x0, top, x1, bottom = table.bbox
    chars = [char for char in _text_between(page, top, bottom) if x0 <= (char["x0"] + char["x1"]) / 2 <= x1]
    for cell in cells:
        if cell[2] - cell[0] >= 2 * _TEXT_COLUMN_WIDTH:
            inside = [char for char in chars if cell[0] <= (char["x0"] + char["x1"]) / 2 <= cell[2]
                      and cell[1] <= (char["top"] + char["bottom"]) / 2 <= cell[3]]
            if len(inside) * 2 > len(chars) and _in_columns_of_text(inside):
                return True
    return False


def _in_columns_of_text(chars: list[dict]) -> bool:
    """Whether lines of sentences begin one under the other, and the lines beside them end before."""
    lines = []
    for char in sorted(chars, key=lambda char: (round(char["bottom"]), char["x0"])):
        last = lines[-1][-1] if lines else None
        if last is not None and abs(last["bottom"] - char["bottom"]) < 2 and (
                char["x0"] - last["x1"] < _WORDS_APART * (char["bottom"] - char["top"])):
            lines[-1].append(char)
        else:
            lines.append([char])
    lines = [line for line in lines if line[-1]["x1"] - line[0]["x0"] >= _TEXT_COLUMN_WIDTH
             and sum(char["text"].isalpha() for char in line) >= _LETTERS_SHARE * len(line)]
    for start in sorted({line[0]["x0"] for line in lines}):
        right = [line for line in lines if abs(line[0]["x0"] - start) < 2]
        if len(right) < _TEXT_COLUMN_LINES or not _are_sentences(right):
            continue
        top, bottom = right[0][0]["bottom"], right[-1][0]["bottom"]
        beside = [line for line in lines if line[0]["x0"] < start - _TEXT_COLUMN_WIDTH and top <= line[0]["bottom"] <= bottom]
        left = [line for line in beside if line[-1]["x1"] < start]
        if len(left) >= max(_TEXT_COLUMN_LINES, _BESIDE_SHARE * len(beside)) and _are_sentences(left):
            return True
    return False


def _are_sentences(lines: list[list[dict]]) -> bool:
    """Whether half of the lines begin with a small letter, and a sentence ends within one."""
    texts = ["".join(char["text"] for char in line) for line in lines]
    return sum(text[:1].islower() for text in texts) * 2 >= len(texts) and any(map(_SENTENCE_END.search, texts))


def _text_between(page: object, top: float, bottom: float) -> list[dict]:
    middles, ordered = _text_by_middle(page)
    return [char for char in ordered[bisect_left(middles, top):bisect_right(middles, bottom)] if top <= char["top"] and char["bottom"] <= bottom]


def _goes_over_its_sides(page: object, table: object, chars: list[dict] | None = None) -> bool:
    """Whether running text goes over the outer sides of a found table (`_runs_over_the_outside`); `chars`: its `_text_between`."""
    x0, top, x1, bottom = table.bbox  # type: ignore[attr-defined]
    chars = _text_between(page, top, bottom) if chars is None else chars
    # (nearly every table ends here)
    left, right = x0 - _ACROSS, x1 + _ACROSS
    across = [char for char in chars if char["x0"] < left and char["x1"] > x0 + _ACROSS or char["x1"] > right and char["x0"] < x1 - _ACROSS]
    return len(across) >= _READS_ON_LINES_MIN and _runs_over_the_outside(chars, _sides_not_drawn(page, table.bbox), x0, x1)  # type: ignore[attr-defined]


def _sides_not_drawn(page: object, box: tuple) -> list[tuple[float, int]]:
    """The left (-1) and the right (1) side of a found table, each only where nothing says that it is the side of a table: it is
    not drawn as a line (`_is_ruled`), and no three lines between the rows end at it (a table open at its sides)."""
    x0, top, x1, bottom = box
    tops, flat = _drawn_lines(page, "h")
    ends = flat[bisect_left(tops, top - _RULE_WIDTH):bisect_right(tops, bottom + _RULE_WIDTH)]
    return [(x, sign) for x, sign, end in ((x0, -1, "x0"), (x1, 1, "x1"))
            if len({round(line["top"]) for line in ends if abs(line[end] - x) <= _RULE_WIDTH}) < _RULES_END_LEAST
            and not _is_ruled(page, x, top, bottom)]


def _is_ruled(page: object, x: float, top: float, bottom: float) -> bool:
    """Whether a side of a found table is drawn as a line over half of its height or more. The sides of what is no table are those of
    filled boxes, which nobody sees as lines: the bars between paragraphs, the boxes a slide program makes a band of."""
    places, upright = _drawn_lines(page, "v")
    spans = sorted((max(line["top"], top), min(line["bottom"], bottom))
                   for line in upright[bisect_left(places, x - _RULE_WIDTH):bisect_right(places, x + _RULE_WIDTH)])
    drawn, reached = 0.0, top
    for start, end in spans:
        drawn += max(0.0, end - max(start, reached))
        reached = max(reached, end)
    return drawn >= _RULE_SHARE * (bottom - top)


def _drawn_lines(page: object, way: str) -> tuple[list[float], list[dict]]:
    """The upright ("v") or the level ("h") edges of the page that are seen as lines, not as the end of a filled box, in order of
    their place, with those places. Built once per page."""
    along, across = ("x0", 0) if way == "v" else ("top", 1)

    def is_line(edge: dict) -> bool:
        sides = [point[across] for point in edge.get("pts") or ()]
        is_thin = bool(sides) and max(sides) - min(sides) <= _RULE_WIDTH
        # (a slanting line is an upright edge at its left end to pdfplumber)
        return is_thin or edge["object_type"] != "line" and bool(edge.get("stroke"))

    def build() -> tuple[list[float], list[dict]]:
        edges = page.vertical_edges if way == "v" else page.horizontal_edges  # type: ignore[attr-defined]
        lines = [edge for edge in edges if edge["object_type"] != "curve_edge" and is_line(edge)]
        # (the edges of a curve do not say whether it is drawn or filled: a frame with round corners is a curve)
        for curve in page.curves:  # type: ignore[attr-defined]
            if curve.get("stroke"):
                lines += [{"x0": min(a[0], b[0]), "x1": max(a[0], b[0]), "top": min(a[1], b[1]), "bottom": max(a[1], b[1])}
                          for a, b in pairwise(curve["pts"]) if abs(a[across] - b[across]) <= 1 < abs(a[1 - across] - b[1 - across])]
        lines = sorted((line for line in lines if line[along] == line[along]), key=lambda line: line[along])
        return [line[along] for line in lines], lines

    return _page_index(page, f"drawn {way}", build)


def _without_grounds(page: object, candidates: list[tuple], found: list[object]) -> list[tuple]:
    """`candidates` without the ground of a slide: a table as large as the page (`_PAGE_SHARE`), of which one cell takes more than
    half (`_GROUND_SHARE`) and holds a found table whose sides running text goes over (the boxes of a drawing, with its text beside
    and on them). With one of those read as a table such a ground is left out as the box around it; left alone, it took the text
    of the page into one cell. Deliberate: only as large as the page. A form with a plan in its largest cell is a form."""
    read = {id(table) for _, _, _, table, _ in candidates}
    halves = [(bbox, cell) for bbox, _, cells, _, _ in candidates if _area(bbox) > _PAGE_SHARE * _area(page.bbox)  # type: ignore[attr-defined]
              for cell in cells if _area(cell) > _GROUND_SHARE * _area(bbox)]
    grounds = {id(bbox) for table in found if halves and id(table) not in read
               for bbox, cell in halves if _encloses(cell, table.bbox) and _goes_over_its_sides(page, table)}
    return [candidate for candidate in candidates if id(candidate[0]) not in grounds]


def _area(box: tuple) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def _by_line(chars: Iterable[dict]) -> dict[int, list[dict]]:
    lines: dict[int, list[dict]] = {}
    for char in chars:
        lines.setdefault(round((char["top"] + char["bottom"]) / 2), []).append(char)
    return lines


def _is_across(chars: list[dict], border: float) -> bool:
    return any(char["x0"] + _ACROSS < border < char["x1"] - _ACROSS for char in chars)


def _is_a_title(lines: Collection[list[dict]], border: float) -> bool:
    """Whether the lines a border cuts are a title: no two letters of one stand further apart than a letter is high, and in one
    of them the border goes through a word (`_cuts_a_word`)."""
    ordered = [sorted(line, key=lambda char: char["x0"]) for line in lines]
    return (all(after["x0"] - before["x1"] <= before["bottom"] - before["top"] for line in ordered for before, after in pairwise(line))
            and any(_cuts_a_word(line, border) for line in ordered))


def _cuts_a_word(line: list[dict], border: float) -> bool:
    """Whether a border goes through the middle of a letter, or through one as near to those beside it as the letters of its line
    are. In the cells of a row a space is left after the last letter, which may be a hair over the border."""
    apart = [after["x0"] - before["x1"] for before, after in pairwise(line)]
    near = sorted(apart)[len(apart) // 2] + _SAME_WORD * max(char["bottom"] - char["top"] for char in line) if apart else 0.0
    for place, char in enumerate(line):
        if _is_across([char], border):
            least = _CUT_SHARE * (char["x1"] - char["x0"])
            if char["x0"] + least < border < char["x1"] - least or max(apart[max(0, place - 1):place + 1], default=math.inf) <= near:
                return True
    return False


def _runs_over_the_outside(chars: list[dict], sides: list[tuple[float, int]], x0: float, x1: float) -> bool:
    """Whether running text goes over a side of a table (`chars`: those between its top and its bottom; `sides`: those of its
    sides that are not drawn, `_sides_not_drawn`): two bars that cross between four paragraphs are found as a table of four
    cells, and each line was cut at its sides. The share is that of all lines with text in the table: where a few rows run
    over its side, the cells are too full. So they are where only the last letter lies on the side: a line that goes on has its
    next letter past it, right after that one; a note mark or the text of the next column stands further off. Letters that do
    not stand upright are no line of text: in the slanted names of columns each is at a height of its own."""
    upright = [char for char in chars if char["upright"]]
    over = [_by_line(char for char in upright if char["x0"] + _ACROSS < side < char["x1"] - _ACROSS) for side, _ in sides]
    if len(set().union(*over)) < _READS_ON_LINES_MIN:
        return False
    inside = _by_line(char for char in upright if x0 < (char["x0"] + char["x1"]) / 2 < x1)
    on: set[int] = set()
    for (side, sign), across in zip(sides, over, strict=True):
        past = _by_line(char for char in upright if (char["x0"] - side if sign > 0 else side - char["x1"]) >= 0)
        on.update(middle for middle in across.keys() & inside.keys() & past.keys() if _goes_on(across[middle], past[middle], sign))
    return len(on) >= _READS_ON_LINES_MIN and len(on) >= len(inside) * _READS_ON_SHARE_MIN


def _goes_on(on_the_side: list[dict], past_it: list[dict], sign: int) -> bool:
    """Whether a letter past a side of a table comes right after one that lies on it, to the left (`sign` -1) or the right."""
    near = _NEXT_LETTER * max(char["bottom"] - char["top"] for char in (*on_the_side, *past_it))
    return any(abs(other["x0"] - char["x1"] if sign > 0 else char["x0"] - other["x1"]) <= near for char in on_the_side for other in past_it)


def _overlapping(first: tuple[float, float, float, float], second: tuple[float, float, float, float]) -> bool:
    return first[0] < second[2] and second[0] < first[2] and first[1] < second[3] and second[1] < first[3]


def _too_many_rules(page: object) -> bool:
    """Whether the page's ruling lines are too many for pdfplumber's table finder (`_MAX_RULE_CROSSINGS`,
    `_MAX_RULE_PAIRS`). The lines are counted after the same snapping and joining the finder does (`TableFinder.get_edges`).

    The finder compares every horizontal line with every vertical one and then, for each crossing, every later crossing
    (`intersections_to_cells`), so its time grows with the square of the crossings: an empty 150 × 150 grid on an A4 page took
    14 seconds and a 300 × 300 one 96 seconds, with every later table search on the page (`_closed_at_the_bottom`,
    `_closed_at_open_ends`, `_open_sided_tables`, the shaded regrids) on top of it. Such a page is read as if its lines were
    not drawn: no ruled table is looked for, and its text goes to the borderless table search and the body flow like that of
    any other page (Pinned by: test_pdf_resource_limits.py::TestTooManyRules).
    """
    finder = TableFinder.__new__(TableFinder)  # only the edge step of the finder, without looking for cells
    finder.page, finder.settings = page, TableSettings.resolve(_TABLE_SETTINGS)
    edges = finder.get_edges()
    horizontals = [edge for edge in edges if edge["orientation"] == "h"]
    verticals = [edge for edge in edges if edge["orientation"] == "v"]
    if len(horizontals) * len(verticals) > _MAX_RULE_PAIRS:
        return True
    if len(horizontals) * len(verticals) <= _MAX_RULE_CROSSINGS:
        return False
    return _rule_crossings(horizontals, verticals, finder.settings.intersection_x_tolerance,
                           finder.settings.intersection_y_tolerance, _MAX_RULE_CROSSINGS) > _MAX_RULE_CROSSINGS


def _rule_crossings(horizontals: list[dict], verticals: list[dict], x_tolerance: float, y_tolerance: float, limit: int) -> int:
    """The number of (horizontal, vertical) line pairs that cross within the tolerances, the same test as pdfplumber's
    `edges_to_intersections`, counted up to just past `limit`. A sweep from top to bottom keeps the x positions of the vertical
    lines that reach the current height in order, so each horizontal line counts its crossings with two bisections."""
    events = sorted([*((edge["top"] - y_tolerance, 0, edge["x0"]) for edge in verticals),
                     *((edge["top"], 1, edge["x0"], edge["x1"]) for edge in horizontals),
                     *((edge["bottom"] + y_tolerance, 2, edge["x0"]) for edge in verticals)], key=lambda event: event[:2])
    active: list[float] = []
    crossings = 0

    for event in events:
        if event[1] == 0:
            insort(active, event[2])
        elif event[1] == 2:
            del active[bisect_left(active, event[2])]
        else:
            crossings += bisect_right(active, event[3] + x_tolerance) - bisect_left(active, event[2] - x_tolerance)
            if crossings > limit:
                break
    return crossings


def _closed_at_the_bottom(page: object, table: object) -> object:
    """If the bottom row has a place that did not become a cell and text inside the table lies in no cell, the table found again
    after adding a horizontal line at the bottom of the table. `table` itself when there is nothing to change.

    A vertically merged cell split at the page end (rowspan in Chrome printing) has no bottom border on that page and did not become
    a cell. Its text ('그룹5 담당: 팀5') fell out as a paragraph outside the table and the first cell of those rows was empty (Pinned by:
    test_pdf_table_columns.py::TestMergedCellOpenAtThePageEnd). When the cell text is longer than the last row and continues beyond
    the bottom of the table (text of the same column continuing within the line spacing), only that column is extended down to the
    end of the text and closed there — closing at the table bottom split the text so that only the first part was in the cell and
    the rest ('담당: 팀10') became a paragraph outside the table. The table is replaced only when exactly one table is found again,
    the row and column counts are the same, and all the text that fell out is now in cells. For the open-topped empty cell on the
    next page see `_carry_open_cells`.
    """
    if not table.rows or all(cell is not None for cell in table.rows[-1].cells):
        return table
    x0, top, x1, bottom = table.bbox
    in_cells = _BoxIndex([cell for cell in table.cells if cell]).holds
    stray = [char for char in page.chars if char["text"].strip() and x0 < (char["x0"] + char["x1"]) / 2 < x1
             and top < (char["top"] + char["bottom"]) / 2 < bottom and not in_cells(char)]
    if not stray:
        return table

    # When the cell text continues beyond the bottom of the table (merged-cell text longer than the last row), only that column is
    # extended down to the end of the continuing lines and closed there
    edges = _column_edges(table)
    middle = (min(char["x0"] for char in stray) + max(char["x1"] for char in stray)) / 2
    index = max(0, min(bisect_right(edges, middle) - 1, len(edges) - 2))
    left, right = edges[index], edges[index + 1]
    end = max(char["bottom"] for char in stray)
    for char in sorted((char for char in page.chars if char["text"].strip() and (char["top"] + char["bottom"]) / 2 >= bottom
                        and left < (char["x0"] + char["x1"]) / 2 < right), key=lambda char: char["top"]):
        if char["top"] - end > (char["bottom"] - char["top"]) * 0.5:
            break
        stray.append(char)
        end = max(end, char["bottom"])
    lowest = max(bottom, end + 1)
    closing = [_rule_line(a, bottom, b, bottom) for a, b in ((x0, left), (right, x1)) if b > a]  # close while leaving that column open
    lines = {"explicit_horizontal_lines": [*closing, _rule_line(left, lowest, right, lowest)],
             "explicit_vertical_lines": [_rule_line(x, bottom, x, lowest) for x in (left, right)] if lowest > bottom else []}

    box = _region_on_page(page, x0, top, x1, lowest)
    if box is None:
        return table
    found = _cropped(page, box).find_tables({**_TABLE_SETTINGS, **lines})
    if (len(found) != 1 or len(found[0].rows) != len(table.rows) or len(found[0].columns) != len(table.columns)
            or not all(map(_BoxIndex([cell for cell in found[0].cells if cell]).holds, stray))):
        return table
    return found[0]


def _closed_at_open_ends(page: object, table: object) -> object:
    """If the vertical rules continue past the bottom (top) of the table at every column boundary and there is text in between, the
    table found again after adding a horizontal line at the end of the continuing vertical lines (a row split at the page end).
    `table` itself when there is nothing to change.

    Chrome printing draws every cell of a row split at the page end without a bottom border, and the remainder on the next page
    without a top border. That row did not become cells, so its first part fell out as a paragraph outside the table, and the
    remainder on the next page also became a paragraph above the table, so the header was not carried to the next page's table
    (Pinned by:
    test_pdf_table_columns.py::TestRowSplitAcrossPages::test_row_whose_cells_are_all_open_at_the_page_end_stays_in_the_table).
    For a vertically merged cell open in one column only see `_closed_at_the_bottom`. The table is replaced only when exactly one
    table is found again, the column count is the same, the rows grow by the number of ends added, and all the text in between is in
    cells. How this row is continued on the next page is in `_carry_table_headers`.
    """
    if not table.rows:
        return table
    x0, top, x1, bottom = table.bbox
    edges = _column_edges(table)
    # The page's vertical rules and characters are sorted once per page and each table takes only those of its own range.
    # Listing every rule and every character of the page again for every table took 31 seconds on a page of 800 small tables
    # (a 51 KB file) (Pinned by: test_audit_pdf_mid.py::TestManyTablesOnOnePage::test_each_table_takes_only_its_own_part_of_the_page)
    positions, verticals = _verticals_by_x(page)
    verticals = verticals[bisect_left(positions, min(edges) - 2):bisect_right(positions, max(edges) + 2)] if edges else []
    lowest = _common_reach(verticals, edges, bottom, 1)
    highest = _common_reach(verticals, edges, top, -1)
    bands = [band for band in ((bottom, lowest), (highest, top)) if band[1] - band[0] >= _CHECKBOX_SIDE[0]]
    if not bands:
        return table
    middles, ordered = _text_by_middle(page)
    stray = [char for low, high in bands for char in ordered[bisect_right(middles, low):bisect_left(middles, high)]
             if x0 < (char["x0"] + char["x1"]) / 2 < x1 and low < (char["top"] + char["bottom"]) / 2 < high]
    if not stray:
        return table

    lines = [_rule_line(x0, y, x1, y) for y in (lowest, highest) if any(y in band for band in bands)]
    box = _region_on_page(page, x0, min(top, highest), x1, max(bottom, lowest))
    if box is None:
        return table
    found = _cropped(page, box).find_tables({**_TABLE_SETTINGS, "explicit_horizontal_lines": lines})
    if (len(found) != 1 or len(found[0].rows) != len(table.rows) + len(lines) or len(found[0].columns) != len(table.columns)
            or not all(map(_BoxIndex([cell for cell in found[0].cells if cell]).holds, stray))):
        return table
    return found[0]


def _with_short_rules_through(page: object, table: object) -> object:
    """If a cell of the last row spans a vertical rule that comes down through most of that row but stops short of its
    bottom, the table found again with that rule drawn down to the bottom. `table` itself when there is nothing to change.

    A slide draws the rules between the columns of a table without bottom border a little short of its last row's end, the
    outer one reaching further: the shorter rules made no cell boundary, and the last row became one cell over three
    columns, its texts read in turn line by line (benchmark 01030000000182). The table is replaced only when exactly one
    table of three columns at least is found again, with the same rows, more cells, and every character it held still in
    a cell: a box of two columns is as often a drawing as a table. A rule is not drawn on through a character below its
    end (Pinned by:
    test_pdf_table_columns.py::TestShortRulesThroughTheLastRow).
    """
    rows = getattr(table, "rows", None)
    if not rows or len(rows) < 2 or len(getattr(table, "columns", ())) < 3:
        return table
    x0, top, x1, bottom = table.bbox
    last_top = min(cell[1] for cell in rows[-1].cells if cell) if any(rows[-1].cells) else bottom
    height = bottom - last_top
    if height <= 0:
        return table
    positions, verticals = _verticals_by_x(page)
    lines = []
    written = [char for char in page.chars if char["text"].strip() and char["top"] < bottom and char["bottom"] > last_top]
    for cell in (cell for cell in rows[-1].cells if cell):
        for edge in verticals[bisect_right(positions, cell[0] + 1.5):bisect_left(positions, cell[2] - 1.5)]:
            if edge["top"] <= last_top + 1.5 and last_top + height * _SHORT_RULE_REACH <= edge["bottom"] < bottom - 1.5:
                x = edge["x0"]
                # drawn on, the rule may cut through no character: text that runs across it there is one cell's
                if not any(char["x0"] < x < char["x1"] and char["bottom"] > edge["bottom"] for char in written):
                    lines.append(_rule_line(x, last_top, x, bottom))
    if not lines:
        return table
    box = _region_on_page(page, x0, top, x1, bottom)
    if box is None:
        return table
    held = _BoxIndex([cell for cell in table.cells if cell]).holds
    chars = [char for char in page.chars if char["text"].strip() and held(char)]
    found = _cropped(page, box).find_tables({**_TABLE_SETTINGS, "explicit_vertical_lines": lines})
    if (len(found) != 1 or len(found[0].rows) != len(rows) or len(found[0].cells) <= len(table.cells)
            or not all(map(_BoxIndex([cell for cell in found[0].cells if cell]).holds, chars))):
        return table
    return found[0]


def _closed_above_open_header(page: object, table: object) -> object:
    """If vertical rules at two or more of the table's column boundaries go on above its top to one height and there is text in
    between, the table found again with a top rule at that height and its outer sides closed up to it. `table` itself when there
    is nothing to change.

    A header of two levels drawn without a top border or outer sides ('No.', 'Political party' merged over both levels, and
    'Provisional registration result' over two sub-columns) has rules only between its merged cells above the second level,
    so the table started at the second level and the first fell out as lines above it (3 of 200 pages of a pdf corpus). Every
    boundary is needed for a row split at the page end (`_closed_at_open_ends`); here the merged cells cover some of them.
    The table is replaced only when exactly one table is found again, with the same columns, one row more, and all the text in
    between in its cells (Pinned by: test_pdf_highlights.py::TestHeaderWithoutTopBorder).
    """
    if not table.rows:
        return table
    x0, top, x1, bottom = table.bbox
    edges = _column_edges(table)
    positions, verticals = _verticals_by_x(page)
    reaches = []
    for x in edges:  # only the rules at each boundary, found by their position (a grid of hundreds of columns)
        ends = [edge["top"] for edge in verticals[bisect_left(positions, x - 1.5):bisect_right(positions, x + 1.5)]
                if abs(edge["bottom"] - top) <= 1.5]
        if ends:
            reaches.append(min(ends))
    if len(reaches) < 2 or max(reaches) - min(reaches) > 1.5:
        return table
    highest = min(reaches)
    if top - highest < _CHECKBOX_SIDE[0]:
        return table
    middles, ordered = _text_by_middle(page)
    stray = [char for char in ordered[bisect_right(middles, highest):bisect_left(middles, top)]
             if x0 < (char["x0"] + char["x1"]) / 2 < x1]
    if not stray:
        return table
    box = _region_on_page(page, x0, highest, x1, bottom)
    if box is None:
        return table
    # The outer sides are closed down to the first cell of the outer column: its merged header cell has no side either
    sides = [(x, next((cell[1] for row in table.rows if (cell := row.cells[column]) is not None), top))
             for x, column in ((x0, 0), (x1, -1))]
    # The table's own cells are drawn as rules too: a table grown from cell shading (`_with_shaded_rows`) has sides the page
    # does not draw, and found again from the page alone it lost them
    cells = [cell for cell in table.cells if cell]
    lines = {"explicit_horizontal_lines": [_rule_line(x0, highest, x1, highest),
                                           *(_rule_line(left, y, right, y) for left, upper, right, lower in cells for y in (upper, lower))],
             "explicit_vertical_lines": [*(_rule_line(x, highest, x, end) for x, end in sides),
                                         *(_rule_line(x, upper, x, lower) for left, upper, right, lower in cells for x in (left, right))]}
    found = _cropped(page, box).find_tables({**_TABLE_SETTINGS, **lines})
    if (len(found) != 1 or len(found[0].rows) != len(table.rows) + 1 or len(found[0].columns) != len(table.columns)
            or not all(map(_BoxIndex([cell for cell in found[0].cells if cell]).holds, stray))):
        return table
    return found[0]


# A vertical rule that comes down through this share of the last row of a table at least, short of its bottom, still
# divides its cells (`_with_short_rules_through`)
_SHORT_RULE_REACH = 0.6


def _verticals_by_x(page: object) -> tuple[list[float], list[dict]]:
    """The page's vertical rules longer than 1pt in order of their x position, as (list of x positions, list of rules). Built
    once per page (`_closed_at_open_ends`). A rule whose position is not a number is at no column boundary and is left out."""
    def build() -> tuple[list[float], list[dict]]:
        ordered = sorted((edge for edge in page.vertical_edges if edge["bottom"] - edge["top"] > 1 and edge["x0"] == edge["x0"]),
                         key=lambda edge: edge["x0"])
        return [edge["x0"] for edge in ordered], ordered

    return _page_index(page, "verticals", build)


def _common_reach(verticals: list[dict], edges: list[float], at: float, direction: int) -> float:
    """The end reached by all the vertical rules that start at height `at` at each column boundary (`edges`) and continue downwards
    (`direction` 1) or upwards (-1). `at` if any boundary has no continuing line."""
    reach = math.inf if direction > 0 else -math.inf

    for x in edges:
        ends = [edge["bottom"] if direction > 0 else edge["top"] for edge in verticals if abs(edge["x0"] - x) <= 1.5
                and abs((edge["top"] if direction > 0 else edge["bottom"]) - at) <= 1.5]
        if not ends:
            return at
        reach = min(reach, max(ends)) if direction > 0 else max(reach, min(ends))

    return reach if edges else at


def _split_column_sections(table: object, bbox: tuple[float, float, float, float],
                           rows: list[list[str]]) -> list[tuple[tuple[float, float, float, float], list[list[str]], list[tuple]]]:
    """Split a ruled table (`table`, cell text `rows`) into groups of rows with different column boundaries. It is split only where
    two groups, each keeping the same column boundaries for `_SECTION_MIN_ROWS` rows or more, touch and neither side's boundaries are
    all contained in the other's; in a split table the columns that have no cell in that group (columns covered by merging) are
    removed. Without a split the single table is returned as is (one (bbox, rows, list of cell boxes)).

    pdfplumber read two touching tables (a 6-column '경비 내역' table right below a 4-column '인적 사항' grid) as one grid combining
    the column boundaries of both, so empty columns were inserted and the lower table's header became a data row (Pinned by:
    test_pdf_table_columns.py::TestAbuttingTablesWithDifferentColumns).
    Header rows and total rows that span columns are part of rows with different boundaries and are not split off.

    Nor are two groups split when the difference between them is merged cells of one grid (`_merged_from`, both ways): the
    groups have the same outer edges, and every cell of one that lies across a boundary of the other is either a block
    merged over all rows of its group or made of whole columns — it starts and ends at a boundary of the other group (for the
    lower group: of any row of the table above it, as far as that has been kept together). The cells of two tables drawn
    with different columns lie across each other's boundaries row by row and end in between them. A form with a block of
    two columns merged over rows 1-2 and, right below, a block of two other columns merged over rows 3-5 was split between
    the blocks, and its second half took a data row as its header (Pinned by:
    test_pdf_table_columns.py::TestAbuttingTablesWithDifferentColumns::test_merged_blocks_below_each_other_keep_one_table,
    test_merged_blocks_with_no_row_of_all_columns_keep_one_table, test_merged_blocks_overlapping_in_a_column_keep_one_table,
    test_rows_merged_from_a_column_that_a_block_above_covers_keep_one_table).
    A row elsewhere in the grid that has the boundaries of both groups says nothing: under a grid of four columns and a
    table of six, a month grid of twelve columns had the boundaries of both, and the three were read as one table of twelve
    columns (Pinned by: test_three_abutting_tables_stay_apart_when_the_third_has_the_columns_of_both,
    test_tables_stay_apart_when_the_rows_above_them_have_the_columns_of_both,
    test_table_below_a_block_with_a_boundary_of_its_own_is_another_table, test_narrower_table_below_a_grid_is_another_table).
    Each pair of neighbouring groups is looked at once, so the time grows with the number of rows.
    """
    table_rows = table.rows  # a property that regroups all the cells on every access
    if any(len(row.cells) != len(rows[0]) for row in table_rows):
        return [(bbox, rows, list(table.cells))]
    held = _row_cells(table_rows, table.cells)
    edges = [tuple(sorted({round(edge) for cell in row for edge in (cell[0], cell[2])})) for row in held]
    runs: list[list[int]] = []  # consecutive row numbers with the same boundaries

    for index, edge in enumerate(edges):
        if runs and _same_edges(edges[runs[-1][0]], edge):
            runs[-1].append(index)
        else:
            runs.append([index])

    sections = [list(runs[0])]
    grid = set(edges[0])  # the column boundaries of the rows of the section so far

    for previous, run in zip(runs, runs[1:], strict=False):
        above, below = edges[previous[0]], edges[run[0]]
        apart = (len(previous) >= _SECTION_MIN_ROWS and len(run) >= _SECTION_MIN_ROWS
                 and not _edges_within(above, below) and not _edges_within(below, above)
                 and not (_merged_from([held[index] for index in previous], below, set(below))
                          and _merged_from([held[index] for index in run], above, grid)))
        if apart:
            sections.append(list(run))
            grid = set(below)
        else:
            sections[-1].extend(run)
            grid.update(below)
    if len(sections) == 1:
        return [(bbox, rows, list(table.cells))]

    split = []

    for section in sections:
        cells = [[table_rows[index].cells[column] for column in range(len(rows[0]))] for index in section]
        columns = [column for column in range(len(rows[0])) if any(line[column] is not None for line in cells)]
        boxes = [cell for line in cells for cell in line if cell is not None]
        area = (min(box[0] for box in boxes), min(box[1] for box in boxes), max(box[2] for box in boxes), max(box[3] for box in boxes))
        split.append((area, [[rows[index][column] for column in columns] for index in section], boxes))
    return split


def _row_cells(table_rows: list[object], cells: list[tuple]) -> list[list[tuple]]:
    """The cells of each row of a ruled table: every cell whose vertical extent covers the middle of that row, so a vertically
    merged cell counts in every row it spans, not only in the row it starts in. Their left and right edges are the column
    boundaries of the row.

    With only the cells starting in a row, a merged cell at the outer edge (the right column merged over rows 1-3, the left
    column over rows 3-5) left the outer boundary out of the rows it covered, the rows looked like two groups with different
    boundaries, and the table was split in two, losing the left merged cell ('채소') (Pinned by:
    test_pdf_table_columns.py::TestAbuttingTablesWithDifferentColumns::test_merged_cells_at_the_outer_edges_keep_one_table).

    A row reaches from its top to the top of the next row (the last row to its bottom). The box of the row is not used: it is
    the union of the cells that start in the row, so a cell merged downwards makes it as tall as the merged cell (the pitfall
    recorded in `_cell_rows`), and its middle then lay in a row further down. In a form of two rows of four boxes, a row of two
    boxes beside a remarks box two rows high and a row of three boxes beside it, the row the remarks box starts in was measured
    inside the row of three boxes, the two looked like a group with columns of its own, and the form was split in two after
    its second row (Pinned by:
    test_pdf_table_columns.py::TestAbuttingTablesWithDifferentColumns::test_row_beside_a_taller_box_is_measured_at_its_own_height).
    """
    tops = sorted({row.bbox[1] for row in table_rows})
    middles = []
    for row in table_rows:
        below = bisect_right(tops, row.bbox[1])
        middles.append((row.bbox[1] + (tops[below] if below < len(tops) else row.bbox[3])) / 2)
    order = sorted(range(len(middles)), key=middles.__getitem__)
    ordered = [middles[index] for index in order]
    found: list[list[tuple]] = [[] for _ in table_rows]

    for cell in cells:
        if cell is None:
            continue
        for position in range(bisect_left(ordered, cell[1]), bisect_right(ordered, cell[3])):
            found[order[position]].append(cell)
    return found


def _same_edges(edges: tuple[int, ...], others: tuple[int, ...]) -> bool:
    return len(edges) == len(others) and all(abs(edge - other) <= 1 for edge, other in zip(edges, others, strict=True))


def _edges_within(edges: tuple[int, ...], others: tuple[int, ...]) -> bool:
    """Whether all column boundaries in `edges` are boundaries of `others` (within 1pt)."""
    return all(any(abs(edge - other) <= 1 for other in others) for edge in edges)


def _merged_from(group: list[list[tuple]], others: tuple[int, ...], grid: set[int]) -> bool:
    """Whether a group of rows (the cells of each of its rows, `_row_cells`) can be rows of the same table as the rows with
    the column boundaries `others`, with some cells merged: the two have the same outer edges, and every cell of the group
    that lies across a boundary of `others` either is a merged block — one cell reaching over all rows of the group, or over
    two or more of them — or starts and ends at a boundary of `grid`: it is made of whole columns.
    `_split_column_sections` says what this decides. The positions are compared as rounded numbers: the table finder has
    already snapped the rules of one boundary to one position.

    A block has to reach over more than one row, not over the whole group: two blocks merged in the same columns right
    below each other are rows with the same boundaries, so one group, and neither block reaches over all of it. A table of
    three columns with the first two merged over rows 1-2 and the last two merged over rows 3-4 and again over rows 5-6 was
    split after its second row and lost a column
    (Pinned by: test_pdf_table_columns.py::TestAbuttingTablesWithDifferentColumns::test_blocks_stacked_in_the_same_columns_keep_one_table).
    """
    first = group[0]
    if not first or min(round(cell[0]) for cell in first) != others[0] or max(round(cell[2]) for cell in first) != others[-1]:
        return False
    reach = Counter(cell for row in group for cell in row)  # how many rows of the group each cell reaches over
    enough = min(len(group), 2)
    for cell, rows in reach.items():
        left, right = round(cell[0]), round(cell[2])
        crossed = bisect_left(others, right) > bisect_right(others, left)  # a boundary of `others` inside the cell
        if crossed and rows < enough and not (left in grid and right in grid):
            return False
    return True


def _written_cells(cells: list[tuple]) -> list[tuple]:
    """The cells of a table whose text is in its rows. Of cells with one upper left corner a row holds the last alone
    (`pdfplumber.table.Table.rows`): the text of a cell as wide as the row that is under no other cell of it is nowhere in the
    table, and is left to the body (Pinned by: test_pdf_table_parts.py::TestCellsWithOneCorner)."""
    return list({(cell[0], cell[1]): cell for cell in cells}.values())


def _cross(first: tuple, second: tuple) -> bool:
    """Whether two boxes lie on each other in part (by more than `_SAME_CELL` both ways), neither in the other. Two tables of which
    that is true are two readings of the same rows: with their parts taken in, both would be written."""
    return (min(first[2], second[2]) - max(first[0], second[0]) > _SAME_CELL and min(first[3], second[3]) - max(first[1], second[1]) > _SAME_CELL
            and not _encloses(first, second) and not _encloses(second, first))


def _is_crossed_by_text(page: object, cells: list[tuple]) -> bool:
    """Whether two lines or more run over a side of one of the cells: no table, but the frame of a page with a table at its
    foot. The sides of that table went on up through the text of the page, which was cut at them. The share of
    `_border_through_running_text` does not see it: in the rows of the table the same side cuts nothing."""
    middles, chars = _text_by_middle(page)
    for x0, top, x1, bottom in cells:
        inside = chars[bisect_right(middles, top):bisect_left(middles, bottom)]
        for side in (x0, x1):
            if len({round((char["top"] + char["bottom"]) / 2) for char in inside
                    if char["x0"] + _ACROSS < side < char["x1"] - _ACROSS}) >= _LINES_ACROSS:
                return True
    return False


def _lie_on_each_other(cells: list[tuple]) -> bool:
    """Whether two of the cells share more than `_SAME_CELL` both ways."""
    open_cells: list[tuple] = []  # those that reach down to the cell being looked at
    for cell in sorted(cells, key=lambda cell: cell[1]):
        open_cells = [other for other in open_cells if other[3] - cell[1] > _SAME_CELL]
        if any(min(cell[2], other[2]) - max(cell[0], other[0]) > _SAME_CELL and min(cell[3], other[3]) - cell[1] > _SAME_CELL
               for other in open_cells):
            return True
        open_cells.append(cell)
    return False


def _parts_of(cells: list[tuple], inner: list[tuple]) -> set[int]:
    """The ids of the boxes of those of `inner` (candidates of `_real_tables` inside a table of these `cells`) that are some
    of its cells found a second time: three quarters of their cells or more (`_OWN_CELLS_OF_A_PART`) are cells of the table too,
    and it has more. The others come from other rules: one of them can be two cells of the whole,
    or the other way round. They are written as the whole has them.

    A table whose rules are not all of one thickness, or with cells shaded each as a box of its own beside a first column that
    names groups of rows, is found whole and in parts. The whole one then counted as a box around other tables and was left out
    (`_with_inner_tables`): the names of the groups, the header and the rows between were read as loose lines. A table
    whose own cells lie on each other was not found right as a whole, and takes none (Pinned by: test_pdf_table_parts.py)."""
    if not inner or _lie_on_each_other(cells):
        return set()
    is_own = _is_one_of(cells)

    def is_part(others: list[tuple]) -> bool:
        return len(others) < len(cells) and sum(map(is_own, others)) >= _OWN_CELLS_OF_A_PART * len(others)

    return {id(other[0]) for other in inner if is_part(other[2])}


def _is_one_of(cells: list[tuple]) -> Callable[[tuple], bool]:
    """Whether a cell is one of `cells`, within `_SAME_CELL` on every side."""
    places: dict[tuple[int, int], list[tuple]] = {}
    for cell in cells:
        places.setdefault((round(cell[0] / 4), round(cell[1] / 4)), []).append(cell)

    def is_own(cell: tuple) -> bool:
        column, row = round(cell[0] / 4), round(cell[1] / 4)
        return any(all(abs(a - b) <= _SAME_CELL for a, b in zip(own, cell, strict=True))
                   for x in (column - 1, column, column + 1) for y in (row - 1, row, row + 1) for own in places.get((x, y), ()))

    return is_own


def _found_once(candidates: list[tuple]) -> list[tuple]:
    """The candidates of `_real_tables` without those whose cells are all cells of an earlier one, and as many: one table found
    twice. Each was a box around the other, and both were left out."""
    kept: list[tuple] = []
    for candidate in candidates:
        cells = candidate[2]
        if not any(len(other[2]) == len(cells) and all(abs(a - b) <= 2 * _SAME_CELL for a, b in zip(other[0], candidate[0], strict=True))
                   and all(map(_is_one_of(other[2]), cells)) for other in kept):
            kept.append(candidate)
    return kept


def _with_inner_tables(table: object, rows: list[list[str]], inner: list[tuple]) -> list[list[str]] | None:
    """If the ruled table `table` (cell text `rows`) that encloses other ruled tables (`inner` = candidates of `_real_tables`) is a
    form containing tables within a table, the cell text with the inner tables spread out in place of the outer cell; otherwise None
    (the outer table is a layout box and is discarded).

    It counts as a form only when every inner table has an outer cell containing it, the row of that cell has other cell text
    (labels) and all of it is `_NESTED_LABEL_MAX` characters or less (deliberate, conservative — one cell holding inner tables per
    row). When the inner table holds all the text of that cell (lines above and below the table become rows before and after), the
    row is expanded to the inner table's row count and the label is repeated on every row ('학력 | 기간 | 학교명 | …'); otherwise (the
    inner table was found for only some rows and text remains beside it, or several tables in one cell) the outer cell's text is
    kept as is. Either way the inner table is not emitted separately. In a résumé printed by Chrome the outer table was discarded as
    'a box enclosing another table', so '성명' and '홍길동' were scattered into paragraphs and '학력' was separated from its table
    (Pinned by: test_pdf_nested_tables.py::TestNestedTables::test_inner_table_found_apart_keeps_the_outer_label_on_its_rows,
    test_inner_table_found_only_in_part_is_kept_as_the_outer_cell_text, test_unit_line_under_the_inner_table_becomes_a_row_after_it).
    """
    if len(rows) != len(table.rows):
        return None  # a table whose header was merged or whose inner-table cell rows were removed
    holders: dict[int, tuple[int, list[tuple]]] = {}  # row → (column, inner tables in that cell)

    for other in inner:
        place = next(((row, column) for row, line in enumerate(table.rows) for column, cell in enumerate(line.cells)
                      if cell is not None and _encloses(cell, other[0])), None)
        if place is None:
            return None
        column, held = holders.setdefault(place[0], (place[1], []))
        if column != place[1]:
            return None
        held.append(other)

    for row, (column, _) in holders.items():
        labels = [text for index, text in enumerate(rows[row]) if index != column and text.strip()]
        if not labels or any(len(text) > _NESTED_LABEL_MAX for text in labels):
            return None

    # The holder cell of each spread row: (first column, number of columns it covers, rows to put in its place). A column
    # at the end of a holder cell is widened by the inner columns the cell lacks, and every other row gets empty cells
    # there too, so the columns to the right of the holder stay under their own header — padding only the ends of the
    # rows put '비고1' of the rows above under the inner table's second column
    # (Pinned by: test_pdf_nested_tables.py::TestNestedTables::test_columns_right_of_the_inner_table_stay_aligned).
    spreads: dict[int, tuple[int, int, list[list[str]]]] = {}
    for row, cells in enumerate(rows):
        column, held = holders.get(row, (0, []))
        around = _text_around(table.page.chars, table.rows[row].cells[column], held[0]) if len(held) == 1 else None
        if around is None:
            continue
        width = 1 + next((count for count, cell in enumerate(table.rows[row].cells[column + 1:]) if cell is not None),
                         len(cells) - column - 1)
        above, below = around
        spreads[row] = (column, width, [*([[above]] if above else []), *held[0][1], *([[below]] if below else [])])
    extra = [0] * max(len(cells) for cells in rows)  # empty cells added after each column
    for column, width, inner_rows in spreads.values():
        end = min(column + width, len(extra)) - 1
        extra[end] = max(extra[end], max(len(inner_row) for inner_row in inner_rows) - width)

    def widened(cells: list[str], start: int = 0) -> list[str]:  # `cells` are the cells from column `start` on
        return [part for index, cell in enumerate(cells, start) for part in (cell, *[""] * (extra[index] if index < len(extra) else 0))]

    spread: list[list[str]] = []
    for row, cells in enumerate(rows):
        if row not in spreads:
            spread.append(widened(cells))
            continue
        column, width, inner_rows = spreads[row]
        room = width + sum(extra[column:column + width])
        spread.extend([*widened(cells[:column]), *inner_row, *[""] * (room - len(inner_row)), *widened(cells[column + width:], column + width)]
                      for inner_row in inner_rows)

    width = max(len(cells) for cells in spread)
    return [[*cells, *[""] * (width - len(cells))] for cells in spread]


def _text_around(chars: list[dict], cell: tuple, inner: tuple) -> tuple[str, str] | None:
    """Text inside the outer cell `cell` that lies outside the cells of the inner table (`inner` = a candidate of `_real_tables`):
    (text above the table, text below the table). None if there are characters beside the table (the inner table was found only in
    part). A unit line ('(단위: 천원)') or caption becomes a row before or after the inner table."""
    bbox, _, inner_cells = inner[:3]
    outside = [char for char in chars
               if char["text"].strip() and _inside_any(char, [cell]) and not _inside_any(char, inner_cells)]
    if any(bbox[1] <= (char["top"] + char["bottom"]) / 2 <= bbox[3] for char in outside):
        return None
    lines: dict[int, set[float]] = {}  # line → the inner-table columns (left edge) the line's characters lie in

    # A line lying across two or more columns of the inner table is not a unit line or caption but a row that was not found as table
    for char in outside:
        middle = (char["x0"] + char["x1"]) / 2
        columns = lines.setdefault(round(char["top"] / _TABLE_ROW_TOLERANCE), set())
        columns.update(x0 for x0, _, x1, _ in inner_cells if x0 <= middle <= x1)
    if any(len(columns) >= 2 for columns in lines.values()):
        return None

    above = _text_outside([char for char in outside if char["bottom"] < bbox[1] + 1], cell, [])
    below = _text_outside([char for char in outside if char["top"] > bbox[3] - 1], cell, [])
    return above, below


# A header row set above a ruled table's top rule: its line is this many character heights above the rule at most, the
# line above it this many at least, and its cells hold this many words at most
_HEADER_ABOVE_GAP = 2.0
_HEADER_ABOVE_APART = 2.0
_HEADER_ABOVE_WORDS = 4
# ... and between the words of two columns it leaves this many character heights at least
_HEADER_ABOVE_GUTTER = 1.0


def _with_headers_above(page: object, tables: list) -> list:
    """The ruled tables, each with the row of column headers set right above its top rule added as its first row.

    A slide names the columns of a table on a line over its top rule, with no rule of their own ('OCR', 'Recommendation',
    'Product semantic search' over the three columns beside the row labels): the names fell out of the table as
    paragraphs above it (benchmark 01030000000182). Added only to a table whose first row is not short cells already,
    when that line is one line within `_HEADER_ABOVE_GAP` character heights of the rule, set apart from the line above
    it, wholly within the table's width, and short pieces in all its columns but one at most, each piece in one column
    and a gap of a character height at least between two columns — a title over a table runs across them. Characters in a
    cell of any table are left out, and no other table may end right above: the last row of the table above is no
    header of the next (Pinned by:
    test_pdf_table_columns.py::TestHeaderAboveTheTopRule).
    """
    if not tables:
        return tables
    # characters in a cell of any table are that table's: the last row of a table above is no header of the one below
    held = _BoxIndex([box for _, _, boxes, _ in tables for box in boxes if box]).holds
    chars = sorted((char for char in page.chars if char["text"] and char["top"] == char["top"] and char["bottom"] == char["bottom"]
                    and not held(char)), key=lambda char: char["bottom"])
    bottoms = [char["bottom"] for char in chars]
    added = []
    for bbox, rows, boxes, header in tables:
        near = chars[bisect_right(bottoms, bbox[1] - 60):bisect_right(bottoms, bbox[1] + 0.5)]
        others = [other for other, _, _, _ in tables if other is not bbox]
        found = _header_above(near, bbox, rows, boxes, others) if header is None else None
        if found is None:
            added.append((bbox, rows, boxes, header))
            continue
        cells, top = found
        firsts = sorted((box for box in boxes if box and abs(box[1] - bbox[1]) <= 1.5), key=lambda box: box[0])
        added.append(((bbox[0], top, bbox[2], bbox[3]), [cells, *rows],
                      [*((box[0], top, box[2], bbox[1]) for box in firsts), *boxes], None))
    return added


def _header_above(chars: list[dict], bbox: tuple, rows: list, boxes: list,
                  others: list | tuple = ()) -> tuple[list[str], float] | None:
    x0, top = bbox[0], bbox[1]
    firsts = sorted((box for box in boxes if box and abs(box[1] - top) <= 1.5), key=lambda box: box[0])
    if len(rows) < 2 or len(firsts) < 3 or len(firsts) != len(rows[0]):
        return None
    above = [char for char in chars if char["text"].strip() and char["bottom"] <= top + 0.5 and char["bottom"] > top - 60]
    if not above:
        return None
    lowest = max(char["bottom"] for char in above)
    line = [char for char in above if char["bottom"] > lowest - 1.5]
    height = statistics.median(char["bottom"] - char["top"] for char in line)
    line_top = min(char["top"] for char in line)
    if top - lowest > height * _HEADER_ABOVE_GAP:
        return None
    in_line = {id(char) for char in line}
    if any(char["bottom"] > line_top - height * _HEADER_ABOVE_APART for char in above if id(char) not in in_line):
        return None
    # another table ends right above: the line is between two tables, or one table split in two
    if any(other[3] > line_top - height * _HEADER_ABOVE_APART and other[1] < top - 0.5 and other[0] < bbox[2] and other[2] > x0
           for other in others):
        return None
    if min(char["x0"] for char in line) < x0 - 1.5 or max(char["x1"] for char in line) > bbox[2] + 1.5:
        return None
    # A table whose first row is short cells already has its header; the line over it is its title
    if all(len((cell or "").split()) <= _HEADER_ABOVE_WORDS for cell in rows[0]):
        return None
    cells = [""] * len(firsts)
    previous = None
    for char in sorted(line, key=lambda char: char["x0"]):
        middle = (char["x0"] + char["x1"]) / 2
        column = next((index for index, box in enumerate(firsts) if box[0] <= middle <= box[2]), None)
        if column is None:
            return None
        # From one column to the next the line leaves a gap: a title or a sentence goes on across the boundary
        if previous is not None and column != previous[0] and char["x0"] - previous[1] < height * _HEADER_ABOVE_GUTTER:
            return None
        cells[column] += char["text"]
        previous = (column, char["x1"])
    spaces = [char for char in chars if not char["text"].strip() and line_top - 1 <= char["top"] and char["bottom"] <= top + 0.5]
    texts = [" ".join(_words_of(firsts, line + spaces, index)) for index in range(len(cells))]
    if sum(1 for text in texts if text) < len(texts) - 1 or any(len(text.split()) > _HEADER_ABOVE_WORDS for text in texts):
        return None
    return texts, line_top - 1.0


def _words_of(firsts: list, line: list[dict], column: int) -> list[str]:
    """The words of one header cell: its characters left to right, split at a space drawn as a character or where two
    stand apart by a third of their height."""
    words, last = [""], None
    for char in sorted((char for char in line if firsts[column][0] <= (char["x0"] + char["x1"]) / 2 <= firsts[column][2]),
                       key=lambda char: char["x0"]):
        if not char["text"].strip():
            words.append("")
        else:
            if last is not None and char["x0"] - last["x1"] > (char["bottom"] - char["top"]) / 3:
                words.append("")
            words[-1] += char["text"]
            last = char
    return [word for word in words if word]
