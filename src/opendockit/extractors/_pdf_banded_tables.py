"""Tables drawn with horizontal rules only: a rule above, a rule under the header row and a rule below, all of one width
and with no vertical line (the tables of papers and textbooks). Run after the borderless tables, on the lines they left.
"""

from collections.abc import Collection
import re
from statistics import median

from opendockit._compat import sum
from opendockit.extractors._pdf_continued_tables import _same_columns
from opendockit.extractors._pdf_drawings import _are_labels_of_a_figure, _is_drawing, _row_boxes
from opendockit.extractors._pdf_model import _Line, _original_lines_of, _Page, _Table, _visual_rows
from opendockit.extractors._pdf_wrapped_cells import _CENTRED_CELL_RATIO
from opendockit.markdown import render_table


# How far (pt) the ends of two rules may differ and still be rules of one table, and how close two rules may lie and still
# be one rule (a rule drawn as a thin rectangle has two sides).
_EXTENT_TOLERANCE = 2.0
_SAME_RULE_GAP = 2.5
# The narrowest gap (pt) between the text of two columns, measured over every row of the table.
_GUTTER_MIN = 3.0
# How far (pt) a line may reach past the ends of the rules and still belong to the table.
_OVERHANG = 3.0
# With rules between the rows, a band holding more visual rows than this is not one row of wrapped cells.
_BAND_MAX_LINES = 4
_MIN_BODY_ROWS = 2
# A region taller than this share of the page between two rules is the page's own frame (a rule under the running header
# and one over the footer), not a table.
_REGION_MAX_HEIGHT_RATIO = 0.8
# The caption of a table ('Table 8:', 'TABLE II', '표 3'), looked for within `_CAPTION_REACH` line heights above the first
# rule and under the last.
_TABLE_CAPTION = re.compile(r"^(?:(?i:table|tab\.)|표)\s*[\dIVXA-Z]")
_CAPTION_REACH = 4.0
# A grid with fewer of its cells filled than this is the value labels of a chart between its grid lines.
_FILLED_MIN = 0.5
# A page with more rules than this is a drawing or a dense form; its rules are compared pair by pair here, so it is left.
_RULES_MAX = 400
# The shortest vertical line (pt) that counts as the side of a box or a column line.
_UPRIGHT_MIN = 5.0
# The widest space between two parts of one table, in line heights (`_are_one_table`)
_PART_GAP_MAX = 1.0
_PAGE_NUMBER = re.compile(r"^\d{1,4}$")


def _extract_banded_tables(page: _Page) -> None:
    """Make tables of the regions between horizontal rules of one width and take their lines out of the body flow.

    Three rules or more are a table with the first band as its header. Two rules are a table only with a caption
    ('Table 6.1: …') right above or below — a pair of rules alone also frames a quotation or the page itself. No
    vertical line may stand in the region or at its ends (`_has_uprights`): the box around the title of a Korean press
    release and the box under it are three rules of one width too.
    The columns are the stretches no text of any row crosses; a region of one column is left, a paragraph between rules
    or a list — one column is written as paragraphs anyway (`render_table`). Left as they are too: the value labels of a chart between its grid lines
    (few cells filled, `_FILLED_MIN`) and a list of contents (a last column of rising page numbers).
    Pinned by: test_pdf_banded_tables.py; judged on the scorecards (`evals/README.md`).
    """
    if page.simple or not 2 <= len(page.rules) <= _RULES_MAX or not page.lines:
        return
    used: set[int] = set()
    for left, right, tops in _rule_groups(page.rules):
        if tops[-1] - tops[0] > page.height * _REGION_MAX_HEIGHT_RATIO:
            continue
        if any(table.top < tops[-1] and table.bottom > tops[0] and table.x0 < right and table.x1 > left for table in page.tables):
            continue
        if _crossed_by_bars(page, left, right, tops) or _has_uprights(page, left, right, tops):
            continue
        found = _banded_table(page, left, right, tops, used)
        if found is None:
            continue
        table, lines = found
        if _are_labels_of_a_figure(page.named_figures, lines, table.rows):
            continue  # the grid lines of a chart in a named figure are rules of one width too (Pinned by: test_pdf_named_figures.py)
        boxes = _row_boxes(table.spans, table.top, table.bottom, len(table.rows))
        if _is_drawing(boxes, page.strokes):
            page.drawings.extend(boxes)
            continue
        page.tables.append(table)
        used.update(id(original) for line in lines for original in _original_lines_of(line))
    if used:
        page.lines = [line for line in page.lines if id(line) not in used]


def _join_parts_between_rules(page: _Page, of: Collection[int] | None = None) -> None:
    """Make one table of the borderless tables that lie one under another between the rules of one table.

    Groups of rows are set apart by a rule or by some space, and the search for aligned rows ended there: a table of
    four groups came out as four, three of them without a header. The rows a writer shades at the end of such a table
    are found as a ruled table of their own, and join the rows above them too. See `_are_one_table` for when.
    With `of` (the `id` of tables), only parts of those tables are joined.
    Pinned by: test_pdf_banded_tables.py::TestTableInParts
    """
    if page.simple or not 2 <= len(page.rules) <= _RULES_MAX or len(page.tables) < 2:
        return
    groups = _rule_groups(page.rules)
    whole: list[_Table] = []
    joined: dict[int, _Table] = {}
    for table in sorted(page.tables, key=lambda table: table.top):
        upper = next((other for other in reversed(whole) if (of is None or id(other) in of or id(table) in of)
                      and _are_one_table(page, other, table, groups)), None)
        if upper is None:
            whole.append(table)
        else:
            _append_rows(upper, table)
            joined[id(upper)] = upper
    for table in joined.values():  # written once, however many parts it had
        table.text = render_table(table.rows)
    if joined:
        kept = {id(table) for table in whole}
        page.tables = [table for table in page.tables if id(table) in kept]


def _are_one_table(page: _Page, upper: _Table, lower: _Table, groups: list[tuple[float, float, list[float]]]) -> bool:
    """Whether two tables are parts of one: right under each other (`_PART_GAP_MAX`) with no text between and the same
    columns, between two rules of one width, and no more than one rule of any width between them. Two tables of their own
    have the last rule of one and the first rule of the other between them, a title, or a header each (`_begins_again`).

    Not two ruled tables, whose cells are drawn: boxes of one form set one under another (the courses of a list, the
    months of a calendar, the blocks of a price list) share their columns and are tables of their own. Nor where a vertical
    line stands, nor where a text stands beside the parts between the same rules: the day of each group of a schedule
    keeps its place between them, and would lose it."""
    gap = lower.top - upper.bottom
    if not -_SAME_RULE_GAP <= gap <= max(upper.bottom - upper.top, lower.bottom - lower.top):
        return False
    if (len(upper.spans) != len(lower.spans) or not (upper.lines or lower.lines)
            or any(table.formula or table.cell_lines for table in (upper, lower))
            or lower.merges or (upper.merges and (upper.cells or not upper.unmerged_header))):
        # `cell_lines`: a picture stands in a cell, and is placed by the boxes of the cells. The merged cells of a table
        # without a grid are those of its header (`_pdf_group_headers`) and stay where they are when rows follow.
        return False
    if gap > _PART_GAP_MAX * median(line.height for row in (*upper.lines[-1:], *lower.lines[:1]) for line in row):
        return False
    if not _same_columns(upper.spans, lower.spans) or _begins_again(upper.rows, lower.rows):
        return False
    left, right = min(upper.x0, lower.x0), max(upper.x1, lower.x1)
    between = {round(top) for top, start, end in page.rules
               if upper.bottom - _SAME_RULE_GAP < top < lower.top + _SAME_RULE_GAP
               and min(end, right) - max(start, left) >= (right - left) / 2}  # not the line under a value
    if len(between) > 1:
        return False
    for start, end, tops in groups:
        above = [top for top in tops if top <= upper.top + _SAME_RULE_GAP]
        below = [top for top in tops if top >= lower.bottom - _SAME_RULE_GAP]
        if start > left + _OVERHANG or end < right - _OVERHANG or not above or not below:
            continue
        if (below[0] - above[-1] <= page.height * _REGION_MAX_HEIGHT_RATIO
                and not any(upper.top < (line.top + line.bottom) / 2 < lower.bottom and line.x0 < end and line.x1 > start for line in page.lines)
                and not _has_uprights(page, start, end, [above[-1], below[0]])):
            return True
    return False


def _begins_again(upper: list[list[str]], lower: list[list[str]]) -> bool:
    """Whether the rows of a lower part begin with a header of their own: the names over the values are those of the upper
    part again ('Assets | 2024 | 2023' and 'Liabilities | 2024 | 2023'), or names without a digit over a row of numbers,
    as in the upper part ('Panel A | OLS | IV' and 'Panel B | Low | High')."""
    names = lower[0][1:]
    if any(names) and names == upper[0][1:]:
        return True
    return all(_names_over_numbers(rows) for rows in (upper, lower))


def _names_over_numbers(rows: list[list[str]]) -> bool:
    return (len(rows) > 1 and all(cell and not any(map(str.isdigit, cell)) for cell in rows[0][1:])
            and all(any(map(str.isdigit, cell or "")) for cell in rows[1][1:]))


def _append_rows(upper: _Table, lower: _Table) -> None:
    upper.rows = [*upper.rows, *lower.rows]
    # the pieces of the rows are kept only when every row has them, the boxes of cells never
    upper.lines = [*upper.lines, *lower.lines] if upper.lines and lower.lines else []
    upper.cells, upper.bands, upper.cell_lines, upper.open_below = (), (), {}, ()
    upper.spans = tuple((min(first[0], second[0]), max(first[1], second[1]))
                        for first, second in zip(upper.spans, lower.spans, strict=True))
    upper.bottom, upper.x0, upper.x1 = max(upper.bottom, lower.bottom), min(upper.x0, lower.x0), max(upper.x1, lower.x1)


def _upright_rules(page: object) -> list[tuple[float, float, float]]:
    """(x, top, bottom) of the vertical lines of a pdfplumber page at least `_UPRIGHT_MIN` long: drawn lines and filled
    rectangles no wider than a rule."""
    found = [((line["x0"] + line["x1"]) / 2, line["top"], line["bottom"]) for line in page.lines  # type: ignore[attr-defined]
             if line["x1"] - line["x0"] <= 1 and line["bottom"] - line["top"] >= _UPRIGHT_MIN]
    found += [((rect["x0"] + rect["x1"]) / 2, rect["top"], rect["bottom"]) for rect in page.rects  # type: ignore[attr-defined]
              if rect["x1"] - rect["x0"] <= _SAME_RULE_GAP and rect["bottom"] - rect["top"] >= _UPRIGHT_MIN]
    return found


def _has_uprights(page: _Page, left: float, right: float, tops: list[float]) -> bool:
    """Whether a vertical line stands between the ends of the rules or at one of them, anywhere from the first rule to
    the last: the side of a box or the column line of a grid. Such a region is left to the search for ruled tables — the
    box around a title and the box under it share their width, and their sides are what tells them from three rules."""
    return any(left - _EXTENT_TOLERANCE <= x <= right + _EXTENT_TOLERANCE and top < tops[-1] - _SAME_RULE_GAP and bottom > tops[0] + _SAME_RULE_GAP
               for x, top, bottom in page.uprights)


def _crossed_by_bars(page: _Page, left: float, right: float, tops: list[float]) -> bool:
    """Whether a filled rectangle narrower than half the region stands across one of its rules: the bar of a chart over
    its grid lines. The shading of a table lies between its rules or runs their whole width."""
    return any(band_right - band_left < (right - left) / 2 and band_left < right and band_right > left
               and any(top + _SAME_RULE_GAP < rule < bottom - _SAME_RULE_GAP for rule in tops)
               for top, bottom, band_left, band_right in page.bands)


def _rule_groups(rules: list[tuple[float, float, float]]) -> list[tuple[float, float, list[float]]]:
    """(left end, right end, tops from the top down) of each set of two or more rules of one width."""
    groups: list[tuple[float, float, list[float]]] = []
    for top, left, right in sorted(rules, key=lambda rule: (rule[1], rule[2], rule[0])):
        for group_left, group_right, tops in groups:
            if abs(group_left - left) <= _EXTENT_TOLERANCE and abs(group_right - right) <= _EXTENT_TOLERANCE:
                tops.append(top)
                break
        else:
            groups.append((left, right, [top]))
    found = []
    for left, right, tops in groups:
        tops.sort()
        apart = [top for index, top in enumerate(tops) if index == 0 or top - tops[index - 1] > _SAME_RULE_GAP]
        if len(apart) >= 2:
            found.append((left, right, apart))
    return sorted(found, key=lambda group: group[2][0])


def _pieces(line: _Line) -> list[tuple[float, float, str]]:
    return list(line.parts) if line.parts else [(line.x0, line.x1, line.text)]


def _columns(lines: list[_Line]) -> list[tuple[float, float]]:
    """The stretches of the width that hold text, split wherever no line has any for `_GUTTER_MIN` or more."""
    columns: list[list[float]] = []
    for start, end, _ in sorted(piece for line in lines for piece in _pieces(line)):
        if columns and start - columns[-1][1] < _GUTTER_MIN:
            columns[-1][1] = max(columns[-1][1], end)
        else:
            columns.append([start, end])
    return [(start, end) for start, end in columns]


def _cells(row: list[_Line], columns: list[tuple[float, float]]) -> list[str]:
    cells = [""] * len(columns)
    for line in row:
        for start, end, text in _pieces(line):
            middle = (start + end) / 2
            column = next((index for index, (low, high) in enumerate(columns) if low <= middle <= high), None)
            if column is None or not text.strip():
                continue
            cells[column] = f"{cells[column]} {text.strip()}" if cells[column] else text.strip()
    return cells


def _banded_table(page: _Page, left: float, right: float, tops: list[float], used: set[int]) -> tuple[_Table, list[_Line]] | None:
    within = [line for line in page.lines if id(line) not in used and left - _OVERHANG <= (line.x0 + line.x1) / 2 <= right + _OVERHANG]
    inside = [line for line in within if tops[0] < (line.top + line.bottom) / 2 < tops[-1]]
    if not inside or any(line.x0 < left - _OVERHANG or line.x1 > right + _OVERHANG for line in inside):
        return None
    bands = [_visual_rows([line for line in inside if upper < (line.top + line.bottom) / 2 < lower])
             for upper, lower in zip(tops, tops[1:], strict=False)]
    bands = [band for band in bands if band]
    if not bands:
        return None
    reach = median(line.height for line in inside) * _CAPTION_REACH
    captioned = any(_TABLE_CAPTION.match(line.text) for line in within
                    if 0 <= tops[0] - line.bottom <= reach or 0 <= line.top - tops[-1] <= reach)
    if len(tops) >= 3:
        if len(bands) < 2:
            return None
        header, body_bands = bands[0], bands[1:]
    else:
        if not captioned:
            return None
        header, body_bands = [bands[0][0]], [bands[0][1:]]
        if not body_bands[0]:
            return None
    lines = [line for row in header for line in row] + [line for band in body_bands for row in band for line in row]
    columns = _columns(lines)
    if len(columns) < 2:
        return None
    # With a rule between every two rows a band is one row, its lines the wrapped lines of its cells; otherwise each
    # visual row is a row, and one that leaves the first column empty continues the cells of the row above.
    ruled_rows = len(body_bands) >= _MIN_BODY_ROWS and all(len(band) <= _BAND_MAX_LINES for band in body_bands)
    grid = [_joined([_cells(row, columns) for row in header], " ")]
    for band in body_bands:
        rows = [_cells(row, columns) for row in band]
        if ruled_rows:
            grid.append(_joined(rows, "<br>"))
            continue
        for cells in _with_names_between_their_lines(band, rows):
            if len(columns) > 1 and not cells[0] and len(grid) > 1:
                grid[-1] = _joined([grid[-1], cells], "<br>")
            else:
                grid.append(cells)
    if len(grid) - 1 < _MIN_BODY_ROWS and not (len(columns) >= 2 and len(grid) == 2 and len(tops) >= 3):
        return None
    filled = sum(1 for row in grid[1:] for cell in row if cell)
    if filled < (len(grid) - 1) * len(columns) * _FILLED_MIN:
        return None
    pages = [row[-1] for row in grid]
    if all(_PAGE_NUMBER.match(page) for page in pages) and all(int(lower) >= int(upper) for upper, lower in zip(pages, pages[1:], strict=False)):
        return None
    table = _Table(top=min(line.top for line in lines), text=render_table(grid), bottom=max(line.bottom for line in lines),
                   x0=min(line.x0 for line in lines), x1=max(line.x1 for line in lines), rows=grid, spans=tuple(columns))
    return table, lines


def _with_names_between_their_lines(band: list[list[_Line]], rows: list[list[str]]) -> list[list[str]]:
    """The cells of the rows of a band, with one row made of three where a name stands between the two lines of its values.

    A table of regressions sets the name of a variable at the middle of its coefficients and the errors in brackets under
    them: three rows of text, of which the first, without a name, was taken for more of the row above. Each name had its own
    errors and the coefficients of the next variable. The name reaches into the height of both lines, as no line of its
    own does, and its middle is theirs (`_CENTRED_CELL_RATIO`)
    (Pinned by: test_pdf_banded_tables.py::TestNamesBetweenTheLinesOfTheirValues)."""
    joined: list[list[str]] = []
    index = 0
    while index < len(rows):
        if (index + 2 < len(rows) and _is_name_between(band[index:index + 3], rows[index:index + 3])
                and _stands_apart(band, index, index + 3)):
            joined.append(_joined(rows[index:index + 3], "<br>"))
            index += 3
        else:
            joined.append(rows[index])
            index += 1
    return joined


def _stands_apart(band: list[list[_Line]], start: int, end: int) -> bool:
    """Whether the rows before `start` and from `end` on are farther off than the two lines of values are from each other: the first
    line may be the errors of the row above, under its coefficients."""
    def gap(above: list[_Line], below: list[_Line]) -> float:
        return min(line.top for line in below) - max(line.bottom for line in above)

    between = gap(band[start], band[end - 1])
    return (start == 0 or gap(band[start - 1], band[start]) > between) and (end == len(band) or gap(band[end - 1], band[end]) > between)


def _is_name_between(lines: list[list[_Line]], cells: list[list[str]]) -> bool:
    """Whether the second of three rows is a name alone, and the others are the lines of its values above and below its middle."""
    above, name, below = lines
    if cells[0][0] or cells[2][0] or not cells[1][0] or any(cells[1][1:]):
        return False
    top, bottom = min(line.top for line in name), max(line.bottom for line in name)
    upper, lower = max(line.bottom for line in above), min(line.top for line in below)
    middle = (min(line.top for line in above) + max(line.bottom for line in below)) / 2
    return top < upper <= lower + 1 and lower < bottom and abs((top + bottom) / 2 - middle) <= (bottom - top) * _CENTRED_CELL_RATIO


def _joined(rows: list[list[str]], joint: str) -> list[str]:
    """The rows as one, the cells of each column joined with `joint`."""
    return [joint.join(cell for cell in column if cell) for column in zip(*rows, strict=True)]
