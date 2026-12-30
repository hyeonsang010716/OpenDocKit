"""The text of the cells of a ruled table: the rows of a cell, lines wrapped inside a cell joined, text repeated below a
merged cell, and cells whose text is drawn sideways.
"""

from bisect import bisect_left, bisect_right
from heapq import heappop, heappush
from operator import itemgetter
import re
import unicodedata

from pdfplumber.utils import cluster_objects, extract_text

from opendockit._compat import sum
from opendockit.extractors._pdf_artifacts import _is_sideways, _sideways_paragraphs
from opendockit.extractors._pdf_bidi import (
    _RIGHT_TO_LEFT,
    _holds_leftward_letter,
    _is_mark,
    _mostly_leftwards,
)
from opendockit.extractors._pdf_chars import _SPACING_TOLERANCE, _glyph_gaps, _letter_spaced_text, _letter_spacings, _text_from_chars
from opendockit.extractors._pdf_mark_rows import _with_marks_in_rows
from opendockit.extractors._pdf_model import (
    _BULLET_START,
    _TABLE_ROW_TOLERANCE,
    _box_area,
    _BoxIndex,
    _encloses,
    _inside_any,
    _page_index,
    _text_by_middle,
)
from opendockit.extractors._pdf_pdfminer import _LAPARAMS
from opendockit.extractors._pdf_wide_spacing import _without_spacing_gaps
from opendockit.markdown import MERGED_REPEAT_MAX_CHARS


# Tolerance for grouping the characters of a table cell into words. The pdfplumber default (a fixed 3pt) is larger than the word
# gap of a 10–11pt font (0.2 × the character size), so spaces disappeared in table cells only. It is made proportional to the
# character size, on the same basis as body lines (pdfminer word_margin 0.1)
# (Pinned by: test_quality.py::test_pdf_table_cell_keeps_spaces_between_words_in_small_fonts).
_CELL_TEXT = {"x_tolerance_ratio": _LAPARAMS["word_margin"]}


# List number at the start of a cell text line ('1)', '(2)', '가.', '①'). The break before such a line is not a wrap caused by the
# cell width (`_soft_wrapped`).
_BARE_LIST_NUMBER = re.compile(r"^(?:\(?(?:\d{1,3}|[가나다라마바사아자차카타파하])[.)]|\((?:\d{1,3}|[가나다라마바사아자차카타파하])\)|[①-⑳])")



def _cell_rows(table: object) -> list[list[str | None]]:
    """The cell text of a table. The value of a vertically merged cell is repeated on the rows below too (same rule as
    markdown.TableGrid: repeat vertically, first cell only horizontally), unless it is longer than
    `markdown.MERGED_REPEAT_MAX_CHARS`.

    pdfplumber gives None for positions hidden by a merge. A cell box spanning several rows is a vertical merge, so the None
    values on the lower rows of that column are filled with the first row's value. None values produced by a horizontal merge
    are left as they are (header merging uses them)
    (pinned by: test_quality.py::test_pdf_table_with_dotted_cell_borders_keeps_rows_and_repeats_merged_cell).

    A cell enclosing two or more other cells is not a merge but a cell holding an inner table (the inner table touches the
    outer border and is caught as one table). Only the text outside the inner cells is kept in that cell and it is not
    repeated, and the first row of such a cell is dropped when it has no such text and holds only values repeated on the row
    below (deliberate). The whole text of the inner table was repeated on every inner row and tripled the character count of
    a LibreOffice résumé (pinned by: test_pdf_nested_tables.py::TestNestedTables::
    test_inner_table_caught_as_cells_of_the_outer_table_is_not_repeated).

    The middle of a row or column is measured not from `row.bbox`/`column.bbox` but from the band where all the cells of
    that row or column overlap (the latest-starting cell to the earliest-ending cell) (deliberate). The box swells by the
    merged cell (a first row containing a cell that spans three rows, a first column containing a '합계' (total) cell that
    spans two columns), its middle moves into another row or column, and the repetition was lost in tables with both
    vertical and horizontal merges (pinned by: test_pdf.py::TestRuledTables::
    test_vertical_merge_is_repeated_in_every_row_when_another_row_merges_columns). The band ends at the start of the next
    row or column at the latest: when every cell starting in a row is merged downwards, the earliest end is the bottom of a
    lower row, the middle fell on the boundary with the next row, and a merged cell ending at that boundary counted that
    row as its own. In a table whose two columns merge staggered pairs of rows, the value of one merge was copied into a
    row it does not cover and the row it does cover kept another merge's text ('| 구현 | 기획팀 |') (Pinned by:
    test_pdf_table_columns.py::TestStaggeredMerges).
    """
    rows = _extracted(table)
    _read_sideways_cells(table, rows)
    _join_soft_wraps(table, rows)
    row_middles = _shared_middles([row.cells for row in table.rows], 1, 3)
    column_middles = _shared_middles([column.cells for column in table.columns], 0, 2)
    containers: list[int] = []  # rows where a cell holding an inner table starts
    # The rows and columns a cell covers are looked up by bisection over the sorted middles, and the cells a merged cell may
    # enclose only among those of its own height bands (`_BoxIndex.near`): scanning every cell of the table for every
    # merged cell took time with the square of the cells, 1.3 seconds for a ruled table of 4,500 cells merged over two rows
    # each (Pinned by: test_pdf_resource_limits.py::TestManyMergedCells)
    by_row, by_column = _sorted_middles(row_middles), _sorted_middles(column_middles)
    nearby = _BoxIndex([cell for cell in table.cells if cell])

    for cell in table.cells:
        x0, top, x1, bottom = cell
        spanned = sorted(_middles_within(by_row, top, bottom))
        column = min(_middles_within(by_column, x0, x1), default=None)
        if len(spanned) < 2 or column is None or column >= len(rows[spanned[0]]) or not rows[spanned[0]][column]:
            continue
        inner = [other for other in nearby.near(cell) if other != cell and _encloses(cell, other)]
        if len(inner) >= 2:
            rows[spanned[0]][column] = _text_outside(table.page.chars, cell, inner)
            containers.append(spanned[0])
            continue
        value = rows[spanned[0]][column]
        # (a value past `markdown.MERGED_REPEAT_MAX_CHARS` is written once, as wherever a table is drawn: see there)
        below = value if len(value.strip()) <= MERGED_REPEAT_MAX_CHARS else ""
        for index in spanned[1:]:
            if rows[index][column] is None:
                rows[index][column] = below

    return [row for index, row in enumerate(rows) if index not in containers or not _repeated_below(rows, index)]


def _sorted_middles(middles: list[float]) -> tuple[list[float], list[int]]:
    """The middles in ascending order with the index each had, as (middles, indexes). A middle that is not a number lies
    within no range and is left out."""
    order = sorted((index for index, middle in enumerate(middles) if middle == middle), key=middles.__getitem__)
    return [middles[index] for index in order], order


def _middles_within(middles: tuple[list[float], list[int]], low: float, high: float) -> list[int]:
    """The indexes of the middles (`_sorted_middles`) from `low` to `high`, both included."""
    values, order = middles
    return order[bisect_left(values, low):bisect_right(values, high)]


def _text_outside(chars: list[dict], cell: tuple, inner: list[tuple]) -> str:
    """The text inside cell `cell` that lies outside the inner cells (`inner`) (a caption above the inner table, etc.). Each
    line is joined left to right."""
    outside = [char for char in chars if _inside_any(char, [cell]) and not _inside_any(char, inner)]
    lines: list[list[dict]] = []

    for char in sorted(outside, key=lambda char: (char["top"], char["x0"])):
        if lines and abs(char["top"] - lines[-1][0]["top"]) <= _TABLE_ROW_TOLERANCE:
            lines[-1].append(char)
        else:
            lines.append([char])

    return "\n".join(text for text in (_text_from_chars(line) for line in lines) if text)


def _repeated_below(rows: list[list[str | None]], index: int) -> bool:
    """Whether every text cell of row `index` is repeated in the same column of the row right below (a row holding only values
    repeated by a vertical merge)."""
    if index + 1 >= len(rows):
        return False
    return all(not cell or (column < len(rows[index + 1]) and rows[index + 1][column] == cell)
               for column, cell in enumerate(rows[index]))


def _shared_middles(groups: list[list[tuple | None]], low: int, high: int) -> list[float]:
    """The middle of the band where all the cells of each row (or column) overlap, the band ending at the start of the next
    row (or column) at the latest (`_cell_rows`). `groups` are the cells of each row (or column); `low` and `high` are the
    positions of the start and end coordinates in a cell box."""
    groups = [[cell for cell in cells if cell is not None] for cells in groups]
    starts = sorted({cell[low] for cells in groups for cell in cells})
    middles = []
    for cells in groups:
        start, end = max(cell[low] for cell in cells), min(cell[high] for cell in cells)
        following = bisect_right(starts, start)
        middles.append((start + (min(end, starts[following]) if following < len(starts) else end)) / 2)
    return middles


def _join_soft_wraps(table: object, rows: list[list[str | None]]) -> None:
    """Join the lines in ruled-table cell text that wrapped because of the cell width (modifies `rows` in place).

    A `<br>` went in for every line of cell text, so one cell of an old-versus-new provisions comparison table was broken at
    every visual line, like '…임직원이 업무를 수<br>행함에…' (pinned by:
    test_pdf_cell_wraps.py::TestSoftWrappedLinesInRuledCells). A wrapped line is one where the cell has no room left for the
    first word of the next line (`_soft_wrapped`), and it is joined with a space. A cell with a single Hangul or Hanja
    character on every line ('인/적/사/항') is a vertically stacked word and is joined without spaces.
    Deliberate: a generator that wraps Korean per character (breaking in the middle of a word) is also joined with a space —
    there is no telling which kind it is, in that case '수 행함에' is broken exactly as much as the former '수<br>행함에',
    and with the word-level wrapping that is the default in Word and Hangul (HWP) the result is the original text. Cells
    containing a picture (the picture's position is decided from the line height of the cell text,
    `_place_images_in_cells`), cells containing rotated characters, and cells where the lines regrouped from characters do
    not match the lines of the cell text are left untouched.
    """
    images = [(image["x0"], image["top"], image["x1"], image["bottom"]) for image in table.page.images]
    bbox = table.bbox  # a property recomputed from all the cell boxes, so calling it per character is quadratic time
    # The page's characters are sorted once per page (`_text_by_middle`) and the table takes those of its own vertical range
    # (Pinned by: test_audit_pdf_mid.py::TestManyTablesOnOnePage::test_each_table_takes_only_its_own_part_of_the_page)
    middles, ordered = _text_by_middle(table.page)
    chars = [char for char in ordered[bisect_left(middles, bbox[1]):bisect_right(middles, bbox[3])] if _inside_any(char, [bbox])]
    middles = [(char["top"] + char["bottom"]) / 2 for char in chars]  # per cell, bisect to only the characters in its vertical range

    for row_index, row in enumerate(table.rows):
        for column_index, cell in enumerate(row.cells):
            text = rows[row_index][column_index] if column_index < len(rows[row_index]) else None
            if cell is None or not text or "\n" not in text or any(_overlaps(cell, image) for image in images):
                continue
            band = chars[bisect_left(middles, cell[1]):bisect_right(middles, cell[3])]
            inside = _with_marks_in_rows(table.page, [char for char in band if _inside_any(char, [cell])])
            parts = text.split("\n")
            if _holds_leftward_text(inside):
                read = _lines_with_leftward_text(inside)
                if [line_text for _, line_text in read] == parts:
                    rows[row_index][column_index] = _joined_leftward_lines(cell, [line for line, _ in read], parts)
                continue
            lines = _char_lines(inside)
            if any(_is_sideways(char) for line in lines for char in line) or len(lines) != len(parts):
                continue
            heads = [_text_from_chars(line) for line in lines]
            if any(head.replace(" ", "") != part.replace(" ", "") for head, part in zip(heads, parts, strict=True)):
                continue
            rows[row_index][column_index] = _joined_cell_lines(cell, lines, parts, heads)


def _joined_leftward_lines(cell: tuple, lines: list[list[dict]], parts: list[str]) -> str:
    """`_joined_cell_lines` for a cell that holds Hebrew or Arabic letters. A line that runs from right to left starts at
    the right edge of its cell and wraps at the left one, so such a cell is measured in the mirror."""
    if _mostly_leftwards([char["text"] for line in lines for char in line]):
        cell = (-cell[2], cell[1], -cell[0], cell[3])
        lines = [[{**char, "x0": -char["x1"], "x1": -char["x0"]} for char in reversed(line)] for line in lines]
    # words are told apart by the gaps between letters: the space glyphs some programs draw would close them
    return _joined_cell_lines(cell, [[char for char in line if char["text"].strip()] for line in lines], parts, parts)


def _char_lines(chars: list[dict]) -> list[list[dict]]:
    """Group characters into lines whose top coordinates are within `_TABLE_ROW_TOLERANCE` (top to bottom, left to right
    inside a line)."""
    lines: list[list[dict]] = []

    for char in sorted(chars, key=lambda char: (char["top"], char["x0"])):
        if lines and abs(char["top"] - lines[-1][0]["top"]) <= _TABLE_ROW_TOLERANCE:
            lines[-1].append(char)
        else:
            lines.append([char])
    return [sorted(line, key=lambda char: char["x0"]) for line in lines]


def _joined_cell_lines(cell: tuple, lines: list[list[dict]], parts: list[str], heads: list[str]) -> str:
    """Join the lines of a cell (`cell`; character groups `lines`, text `parts`, read again from the characters `heads`)
    with a space for wrapped lines and a line break for real line breaks (`_join_soft_wraps`)."""
    if _is_stacked(parts):
        return "".join(part.strip() for part in parts)

    # Only left-aligned cells are considered (a first-line indent is fine). The lines of a centred cell
    # ('위와 같이 신청합니다. / 2024년 7월 25일 / 신청인') are real line breaks even though, measured against the widest line,
    # there seems to be no room left.
    starts = [min(char["x0"] for char in line) for line in lines]
    if max(starts[1:]) - min(starts[1:]) > _TABLE_ROW_TOLERANCE or starts[0] < min(starts[1:]) - _TABLE_ROW_TOLERANCE:
        return "\n".join(parts)
    margin = max(0.0, min(starts) - cell[0])  # assume the same cell padding on the right as on the left
    right = cell[2] - margin
    text = parts[0]

    for line, following, part, head in zip(lines, lines[1:], parts[1:], heads[1:], strict=False):
        text += (" " if _soft_wrapped(line, following, right, head) else "\n") + part
    return text


def _is_stacked(parts: list[str]) -> bool:
    """Whether the lines of a cell are the letters of one word set one under another (`_STACKED_WORD`): '적/용/제/외',
    '環/境/・/体/制/整/備'. The values of a column whose rows have no rule between them stand the same way: kana alone
    ('ア/イ/ウ', the answers of a test) and a long vowel mark behind no kana ('出/ー/出') make no word
    (Pinned by: test_pdf_cell_wraps.py::TestStackedLabels)."""
    letters = [part.strip() for part in parts]
    return all(len(letter) == 1 for letter in letters) and _STACKED_WORD.fullmatch("".join(letters)) is not None


def _soft_wrapped(line: list[dict], following: list[dict], right: float, head: str) -> bool:
    """Whether line `line` of cell text wrapped because of the cell width: the next line (its text `head`) does not start
    with a list item (`_BARE_LIST_NUMBER`, `_BULLET_START`), has the same font size, and its first word (plus a space)
    does not fit between the end of this line and the right end of the cell (`right`)."""
    size = line[-1]["size"]
    if abs(following[0]["size"] - size) > 0.5 or _BULLET_START.match(head) or _BARE_LIST_NUMBER.match(head):
        return False
    word: list[dict] = []

    for char in following:
        if word and char["x0"] - word[-1]["x1"] > _LAPARAMS["word_margin"] * max(char["width"], char["height"]):
            break
        word.append(char)
    return right - line[-1]["x1"] < word[-1]["x1"] - word[0]["x0"] + size * 0.5


def _overlaps(box: tuple, other: tuple) -> bool:
    """Whether two boxes (x0, top, x1, bottom) overlap."""
    return box[0] < other[2] and other[0] < box[2] and box[1] < other[3] and other[1] < box[3]


def _read_sideways_cells(table: object, rows: list[list[str | None]]) -> None:
    """Replace the text of cells whose characters are all rotated 90 degrees with the text read in the rotated direction
    (modifies `rows` in place).

    A category name written sideways in a vertically merged cell ('기계 설비') was read top to bottom like horizontal text and
    became '비설<br>계기' (pinned by:
    test_pdf.py::TestRuledTables::test_text_rotated_inside_a_cell_is_read_in_its_own_direction). A cell with even one
    horizontal character mixed in (the axis title and ticks of a chart caught as a table) is left as is — there is no way to
    decide in what order to join text of two directions in one cell.
    """
    index = _sideways_by_middle(table.page)
    if not index:
        return
    # Each cell looks only at the characters of its own vertical range. Scanning the rotated characters and then every
    # character of the page for every cell took 23 seconds on a table laid sideways on one page (100 rows of 20 columns,
    # a 10 KB file) (Pinned by: test_audit_pdf_mid.py::TestSidewaysCells::test_each_cell_looks_only_at_its_own_band)
    marked, every = index

    for row_index, row in enumerate(table.rows):
        for column_index, cell in enumerate(row.cells):
            if cell is None or not _chars_in_cell(marked, cell):
                continue
            chars = _chars_in_cell(every, cell)
            if all(_is_sideways(char) for char in chars if char["text"].strip()):
                rows[row_index][column_index] = "\n".join(_sideways_paragraphs(chars))


def _extracted(table: object) -> list[list[str | None]]:
    """The cell text of a ruled table as pdfplumber's `Table.extract(**_CELL_TEXT)` gives it — the same characters of every row
    and cell in the same order, read with the same `extract_text` — except that a row takes its characters from the page's
    characters sorted by vertical middle (`_chars_by_middle`, built once per page) instead of testing every character of the
    page. pdfplumber tests every character for every row: a 9.5 KB page of a 600-row table of 100 characters a row spent 9
    of its seconds there (Pinned by: test_pdf_resource_limits.py::TestManyLinesReachingOutOfTheirCells)."""
    middles, placed = _chars_by_middle(table.page)

    def in_box(char: dict, box: tuple[float, float, float, float]) -> bool:  # pdfplumber's `char_in_bbox`
        middle_y, middle_x = (char["top"] + char["bottom"]) / 2, (char["x0"] + char["x1"]) / 2
        return box[0] <= middle_x < box[2] and box[1] <= middle_y < box[3]

    found: list[list[tuple[tuple[float, float, float, float], list[dict]] | None]] = []
    for row in table.rows:
        top, bottom = row.bbox[1], row.bbox[3]
        # every character whose middle is a number in [top, bottom); one that is not a number is in no box
        band = sorted(placed[bisect_left(middles, top):bisect_left(middles, bottom)], key=lambda item: item[0])
        row_chars = [char for _, char in band if in_box(char, row.bbox)]
        found.append([None if cell is None else (cell, [char for char in row_chars if in_box(char, cell)]) for cell in row.cells])
    _leave_to_smaller_cells(found)

    rows = []
    for cells in found:
        texts: list[str | None] = []
        for item in cells:
            if item is None:
                texts.append(None)
                continue
            cell_chars = _with_marks_in_rows(table.page, item[1])
            texts.append(_cell_text(cell_chars) if cell_chars else "")
        rows.append(texts)
    return rows


def _cell_text(chars: list[dict]) -> str:
    """The text of the characters of one cell, a line for each of its lines.

    `extract_text` joins the characters of a line from left to right. A line that holds Hebrew or Arabic letters is read
    in their direction instead (`_lines_with_leftward_text`), as the lines of the body are. Read from left to right, every
    word of a ruled Arabic, Hebrew or Persian table came out backwards letter by letter, the body beside it right and no
    warning given (Pinned by: test_pdf_right_to_left.py::TestRuledCells). A cell without such a letter is read as it was."""
    if _holds_leftward_text(chars):
        return "\n".join(text for _, text in _lines_with_leftward_text(chars))
    return _left_to_right_text(chars)


def _holds_leftward_text(chars: list[dict]) -> bool:
    """Whether a cell holds Hebrew or Arabic letters and nothing but upright characters (a cell with others is left as it
    is, `_read_sideways_cells`). Digits and signs of these scripts alone do not say how the cell was set: such a cell is
    left as it is too."""
    return _holds_leftward_letter(chars) and all(char.get("upright", True) for char in chars)


def _lines_with_leftward_text(chars: list[dict]) -> list[tuple[list[dict], str]]:
    """The lines of a cell that holds Hebrew or Arabic letters, from top to bottom: the characters of each from left to
    right, and its text. A mark set on a letter (a vowel sign) is drawn higher or lower than the letters and belongs to
    the nearest line; by its own height it was a line of its own."""
    marks = [char for char in chars if _is_mark(char["text"])]
    letters = [char for char in chars if not _is_mark(char["text"])]
    lines = sorted(cluster_objects(letters, itemgetter("top"), 3), key=_middle_height)  # by height, as `extract_text` does
    middles = [_middle_height(line) for line in lines]
    for mark in marks:
        height = (mark["top"] + mark["bottom"]) / 2
        below = bisect_left(middles, height)
        near = [index for index in (below - 1, below) if 0 <= index < len(lines)]
        lines[min(near, key=lambda index: abs(middles[index] - height))].append(mark)
    read = []
    for line in lines:
        ordered = sorted(line, key=itemgetter("x0"))
        text = _text_from_chars(ordered, in_a_cell=True) if any(_RIGHT_TO_LEFT.search(char["text"]) for char in line) else _left_to_right_text(line)
        if text.strip():
            read.append((ordered, text))
    return read


def _middle_height(line: list[dict]) -> float:
    return (min(char["top"] for char in line) + max(char["bottom"] for char in line)) / 2


def _left_to_right_text(chars: list[dict]) -> str:
    """The text of characters joined from left to right, letter-spaced lines closed up (`_closed_up`)."""
    text = extract_text(chars, **_CELL_TEXT)
    return _closed_up(chars, text) if _SPELLED_OUT.search(text) else text


def _leave_to_smaller_cells(found: list[list[tuple[tuple[float, float, float, float], list[dict]] | None]]) -> None:
    """Take out of a cell the characters a smaller cell overlapping it holds, so that each is written once.

    Two ruled cells that overlap (a box drawn over a column, rules that do not meet) both took every character in their
    overlap: a block of 1,355 characters was written twice in a web PDF, 26 of 1,780 sampled PDFs repeated text so. The smaller cell
    keeps them, and only the characters it holds itself are taken out of the larger one: a character of the overlap that
    the smaller cell's row does not hold stays where it was. A cell that encloses two cells or more holds an inner table and
    is left whole (`_cell_rows` writes it by `_text_outside` when it spans two rows; otherwise its text is written twice, as
    before), and a smaller cell whose edge cuts a word of the larger one takes nothing (`_cuts_words`)
    (Pinned by: test_pdf_nested_tables.py::TestOverlappingCells)."""
    cells = [item for row in found for item in row if item is not None]
    if len(cells) < 2 or not _any_overlap([item[0] for item in cells]):
        return
    held = {item[0]: list(item[1]) for item in cells}  # as found, before any is taken out
    nearby = _BoxIndex(list(held))
    for cell, chars in cells:
        if not chars:
            continue
        smaller = [other for other in nearby.near(cell)
                   if other != cell and _box_area(other) < _box_area(cell) and _overlap(cell, other) > 1]
        if not smaller or sum(_encloses(cell, other) for other in smaller) >= 2:
            continue
        taken = {id(char) for other in smaller if not _cuts_words(held.get(other, ()), chars, other)
                 for char in held.get(other, ())}
        if taken:
            chars[:] = [char for char in chars if id(char) not in taken]


def _any_overlap(boxes: list[tuple[float, float, float, float]]) -> bool:
    """Whether two of the boxes share more than a point each way (`_overlap`): a sweep from left to right over the boxes
    still open, kept in the order of their tops. Until two overlap, the open ones are apart from top to bottom, so a box
    is checked against the open one above it and the one below it only. The cells of almost every table touch at their
    rules and nothing more, and they were each looked up among their neighbours for nothing (a table of 18,000 cells
    read 8 % slower)."""
    open_tops: list[float] = []
    open_boxes: list[tuple[float, float, float, float]] = []
    ends: list[tuple[float, int, tuple[float, float, float, float]]] = []
    for count, box in enumerate(sorted(boxes)):
        while ends and ends[0][0] <= box[0] + 1:
            gone = heappop(ends)[2]
            place = bisect_left(open_tops, gone[1])
            while open_boxes[place] is not gone:
                place += 1
            del open_tops[place], open_boxes[place]
        place = bisect_left(open_tops, box[1])
        if any(_overlap(box, open_boxes[near]) > 1 for near in (place - 1, place) if 0 <= near < len(open_boxes)):
            return True
        open_tops.insert(place, box[1])
        open_boxes.insert(place, box)
        heappush(ends, (box[2], count, box))
    return False


def _cuts_words(inner: list[dict] | tuple[()], outer: list[dict], box: tuple[float, float, float, float]) -> bool:
    """Whether the edge of the smaller cell `box` runs through a word of the larger cell's text: a character of the smaller
    cell and one of the larger that is not in it stand on one line with less than a tenth of their size between them. Such a
    sliver of a cell (a rule drawn over the last letters of a line) took the `l` of `cultural`, and the larger cell keeps
    its characters then (Pinned by: test_pdf_nested_tables.py::TestOverlappingCells::test_a_sliver_over_a_word_takes_none_of_it)."""
    if not inner:
        return False
    mine = {id(char) for char in inner}
    reach = max(float(char["size"]) for char in inner)

    def at_a_side(char: dict) -> bool:  # near the left or the right edge of the box, within a character's size
        return abs(char["x1"] - box[0]) < reach or abs(char["x0"] - box[0]) < reach \
            or abs(char["x0"] - box[2]) < reach or abs(char["x1"] - box[2]) < reach

    beside = sorted((char for char in outer if id(char) not in mine and at_a_side(char)
                     and box[1] - reach < char["bottom"] and char["top"] < box[3] + reach), key=itemgetter("top"))
    tops = [char["top"] for char in beside]
    for char in inner:
        if not at_a_side(char):
            continue
        size = float(char["size"])
        for other in beside[bisect_left(tops, char["top"] - size / 2):bisect_right(tops, char["top"] + size / 2)]:
            if min(abs(other["x0"] - char["x1"]), abs(char["x0"] - other["x1"])) < size / 10:
                return True
    return False


def _overlap(first: tuple[float, ...], second: tuple[float, ...]) -> float:
    """The smaller of the width and the height the two boxes share (negative when they are apart)."""
    return min(min(first[2], second[2]) - max(first[0], second[0]), min(first[3], second[3]) - max(first[1], second[1]))


# Three characters or more of a cell text each set apart from the next, as words of one character: the text may be
# letter-spaced (`_closed_up`). (Not the 'a' of 'is a big': asked without the ends of the words around it, every cell of
# running English text was looked at line by line)
_SPELLED_OUT = re.compile(r"(?<!\S)\S(?: \S){2}(?!\S)")
# A character of the scripts written without spaces between the characters of a word: Hangul, Han and the kana
_UNSPACED_SCRIPT = re.compile(r"[\uac00-\ud7a3\u4e00-\u9fff\u3040-\u30ff]")
# A word set from top to bottom, one letter a line (`_is_stacked`): Hangul, Han characters and kana, one at least no kana, with the
# long vowel mark behind a kana and a middle dot between two parts of two letters or more
_STACKED_LETTER = r"(?:[\uac00-\ud7a3\u3400-\u4dbf\u4e00-\u9fff\u3005]|[\u3041-\u3096\u30a1-\u30fa]\u30fc*)"
_STACKED_WORD = re.compile(rf"(?=.*[\uac00-\ud7a3\u3400-\u4dbf\u4e00-\u9fff]){_STACKED_LETTER}{{2,}}(?:\u30fb{_STACKED_LETTER}{{2,}})*")
# A line spread over the width of its cell is mostly such characters (the rest are digits and marks: '議 第 １ 号'), and its
# characters stand at most this many character sizes apart (3.0 on a real sheet)
_SPREAD_SCRIPT_SHARE = 2 / 3
_SPREAD_GAP_MAX = 4.0
# A line of a script that has spaces is letter-spaced words from this many letters on; fewer are items ('A B C D')
_SPACED_WORD_LETTERS = 6
# The width of the space of a font of these scripts, in character sizes, and how near it a gap is a space that was typed
_TYPED_SPACE, _TYPED_SPACE_TOLERANCE = 0.5, 0.03


def _closed_up(chars: list[dict], text: str) -> str:
    """The text of a cell (`text`, of its characters `chars`) with its letter-spaced lines closed up; `text` itself when
    it has none.

    pdfplumber puts a space where two characters stand further apart than a tenth of their size, so a line set with widened
    character spacing, or spread over the width of its cell, was spelled out: '채 용 담 당 부 서', 'マ ー ケ テ ィ ン グ 特 論'
    (the body lines were closed up, the cells were the gap recorded with them).
    A line of the cell (its upright characters at one height) is closed up when

    - it is spread (`_spread_text`): mostly characters of a script written without spaces (`_UNSPACED_SCRIPT`), no space
      character among them, two gaps or more, all of one width (`_SPACING_TOLERANCE`, or a tenth of the gap) and at most
      `_SPREAD_GAP_MAX` character sizes. Text spread to the width of a cell stands as far apart as the cell asks, up to
      three sizes on a real sheet, which the rule of the body lines cannot tell from word gaps; or
    - it is letter-spaced by the rule of the body lines (`_letter_spacings`, asked of the line alone: every gap over the
      word gap, three or more of them and 60% at the narrowest, under half the character size), a wider gap staying a
      space ('채용담당 부서'), and it is a line of words (`_spaced_words`).

    A gap of half the character size (`_TYPED_SPACE`) is a space that was typed, by either rule: Hangul writes no glyph
    for a space, so '기 관 장' typed with a space after each syllable stands exactly like a spread line, half a size
    apart. The readers of the Hangul formats leave such a line as typed (`_hangul.unspaced_label` closes up only a label
    typed with two spaces or more), and the PDF of the same document reads the same: closed up, one document of the
    Korean holdout moved away from its HWPX twin.

    Deliberate: a line holding a digit or a sign, and a line of fewer than `_SPACED_WORD_LETTERS` letters of a script that
    has spaces, is never closed up. A cell judged by itself has no page to say what its spacing is, and '0 1 0 0 1' (the
    counts of twelve months in one cell of a real report), 'A B C D', 'O X O X' and '○ ○ ○' at even gaps are items: two
    numbers read as one are worse than a label spelled out. Known accepted gaps: two characters ('구 분') are left apart;
    single-character items of the unspaced scripts at even gaps in one cell are joined ('월 화 수 목 금' reads '월화수목금');
    six letters or more that are items ('O X O X O X') are joined; a font whose space is not half its size.
    Pinned by: test_pdf_cell_letter_spacing.py."""
    lines = cluster_objects(chars, itemgetter("top"), 3)  # by height, as `extract_text` groups the words of the cell
    parts, closed = [], False
    for line in lines:
        if not any(char["text"].strip() for char in line):
            continue  # a space drawn at a height of its own is no line
        joined = _line_closed_up(line)
        closed = closed or joined is not None
        if joined is None:
            as_read = extract_text(line, **_CELL_TEXT)
            joined = _without_spacing_gaps(line, as_read, [])
            closed = closed or joined != as_read
        parts.append(joined)
    return "\n".join(parts) if closed else text


def _line_closed_up(line: list[dict]) -> str | None:
    """The text of a letter-spaced or spread line of a cell (`_closed_up`); None for any other line."""
    ordered, gaps = _glyph_gaps(line)
    solid = [char for char in ordered if char["text"].strip()]
    size = max((char["size"] for char in solid), default=0.0)
    if not gaps or size <= 0 or not all(char.get("upright", True) for char in solid):
        return None
    if abs(min(gaps) / size - _TYPED_SPACE) <= _TYPED_SPACE_TOLERANCE:
        return None
    spread = _spread_text(ordered, solid, gaps, size)
    if spread is not None:
        return spread
    return _letter_spaced_text(line, _letter_spacings([line])) if _spaced_words(solid) else None


def _spaced_words(solid: list[dict]) -> bool:
    """Whether the characters of a line can be the letters of words set apart, not items: letters and the marks of
    writing only (no digit, no sign), and of a script that has spaces at least `_SPACED_WORD_LETTERS` letters."""
    letters = 0
    for char in solid:
        for letter in char["text"]:
            kind = unicodedata.category(letter)[0]
            if kind not in "LMP":
                return False
            letters += kind == "L"
    unspaced = sum(1 for char in solid if _UNSPACED_SCRIPT.match(char["text"]))
    return unspaced >= len(solid) * _SPREAD_SCRIPT_SHARE or letters >= _SPACED_WORD_LETTERS


def _spread_text(ordered: list[dict], solid: list[dict], gaps: list[float], size: float) -> str | None:
    """The text of a line spread over the width of its cell, without the gaps (`_closed_up`); None for any other line.
    `ordered` are its characters from left to right, `solid` those that are no spaces, `gaps` the gaps between two
    neighbours of them and `size` their size."""
    if len(gaps) < 2 or len(gaps) != len(solid) - 1 or len(solid) != len(ordered):
        return None
    narrowest, widest = min(gaps), max(gaps)
    if (narrowest <= _LAPARAMS["word_margin"] * size or widest > _SPREAD_GAP_MAX * size
            or widest - narrowest > max(_SPACING_TOLERANCE, narrowest * 0.1)):
        return None
    if sum(1 for char in solid if _UNSPACED_SCRIPT.match(char["text"])) < len(solid) * _SPREAD_SCRIPT_SHARE:
        return None
    return "".join(char["text"] for char in solid)


def _chars_by_middle(page: object) -> tuple[list[float], list[tuple[int, dict]]]:
    """All of the page's characters in order of their vertical middle, each with its place in `page.chars` (page order where
    the middles are equal), as (list of middles, list of (place, character)). Built once per page (`_extracted`). A character
    whose middle is not a number is inside no box and is left out."""
    def build() -> tuple[list[float], list[tuple[int, dict]]]:
        placed = [((char["top"] + char["bottom"]) / 2, order, char) for order, char in enumerate(page.chars)]
        ordered = sorted((item for item in placed if item[0] == item[0]), key=lambda item: (item[0], item[1]))
        return [middle for middle, _, _ in ordered], [(order, char) for _, order, char in ordered]

    return _page_index(page, "chars_by_middle", build)


def _sideways_by_middle(page: object) -> tuple:
    """The page's non-blank rotated characters and all of its characters, each sorted by position (`_by_middle`). An empty
    tuple when the page has no rotated character. Built once per page (`_read_sideways_cells`), not once per table (Pinned by:
    test_audit_pdf_mid.py::TestManyTablesOnOnePage::test_each_table_takes_only_its_own_part_of_the_page)."""
    def build() -> tuple:
        sideways = [char for char in page.chars if char["text"].strip() and _is_sideways(char)]
        return (_by_middle(sideways), _by_middle(page.chars)) if sideways else ()

    return _page_index(page, "sideways", build)


def _by_middle(chars: list[dict]) -> list[tuple[list[float], list[tuple[float, int, dict]]]]:
    """The characters as (middle, position in `chars`, character) in order of the vertical middle and in order of the
    horizontal middle, each together with the list of those middles (to bisect on). A character whose middle is not a number
    is inside no box and is left out."""
    index = []
    for low, high in (("top", "bottom"), ("x0", "x1")):
        placed = [((char[low] + char[high]) / 2, position, char) for position, char in enumerate(chars)]
        ordered = sorted((item for item in placed if item[0] == item[0]), key=lambda item: item[0])
        index.append(([item[0] for item in ordered], ordered))
    return index


def _chars_in_cell(index: list[tuple[list[float], list[tuple[float, int, dict]]]], cell: tuple) -> list[dict]:
    """The characters of `index` (`_by_middle`) whose centre is inside `cell`, in the order of the list they came from. Only
    the characters of the cell's vertical range or of its horizontal range are examined, whichever are fewer (a table of one
    long row has every character in the same vertical range)."""
    (middles, by_row), (centres, by_column) = index
    rows = bisect_left(middles, cell[1]), bisect_right(middles, cell[3])
    columns = bisect_left(centres, cell[0]), bisect_right(centres, cell[2])
    band = by_row[rows[0]:rows[1]] if rows[1] - rows[0] <= columns[1] - columns[0] else by_column[columns[0]:columns[1]]
    return [char for _, _, char in sorted((item for item in band if _inside_any(item[2], [cell])), key=lambda item: item[1])]
