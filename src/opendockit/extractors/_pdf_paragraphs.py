"""From the lines and tables of a page to its Markdown: paragraphs, headings by font size, pictures placed in cells, and
the columns a paragraph belongs to.
"""

from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable
from contextvars import ContextVar
from itertools import accumulate, groupby, pairwise
import math
import re
from typing import NamedTuple
import unicodedata

from opendockit._compat import sum
from opendockit.extractors._hangul import (
    _ATTACHMENT_LABEL,
    _CONTACT,
    _KOREAN_DATE,
    _RAISED_SIZE_RATIO,
    _SECTION_MARK,
    _SECTION_MARK_LEVEL,
    _SECTION_MARK_SIZE,
    _WEEKDAY,
    SectionNumber,
    heads_its_items,
    korean_sentence_end,
    numbered_title,
    numbered_title_level,
    raised_alone,
    raised_mark_kind,
    section_mark_title,
    starts_with_a_box,
    titles_among,
    typed_number,
)
from opendockit.extractors._inline import resolve_inline
from opendockit.extractors._pdf_book_levels import _levels_in_a_book
from opendockit.extractors._pdf_bylines import _bylines
from opendockit.extractors._pdf_code import _code_text
from opendockit.extractors._pdf_drawings import _stand_in
from opendockit.extractors._pdf_figure_labels import _write_labels_together
from opendockit.extractors._pdf_formula_text import _goes_on_small, _is_formula_alone, _last_letter, _with_formulas_as
from opendockit.extractors._pdf_links import _mark_links, address_runs_on, addresses_over_lines, link_table_text, relink_lines
from opendockit.extractors._pdf_model import (
    _BOLD_BODY_MAX_RATIO,
    _BOLD_HEADING_MIN_RATIO,
    _BULLET_START,
    _CAPTION_LABEL,
    _CAPTION_START,
    _HEADING_MIN_RATIO,
    _HEADING_SIZE_RATIO,
    _LONE_BULLET,
    _SYMBOL_BULLETS,
    _TABLE_ROW_TOLERANCE,
    _TITLE_SIZE_RATIO,
    _BoxIndex,
    _has_letter,
    _Line,
    _LineGap,
    _Page,
    _Paragraph,
    _Table,
    _word_chars,
)
from opendockit.extractors._pdf_paper_title import _names_of_the_journal, _title_of_the_paper
from opendockit.extractors._pdf_ruled_tables import _in_cell, _spanned_text
from opendockit.extractors._pdf_section_names import _level_of_names, _Named, _named_sections, _Titled
from opendockit.extractors._pdf_skipped_sections import _next_numbers, _Numbered, _reads_as_a_title, _skipped_sections
from opendockit.extractors._pdf_strikes import restrike_lines, strike_table_text, strike_text
from opendockit.extractors._pdf_title_styles import _Heading, _levels_under_the_others
from opendockit.markdown import escape_block_marks, render_table


# Dot leader left in the page text (5 or more dots/middle dots or 3 or more ellipses; they may be spaced one apart). Shortened to a
# single ellipsis (`_shortened_leaders`).
_LEADER_RUN = re.compile(r"[ \t]*(?:[.·∙・](?:[ \t]?[.·∙・]){4,}|[…‥](?:[ \t]?[…‥]){2,})[ \t]*")


# Maximum number of lines of a label paragraph that sits to the left of a table or picture and is read before it (`_is_side_label`).
_SIDE_LABEL_MAX_LINES = 3


# Minimum width (relative to the table/picture width) for a paragraph that does not overlap a table or picture horizontally to
# count as 'body text of another column'. Narrow text such as a category name placed separately to the left of a table stays between
# the tables in height order as before — treated as a column, the category names were separated from their tables (public paper PDF).
_COLUMN_MIN_WIDTH_RATIO = 0.5


# Pictures placed side by side at the same height are kept together as one row when there are at least this many (`_picture_rows`).
_PICTURE_ROW_MIN = 3


def _link_cells(table: _Table) -> tuple[tuple[int, float, float, float, float], ...]:
    """The cell boxes of a ruled table with the row each is written in, for placing links (`link_table_text`): (row, x0,
    top, x1, bottom) of each cell. Empty when the rows are not known for certain: no row ranges, or a top row merged from
    two (`unmerged_header`)."""
    if not table.bands or not table.cells or table.unmerged_header:
        return ()
    found = []
    for x0, top, x1, bottom in table.cells:
        rows = [index for index, (band_top, band_bottom) in enumerate(table.bands) if band_top - 1 <= top + 1 <= band_bottom]
        if not rows:
            return ()
        found.append((rows[0], x0, top, x1, bottom))
    return tuple(found)


def _marked_table_text(table: _Table, page: _Page) -> str:
    """The text of a table with the web links and the struck-through text of the page that lie in it."""
    text = _authors_text(table) or _spanned_text(table)
    box = (table.x0, table.top, table.x1, table.bottom)
    cells = _link_cells(table) if page.link_entries or page.strike_entries else ()
    text = link_table_text(text, box, page.link_entries, from_the_right=table.from_the_right, cells=cells)
    return strike_table_text(text, box, page.strike_entries, from_the_right=table.from_the_right, cells=cells)


def _render_page(page: _Page, heading_levels: dict[tuple[float, bool], int], line_gap: _LineGap,
                 images: list[tuple[tuple[float, ...], str]] | None = None, body_size: float = 0.0,
                 following: _Page | None = None) -> str:
    """Join the page's paragraphs, tables and pictures in reading order. `images` is a list of ((top, x0, x1, bottom),
    placeholder); `following` is the next page, which says what the last line of this one stands over
    (`_marked_headings`)."""
    items: list[tuple[float, str, bool]] = []
    spans: list[tuple[float, float]] = []  # horizontal ranges (x0, x1) in the same order as items
    sizes: list[tuple[float, int]] = []  # (bottom coordinate, line count) in the same order as items. Tables and pictures are (bottom, 0)
    boxes: list[tuple[float, float, float, float]] = []  # (top, bottom, x0, x1) of paragraphs. Tables and pictures are not included
    restrike_lines(page.lines, page.strike_entries)
    relink_lines(page.lines, page.link_entries)  # lines made after the links were set (`_pdf_links.relink_lines`)
    paragraphs, marked, raised = _paragraphs_with_heads(page, line_gap, body_size, following)
    side_by_side = _side_by_side_lines(page.lines, paragraphs, body_size) if heading_levels else frozenset()
    numbered = _numbered_headings(paragraphs, body_size, page.section_letters) if heading_levels else frozenset()
    previous = None
    first_top = min([paragraph.top for paragraph in paragraphs] + [table.top for table in page.tables], default=0.0)
    bars = _attachment_bars(paragraphs, first_top, body_size)
    listings: set[str] = set()
    written_at: dict[int, int] = {}  # the paragraphs that are text, each with the index of its item
    for index, paragraph in enumerate(paragraphs):
        if paragraph.lines[0].code:
            previous = paragraph
            items.append((paragraph.top, _code_text(paragraph.lines), False))
            listings.add(items[-1][1])
            spans.append((min(line.x0 for line in paragraph.lines), max(line.x1 for line in paragraph.lines)))
            sizes.append((paragraph.lines[-1].bottom, len(paragraph.lines)))
            boxes.append((paragraph.top, paragraph.lines[-1].bottom, *spans[-1]))
            continue
        key = _heading_key(paragraph, heading_levels, body_size, side_by_side, previous, numbered)
        previous = paragraph
        if id(paragraph.lines[0]) in page.labels:
            key = None  # one of a row of labels (`_label_runs`, found once for the document by `_heading_levels`)
        level = heading_levels[key] if key else 0
        if key:
            level = page.numbered_levels.get(id(paragraph.lines[0]), level)  # '2.1' one below '2', whatever its size
        # a numbered title at the size of the text (`page.section_heads`) keeps the level of its number when it is set a
        # little larger too
        by_mark = id(paragraph) in marked or (id(paragraph) in raised and id(paragraph.lines[0]) not in page.section_heads
                                              and not any(id(line) in side_by_side for line in paragraph.lines))
        if key is None and by_mark and id(paragraph.lines[0]) not in page.labels:
            level = _SECTION_MARK_LEVEL  # a head by its mark: the level the Hangul readers give it, whatever the page's sizes
        elif key is None and id(paragraph.lines[0]) not in page.labels and (len(paragraph.lines) == 1
                                                                            or id(paragraph.lines[0]) in page.whole_titles):
            level = page.section_heads.get(id(paragraph.lines[0]), level)  # a numbered title at the size of the text
        if all(line.outline_level for line in paragraph.lines):
            # the author's own heading (`_pdf_outline`), under the title of the document (`_levels_beside_the_outline`)
            level = min(min(line.outline_level for line in paragraph.lines) + page.outline_shift, _DEEPEST_LEVEL)
            page.headings_stated += index not in bars
        # A small 'Abstract' the bookmarks leave out does not say that they leave out headings (Pinned by:
        # test_pdf_section_names.py::test_a_document_whose_bookmarks_leave_the_name_out)
        page.headings += bool(bars[index] if index in bars else level) and (
            index in bars or id(paragraph.lines[0]) not in page.small_names or paragraph.lines[0].outline_level > 0)
        if index in bars:
            if not bars[index]:
                continue  # the title of a bar, written with its label
            text = f"{'#' * _ATTACHMENT_BAR_LEVEL} {bars[index]}"
        elif not level and len(paragraph.lines) > 1 and any(id(line) in page.section_heads for line in paragraph.lines):
            # a numbered title set at the spacing of its text is a line of the paragraph (`_numbered_lines`)
            for piece in _cut_at_titles(paragraph, page.section_heads):
                head = page.section_heads.get(id(piece.lines[0]), 0)
                page.headings += head > 0
                items.append((piece.top, f"{'#' * head} {_linked(_paragraph_text(piece, ' '), piece)}" if head
                              else _linked(_paragraph_text(piece, whole=paragraph.lines), piece, escape=True), False))
                spans.append((min(line.x0 for line in piece.lines), max(line.x1 for line in piece.lines)))
                sizes.append((piece.lines[-1].bottom, len(piece.lines)))
                boxes.append((piece.top, piece.lines[-1].bottom, *spans[-1]))
            continue
        else:
            # A line that goes as a header by its mark (`_Line.gone`) is not written; its paragraph keeps its place among
            # the others, so nothing that is placed by them moves
            written = paragraph
            if any(line.gone for line in paragraph.lines):
                written = _Paragraph([line for line in paragraph.lines if not line.gone])
            text = ("" if not written.lines
                    else f"{'#' * level} {_linked(_paragraph_text(written, ' '), written)}" if level
                    else _linked(_paragraph_text(written), written, escape=True))
            if not level:
                written_at[index] = len(items)
        items.append((paragraph.top, text, False))
        spans.append((min(line.x0 for line in paragraph.lines), max(line.x1 for line in paragraph.lines)))
        sizes.append((paragraph.lines[-1].bottom, len(paragraph.lines)))
        boxes.append((paragraph.top, paragraph.lines[-1].bottom, *spans[-1]))

    _write_labels_together(items, written_at, paragraphs, page.named_figures)

    # The flow order is kept, and a table or picture is inserted before the first paragraph that starts below it. When that
    # paragraph is a label placed to the left of the table or picture, it is inserted after it. A picture inside a ruled-table
    # cell is put in that cell.
    images = _place_images_in_cells(page.tables, images or [])
    blocks = [((table.top, table.x0, table.x1, table.bottom),
               _formula_text(table) or _bar_of_table(table) or _marked_table_text(table, page))
              for table in page.tables]
    page.headings += sum(1 for table in page.tables if _bar_of_table(table))
    blocks += images
    follows = _picture_rows(images)
    # pictures joined as a row are placed left to right at the height of the row's first picture
    starts = {text: box[0] for box, text in images}

    for text in follows:
        start = text
        while start in follows:
            start = follows[start]
        starts[text] = starts[start]

    def order(block: tuple[tuple[float, ...], str]) -> tuple[float, float]:
        return (starts[block[1]], block[0][1]) if block[1] in follows else (block[0][0], -math.inf)

    authors = [table for table in page.tables if table.authors]
    for (block_top, x0, x1, block_bottom), block_text in sorted(blocks, key=order):
        position = next((index for index, (top, _, is_block) in enumerate(items)
                         if not is_block and top >= block_top), len(items))
        if block_text in follows:
            position = next(index for index, (_, text, is_block) in enumerate(items)
                            if is_block and text == follows[block_text]) + 1
        elif (position < len(items) and _in_other_column(spans[position], x0, x1, spans)
                and _columns_apart(spans[position], (block_top, block_bottom, x0, x1), boxes)):
            position = _position_in_column(items, spans, block_top, x0, x1,
                                           _end_of_the_authors_over(authors, (block_top, x0, x1, block_bottom), boxes))
        elif ((position == len(items) or not _in_other_column(spans[position], x0, x1, spans))
              and _after_other_column(items, spans, position, (block_top, block_bottom, x0, x1), boxes)):
            position = _position_in_column(items, spans, block_top, x0, x1)
        else:
            while (position < len(items) and not items[position][2]
                   and _is_side_label(items[position][0], *sizes[position], spans[position], (block_top, block_bottom, x0, x1), spans)):
                position += 1
        items.insert(position, (block_top, block_text, True))
        spans.insert(position, (x0, x1))
        sizes.insert(position, (block_bottom, 0))
    texts = [text for text in [*map(escape_block_marks, page.head_lines), *(text for _, text, _ in items),
                               *map(escape_block_marks, page.foot_lines), *page.sideways, *page.tilted,
                               "\n".join(page.form_values)] if text.strip()]
    # the dots of a listing are its own, not leaders
    return "\n\n".join(text for code, run in groupby(texts, key=listings.__contains__)
                       for text in (run if code else [_shortened_leaders("\n\n".join(run))]))


def _cut_at_titles(paragraph: _Paragraph, heads: dict[int, int]) -> list[_Paragraph]:
    """The paragraph as its numbered titles (`heads`, by the id of the line), each a paragraph of its own, and the lines
    between them. A line that is not written (`_Line.gone`) is left out."""
    pieces: list[_Paragraph] = []
    rest: list[_Line] = []
    for line in paragraph.lines:
        if line.gone:
            continue
        if id(line) in heads:
            if rest:
                pieces.append(_Paragraph(rest))
                rest = []
            pieces.append(_Paragraph([line]))
        else:
            rest.append(line)
    if rest:
        pieces.append(_Paragraph(rest))
    return pieces


# The bar an attachment of a Korean official document opens with: its label ('붙임', '참고 2', '붙 임'), a gap, its title.
# A title that starts as an item of a list does ('붙임 1. …', '붙임 : …') is the list of attachments in the body.
_ATTACHMENT_BAR = re.compile(rf"^({_ATTACHMENT_LABEL.pattern[1:-1]})\s+(?!\d{{0,2}}\s*[.:)·,])(\S.*)$")
_ATTACHMENT_BAR_LEVEL = 2
# Two pieces of a title no farther apart than this share of the text size are one word
_TOUCHING_PIECES = 0.3
# A bar is set this much larger than the body at least (15 pt over 14 pt)
_ATTACHMENT_BAR_SIZE_RATIO = 1.05


def _attachment_bars(paragraphs: list[_Paragraph], first_top: float, body_size: float) -> dict[int, str]:
    """Index → heading text of the paragraphs that are the bar of an attachment, and "" for the paragraph that holds only
    the title of the bar before it.

    The parts of a Korean official document after its body — 붙임 1, 참고 2 — each open with a bar: a label and a
    title in a box of one row, set a point or two larger than the body, too little for a heading by size. HWP and HWPX
    write it as a heading of level 2 (`_hangul.SizeHeadings.row`), and so does the PDF, where the page shows it: one
    line set larger than the body (`_ATTACHMENT_BAR_SIZE_RATIO`), the label and then the title, that is the first thing
    on its page or holds the label as a piece of its own (the two cells of the box). A label alone is a bar with what
    stands beside it, at the height of the label, as its title.

    Deliberate: the list of attachments at the end of the body ('붙임 1. … 1부.', '<붙임>', '붙임 : 행사 사진') is
    body text — set at the body size, further down its page, its label followed by a mark.
    Pinned by: test_pdf_attachment_bars.py; judged on the Korean pairs (`evals/README.md`).
    """
    bars: dict[int, str] = {}
    if body_size <= 0:
        return bars
    for index, paragraph in enumerate(paragraphs):
        line = paragraph.lines[0]
        if len(paragraph.lines) != 1 or line.footnote or line.size < body_size * _ATTACHMENT_BAR_SIZE_RATIO or index in bars:
            continue
        first = paragraph.top <= first_top
        if _ATTACHMENT_LABEL.match(line.text):
            # The title is what stands beside the label, at its height: one paragraph, or the pieces of one drawn apart
            # (a bracket in another font)
            title, end = "", line.x1
            for place in range(index + 1, len(paragraphs)):
                beside = paragraphs[place]
                if not (beside.lines[0].x0 >= end - 1.0 and beside.lines[0].top < line.bottom and beside.lines[-1].bottom > line.top):
                    break
                touching = title and beside.lines[0].x0 - end < beside.lines[0].size * _TOUCHING_PIECES
                title += ("" if touching or not title else " ") + _paragraph_text(beside, " ")
                end = max(piece.x1 for piece in beside.lines)
                bars[place] = ""
            if title:
                bars[index] = f"{line.text} {title}"
            continue
        match = _ATTACHMENT_BAR.match(line.text)
        if match and (first or (len(line.parts) > 1 and line.parts[0][2].strip() == match.group(1))):
            bars[index] = line.text
    return bars


def _bar_of_table(table: _Table) -> str:
    """The heading a ruled table of one row is when it is the bar of an attachment (`_attachment_bars`) whose box is drawn
    with a line between the label and the title: two cells, the label in the first, a title of one line in the second."""
    if len(table.rows) != 1:
        return ""
    cells = [cell for cell in table.rows[0] if cell and cell.strip()]
    if len(cells) != 2 or not _ATTACHMENT_LABEL.match(cells[0].strip()) or "<br>" in cells[1] or "\n" in cells[1]:
        return ""
    return f"{'#' * _ATTACHMENT_BAR_LEVEL} {cells[0].strip()} {cells[1].strip()}"


def _shortened_leaders(text: str) -> str:
    """The page text with dot leaders (`_LEADER_RUN`) shortened to a single ellipsis (' … ', without the space on that side at
    the start or end of a line).

    Deliberate: the dot leaders (tab fill) of a table of contents or price list are only a drawing that connects positions,
    yet left as they are more than 1,300 dots remained on one page and used over five times as much of the character limit
    (1,696 characters) as the DOCX of the same document (325 characters) (pinned by:
    test_pdf_toc_and_checkboxes.py::TestDotLeaderPageNumbers::test_dot_leaders_are_shortened_to_one_ellipsis). The leader
    test (`_leader_rows`) is done on the original line text, not the shortened text. Only PDF is shortened — DOCX and HWP
    draw leaders as tab fill and have no characters for them.
    """
    def shortened(match: re.Match[str]) -> str:
        before = "" if match.start() == 0 or text[match.start() - 1] == "\n" else " "
        after = "" if match.end() == len(text) or text[match.end()] == "\n" else " "
        return f"{before}…{after}"

    return _LEADER_RUN.sub(shortened, text)


def _picture_rows(images: list[tuple[tuple[float, ...], str]]) -> dict[str, str]:
    """In a row of `_PICTURE_ROW_MIN` or more pictures placed side by side at the same height (top and bottom ends within
    `_TABLE_ROW_TOLERANCE`) without overlapping horizontally: placeholder of a picture to put right after the one on its
    left → placeholder of the picture just before it (on the left).

    In a photo grid of four or more columns (product guide, product line-up) the caption under a photo is wider than half
    the photo width and looked like 'body text of another column' (`_in_other_column`) to the neighbouring photo, so photos
    and captions were mixed up arbitrarily (with 2 or 3 columns each row reads as photos → captions). Only the first picture
    of a row gets a position looked up and the rest follow it (pinned by: test_pdf_images.py::TestPictureGrid). Two pictures
    side by side may be the pictures of two columns and are left as before.
    """
    follows: dict[str, str] = {}
    pictures = sorted(images, key=lambda image: (image[0][0], image[0][1]))
    used: set[int] = set()

    for index, ((top, _, _, bottom), _) in enumerate(pictures):
        if index in used:
            continue
        row = [other for other, ((other_top, _, _, other_bottom), _) in enumerate(pictures)
               if other not in used and abs(other_top - top) <= _TABLE_ROW_TOLERANCE
               and abs(other_bottom - bottom) <= _TABLE_ROW_TOLERANCE]
        row.sort(key=lambda other: pictures[other][0][1])
        boxes = [pictures[other][0] for other in row]
        if len(row) < _PICTURE_ROW_MIN or any(right[1] < left[2] for left, right in zip(boxes, boxes[1:], strict=False)):
            continue
        used.update(row)
        follows.update((pictures[right][1], pictures[left][1]) for left, right in zip(row, row[1:], strict=False))
    return follows


def _place_images_in_cells(tables: list[_Table], images: list[tuple[tuple[float, ...], str]]) -> list[tuple[tuple[float, ...], str]]:
    """Put the placeholder of each picture lying inside one cell box of a ruled table (with `_CELL_IMAGE_SLACK` allowed)
    between the lines of that cell's text at the picture's height (`_with_pictures`) and rebuild the table text. Returns the
    list of remaining pictures. Tables whose row and column ranges could not be determined (tables with empty `bands` or
    `spans`) and borderless tables are left as they are.

    Photos inside cells (photo registers, product lists) piled up after the table with their cells left empty, so there was
    no telling which row a photo belonged to. The other formats put the placeholder inside the cell (pinned by:
    test_pdf_images.py::TestPicturesInTableCells). A picture in a vertically merged cell is put only on the first row of the
    merge.
    """
    left: list[tuple[tuple[float, ...], str]] = []
    placed: dict[tuple[int, int, int, int], list[tuple[float, str]]] = {}  # (table, row, column, cell) → [(picture top, placeholder)]

    for box, placeholder in images:
        top, x0, x1, bottom = box
        found = None
        for table_index, table in enumerate(tables):
            if not (table.bands and table.spans):
                continue
            for cell_index, cell in enumerate(table.cells):
                if not _in_cell((x0, top, x1, bottom), cell):
                    continue
                row = next((index for index, band in enumerate(table.bands) if abs(band[0] - cell[1]) <= 1.0), None)
                column = next((index for index, span in enumerate(table.spans) if abs(span[0] - cell[0]) <= 1.0), None)
                if row is not None and column is not None:
                    found = (table_index, row, column, cell_index)
                    break
            if found:
                break
        if found is None:
            left.append((box, placeholder))
            continue
        placed.setdefault(found, []).append((top, placeholder))

    for (table_index, row, column, cell_index), pictures in placed.items():
        table = tables[table_index]
        table.rows[row][column] = _with_pictures(table.rows[row][column] or "", table.cell_lines.get(cell_index, ()), pictures)

    for table_index in {key[0] for key in placed}:
        tables[table_index].text = _table_text(tables[table_index])
    return left


def _formula_text(table: _Table) -> str:
    """A displayed formula found as a table (`_Table.formula`) as it is written: each row its cells in order, joined by a
    space, on a line of its own, with the marks of a block escaped as in a paragraph; "" for any other table."""
    if not table.formula:
        return ""
    rows = [" ".join(cell.replace("<br>", " ") for cell in row if cell) for row in table.rows]
    return escape_block_marks("\n".join(row for row in rows if row))


def _authors_text(table: _Table) -> str:
    """The grid of the authors of a paper found as a table (`_Table.authors`) as it is written: each author a block of
    her lines, with the marks of a block escaped as in a paragraph; "" for any other table."""
    return "\n\n".join(escape_block_marks("\n".join(lines)) for lines in table.authors)


def _table_text(table: _Table) -> str:
    """The table text rebuilt from the table's cell text (`rows`). For a ruled table continued from the previous page, the top
    row is pulled out as a title only when it is a horizontally merged cell — in the cell text a cell covered by a merge is
    also "", so the covered columns of the top row are found from the cell boxes and passed as None (`merged_titles_only` of
    `render_table`).

    Only an empty cell is passed as None. A cell with text and no box starting at the top edge is the rest of a merged cell open
    at the previous page's end, filled with that cell's text (`_carry_open_cells`); passed as None, the carried text was
    dropped and the first row of a table continued without its header showed an empty first cell (Pinned by:
    test_pdf_table_columns.py::TestMergedCellOpenAtThePageEnd::
    test_rows_continued_without_a_header_get_the_open_cell_whatever_their_values)."""
    if not table.continued:
        return render_table([_from_the_right(row) for row in table.rows] if table.from_the_right else table.rows)
    rows = [list(row) for row in table.rows]

    if table.bands and table.spans and math.isfinite(table.bands[0][0]):
        top = table.bands[0][0]
        starts = [cell[0] for cell in table.cells if abs(cell[1] - top) <= 1.0]
        rows[0] = [cell if cell or any(abs(start - span[0]) <= 1.0 for start in starts) else None
                   for cell, span in zip(rows[0], table.spans, strict=False)]
    return render_table([_from_the_right(row) for row in rows] if table.from_the_right else rows, merged_titles_only=True)


def _from_the_right(row: list) -> list:
    """The cells of a row from the rightmost to the leftmost. A cell covered by the one to its left (None) stays behind
    the cell that covers it."""
    groups: list[list] = []
    for cell in row:
        if cell is None and groups:
            groups[-1].append(cell)
        else:
            groups.append([cell])
    return [cell for group in reversed(groups) for cell in group]


def _read_tables_from_the_right(page: _Page) -> None:
    """Write the tables of a page laid out from right to left with their rightmost column first.

    The first column of a table in an Arabic or Hebrew document is the one on the right: the page is read from there,
    and a DOCX of the same document states its cells in that order. Read from the left as every table was, the columns
    came out last to first ('| المدينة | العمر | الاسم |' for name, age, city). A table is turned when the lines of its page
    run from right to left (`_Page.leftwards`) and most of the letters in its cells are right-to-left ones — a table of
    Latin text in such a document is laid out from the left. `rows` and `spans` keep the order of the page, on which
    the tables continued over a page and the pictures in cells are placed; only the text is written from the right
    (`_table_text`). A table read from the tags of a tagged PDF is in the order of reading already (`_Table.stated`).

    Deliberate: a merged cell is not known from an empty one in `rows`, so the text of a cell that spans columns stands
    in the last of them and not in the first.
    Pinned by: test_pdf_right_to_left.py::TestTables.
    """
    if not page.leftwards:
        return
    for table in page.tables:
        if table.stated or table.from_the_right or not table.rows or max(len(row) for row in table.rows) < 2:
            continue
        kinds = [unicodedata.bidirectional(letter) for row in table.rows for cell in row for letter in cell or "" if letter.isalpha()]
        leftwards = sum(kind in ("R", "AL") for kind in kinds)
        if leftwards > len(kinds) - leftwards:
            table.from_the_right = True
            table.text = _table_text(table)


def _with_pictures(text: str, tops: tuple[float, ...], pictures: list[tuple[float, str]]) -> str:
    """Insert picture placeholders into cell text `text` between the lines at each picture's height (`tops` is the top
    coordinate of each line of the cell text). When the line counts do not match (a cell whose text was split differently)
    they go at the end of the cell text."""
    lines = text.split("\n") if text else []
    if len(lines) != len(tops):
        tops = (-math.inf,) * len(lines)

    for top, placeholder in sorted(pictures, key=lambda picture: picture[0], reverse=True):
        lines.insert(sum(1 for line_top in tops if line_top < top), placeholder)
    return "\n".join(lines)


def _is_side_label(top: float, bottom: float, lines: int, span: tuple[float, float], block: tuple[float, float, float, float],
                   spans: list[tuple[float, float]]) -> bool:
    """Whether a paragraph (top and bottom `top`/`bottom`, line count `lines`, horizontal range `span`) is a label placed to
    the left of a table or picture (`block` = top, bottom, x0, x1): at most `_SIDE_LABEL_MAX_LINES` lines, within the height
    of the table or picture, its right end before the left end of the table or picture, and not body text of another column
    (`_in_other_column`).

    Deliberate: 'AS-IS' and 'TO-BE' placed vertically centred to the left of a table start below the top of the table, were
    pushed after the table and read like the title of the next table (pinned by:
    test_pdf.py::TestBlockPlacement::test_label_beside_a_table_comes_before_it,
    test_wide_paragraph_left_of_a_table_is_not_taken_for_its_label). Text placed on the right goes after the table, in
    reading order.
    """
    block_top, block_bottom, x0, x1 = block
    return (lines <= _SIDE_LABEL_MAX_LINES and block_top - 1 <= top and bottom <= block_bottom + 1 and span[1] <= x0 + 1
            and not _in_other_column(span, x0, x1, spans))


def _in_other_column(span: tuple[float, float], x0: float, x1: float, spans: list[tuple[float, float]]) -> bool:
    """Whether a paragraph (horizontal range `span`) is body text of a different column from the table or picture (x0~x1): it
    does not overlap horizontally and is at least `_COLUMN_MIN_WIDTH_RATIO` times as wide as the table or picture. Narrow
    text placed separately beside a table (a category name, a note marker) is not another column.

    A narrow paragraph is also another column when its left end matches such other-column body text (one of `spans`). A
    short subheading of the left column ('2. 관련 연구') looked like narrow text beside a table, and a table lower in the
    right column was inserted before it (pinned by: test_pdf.py::TestBlockPlacement::
    test_table_in_the_right_column_is_not_inserted_before_a_short_heading_of_the_left_column). The body text of a
    single-column page overlaps the table horizontally, so narrow text beside a table is handled as before.
    """
    def is_body(other: tuple[float, float]) -> bool:
        return not (other[0] < x1 and x0 < other[1]) and other[1] - other[0] >= (x1 - x0) * _COLUMN_MIN_WIDTH_RATIO

    left, right = span
    if left < x1 and x0 < right:
        return False
    return is_body(span) or any(is_body(other) and abs(other[0] - left) <= _TABLE_ROW_TOLERANCE for other in spans)


def _columns_apart(span: tuple[float, float], block: tuple[float, float, float, float],
                   boxes: list[tuple[float, float, float, float]]) -> bool:
    """Whether the columns really divide between a paragraph that `_in_other_column` took for another column (horizontal range
    `span`) and the table or picture (`block` = top, bottom, x0, x1). They divide when any paragraph (`boxes` = top, bottom,
    x0, x1) either (1) overlaps the table or picture horizontally, does not overlap `span`, is at least
    `_COLUMN_MIN_WIDTH_RATIO` times as wide as the table or picture, and has a paragraph of `span`'s column beside it
    (body text of the table's or picture's column, flowing side by side with the other column), or (2) does not overlap the
    table or picture horizontally but overlaps it in height (text beside the table or picture, including slides that put a
    picture beside text). Side by side means overlapping in height by more than `_TABLE_ROW_TOLERANCE`.

    With neither, the table or picture sits alone on its line in a single-column flow and is left in height order. On a
    single-column page the only paragraphs overlapping a centred narrow table or picture are page-width paragraphs that also
    overlap the left-aligned paragraph below it, yet that left-aligned paragraph was taken for another column and the table
    or picture was moved after the paragraph at the top of the page (or to the end of the page), away from its subheading
    (pinned by: test_pdf.py::TestBlockPlacement::
    test_centred_narrow_table_on_a_one_column_page_stays_under_its_heading).

    Deliberate: both cases ask for a real overlap in height and a column of its own. A short label right above a centred
    table reaches about 0.1pt into its top edge with its descent, and a centred title wider than half the table touches
    neither the table's height nor the short left-aligned lines; either one made a one-column page two columns, so the
    tables went to the end of the page away from their labels, or before the short list above them (pinned by:
    test_pdf.py::TestBlockPlacement::test_table_right_under_a_touching_label_stays_under_it,
    test_centred_title_above_a_centred_narrow_table_does_not_make_two_columns).
    """
    top, bottom, x0, x1 = block
    if any(not (left < x1 and x0 < right) and _beside((other_top, other_bottom), (top, bottom))
           for other_top, other_bottom, left, right in boxes):
        return True

    body = [box for box in boxes if box[2] < x1 and x0 < box[3] and not (box[2] < span[1] and span[0] < box[3])
            and box[3] - box[2] >= (x1 - x0) * _COLUMN_MIN_WIDTH_RATIO]
    near = [box for box in boxes if box[2] < span[1] and span[0] < box[3]]
    if not body or not near:
        return False
    if not all(math.isfinite(value) for box in (*body, *near) for value in box):
        return any(_beside(box[:2], other[:2]) and not (box[2] < other[3] and other[2] < box[3]) for other in body for box in near)
    # A paragraph that does not overlap `span` lies wholly on one side of it, and a paragraph of `span`'s column clears it
    # only on that side: before it when it lies to the right of `span`, after it when to the left (mirrored, so that both
    # read 'the near edge is at most the body edge')
    return (_side_by_side([(other_top, other_bottom, left) for other_top, other_bottom, left, _ in body if left >= span[1]],
                          [(near_top, near_bottom, right) for near_top, near_bottom, _, right in near])
            or _side_by_side([(other_top, other_bottom, -right) for other_top, other_bottom, left, right in body
                              if left < span[1]],
                             [(near_top, near_bottom, -left) for near_top, near_bottom, left, _ in near]))


def _beside(first: tuple[float, float], second: tuple[float, float]) -> bool:
    """Whether two vertical ranges (top, bottom) overlap by more than `_TABLE_ROW_TOLERANCE`."""
    return min(first[1], second[1]) - max(first[0], second[0]) > _TABLE_ROW_TOLERANCE


def _side_by_side(bodies: list[tuple[float, float, float]], nears: list[tuple[float, float, float]]) -> bool:
    """Whether some range of `bodies` (top, bottom, edge) is `_beside` some range of `nears` (top, bottom, edge) whose edge
    is at most its own. All values are finite.

    The bodies are taken by edge, the nears admitted as their edge is reached into a tree of the largest bottom by order
    of top, and each body asks it about the nears whose top lies far enough above its bottom: n log n for each table or
    picture. Pairing every body with every near took the square of the paragraphs (Pinned by: test_pdf.py::
    TestBlockPlacement::test_many_blocks_over_two_columns_of_many_paragraphs_take_linear_time). `_beside` holds exactly
    when every bottom is more than the tolerance below every top of the pair, and each of those is monotone in one value.
    """
    nears = [near for near in nears if near[1] - near[0] > _TABLE_ROW_TOLERANCE]
    if not nears:
        return False
    by_top = sorted(range(len(nears)), key=lambda index: nears[index][0])
    place = {index: rank for rank, index in enumerate(by_top, start=1)}
    tops = [nears[index][0] for index in by_top]
    deepest = [-math.inf] * (len(nears) + 1)  # Fenwick tree: the largest bottom among the admitted nears up to each rank
    admitted = sorted(range(len(nears)), key=lambda index: nears[index][2])
    taken = 0

    for body_top, body_bottom, edge in sorted(bodies, key=lambda body: body[2]):
        while taken < len(admitted) and nears[admitted[taken]][2] <= edge:
            rank, lowest = place[admitted[taken]], nears[admitted[taken]][1]
            while rank < len(deepest):
                deepest[rank] = max(deepest[rank], lowest)
                rank += rank & -rank
            taken += 1
        if body_bottom - body_top <= _TABLE_ROW_TOLERANCE:
            continue
        rank, reach = bisect_left(tops, True, key=lambda near_top: not body_bottom - near_top > _TABLE_ROW_TOLERANCE), -math.inf
        while rank:
            reach = max(reach, deepest[rank])
            rank -= rank & -rank
        if reach - body_top > _TABLE_ROW_TOLERANCE:
            return True
    return False


def _after_other_column(items: list[tuple[float, str, bool]], spans: list[tuple[float, float]], position: int,
                        block: tuple[float, float, float, float], boxes: list[tuple[float, float, float, float]]) -> bool:
    """Whether the paragraph right before the position chosen by height (`position`, the end of the page or before narrow text
    such as a page number) is body text of another column, so the table or picture (`block` = top, bottom, x0, x1) has to
    be moved into the flow of its own column. On a two-column page a table at the very bottom of the left column was
    attached after the body text of the right column (the end of the page) (pinned by:
    test_pdf.py::TestBlockPlacement::test_table_at_the_bottom_of_the_left_column_stays_in_the_left_column and 1 more).

    It is moved only when that paragraph comes down beside the table or picture or starts before the paragraph above in the
    table's or picture's column (a caption row above two side-by-side tables starting at the same height is handled as
    before), and there is a height above the table or picture where two columns flow side by side (text to the right of a
    picture has no text of the picture's column at that height and is read after the picture as before —
    test_pdf_pictures_beside_text.py::TestTextBesideAPicture).
    """
    top, _, x0, x1 = block
    previous = next((index for index in range(position - 1, -1, -1) if not items[index][2]), None)
    if previous is None:
        return False
    box = boxes[sum(1 for _, _, is_block in items[:previous] if not is_block)]
    if not _in_other_column(box[2:], x0, x1, spans):
        return False
    column = [(other_top, bottom) for other_top, bottom, left, right in boxes if other_top < top and left < x1 and x0 < right]
    if not column or (box[1] <= top and box[0] >= max(column)[0] - _TABLE_ROW_TOLERANCE):
        return False

    beside = sorted((other_top, bottom) for other_top, bottom, left, right in boxes
                    if not (left < x1 and x0 < right) and _in_other_column((left, right), x0, x1, spans))
    tops, lowest = [other_top for other_top, _ in beside], list(accumulate((bottom for _, bottom in beside), max))
    return any((reach := bisect_left(tops, bottom)) and lowest[reach - 1] > other_top for other_top, bottom in column)


def _end_of_the_authors_over(authors: list[_Table], box: tuple[float, float, float, float],
                             boxes: list[tuple[float, float, float, float]]) -> float:
    """Where the authors of a paper (`authors`, the tables written author by author) end over the table or picture in
    `box` (top, x0, x1, bottom) that has a paragraph (`boxes` = top, bottom, x0, x1) beside it on its left: text that
    is read before it. -inf when none ends over it, when nothing stands so beside it (a picture over both columns, or
    with the text on its right, follows the authors), and for the authors of a further row themselves, which follow
    those over them."""
    top, x0, _, bottom = box
    if any((table.top, table.x0, table.x1, table.bottom) == box for table in authors):
        return -math.inf
    if not any(right <= x0 and _beside((other_top, other_bottom), (top, bottom)) for other_top, other_bottom, _, right in boxes):
        return -math.inf
    return max((table.bottom for table in authors if table.bottom <= top), default=-math.inf)


def _position_in_column(items: list[tuple[float, str, bool]], spans: list[tuple[float, float]],
                        block_top: float, x0: float, x1: float, floor: float = -math.inf) -> int:
    """When the position chosen by height is a paragraph of another column, the position that puts the table or picture in the
    flow of its own column (the paragraphs overlapping it horizontally).

    On a two-column page a table of the right column cut in before a paragraph of the left column that was 'the first
    paragraph starting below the table'. It goes after the last paragraph above it in the same column (after any table or
    picture already placed there), or, when there is no such paragraph, before the first paragraph below it in the same
    column (pinned by: test_pdf.py::TestBlockPlacement).

    Deliberate: a paragraph that begins over `floor`, the end of the authors of a paper written author by author
    (`_Table.authors`) over the table or picture, is none of its column. The title over the authors reaches over every
    column, and a picture at the head of the right column of a paper went right under the authors, before the whole
    left column and away from the caption under it. The authors of a further row have no floor: they follow those
    over them (Pinned by: test_pdf_author_grid.py::TestAPictureUnderTheAuthors).
    """
    column = [index for index, (top, _, is_block) in enumerate(items)
              if not is_block and top >= floor and spans[index][0] < x1 and x0 < spans[index][1]]
    above = [index for index in column if items[index][0] < block_top]
    if not above:
        # before the topmost paragraph, not the first in reading order (a page where a slide's picture caption was read
        # after the row of cards)
        return min(column, key=lambda index: items[index][0]) if column else len(items)

    # after the tables and pictures already placed in the same column. A table of another column (the lower rows of a table
    # that broke over from the previous column) is not skipped
    position = above[-1] + 1
    while position < len(items) and items[position][2] and spans[position][0] < x1 and x0 < spans[position][1]:
        position += 1
    return position


def _group_paragraphs(lines: list[_Line], line_gap: _LineGap) -> list[_Paragraph]:
    paragraphs: list[_Paragraph] = []
    for index, line in enumerate(lines):
        if (paragraphs and (_continues(paragraphs[-1].lines[-1], line, line_gap) or _is_rest_of_an_address(paragraphs[-1].lines, line))
                and not _opens_the_first_subsection(paragraphs[-1], lines, index)):
            paragraphs[-1].lines.append(line)
        else:
            paragraphs.append(_Paragraph([line]))
    return paragraphs


# How many lines the title of a section has at most over the title of its first subsection (`_opens_the_first_subsection`)
_STACKED_TITLE_LINES = 3
# The end of an entry of a list of contents: the number of its page, or the dots before it
_CONTENTS_END = re.compile(r"(?:\s(?:\d{1,4}|[ivxlc]{1,6}|[IVXLC]{1,6})|\.{3,}|\u2026)$")


def _opens_the_first_subsection(above: _Paragraph, lines: list[_Line], index: int) -> bool:
    """Whether the line at `index` is the title of the first subsection of the section whose title is the whole
    paragraph `above` ('2. Materials and Methods' and right under it '2.1. Study Design'), so that it starts a paragraph
    of its own.

    The journals of MDPI set the two in the size and the spacing of the text, the first in bold and the second slanted:
    they were two lines of one paragraph, and neither was a heading. The numbers say what they are: the second is the
    number of the first with a '1' after it. Not in a list of contents (`_numbered_over_its_first`, and the number before
    stands right over the first), and not where neither line is bold or slanted: the clauses of a contract (Pinned by:
    test_pdf_headings.py::TestTitleOverItsFirstSubsection)."""
    first, line = above.lines[0], lines[index]
    if len(above.lines) > _STACKED_TITLE_LINES or first.outline_entry >= 0 or not (first.bold or first.italic or line.bold or line.italic):
        return False
    texts = [line.text for line in lines[index:index + _STACKED_TITLE_LINES + 1]]
    if not _numbered_over_its_first(first.text, above.lines[-1].text, texts):
        return False
    over = index - len(above.lines) - 1
    return over < 0 or not _next_entry(_section_number(lines[over].text), _section_number(first.text))


def _next_entry(number: tuple[int, ...], after: tuple[int, ...]) -> bool:
    """Whether `after` comes right after the section `number` without being its first subsection ('2.1' \u2192 '2.2', '3')."""
    return bool(number and after) and after != (*number, 1) and after in _next_numbers(number)


def _numbered_over_its_first(text: str, end: str, under: list[str]) -> bool:
    """Whether the first of the lines `under` has the number of the title `text` (whose last line is `end`) with a '1'
    after it, and the two are no entries of a list of contents: the number of a page or dots at the end of both, or the
    next number right under them and under the titles of deeper subsections they stand over ('2', '2.1', '2.1.1', '3')."""
    if not text[:1].isdigit() or not under or not under[0][:1].isdigit():
        return False
    number = _section_number(text)
    if not number or _section_number(under[0]) != (*number, 1):
        return False
    for line in under:
        following = _section_number(line)
        if _next_entry(number, following):
            return False
        if following != (*number, 1):
            break
        number = following
    return not (_CONTENTS_END.search(end.rstrip()) and _CONTENTS_END.search(under[0].rstrip()))


# The mark of an item or a note under the head of a section of a Korean report ('○ …', 'ㅇ …', '- …', '* …', '※ …'): no
# box, whose line is another head or another choice
_ITEM_OR_NOTE = re.compile(r"^(?:[ㅇo❍](?=\s)|[○◦●·•∙\-–*※▸▶◆◇▪])")


def _paragraphs_with_heads(page: _Page, line_gap: _LineGap, body_size: float,
                           following: _Page | None = None) -> tuple[list[_Paragraph], frozenset[int], frozenset[int]]:
    """The paragraphs of a page (`_group_paragraphs`) and the ids of those that are the head of a section by their mark
    (`_marked_headings`: '□ 행사 개요'). Hangul's PDF of a release sets such a head at the size and the spacing of the
    items under it, so it is a line of their paragraph — and of the one before, the items of the section above — where
    the Hangul document has a paragraph of its own. Each line that reads as such a head is therefore tried as a
    paragraph of its own, and one that is found to be no head goes back into the paragraph it was a line of: a page
    without a head, a check list and the choices of a form are in the paragraphs they were in
    (Pinned by: test_pdf_section_marks.py::TestHeadOverItsItems, ::TestBoldAndLargeRows)."""
    paragraphs = _group_paragraphs(page.lines, line_gap)
    cuts: dict[int, tuple[bool, bool]] = {}  # a line tried on its own: whether it went on from a line above, and into one under
    tried: list[_Paragraph] = []
    for paragraph in paragraphs:
        if len(paragraph.lines) == 1 or not any(line.text.startswith(_SECTION_MARK) for line in paragraph.lines):
            tried.append(paragraph)
            continue
        rest: list[_Line] = []
        for index, line in enumerate(paragraph.lines):
            if line.text.startswith(_SECTION_MARK) and section_mark_title(line.text):
                if rest:
                    tried.append(_Paragraph(rest))
                    rest = []
                tried.append(_Paragraph([line]))
                cuts[id(tried[-1])] = (index > 0, index + 1 < len(paragraph.lines))
            else:
                rest.append(line)
        if rest:
            tried.append(_Paragraph(rest))
    marked = _marked_headings(page, tried, body_size, cuts, following)
    if not cuts:
        return _with_raised_heads(paragraphs, marked, body_size, following is None)
    kept: list[_Paragraph] = []
    into_the_next = False
    for paragraph in tried:
        above, under = cuts.get(id(paragraph), (False, False)) if id(paragraph) not in marked else (False, False)
        if kept and (into_the_next or above) and id(kept[-1]) not in marked and id(paragraph) not in marked:
            kept[-1].lines.extend(paragraph.lines)
        else:
            kept.append(paragraph)
        into_the_next = under
    return _with_raised_heads(kept, marked, body_size, following is None)


def _with_raised_heads(paragraphs: list[_Paragraph], marked: frozenset[int], body_size: float,
                       last_page: bool) -> tuple[list[_Paragraph], frozenset[int], frozenset[int]]:
    """The paragraphs, the heads by their square, and the heads by a raised mark (`_raised_heads`). A raised title can be
    the first line of a paragraph, set at the spacing of the line under it, where the Hangul document has a paragraph of
    its own ('1. 주요 내용' over the title of its first item, whose circled number was drawn and is no text). Such a first
    line — set in the size of a raised head, reading as one, ending short of the line under it although the first word
    of that line had room there (`_ends_short`) — is tried as a paragraph of its own, and goes back into its paragraph
    when it is no head (Pinned by: test_pdf_section_marks.py::TestRaisedMarks::test_first_line_over_its_text)."""
    if not body_size:
        return paragraphs, marked, frozenset()
    tried: list[_Paragraph] = []
    cut: set[int] = set()  # the ids of the first lines tried on their own
    for paragraph in paragraphs:
        first = paragraph.lines[0]
        kind = raised_mark_kind(first.text) if len(paragraph.lines) > 1 else None
        # not the first item of a list whose items are lines of the paragraph ('① 국비 지원' / '② 지방비 매칭 추진 계획 수립')
        if (kind and id(paragraph) not in marked
                and body_size * _RAISED_SIZE_RATIO <= first.size < body_size * _HEADING_SIZE_RATIO
                and _ends_short(paragraph, 0) and all(raised_mark_kind(line.text) != kind for line in paragraph.lines[1:])):
            tried += [_Paragraph([first]), _Paragraph(paragraph.lines[1:])]
            cut.add(id(tried[-2]))
        else:
            tried.append(paragraph)
    raised = _raised_heads(tried, body_size, last_page)
    if not cut:
        return paragraphs, marked, raised
    kept: list[_Paragraph] = []
    back = False  # the paragraph before was a first line that is no head: this is the rest of its paragraph
    for paragraph in tried:
        if back:
            kept[-1].lines.extend(paragraph.lines)
            back = False
            continue
        kept.append(paragraph)
        back = id(paragraph) in cut and id(paragraph) not in raised
    return kept, marked, raised


def _is_rest_of_an_address(lines: list[_Line], line: _Line) -> bool:
    """Whether the line goes on with an address the paragraph `lines` ends in, set wider than the text or under its first words."""
    previous = lines[-1]
    return -previous.height <= line.top - previous.bottom <= 2 * previous.height and address_runs_on(lines, line)


def _continues(previous: _Line, line: _Line, line_gap: _LineGap) -> bool:
    """Whether `line` is in the same paragraph as `previous`. `line_gap` is the ratio of the usual line gap to the line height."""
    if line.code or previous.code:
        return bool(line.code and previous.code) and line.code[0] == previous.code[0]  # a listing (`_pdf_code`)
    if line.outline_level != previous.outline_level or line.outline_entry != previous.outline_entry:
        return False  # the title of an outline entry is a paragraph of its own (`_pdf_outline`)
    if line.outline_entry >= 0:
        # and its lines, which the entry marks in one place, are one paragraph however far apart: a title set in a box with
        # wide spacing came out as two headings (Pinned by: test_pdf_outline.py::TestTitlesInAColumn)
        return True
    if line.title_run or previous.title_run:
        return line.title_run == previous.title_run
    if line.footnote_start or line.footnote != previous.footnote:
        # Each linked note is a paragraph of its own: a footnote definition joined to the body line above it, or to the note
        # before it, would not start a definition in Markdown. The wrapped lines of a note stay with it whatever their spacing —
        # a paragraph of their own would fall out of the definition (Pinned by:
        # test_pdf_footnotes.py::TestLinked::test_each_note_is_a_paragraph_of_its_own)
        return False
    if line.footnote:
        return True
    if _LONE_BULLET.match(previous.text):
        # A line holding only a bullet character is one line with the next line at the same height.
        return abs((previous.top + previous.bottom) / 2 - (line.top + line.bottom) / 2) <= previous.height
    if previous.size and line.size and abs(previous.size - line.size) > 0.15 * max(previous.size, line.size):
        return False
    if _weight_breaks(previous, line):
        return False
    gap = line.top - previous.bottom
    allowed = line_gap.allowed(previous.size, previous.height)
    horizontally_overlaps = line.x0 < previous.x1 and previous.x0 < line.x1
    return -previous.height * 0.3 <= gap and (gap <= allowed or line.goes_on) and horizontally_overlaps


def _weight_breaks(previous: _Line, line: _Line) -> bool:
    """Whether a change of weight between two lines starts a new paragraph: a bold line that stops clearly short of the
    regular line below it (by more than twice its height) is a title over that text, and a bold line after a regular line
    that ends a sentence starts something new.

    Deliberate: a bold title set at the body size and spacing ('5. The dynamics', 'Procedure:') was joined to the text below
    it, so it could not be a heading. A bold sentence wrapped onto a full line, a bold word inside a sentence, and a bold
    sentence closing a paragraph keep their paragraph (Pinned by: test_pdf_headings.py::TestBoldHeadings,
    TestBoldSentenceEnds::test_a_bold_sentence_closing_a_paragraph_keeps_it)."""
    if previous.bold and not line.bold:
        return previous.x1 < line.x1 - 2 * previous.height
    if line.bold and not previous.bold:
        # A bold line that is itself a sentence ('Do not discard this notice!') closes the paragraph it is set in
        return previous.text.rstrip().endswith((".", "!", "?", ":", "。")) and not _ends_like_a_sentence(line.text.strip())
    return False


def _linked(text: str, paragraph: _Paragraph, *, escape: bool = False) -> str:
    """`text` with the web links of the paragraph's lines written as `[text](address)` (`_pdf_links`), and with `escape`
    its block marks escaped (`escape_block_marks`) after the links are marked, so a link at the start of a line ('# not')
    opens before the mark it holds."""
    linked = any(line.links for line in paragraph.lines)
    marked = strike_text(_mark_links(text, paragraph.lines) if linked else text, paragraph.lines)
    if not linked:
        return escape_block_marks(marked) if escape else marked
    return resolve_inline(escape_block_marks(marked) if escape else marked, emphasis=False)


def _paragraph_text(paragraph: _Paragraph, joint: str = "\n", whole: list[_Line] | None = None) -> str:
    """The lines of a paragraph joined with `joint`; a bullet on a line of its own is joined to the next line, and a line
    broken inside a word or an address to the rest of it (`_breaks_inside_a_word`, `_hyphenated_word`, `addresses_over_lines`). With the line break as
    the joint, a blank line stands where a paragraph ends inside the block (`_ends_its_paragraph`)."""
    parts: list[str] = []
    ends: set[int] = set()  # the parts a paragraph ends before (`_ends_its_paragraph`)
    lines = paragraph.lines
    measured = whole or lines  # a piece of a paragraph cut at its titles is measured against the whole (`_cut_at_titles`)
    right = max(line.x1 for line in measured)
    block = _block_of(measured) if joint == "\n" and len(measured) > 1 else None
    goes_on, _ = addresses_over_lines(lines)
    for index, line in enumerate(lines):
        previous = lines[index - 1] if index else None
        if parts and _LONE_BULLET.match(parts[-1]):
            parts[-1] = f"{parts[-1]} {line.text}"
        elif index in goes_on or previous is not None and _breaks_inside_a_word(previous, line, right):
            parts[-1] += line.text
        elif previous is not None and (whole := _hyphenated_word(parts[-1], line.text)) is not None:
            parts[-1] = whole
        else:
            if previous is not None and block is not None and _ends_its_paragraph(
                    lines[index - 2] if index > 1 else None, previous, line, block):
                ends.add(len(parts))
            parts.append(line.text)
    return "".join(("" if not index else "\n\n" if index in ends else joint) + part for index, part in enumerate(parts))


# How much room past the word that would have fit a line must leave to be the last of its paragraph, in text sizes
_PARAGRAPH_END_SLACK = 0.5
# The space before a word whose width was measured, as a share of the text size
_WORD_SPACE = 0.25
# The mark of a note at the end of a line ('[^3]'): the line ends in what stands before it
_NOTE_MARK_AT_THE_END = re.compile(r"(?:\[\^[^\]\s]{1,8}\]|\^\{[^}\s]{1,8}\})+$")
# The label of an item of a list in small letters ('b) ', '(c) ', 'iv) ', 'iv. '): no sentence going on. A letter and
# a full stop is left out: 'p. 45' and 'v. Smith' begin lines of running text
_LETTERED_ITEM = re.compile(r"\s*(?:\(?(?:[a-z]|[ivx]{1,4})\)|[ivx]{2,4}\.)\s")
# The widest indent of a first line, in text sizes: a line set in farther than this on both sides is centred, whatever
# the lines around it do, and a line that stops this far short of its block is no first line stopped by its indent
_INDENT_MAX = 4.0
# Two lines are centred on each other when their middles lie no farther apart than this share of the text size while
# their left ends lie farther apart than the text size
_CENTRED_MIDDLES = 0.5
# A line that ends no farther than this share of the text size from where the line above or under it ends ran to the edge
# both were set to: the text beside a picture, a quotation set narrower than the text around it
_SAME_EDGE = 0.5


class _Block(NamedTuple):
    """What the lines of a block say together about one of them (`_ends_its_paragraph`): the edges the lines run to,
    whether they are set from the right one, and the left and right ends two lines or more share (rounded)."""

    left: float
    right: float
    from_the_right: bool = True
    starts: frozenset[int] = frozenset()
    ends: frozenset[int] = frozenset()

    def is_margin_of(self, line: _Line) -> bool:
        """Whether `line` starts or ends where another line of the block does."""
        return (any(round(line.x0) + near in self.starts for near in (-1, 0, 1))
                or any(round(line.x1) + near in self.ends for near in (-1, 0, 1)))


def _block_of(lines: list[_Line]) -> _Block:
    left, right = min(line.x0 for line in lines), max(line.x1 for line in lines)
    starts, ends = Counter(round(line.x0) for line in lines), Counter(round(line.x1) for line in lines)
    # Two lines alone cannot show a margin: each is taken to stand at one, so that the first two lines of a paragraph
    # with an indent, alone at the foot of a page, are not centred on each other
    shared = 1 if len(lines) > 2 else 0
    return _Block(left, right, _set_from_the_right(lines, left, right),
                  frozenset(x for x, count in starts.items() if count > shared),
                  frozenset(x for x, count in ends.items() if count > shared))


def _set_from_the_right(lines: list[_Line], left: float, right: float) -> bool:
    """Whether the lines of a block are set from its right edge, asked of the lines that stop well short of its width
    (more than `_INDENT_MAX`: the last lines of paragraphs, which no indent explains) and then of all of them: more of
    them end at the right edge than start at the left. Hebrew typed into a paragraph set from the left wraps at the
    right like any other text, and the indent of its first line is no room left over; in a justified block, where
    every line but the last ones touches both edges, the last ones say it (`_ends_its_paragraph`)."""
    size = max(max(line.size for line in lines), 1.0)
    short = [line for line in lines if (right - left) - (line.x1 - line.x0) > size * _INDENT_MAX]
    for asked in (short, lines):
        at_the_right = sum(right - line.x1 <= size * _SAME_EDGE for line in asked)
        at_the_left = sum(line.x0 - left <= size * _SAME_EDGE for line in asked)
        if at_the_right != at_the_left:
            return at_the_right > at_the_left
    return True


def _ends_its_paragraph(above: _Line | None, previous: _Line, line: _Line, block: _Block) -> bool:
    """Whether `previous` is the last line of a paragraph and `line` the first of the next, where nothing but the line
    break says so: a document set without space between its paragraphs. The line was broken where the first word of
    the next one would still have fit — between the end of `previous` and the edge the lines of the block run to
    (`block`), with the space before it and `_PARAGRAPH_END_SLACK` to spare — so the writer broke it and no margin
    did. The word is as wide as its characters stand on the page, with the words a writer keeps on its line
    (`_Line.first_word`), and estimated only where that is not known (`_first_word_width`). Lines centred on each
    other have the room on both sides — but a line set in by no more than an indent (`_INDENT_MAX`) over one that
    stands at a margin of the block is the first line of a paragraph, and its indent is no room. A line that reads
    from the right ends at its left when the block is set from the right. A line that ends where the line above it
    (`above`) or the one under it ends, short of that edge, ran to an edge of its own (`_SAME_EDGE`: justified text
    beside a picture) and is no last line by its length.

    Deliberate: only a blank line is written (`_paragraph_text`); the lines stay one `_Paragraph`, so what is a heading,
    a table or a label is decided as before. The longest line of a block is never found to be a last line, and a
    sentence that goes on in small letters is not cut: a paragraph left whole is what the reader had before, a
    sentence cut in two is worse. Known to cut a sentence: ragged lines in one block with wider ones (beside a
    picture, under a line that overran), where the edge is not theirs (docs/decisions/pdf-flow.md). Pinned by:
    test_pdf_paragraph_ends.py."""
    words = line.text.split()
    if not words or previous.footnote or line.footnote:
        return False  # the lines of a note stay with its definition (`_continues`)
    if any(_is_formula_alone(each.text) and each.x0 - block.left > each.size for each in (previous, line)):
        return True  # a formula on a line of its own; one that fills a line of its sentence begins at the margin
    if _DIVIDED_AT_THE_END.search(previous.text):
        return False  # a word divided at the end of the line goes on
    if _LONE_BULLET.match(line.text) or (
            _ITEM_BULLET.match(line.text) and line.text[0] not in line.text[1:] and line.text[0] not in previous.text[1:]):
        # A bullet opens an item, whatever the length of the line above it. The mark a second time in the line, or inside
        # the line above, is one of the boxes of a row of choices that went on to the next line.
        return True
    last = _last_letter(_NOTE_MARK_AT_THE_END.sub("", previous.text.rstrip()))
    if (last.islower() or last.isdigit()) and _goes_on_small(line.text) and not _LETTERED_ITEM.match(line.text):
        # A sentence that goes on in small letters after a line that ended in one or in a number, with no mark between:
        # the line was set short for another reason (beside a picture, by a break the writer put into a title)
        return False
    size = max(previous.size, line.size, 1.0)
    if line.first_word is not None and line.first_word[0] == words[0]:
        needed = line.first_word[1] + size * (_WORD_SPACE + _PARAGRAPH_END_SLACK)
    else:
        needed = _first_word_width(line, words[0]) + size * _PARAGRAPH_END_SLACK
    inset = abs(previous.x0 - line.x0)
    if (abs((previous.x0 + previous.x1) - (line.x0 + line.x1)) / 2 <= size * _CENTRED_MIDDLES and inset > size
            and (inset > size * _INDENT_MAX
                 or not block.is_margin_of(line if line.x1 - line.x0 > previous.x1 - previous.x0 else previous))):
        return (block.right - block.left) - (previous.x1 - previous.x0) > needed
    from_the_right = block.from_the_right and _reads_from_the_right(previous.text)
    end, edge = (previous.x0, block.left) if from_the_right else (previous.x1, block.right)
    if abs(end - edge) > size * _SAME_EDGE and any(
            abs((other.x0 if from_the_right else other.x1) - end) <= size * _SAME_EDGE for other in (above, line) if other is not None):
        return False
    return abs(edge - end) > needed


# A bullet no sentence begins with, before a space: the line it opens is an item of a list
_ITEM_BULLET = re.compile(rf"^[•●○◦▪▫■□◆◇►▶➢✓✔{_SYMBOL_BULLETS}]\s")


def _first_word_width(line: _Line, word: str) -> float:
    """About how wide the first word of `line` is with the space before it: a wide character (Hangul, kana, an
    ideograph, a full-width form) is as wide as the text is high, and the others share what the wide ones leave of the
    line evenly — between a fifth of the size and the whole of it, half where the line says nothing. A mark set on
    another character (a vowel point, a virama, a tone mark) and a character of no width take no room: a line full of
    them would make a word without one look narrow."""
    size = max(line.size, 1.0)
    wide, narrow = _widths(line.text)
    each = min(max((line.x1 - line.x0 - wide * size) / narrow, size * 0.2), size) if narrow else size * 0.5
    wide, narrow = _widths(word)
    return wide * size + (narrow + 1) * each


def _widths(text: str) -> tuple[int, int]:
    """The number of wide characters in `text` and of the other characters that take room (`_first_word_width`)."""
    if text.isascii():
        return 0, len(text)
    wide = sum(1 for character in text if unicodedata.east_asian_width(character) in "WF")
    without = sum(1 for character in text if unicodedata.category(character) in ("Mn", "Me", "Cf"))
    return wide, len(text) - wide - without


def _reads_from_the_right(text: str) -> bool:
    """Whether the first letter of `text` with a direction is Hebrew or Arabic."""
    for character in text:
        direction = unicodedata.bidirectional(character)
        if direction in ("R", "AL"):
            return True
        if direction == "L":
            return False
    return False


# A document writes the space a line was broken at when this many of its lines end in one.
_SPACED_ENDS_MIN = 3
# How far (in text sizes) the end of a line may lie from the end of a line of its size that ends in a space on the same
# page, and from the right end of its paragraph, and still be a line that ran to the end of the column. The space at the
# end of the other line is part of the distance.
_LINE_END_REACH = 0.75
_HANGUL_AT_END = re.compile(r"[가-힣]$")
_HANGUL_AT_START = re.compile(r"^[가-힣]")


def _keep_proven_line_ends(pages: list[_Page]) -> None:
    """Keep what a line says of the space at its end (`_Line.space_at_end`) only where the document proves what a missing
    one means, and forget it everywhere else.

    Hangul (HWP) breaks a line of Korean after any syllable, in the middle of a word as readily as between two, and its
    PDF draws the space the line was broken at as the last glyph of the line. So in such a document a line that ends
    without one was broken inside a word. A document proves it by `_SPACED_ENDS_MIN` lines ending in a space, and a
    line is believed only when it ends where such a line of its size and page does (`_LINE_END_REACH`), the right end of
    the column: a short line is the end of a paragraph and has no space after it either, and so is each line of a title
    the writer broke by hand. Chrome and most other generators
    draw no space at the end of a line; nothing is known of their lines and nothing changes for them.
    """
    proven = sum(1 for page in pages for line in page.lines if line.space_at_end) >= _SPACED_ENDS_MIN
    for page in pages:
        ends: dict[int, list[float]] = {}  # text size in half points → where the lines of that size ending in a space end
        for line in page.lines if proven else ():
            if line.space_at_end:
                ends.setdefault(round(line.size * 2), []).append(line.x1)
        for same_size in ends.values():
            same_size.sort()
        for line in page.lines:
            if line.space_at_end is False:
                same_size = ends.get(round(line.size * 2), [])
                place = bisect_left(same_size, line.x1)
                if not any(abs(end - line.x1) <= line.size * _LINE_END_REACH for end in same_size[max(place - 1, 0):place + 1]):
                    line.space_at_end = None


def _breaks_inside_a_word(previous: _Line, line: _Line, right: float) -> bool:
    """Whether the line break between two lines of a paragraph falls inside a Korean word, so the two are written as one
    line with nothing between them: the document writes the space a line is broken at and `previous` has none
    (`_keep_proven_line_ends`), it runs to the right end of its paragraph (`right`), and Hangul stands on both sides.

    Deliberate: every other line break of a paragraph stays a line break — a line broken at a space, and any line of a
    document that does not show where its spaces were. Markdown reads a line break inside a paragraph as a space, which
    is what stood there; inside a word it put a space into the word ('산림\n청과' for '산림청과').
    Pinned by: test_pdf_words_broken_at_line_ends.py.
    """
    return (previous.space_at_end is False and previous.x1 >= right - max(previous.size, 1.0) * _LINE_END_REACH
            and _HANGUL_AT_END.search(previous.text) is not None and _HANGUL_AT_START.match(line.text) is not None)


# The hyphens a line may end in, where a word was divided or a compound broken at its own hyphen: '-' and U+2010
_HYPHENS = "-\u2010"
# A line that ends in a letter or a digit and a hyphen: a word divided there, or a compound or a range broken at its hyphen
_DIVIDED_AT_THE_END = re.compile(rf"[^\W_][{_HYPHENS}]$")
# The word a line ends in before its hyphen, with the hyphens inside it ('state-of-the' before '-'), and the letters the
# next line starts with
_DIVIDED_HEAD = re.compile(rf"(?:[^\W\d_]+[{_HYPHENS}])*([^\W\d_]{{2,}})[{_HYPHENS}]$")
_DIVIDED_TAIL = re.compile(r"[^\W\d_]{2,}")
_HYPHENED_WORD = re.compile(rf"[^\W\d_]+(?:[{_HYPHENS}][^\W\d_]+)*([{_HYPHENS}]$)?")
_HYPHEN = re.compile(rf"[{_HYPHENS}]")
# What follows a hyphen left hanging: 'short-' / 'and long-term', 'Kinder-' / 'und Jugendhilfe'. Not 'to' and 'en', which
# are the ends of words as well ('excep-' / 'to')
_AFTER_A_HANGING_HYPHEN = frozenset(("and", "or", "und", "oder", "sowie", "och", "og", "eller"))
# The last word of a line and the first of the next where they are pieces of a web address, a file name, a mail address
# or an option of a command, whose hyphens are their own
_ADDRESS_ABOVE = re.compile(r"(?:^|\s)(?:-\S*|\S*(?:[/\\@_=]|[^\W\d_]\.[^\W\d_])\S*)$")
_ADDRESS_BELOW = re.compile(r"\S*(?:[/\\@_=]|[^\W\d_]\.[^\W\d_])")


class _Words:
    """The words of a document as it is written, read when the first line that ends in a hyphen asks: every run of letters
    (`solid`), and every two runs with a hyphen between them (`pairs`), without case. The run a line ends in before its
    hyphen is left out: it is the half of a word. For a word the document writes nowhere else (`divides`) the run the
    next line starts with is left out too (`known`): it is the other half."""

    __slots__ = ("_fours", "_pages", "hyphened", "known", "pairs", "solid")

    def __init__(self, pages: list[_Page]) -> None:
        self._pages: list[_Page] | None = pages
        self.solid: set[str] = set()
        self.pairs: set[tuple[str, str]] = set()
        self.known: set[str] = set()
        self.hyphened: set[str] = set()
        self._fours: set[str] | None = None

    def read(self) -> "_Words":
        if self._pages is None:
            return self
        pages, self._pages = self._pages, None
        for page in pages:
            divided = False  # whether the line before ends in a half word
            for text in [*(line.text for line in page.lines), *(table.text for table in page.tables)]:
                after, divided = divided, False
                for match in _HYPHENED_WORD.finditer(text):
                    runs = _HYPHEN.split(match.group().casefold())
                    if match.group(1):
                        runs = runs[:-2]  # the hyphen the line ends in leaves an empty run after the half word
                        divided = True
                    self.solid.update(runs)
                    self.pairs.update(zip(runs, runs[1:], strict=False))
                    self.known.update(runs[1:] if after and match.start() == 0 else runs)
        self.hyphened.update(run for pair in self.pairs for run in pair)
        return self

    def divides(self, first: str, second: str) -> bool:
        """Whether 'implemen' and 'tation' are the halves of one word, where the document writes it nowhere else, by
        what the document does write. Two things have to agree. The halves are no words of their own: the second is
        none and the first is none or two letters at most ('re-' / 'sults'), or one of them is none and neither stands
        beside a hyphen anywhere ('cross' of 'cross-entropy' does). And the letters across the break ('enta', 'ment',
        'ntat') stand inside other words of the document: one of the three in the first case, two in the second. Both
        are read from the document, so a short one, which holds few words, proves little and joins little.
        Pinned by: test_pdf_hyphenated_words.py::TestWordsWrittenOnce"""
        no_first, no_second = first not in self.known, second not in self.known
        if first == second or not (no_first or no_second):
            return False
        if self._fours is None:
            self._fours = {word[start:start + 4] for word in self.known for start in range(len(word) - 3)}
        across = (first[-2:] + second[:2], first[-3:] + second[:1], first[-1:] + second[:3])
        seen = sum(letters in self._fours for letters in across)
        if no_second and (no_first or len(first) <= 2) and seen:
            return True
        return seen >= 2 and first not in self.hyphened and second not in self.hyphened


# The words of the document being written (`_hyphenated_word`); None outside the writing of one
_WORDS: ContextVar["_Words | None"] = ContextVar("_WORDS", default=None)


def _keeps_its_hyphen(above: str, below: str, head: re.Match[str], second: str, words: _Words) -> bool:
    """Whether the hyphen between two lines is more likely the text's own than that of a divided word, so that nothing is
    guessed of it (`_Words.divides`): a hyphen left hanging before 'and' or 'und'; one inside an address, a file name or
    an option, which is dead without it; one after an acronym ('AI-' / 'generated'); and the last one of a compound of
    three or more ('up-to-' / 'date'), unless what stands before it is a piece of four letters or more that is no word.
    Pinned by: test_pdf_hyphenated_words.py::TestHyphensThatAreTheTextsOwn"""
    first = head.group(1)
    if second in _AFTER_A_HANGING_HYPHEN or (first.isupper() and len(first) > 1):
        return True
    if head.start(1) > head.start() and (len(first) <= 3 or first.casefold() in words.known):
        return True
    return _ADDRESS_ABOVE.search(above) is not None or _ADDRESS_BELOW.match(below) is not None


def _hyphenated_word(above: str, below: str) -> str | None:
    """The two lines of a paragraph as one line when `above` ends in a hyphen inside a word, by what the document itself
    writes elsewhere; None when it says nothing of it.

    A program that sets justified text divides a word at the end of a line ('implemen-' / 'tation'), and the page does
    not tell that hyphen from the one of a compound broken at its own ('long-' / 'term'). The document does, where it
    writes the word a second time: the two halves as one run of letters ('implementation') say the hyphen is the line's,
    and it goes with the line break; the two halves with a hyphen between them ('long-term') say it is the word's, and
    only the line break goes. A word the document writes both ways stays as the page has it, and so does one it writes
    nowhere else, unless its halves and the letters across the break say that it is one word (`_Words.divides`): taken
    out by guess, the hyphen of 'long-term' was lost as often as that of 'inter-nal' was rightly removed
    (Pinned by: test_pdf_hyphenated_words.py).

    The line below starts in a small letter: a capital starts a name or the second word of a compound ('Anglo-' /
    'Saxon'), and a script without cases divides no word with a hyphen."""
    words = _WORDS.get()
    if words is None or not above or above[-1] not in _HYPHENS or not below[:1].islower():
        return None
    head, tail = _DIVIDED_HEAD.search(above), _DIVIDED_TAIL.match(below)
    if head is None or tail is None:
        return None
    words.read()
    first, second = head.group(1).casefold(), tail.group().casefold()
    one_word, two_words = first + second in words.solid, (first, second) in words.pairs
    if one_word == two_words:
        if one_word or _keeps_its_hyphen(above, below, head, second, words) or not words.divides(first, second):
            return None
        one_word = True
    return (above[:-1] if one_word else above) + below


def _heading_size(paragraph: _Paragraph) -> float:
    return round(max(line.size for line in paragraph.lines) * 2) / 2


# Share of digits among the characters of a three-line title at most (`_title_text`)
_TITLE_DIGITS_MAX = 0.2
# ... and what it does not end in: '!', '?', an ellipsis, and the wide full stop, comma, '!' and '?' and the ideographic comma
_TITLE_NEVER_ENDS = ("!", "?", "\u2026", "\u3002", "\u3001", "\uff0c", "\uff01", "\uff1f")
# What no heading holds (`_heading_shaped`): a semicolon at its end, which ends a clause of a list ('(1) the strength of
# the claimants' case;'); letters of the mathematical alphabets for half of its letters or more, a piece of a formula
# ('2\U0001d45a', '\U0001d451\U0001d467'; `_formula_piece`); and the number of a page among the number of pages ('DE AT LU | Seite 1 von 4',
# 'Page 2 of 9'), the header of each page
_HEADING_NEVER_ENDS = (";", "\uff1b")
# ... and the end or the other branch of a block of an algorithm, set in bold with or without the number of its line ('end for',
# '22 end', '5: end if', 'else'). 'Input' and 'Output' are titles too, and 'End' with a capital may be one.
_KEYWORD_OF_AN_ALGORITHM = re.compile(
    r"(?:\d{1,3}(?:\s?[:.]\s*|\s+)|_\{\d{1,3}\s?[:.]?\}\s*)?"
    r"(?:(?i:end\s?(?:if|for|foreach|while|loop|function|procedure|switch|case)|else\s?if)|end|else)\s?[:;.]?")
_MATH_LETTER = re.compile("[\U0001d400-\U0001d7ff]")
# ... four of them in a row are a word set in such an alphabet (a title made bold that way), not the symbols of a formula
_MATH_WORD = re.compile("[\U0001d400-\U0001d7ff]{4}")
_PAGE_OF_PAGES = re.compile(r"(?i)\b(?:page|seite|p[aá]gina|pag\.|p\.)\s*\d{1,4}\s*(?:of|von|de|di|sur|/)\s*\d{1,4}\b")


# A heading level key: (heading size in 0.5pt steps, whether it is a bold heading at about the body size).
_HeadingKey = tuple[float, bool]


# A line that is one quotation from its first character to its last: a saying or a slogan, however it is set.
# Deliberate: not a line in corner brackets. Those are the marks of a title in Japanese and Korean (the name of a work or a
# law, '『世界人権宣言』'), and with them the title of a Japanese document was no heading; no quotation of the Korean
# releases the rule was written on is set in them (Pinned by:
# test_pdf_scripts.py::TestTitlesInCornerBrackets).
_QUOTED_LINE = re.compile(r"""["“'‘].*["”'’]""", re.DOTALL)


# The months in the languages of Western Europe, written out or cut short
_MONTHS = (r"jan(?:uary|uar|vier|eiro|uari)?|feb(?:ruary|ruar|rero|braio|ruari)?|f[ée]v(?:rier)?|fev(?:ereiro)?|ene(?:ro)?|gen(?:naio)?"
           r"|mar(?:ch|s|zo|ço|co)?|m[äa]rz|maart|apr(?:il|ile)?|avr(?:il)?|abr(?:il)?|may|mai|mayo|maggio|maio|mei"
           r"|june?|juin|juni|junio|giugno|junho|july?|juil(?:let)?|juli|julio|luglio|julho|aug(?:ust|ustus)?|ao[ûu]t|ago(?:sto)?"
           r"|sep(?:t(?:ember|embre|iembre|embro)?)?|set(?:tembre|embro|iembre)?|oct(?:ober|obre|ubre)?|okt(?:ober)?|ott(?:obre)?|out(?:ubro)?"
           r"|nov(?:ember|embre|iembre|embro)?|dec(?:ember)?|d[ée]c(?:embre)?|dez(?:ember|embro)?|dic(?:iembre|embre)?")
_A_DATE = (rf"(?:\d{{1,2}}(?:st|nd|rd|th|er)?\.?\s+(?:de\s+)?)?(?:{_MONTHS})\.?,?\s+(?:de\s+)?(?:\d{{1,2}}(?:st|nd|rd|th)?,?\s+)?\d{{4}}")
# A line that is a date with its month and nothing else ('June 2023', 'Le 19 janvier 2021', '29. März 2019', 'Março de
# 2021', 'JULY 2009 – JUNE 2010', 'Dec 2019 to Jan 2020'), after 'le' / 'den' at most, a full stop after it at most. A date
# led by its weekday ('Wednesday, September 22, 2021') heads the day of a programme and is left to the other rules
# (Pinned by: test_pdf_headings.py::TestDatesAreNoHeadings)
_DATE_ONLY = re.compile(rf"(?i)(?:(?:le|den|am|el)\s+)?{_A_DATE}(?:\s*(?:[-–—~/]|to|au|bis|a|al)\s*{_A_DATE})?\.?")
# Whether the document being written heads its sections with dates ('January 2024', 'February 2024' of a monthly report):
# then a date alone is a heading as any other (`_dates_head_sections`)
_DATES_HEAD_SECTIONS: ContextVar[bool] = ContextVar("_DATES_HEAD_SECTIONS", default=False)


def _dates_head_sections(pages: list[_Page], body_size: float, line_gap: _LineGap) -> bool:
    """Whether two different dates alone at least are set as headings would be (larger than the body or bold): a
    monthly report, a newsletter or a chronology heads its sections with them. A single one is the date of a cover or
    of a letter (Pinned by: test_pdf_headings.py::TestDatesAreNoHeadings)."""
    found: set[str] = set()
    for page in pages:
        if page.simple:
            continue
        for paragraph in _group_paragraphs(page.lines, line_gap):
            text = " ".join(line.text for line in paragraph.lines).strip()
            if len(paragraph.lines) > 2 or not _DATE_ONLY.fullmatch(text):
                continue
            if all(line.bold for line in paragraph.lines) or (
                    body_size and max(line.size for line in paragraph.lines) >= body_size * _HEADING_SIZE_RATIO):
                found.add(_squeeze_date(text))
                if len(found) >= 2:
                    return True
    return False


def _squeeze_date(text: str) -> str:
    return re.sub(r"\W+", "", text).casefold()


def _formula_piece(text: str) -> bool:
    """Whether letters of the mathematical alphabets are half of the letters of `text` or more, and spell no word: a
    title with a symbol in it ('4.2 The case \U0001d45b = 2', 'Wektor polaryzacji \U0001d40f') and one made bold with such letters stay
    titles (Pinned by: test_pdf_headings.py::TestNeverAHeading::test_a_piece_of_a_formula_is_no_heading_shape)."""
    symbols = len(_MATH_LETTER.findall(text))
    if not symbols or _MATH_WORD.search(text):
        return False
    return 2 * symbols >= sum(char.isalpha() for char in text)


_IN_BRACKETS = re.compile(r"\([^()]*\)")
_WORD_OF_LETTERS = re.compile(r"[^\W\d_]{2}")


def _heading_shaped(paragraph: _Paragraph, body_size: float = 0.0) -> bool:
    """A paragraph that is short (two lines, three for a large title, see below; 100 characters at most; a line holding
    only the section number, '3.' or 'III.',
    is not counted), mostly letters and holding one (a large '56%' or '20%↑' of an infographic is a value) or a year alone
    ('2023', '2023–2024', the headings of a timeline; a bold year at the body size is still a value, `_is_bold_heading`),
    does not start with a bullet, and is not a form row with check boxes ('☐ Yes ☑'), a table-of-contents row with a dot
    leader ('2.4. Results … 7') or a line among the entries of a table of contents without leaders
    (`_Line.among_entries`), and holds nothing that no heading holds (a semicolon at its end, a piece of a formula, the
    number of a page among the number of pages, the end of a block of an algorithm: `_HEADING_NEVER_ENDS`, `_formula_piece`,
    `_PAGE_OF_PAGES`, `_KEYWORD_OF_AN_ALGORITHM`).

    Deliberate: asked for a letter, a year set large over its part of a timeline was no heading any more (Pinned by:
    test_pdf_headings.py::TestHeadingSizes::test_a_large_year_is_a_heading).

    A paragraph at least `_TITLE_SIZE_RATIO` times the body size (`body_size`, where the caller knows it) may be three
    lines: the title on the cover of a report, set large in a narrow measure ('Restrictions on Land Ownership / by
    Foreigners in Selected / Jurisdictions' at 26pt over a 10.5pt body), was body text and the date under it the only
    heading of the page (Pinned by: test_pdf_headings.py::TestTitlesOfThreeLines).

    The title of a paper (`_Line.title` on each of its lines, `_mark_the_title`) may be longer than either bound, and
    is held to everything else (Pinned by: test_pdf_paper_title.py::TestTheShapeOfAMarkedParagraph)."""
    if paragraph.lines[0].code:
        return False  # a listing (`_pdf_code`)
    text = " ".join(line.text for line in paragraph.lines)
    if (words := _with_formulas_as(text, lambda _: " ")) != text:
        text = words  # a title with a formula in it is a title by its words
        if not _WORD_OF_LETTERS.search(_IN_BRACKETS.sub(" ", text)):
            return False  # nor by a unit in brackets: `$q_1 \cdot q_2$ (GeV^2)` is the name of an axis
    if _CHECKBOX_MARK.search(text) or _LEADER_RUN.search(text) or _QUOTED_LINE.fullmatch(text.strip()):
        return False
    if text.rstrip().endswith(_HEADING_NEVER_ENDS) or _formula_piece(text) or _PAGE_OF_PAGES.search(text):
        return False  # a clause of a list, a piece of a formula, the header of a page (Pinned by: test_pdf_headings.py::TestNeverAHeading)
    if _KEYWORD_OF_AN_ALGORITHM.fullmatch(text.strip()):
        return False  # (Pinned by: test_pdf_headings.py::TestNeverAHeading)
    if any(line.among_entries for line in paragraph.lines):
        return False
    if any(line.text.startswith(_SECTION_MARK) for line in paragraph.lines[1:]):
        return False  # a line that begins with the square is an item or a head of its own, never the second line of a title
    if not _has_letter(text) and not _YEAR.fullmatch(text.strip()):
        return False
    if not _DATES_HEAD_SECTIONS.get() and _DATE_ONLY.fullmatch(text.strip()):
        return False
    counted = [line for line in paragraph.lines if not _LONE_SECTION_NUMBER.match(line.text.strip())]
    largest = max(line.size for line in paragraph.lines)
    lines_max = 3 if body_size and largest >= body_size * _TITLE_SIZE_RATIO and _title_text(text.strip()) else 2
    long = not all(line.title for line in paragraph.lines) and (len(counted) > lines_max or len(text) > 100)
    if not counted or not largest or long or _BULLET_START.match(text):
        return False
    word_chars = _word_chars(text)
    return word_chars >= 2 and word_chars >= len(text.replace(" ", "")) * 0.5


def _title_text(text: str) -> bool:
    """Whether a text set large in three lines can be a title: it is no sentence (`_ends_like_a_sentence`, or any text
    ending in a mark of `_TITLE_NEVER_ENDS`), no line of values (`_is_value_text`), and under
    `_TITLE_DIGITS_MAX` of its characters are digits. Of the three-line texts at twice the body size of 3,258 real PDFs
    the notice of a parish, the slogans of a hoarding, a meeting's number and passcode and the telephone lines of a
    poster were none (Pinned by: test_pdf_headings.py::TestTitlesOfThreeLines)."""
    if _is_value_text(text) or _ends_like_a_sentence(text) or text.endswith(_TITLE_NEVER_ENDS):
        return False
    solid = text.replace(" ", "")
    return sum(char.isdigit() for char in solid) < len(solid) * _TITLE_DIGITS_MAX


def _is_heading(paragraph: _Paragraph, body_size: float, side_by_side: frozenset[int] = frozenset()) -> bool:
    """A heading-shaped paragraph (`_heading_shaped`) at least `_HEADING_SIZE_RATIO` times the body size, not a header cell
    of a table (`_header_cells`) and not a sentence set a little larger (`_slightly_larger_text`)."""
    return (_heading_shaped(paragraph, body_size) and bool(body_size) and not any(id(line) in side_by_side for line in paragraph.lines)
            and max(line.size for line in paragraph.lines) / body_size >= _HEADING_SIZE_RATIO
            and not _slightly_larger_text(paragraph, body_size) and not _is_numbered_caption(paragraph))


# The address of a web page or of mail, as written: 'https://example.org/apply', 'www.example.org', 'office@example.org'
_ADDRESS = re.compile(r"(?i:https?://|www\.)\S|[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b")


def _address_set_large(paragraph: _Paragraph) -> bool:
    """Whether a paragraph set larger than the body holds the address of a web page or of mail (`_ADDRESS`): the contact
    line of a cover, a flyer or a slide, not a title.

    Deliberate: an address was no heading only where it was set in bold at the body size (`_is_value_text`); set larger it
    was one ('## www.example.org', '## Informations et inscriptions sur www.example.com'). Only what is written as an
    address is asked: `_hangul._CONTACT` also reads a name ending in '.com' and four digits after '15xx-' to '19xx-' as
    contacts, and a larger line is often the title of a document ('Amazon.com Annual Report', '1998-1999 Annual Report').
    The other values of `_is_value_text` are not asked either: the title of a Korean release holds a count or a list
    ('사이버도박 집중단속으로 6,310명 검거', '“…”, 국회·정부, 상법 개정 본격화'), and with amounts and commas asked those
    titles were body text; dates set large have a rule of their own (`_DATE_ONLY`)
    (Pinned by: test_pdf_headings.py::TestAddressesSetLarge).

    It is asked where a heading is written (`_heading_key`) and where the heading sizes of the document are collected
    (`_heading_levels`), not by `_is_heading`: among the labels of a chart or the lines of a flyer an address still stands
    in the row with the others (`_label_runs`), and taking it out of the row made headings of the rest."""
    return bool(_ADDRESS.search(" ".join(" ".join(line.text for line in paragraph.lines).split())))


# The full stop, the commas and the semicolon of Japanese and Chinese, the first two in half the width too
_EAST_ASIAN_STOPS = ("\u3002", "\u3001", "\uff0c", "\uff1b", "\uff61", "\uff64")


def _ends_with_an_east_asian_stop(paragraph: _Paragraph) -> bool:
    """Whether a paragraph ends with the full stop or a comma of Japanese or Chinese: a sentence, or a piece of one, set
    larger than the text or in bold, not a title. The title of a paper (`_Line.title`) is one however it ends.

    Deliberate: more is asked of these languages than of a line that ends in '.' or ',', which is no heading only in bold
    or a little larger than the text (`_ends_like_a_sentence`): their titles are set without a full stop, and their
    notices are set large.

    Asked where `_address_set_large` is asked and for its reason: a text set a little larger than the rest, each of its
    lines a paragraph, stands in one row (`_label_runs`), and with its last line out of the row the others became
    headings (Pinned by: test_pdf_headings.py::TestEastAsianSentences)."""
    last = paragraph.lines[-1]
    return not last.title and last.text.rstrip().endswith(_EAST_ASIAN_STOPS)


def _is_numbered_caption(paragraph: _Paragraph) -> bool:
    """Whether the paragraph starts with the numbered label of a figure or table ('Table 13.2. Effect of …', 'Figure 1.6.',
    'TABLE 28: …', '표 3', `_CAPTION_LABEL`): a caption, however large it is set, not a heading of the text.

    Deliberate: textbooks and reports set their captions larger than the body, and each became a heading — 10 of the 82
    headings wrongly made on the scorecard's corpus (`evals/README.md`). A label without a number ('Table of Contents',
    'Notes') stays a heading (Pinned by: test_pdf_headings.py::TestLargeCaptions)."""
    return bool(_CAPTION_LABEL.match(paragraph.lines[0].text.lstrip()))


def _slightly_larger_text(paragraph: _Paragraph, body_size: float) -> bool:
    """Whether a paragraph under `_HEADING_MIN_RATIO` times the body size (the 1.15–1.2 band a heading by size may also be
    in) ends like a sentence (`_ends_like_a_sentence`) or is longer than `_SLIGHTLY_LARGER_MAX_CHARS`: a pull quote or a
    paragraph set a little larger than the body, not a heading. From 1.2 times the body on, the size alone makes a heading,
    as it did before the band.

    Deliberate: the band was looked at by size only, so an 11.5pt pull quote over a 10pt body and 10.5pt paragraphs over a
    9pt body became headings ('## Revenue grew in every region this year.') (Pinned by:
    test_pdf_headings.py::TestHeadingSizes::test_a_sentence_a_little_larger_than_the_body_is_body_text).

    The long title of a paper (`_Line.title`, `_mark_the_title`) is none: the largest paragraph over its abstract, where
    a quotation or a paragraph of the text is not looked for. Taken for one, a title in bold was a heading by its weight
    where nothing in it read as a value or a question, at a level under the sections, and where the sections had its
    size it was text that left a level empty (Pinned by:
    test_pdf_paper_title.py::TestTheTitleOfAPaper::test_a_title_a_little_larger_than_the_text_is_a_heading)."""
    if not body_size or max(line.size for line in paragraph.lines) / body_size >= _HEADING_MIN_RATIO:
        return False
    if all(line.title for line in paragraph.lines):
        return False
    text = " ".join(line.text for line in paragraph.lines).strip()
    text = _with_formulas_as(text, lambda _: "x")  # which is longer in LaTeX than on the page
    # the number of a section is no part of its length: with it a title was text that is a heading without it
    # (Pinned by: test_pdf_headings.py::TestSectionNumberSetApart::test_a_number_does_not_make_a_title_too_long)
    return len(_SECTION_LEAD.sub("", text)) > _SLIGHTLY_LARGER_MAX_CHARS or _ends_like_a_sentence(text)


def _is_bold_heading(paragraph: _Paragraph, body_size: float, side_by_side: frozenset[int] = frozenset(),
                     previous: _Paragraph | None = None) -> bool:
    """A heading set in a bold face at about the body size: every line is bold, the size is at least
    `_BOLD_HEADING_MIN_RATIO` of the body, it holds a letter, is not a caption or note label ('Figure 3.', 'Source:',
    `_CAPTION_START`), and does not end like a sentence (',' or ';'; '.' only when the whole text is a numbered label,
    `_NUMBERED_LABEL`, such as 'CHAPTER 1.' or 'Part IV.', or it ends in three, a title cut short;
    `_ends_like_a_sentence`). A short heading may end in ':'
    ('Procedure:'), '?' or '!'. A bold line with another bold line beside it on the same row (`side_by_side`,
    `_header_cells`) is a header cell of a table the page did not find, not a heading. Nor is a value line (an amount, a
    date, an address or a contact, `_is_value_text`) or the name under the closing of a letter (the paragraph before it,
    `previous`, ends in ',': 'Sincerely,').

    Deliberate: a heading in many books and papers differs from the body only by its weight ('5. The dynamics' in 11pt
    bold over a 10pt body), and with the size rule alone 53 of 193 headings of a 200-page pdf corpus were body text (Pinned
    by: test_pdf_headings.py::TestBoldHeadings)."""
    if not body_size or not _heading_shaped(paragraph) or not all(line.bold for line in paragraph.lines):
        return False
    if any(id(line) in side_by_side for line in paragraph.lines):
        return False
    text = " ".join(line.text for line in paragraph.lines).strip()
    if (not paragraph.lines[0].title_run and max(line.size for line in paragraph.lines) < body_size * _BOLD_HEADING_MIN_RATIO
            or _CAPTION_START.match(text)):
        return False
    if previous is not None and previous.lines[-1].text.rstrip().endswith(","):
        return False
    return _has_letter(text) and not _ends_like_a_sentence(text, capitals=True) and not _is_value_text(text)


def _is_value_text(text: str) -> bool:
    """Whether a short bold text is a value set in bold, not a title: it holds an amount (a currency sign or code, '원', or
    digits grouped in thousands, `_AMOUNT`), is a date or a period ('March 3, 2024', 'Q3 2024', '2024-03-01', '2024년 3월
    5일', `_DATE_LINE`, `_hangul._KOREAN_DATE`), is an address or a list holding a number between two commas or more
    ('Acme Corp, PO Box 12, Springfield'), or holds a web or e-mail address or a phone number (`_hangul._CONTACT`).

    Deliberate: a bold total, date line or address at the body size became a heading ('# Total due USD 1,234.00', '# 합계
    금액 1,000,000원', '# March 3, 2024', '# Q3 2024') (Pinned by: test_pdf_headings.py::TestBoldValues)."""
    if _AMOUNT.search(text) or _DATE_LINE.fullmatch(text) or _KOREAN_DATE.fullmatch(_WEEKDAY.sub("", text)):
        return True
    return (text.count(",") >= 2 and any(char.isdigit() for char in text)) or bool(_CONTACT.search(text))


def _ends_like_a_sentence(text: str, *, capitals: bool = False) -> bool:
    """Whether a short bold text is a sentence rather than a title: it ends in ',' or ';'; in '.' unless the whole text is
    a numbered label (`_NUMBERED_LABEL`); in '!' or '?' after `_SENTENCE_MIN_WORDS` words or more, or in ':' after
    `_LEAD_IN_MIN_WORDS`, a leading section number not counted, unless it is set in title case ('The applicant must
    provide:'; 'Key findings:', 'Summary of Key Findings:' and '1. Scope of Work:' are titles; a Korean line ending in ':'
    is held to its sentence endings alone);
    it holds a '!' or '?' with more text after it ('Questions? Call 1-800-555-0100'); or it ends like a Korean sentence
    without its full stop (`_hangul.korean_sentence_end`, the rule the Hangul readers tell sentences from titles by:
    `…합니다`, `…할 수 없다`) or like a Korean notice (`_korean_notice_end`). With `capitals` (a line that is bold and a
    paragraph of its own, `_is_bold_heading`; the name is the first thing it governed), a question whose every letter is
    a capital is a title however long, and a text ending in three full stops ('...') is judged by what stands before
    them, as one ending in an ellipsis (U+2026) is: a title cut short where it was copied. Full stops alone are a sentence.

    Deliberate: with only ',', ';' and '.' looked at, bold notices and lead-ins at the body size became headings ('# Do not
    discard this notice!', '# The following documents must be attached:', '# 을은 갑의 사전 동의 없이 업무를 위탁할 수
    없다'), where 'Procedure:', 'Why entropy?' and '제1조(목적)' are headings (Pinned by:
    test_pdf_headings.py::TestBoldSentences, TestBoldSentenceEnds)."""
    if capitals and text.endswith("..."):
        # A title cut short where it was copied (the titles of search results, of a list of articles: 'Lanterne Rouge:
        # The Last Man in the Tour de France by ...') ends in three full stops as it would in an ellipsis, which was
        # never read as the end of a sentence; what stands before them is judged. Only the three are taken off: a
        # sentence that trails off after its own full stop ('He said no....') is still one
        # (Pinned by: test_pdf_headings.py::TestTitlesCutShort)
        text = text[:-3].rstrip()
        if not text:
            return True
    if text.endswith((",", ";")):
        return True
    if text.endswith("."):
        return not _NUMBERED_LABEL.fullmatch(text)
    if _INNER_SENTENCE_END.search(text):
        return True
    if text.endswith(("!", "?")) and len(text.split()) >= _SENTENCE_MIN_WORDS:
        # A question whose letters are all capitals is the title of a section ('ARE CIGARETTE SMOKERS HYPERBOLIC TIME
        # DISCOUNTERS?' in a textbook), asked only of a bold paragraph of its own; a notice in capitals ends in '!'. A
        # letter without a case is no capital: a Korean question holding 'KTX' is a sentence
        # (Pinned by: test_pdf_headings.py::TestQuestionsInCapitals)
        if not (capitals and text.endswith("?") and all(char.isupper() for char in text if char.isalpha())):
            return True
    if text.endswith(":") and not _HANGUL.search(text):
        words = _SECTION_LEAD.sub("", text).split()
        if len(words) >= _LEAD_IN_MIN_WORDS and not _title_case(words):
            return True
    if text.endswith(":") and _korean_lead_in(text[:-1].split()):
        return True
    return korean_sentence_end(text) or _korean_notice_end(text)


def _korean_lead_in(words: list[str]) -> bool:
    """Whether the words of a Korean line ending in ':' are the clause of a lead-in, not a title: a word joined to the next
    by `…하여` (`첨부하여`), or the object of what the line asks for (a word in the object particle 을 / 를 before the
    last word: `다음 각 호의 서류를 첨부하여 제출:`, `신청자는 다음 서류를 제출:`). '추진 현황 및 향후 계획:' and '신청 방법 및 절차
    안내:' are titles (Pinned by: test_pdf_headings.py::TestBoldSentenceEnds::test_a_korean_notice_is_no_heading)."""
    return any(word.endswith("하여") for word in words) or any(_object_word(word) for word in words[:-1])


def _object_word(word: str) -> bool:
    """Whether a Korean word ends in the object particle: 를 after a syllable without a final consonant (`서류를`), 을 after
    one with it (`사항을`); not the 을 of a noun after an open syllable (`마을`)."""
    if len(word) < 2 or not "가" <= word[-2] <= "힣":
        return False
    closed = (ord(word[-2]) - 0xAC00) % 28 != 0
    return (word[-1] == "를" and not closed) or (word[-1] == "을" and closed)


def _korean_notice_end(text: str) -> bool:
    """Whether a Korean line ends like the clause of a notice or an instruction, which `_hangul.korean_sentence_end` (the
    rule the Hangul readers keep for their titles) does not look at:

    - a verb made a noun after a stem or tense (`…같음`, `…있음`, `…하였음`);
    - a verbal noun closed by 함, 됨 or 임 (a last word of three syllables or more) said of something earlier in the line:
      a word ending in a subject, topic or object particle, or two words or more before it (`본 계약은 무효임`, `기한 내
      제출함`, `외부 회의 참여함`); not the nouns `교수 정년퇴임` or `핵 잠수함`, nor a compound ending in a noun of
      `_KOREAN_NOUN_ENDS` (`재난 대응 골든타임`, `미 해군 항공모함`);
    - `…할 것` (not `알아야 할 것`, `해야 할 것`: the things to know or do, a title);
    - `바람` after the noun of a request (`협조 바람`, `기한 내 회신 바람`, `협조하기 바람`; not the wind, `변화의 바람`,
      `한류 바람`, `_requested`);
    - the polite request `…세요` and `…하십시오` / `…시오` (not a greeting, `안녕하세요`, `어서 오세요`), the plain
      command `…하라` after two words or more (not `사하라`), and `…는다` after two words or more (`결과를 얻는다`).

    Deliberate: in a PDF a bold notice at the body size ('# 서류는 기한 내 제출함', '# 확인해 주세요') became a heading,
    where '개요', '필요', '다음', '모임' and '향후 과제' are titles (Pinned by:
    test_pdf_headings.py::TestBoldSentenceEnds::test_a_korean_notice_is_no_heading,
    test_a_korean_compound_noun_ending_like_a_notice_is_a_heading)."""
    words = text.rstrip(_KOREAN_CLOSING).split()
    if not words:
        return False
    last = words[-1]
    if " ".join(words) in _KOREAN_GREETINGS:
        return False
    if _KOREAN_VERB_END.search(last):
        return True
    if len(words) < 2:
        return False
    if last.endswith(("하라", "되라")):
        # the plain command after a word it is said with (`반드시 확인하라`); a single word is a name as often (`사하라`)
        return True
    if (last == "것" and "가" <= words[-2][-1] <= "힣" and (ord(words[-2][-1]) - 0xAC00) % 28 == _FINAL_L
            and not (len(words) >= 3 and words[-3].endswith("야"))):
        # `…할 것` tells what to do; `…해야 할 것`, `알아야 할 것` is what one must do or know, the title of a list
        return True
    if (_KOREAN_NOMINAL_END.fullmatch(last) and not last.endswith(_KOREAN_NOUN_ENDS)
            and (len(words) >= 3 or any(word[-1] in _KOREAN_PARTICLES for word in words[:-1]))):
        return True
    if last == "바람" and _requested(words[-2]):
        return True
    return last.endswith("는다")


def _requested(word: str) -> bool:
    """Whether `word` before a closing `바람` names what is asked for (`협조 바람`, `내용 확인 바람`, `기한 내 회신 바람`,
    `제출하기 바람`): a noun of a request of `_REQUEST_NOUNS` or a word ending in 기. Any other word makes the line a title
    about the wind (`한류 바람`, `변화의 바람`, `따뜻한 바람`, `세계를 움직이는 바람`, `새로운 변화 바람`)."""
    return word.endswith(_REQUEST_NOUNS) or word.endswith("기")


# The longest heading by a size 1.15 to 1.2 times the body (`_slightly_larger_text`)
_SLIGHTLY_LARGER_MAX_CHARS = 60
# A bold text ending in '!' or '?' with this many words or more is a sentence ('Do not discard this notice!'), not a title
# ('Why entropy?', 'Welcome!')
_SENTENCE_MIN_WORDS = 5
# A bold text ending in ':' with this many words or more, not counting a leading section number, and not in title case
# (`_title_case`) is the lead-in of a list ('The applicant must provide:'), not a title ('Procedure:', 'Key findings:',
# 'Summary of Key Findings:', '2.1 Data and Methods:'). A Korean line ending in ':' is held to its sentence endings alone:
# its lead-ins end like a sentence before the ':' ('1. 추진 경과 및 향후 계획:' is a title). Pinned by:
# test_pdf_headings.py::TestBoldSentenceEnds::test_a_bold_sentence_with_another_end_is_no_heading,
# test_a_short_title_is_a_heading
_LEAD_IN_MIN_WORDS = 4
# A section number leading a heading ('1. ', '2.1 ', 'III. '), not counted as a word of it
_SECTION_LEAD = re.compile(r"^(?:\d{1,3}(?:\.\d{1,3})*\.?|[IVXLC]{1,6}\.)\s+")
# The small words a title in title case keeps in lower case
_MINOR_WORDS = frozenset(("a", "an", "the", "and", "or", "nor", "but", "of", "for", "to", "in", "on", "at", "by", "with", "from",
                          "into", "vs", "per", "as", "via"))
# Function words of a sentence a title does not capitalize after its first word (`_title_case`)
_SENTENCE_WORDS = frozenset(("is", "are", "was", "were", "be", "will", "must", "shall", "should", "can", "may", "you", "your", "we",
                             "please", "this", "that", "these", "those"))
# The first words of a sentence, not of a title (`_title_case`)
_SENTENCE_STARTS = frozenset(("please", "you", "we", "i", "to"))


def _title_case(words: list[str]) -> bool:
    """Whether the words are set in title case, the way a title is and a sentence is not: the first and every word but the
    small ones (`_MINOR_WORDS`) start with a capital or a digit, the small ones and the function words of a sentence
    (`_SENTENCE_WORDS`) after the first word do not, the first word is no word a sentence starts with (`_SENTENCE_STARTS`),
    the line holds a lowercase letter and no comma ('Summary of Key Findings', 'Q&A Session with Panelists', 'Part 1:
    Getting Started'; not 'Please Read The Following Carefully', 'Payment Is Due Within 30 Days Of', 'To Apply, Please
    Include', 'THE PARTIES AGREE AS FOLLOWS')."""
    text = " ".join(words)
    if "," in text or not any(char.islower() for char in text):
        return False
    for index, word in enumerate(words):
        word = word.strip(":;,.()\"'“”‘’")
        if not word or not word[0].isalpha():
            continue
        if index == 0 and word.lower() in _SENTENCE_STARTS:
            return False
        if word[0].islower() and (index == 0 or word.lower() not in _MINOR_WORDS):
            return False
        if index and word[0].isupper() and word.lower() in _MINOR_WORDS | _SENTENCE_WORDS:
            return False
    return True
_HANGUL = re.compile(r"[가-힣]")
# Closing marks after the end of a Korean clause (`_korean_notice_end`)
_KOREAN_CLOSING = ".!?:\"'”’)） "
# Endings of a Korean notice or instruction in the last word, whatever the words before it: a verb made a noun after a stem
# or tense (`같음`, `있음`, `제출하였음`) and the polite request (`주세요`, `하십시오`, `기입하시오`)
_KOREAN_VERB_END = re.compile(r"(?:[하되있없같았었였했됐겠않]음|세요|시오)\Z")
# Greetings ending like a polite request, set as the title of a page (`_korean_notice_end`)
_KOREAN_GREETINGS = frozenset(("안녕하세요", "어서 오세요", "어서오세요"))
# A verbal noun closed by 함, 됨 or 임 (`제출함`, `신청함`, `완료됨`, `무효임`): three syllables or more, not `책임` or `모임`
_KOREAN_NOMINAL_END = re.compile(r"[가-힣]{2,}[함됨임]")
# Nouns ending like such a verbal noun (`_korean_notice_end`): a meeting, a responsibility, an appointment or a retirement, a
# frame, a time or a paradigm, a ship, a box, `포함`, and the nouns of adjectives (`독서 정기모임`, `기업의 사회적책임`, `사외이사
# 재선임`, `분석 프레임`, `자바 런타임`, `에너지 산업의 새로운 패러다임`, `미 해군 항공모함`, `해군 이지스 구축함`, `고객 건의함`,
# `받은 편지함`, `부가세 불포함`, `모바일 결제의 편리함`, `일상 속 작은 소중함`)
_KOREAN_NOUN_ENDS = ("모임", "책임", "선임", "퇴임", "취임", "연임", "사임", "부임", "프레임", "타임", "게임", "패러다임", "잠수함", "모함",
                     "군함", "구축함", "건의함", "사서함", "편지함", "우편함", "보관함", "포함", "편리함", "불편함", "간편함", "소중함",
                     "따뜻함", "투명함", "편안함", "익숙함", "다양함", "친절함")
# Subject, topic and object particles: a word ending in one is what a verbal noun at the end of the line is said of
# (`본 계약은 무효임`)
_KOREAN_PARTICLES = frozenset("은는이가을를")
# The final consonant ㄹ (종성 index) of `할` in `…할 것`
_FINAL_L = 8
# The nouns of a request before a closing `바람` in an official letter (`_requested`)
_REQUEST_NOUNS = ("협조", "확인", "참석", "참고", "회신", "제출", "숙지", "준수", "엄수", "양지", "협력", "참여", "검토", "조치", "실천", "개선",
                  "확산", "동참", "신청", "회람", "공유", "전달", "협의", "응모", "이행", "활용", "보고", "주의", "유의", "작성", "점검")
# A '!' or '?' after a word with more text after it: two sentences on the line ('Questions? Call 1-800-555-0100')
_INNER_SENTENCE_END = re.compile(r"[^\W\d_][!?]\s+\S")
# An amount: a currency sign or code by a number ('$110.00', 'USD 1,234.00', '1,000원', '30 EUR') or digits grouped in thousands
# ('1,000,000')
_AMOUNT = re.compile(r"[$€£¥₩]\s?\d|\b(?:USD|EUR|GBP|JPY|KRW|CNY|CHF)\s?\d|\d\s?(?:USD|EUR|GBP|JPY|KRW|CNY|CHF)\b"
                     r"|\d\s?(?:원|달러|엔|위안)(?![가-힣])|\d{1,3}(?:,\d{3})+")
# A date or a period alone on the line ('March 3, 2024', '3 March 2024', 'March 2024', 'Q3 2024', 'FY2024', '2024-03-01',
# '03/01/2024')
_MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?"
          r"|Nov(?:ember)?|Dec(?:ember)?)\.?")
_DATE_LINE = re.compile(rf"(?:[A-Z][a-z]{{2,8}},?\s+)?(?:{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}"
                        rf"|\d{{1,2}}\.?\s+{_MONTH},?\s+\d{{4}}|{_MONTH},?\s+\d{{4}})"
                        r"|(?:Q[1-4]|H[12])\s*(?:FY\s*)?'?\d{2,4}|FY\s*'?\d{2,4}"
                        r"|\d{4}\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{1,2}\.?|\d{1,2}\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{2,4}")
# The rows of cells under heading-like lines side by side that make them the header row of a table (`_header_cells`): the
# panels of a slide have a line or two of text under their headings
_HEADER_DATA_ROWS = 2
# A line of this many words or more under a header column is a line of prose, not a cell (`_cell_rows_under`)
_PROSE_LINE_MIN_WORDS = 3
# The most words of a value beside a form label on its row ('Kim', 'Acme Corporation', '010-1234-5678') (`_stacked_labels`)
_LABEL_VALUE_MAX_WORDS = 4
# The most words of a form label stacked over another ('Name', 'Date of birth') (`_stacked_labels`)
_LABEL_MAX_WORDS = 3
# A line of this many words or more is a line of prose under the headings of two columns (`_heads_prose_columns`)
_PROSE_MIN_WORDS = 5
# How far under two headings side by side, in line heights, the prose of their columns starts (`_heads_prose_columns`)
_PROSE_COLUMN_REACH = 4
# A year or a span of years alone ('2023', '1990–1999', '2023-24'): a heading of a timeline by its size (`_heading_shaped`)
_YEAR = re.compile(r"(?:1[5-9]|20)\d{2}(?:\s*[-–—~]\s*(?:(?:1[5-9]|20)\d{2}|\d{2}))?")
# A check box drawn or typed on the line (`_mark_checkboxes`).
_CHECKBOX_MARK = re.compile(r"[☐☑☒]")
# A line holding only a section number ('3.', '12', 'III.'), set above the title of a numbered heading.
_LONE_SECTION_NUMBER = re.compile(r"^(?:\d{1,3}(?:\.\d{1,3})*|[IVXLC]{1,6})\.?$")
# A bold heading that ends in a full stop: the whole text is a numbered label ('CHAPTER 1.', 'Part IV.', 'Section 2.3.',
# 'Appendix C.', '제 3 장.'). A sentence that only ends in a number or a capital ('… received by June 30.', '… given in
# Appendix C.') is no heading (Pinned by: test_pdf_headings.py::TestBoldSentences::test_a_sentence_ending_in_a_number_is_no_heading).
_NUMBERED_LABEL = re.compile(r"(?:(?i:chapter|part|section|article|appendix|annex|book|unit|lesson|lecture|step|stage|phase)\s+"
                             r"(?:\d{1,3}(?:\.\d{1,3})*|[IVXLC]{1,6}|[A-Z])|\d{1,3}(?:\.\d{1,3})*|[IVXLC]{1,6}"
                             r"|제\s*\d{1,3}\s*[장절조편부관항])\.")


def _rows(lines: list[_Line]) -> list[list[_Line]]:
    """The lines grouped into rows: sorted by their middle, a line joins the row whose first line it overlaps by half the
    lower height. The rows are made once and each is looked at once: comparing every line of a crowded row with the others
    took minutes on a page of a thousand letters set one by one on a row."""
    rows: list[list[_Line]] = []
    for line in sorted(lines, key=lambda line: (line.top + line.bottom) / 2):
        first = rows[-1][0] if rows else None
        if first is not None and min(first.bottom, line.bottom) - max(first.top, line.top) >= min(first.height, line.height) * 0.5:
            rows[-1].append(line)
        else:
            rows.append([line])
    return rows


def _side_by_side_lines(lines: list[_Line], paragraphs: list[_Paragraph], body_size: float) -> frozenset[int]:
    """ids of the lines that are no heading for what stands beside them on their row: the header cells of a table
    (`_header_cells`) and the lines of stacked labels (`_stacked_labels`)."""
    return _header_cells(lines, body_size) | _stacked_labels(lines, paragraphs, body_size)


def _stacked_labels(lines: list[_Line], paragraphs: list[_Paragraph], body_size: float) -> frozenset[int]:
    """ids of the lines of a paragraph of two lines or more where every line is a label with a value on its right on its
    row: the labels of a form stacked in one column ('Name' over 'Phone', each with its value beside it), not a heading
    wrapped over two lines; and of their values. A label is a bold line under `_HEADING_SIZE_RATIO` times the body size (a
    heading by its size is no form label) of `_LABEL_MAX_WORDS` words at most; its value is the next line on its right,
    bold or not, of `_LABEL_VALUE_MAX_WORDS` words at most and under `_HEADING_SIZE_RATIO` times the body size as well. A
    column of values set in bold is no column of labels of the next column on its right (`Author` / `Date` with `Kim` /
    `May 2024` beside a title). Labels and values are a heading and the heading of the next column all the same when each
    of the two heads a column of prose of its own (`_heads_prose_columns`).

    Deliberate: two bold labels at the usual line gap were joined into one heading, and their line break was lost ('# Name
    Phone'). Taken for labels whatever their size and whatever stood on their right, a heading wrapped over two lines beside
    a short line was lost: a cover title beside 'Draft' / 'May 2024', the left one of two headings of two columns on the
    same rows, a heading beside a list of facts. Told from the next column's heading by where that column's prose starts,
    labels whose values line up with the prose of the page ('Email' / 'Phone' in the margin of a resume) became a heading
    again and both headings of two columns were lost when the right one stood off its prose (indented, centred, numbered)
    (Pinned by: test_pdf_headings.py::TestStackedLabels)."""
    values: dict[int, _Line] = {}  # id of a label → its value
    for row in _rows(lines):
        ordered = sorted(row, key=lambda line: line.x0)
        for line, after in pairwise(ordered):
            if (line.bold and after.x0 >= line.x1 and line.size < body_size * _HEADING_SIZE_RATIO
                    and after.size < body_size * _HEADING_SIZE_RATIO and len(line.text.split()) <= _LABEL_MAX_WORDS
                    and len(after.text.split()) <= _LABEL_VALUE_MAX_WORDS):
                values[id(line)] = after
    stacked = [paragraph for paragraph in paragraphs
               if len(paragraph.lines) >= 2 and all(id(line) in values for line in paragraph.lines)]
    value_ids = {id(values[id(line)]) for paragraph in stacked for line in paragraph.lines}
    prose = sorted((line for line in lines if len(line.text.split()) >= _PROSE_MIN_WORDS), key=lambda line: line.top)
    prose_tops = [line.top for line in prose]
    found: set[int] = set()
    for paragraph in stacked:
        beside = [values[id(line)] for line in paragraph.lines]
        if all(id(line) in value_ids for line in paragraph.lines) or _heads_prose_columns(paragraph.lines, beside, prose, prose_tops):
            continue  # a column of values (of the labels on its left), or two headings of two columns of prose
        found.update(id(line) for line in paragraph.lines)
        found.update(id(line) for line in beside)  # bold values stacked beside the labels are no heading either
    return frozenset(found)


def _heads_prose_columns(left: list[_Line], right: list[_Line], prose: list[_Line], prose_tops: list[float]) -> bool:
    """Whether the lines `left` and the lines `right` beside them each head a column of prose of their own: within
    `_PROSE_COLUMN_REACH` line heights under them a line of `_PROSE_MIN_WORDS` words or more overlaps the left lines and
    ends before the right ones start, and another overlaps the right lines and starts after the left ones end. The
    headings of two columns do; labels and their values in a form do not (the prose under them, if any, runs under both,
    or under the values only)."""
    left_x0, left_x1 = min(line.x0 for line in left), max(line.x1 for line in left)
    right_x0, right_x1 = min(line.x0 for line in right), max(line.x1 for line in right)
    bottom = max(line.bottom for line in left + right)
    reach = bottom + _PROSE_COLUMN_REACH * max(line.height for line in left + right)
    under_left = under_right = False
    for line in prose[bisect_left(prose_tops, bottom):bisect_right(prose_tops, reach)]:
        under_left = under_left or (line.x0 < left_x1 and line.x1 > left_x0 and line.x1 <= right_x0)
        under_right = under_right or (line.x0 < right_x1 and line.x1 > right_x0 and line.x0 >= left_x1)
    return under_left and under_right


def _header_cells(lines: list[_Line], body_size: float) -> frozenset[int]:
    """ids of the heading-like lines (short, and bold or at least `_HEADING_SIZE_RATIO` times the body) that stand on one
    row (overlapping by half the lower height vertically, apart horizontally) with other heading-like lines and have rows
    of cells under them (`_cell_rows_under`): the header cells of a table the page did not find ('Item | Qty | Price',
    'Service Stage | Function | Explanation | Benefit'), not headings. Headings side by side with prose under them, or one
    line each (the panels of a slide: 'Plan', 'Build', 'Test', 'Ship', each over a line of text), and the headings of two
    columns of a page on one row stay headings, however many stand on the row.

    Deliberate: with the size rule alone, the 7pt bold header row of a table over a 5pt body came out as four headings, and
    the bold header of a table of two or three columns came out as a heading ('# Description'); counting four heading-like
    lines on a row instead dropped the four panel headings of a slide (Pinned by: test_pdf_headings.py::TestHeaderRows)."""
    if not body_size:
        return frozenset()

    def heading_like(line: _Line) -> bool:
        return (len(line.text) <= 100 and _has_letter(line.text)
                and (line.bold or line.size >= body_size * _HEADING_SIZE_RATIO))

    found: set[int] = set()
    rows = _rows(lines)
    for index, row in enumerate(rows):
        alike = [line for line in row if heading_like(line)]
        if len(alike) < 2:
            continue
        apart, end = [], -math.inf  # heading-like lines side by side, left to right, not overlapping each other
        for line in sorted(alike, key=lambda line: line.x0):
            if line.x0 >= end:
                apart.append(line)
                end = line.x1
        if len(apart) >= 2 and _cell_rows_under(apart, rows[index + 1:index + 1 + _HEADER_DATA_ROWS], heading_like):
            found.update(id(line) for line in alike)
    return frozenset(found)


def _cell_rows_under(header: list[_Line], below: list[list[_Line]], heading_like: Callable[[_Line], bool]) -> bool:
    """Whether the `_HEADER_DATA_ROWS` rows right under a row of heading-like lines (`header`, left to right) are rows of
    the cells of a table under them: each row follows the one above within twice its height, holds no heading-like line,
    has a line in two columns of the header or more (a column runs from a header line's left edge, less its height, to the
    next one's) and none left of the first, and has a line narrower than half the pitch of its column (a cell, where the
    lines of prose under side-by-side headings fill their column); and one column of the header or more holds a cell
    there: a line of fewer than `_PROSE_LINE_MIN_WORDS` words. A column whose every line under the header holds that many
    words or more is a column of prose, however short its lines ('Open Monday to Friday' / 'from nine to five and' under
    'Opening Hours'), and headings over columns of prose only are headings.

    Known accepted gap: a table with a single data row is not told from headings with one line under each (the panels of
    a slide), and its header cells are headings; so is the header of a table whose every cell holds three words or more
    (Pinned by: test_pdf_headings.py::TestHeaderRows)."""
    if len(below) < _HEADER_DATA_ROWS:
        return False
    lefts = [line.x0 - line.height for line in header]
    pitches = [after - left for left, after in pairwise(lefts)]
    pitches.append(pitches[-1])
    above = header
    cells = set()  # the columns with a line of fewer than `_PROSE_LINE_MIN_WORDS` words under the header
    for row in below:
        if min(line.top for line in row) - max(line.bottom for line in above) > 2 * max(line.height for line in above):
            return False
        columns = set()
        narrow = False
        for line in row:
            column = bisect_left(lefts, line.x0 + 1e-9) - 1
            if column < 0 or heading_like(line):
                return False
            columns.add(column)
            narrow = narrow or line.x1 - line.x0 < pitches[column] * 0.5
            if len(line.text.split()) < _PROSE_LINE_MIN_WORDS:
                cells.add(column)
        if len(columns) < 2 or not narrow:
            return False
        above = row
    return bool(cells)


def _bold_body(pages: list[_Page]) -> bool:
    """Whether the document sets its body in a bold face: at least `_BOLD_BODY_MAX_RATIO` of the characters of its lines are
    in bold lines. A bold line is then no sign of a heading."""
    total = bold = 0
    for page in pages:
        if page.simple:
            continue
        for line in page.lines:
            total += len(line.text)
            bold += len(line.text) if line.bold else 0
        total, bold = total + page.listed_chars[0], bold + page.listed_chars[1]
    return bool(total) and bold >= total * _BOLD_BODY_MAX_RATIO


# The number of a section in front of its title: a Roman numeral or a capital letter with '.' or ')', or Arabic numbers
# with a dot between or after them ('IV.', 'B)', '3.', '2.1', '1.2.3.'), then the title
_SECTION_TITLE = re.compile(r"^(?:[IVXLC]{1,6}[.)]|[A-Z][.)]|\d{1,2}(?:\.\d{1,2}){1,3}\.?|\d{1,2}[.)])\s+(?P<title>\S.*)$")
# The Roman numbers of the sections of a paper, so many of them at least, and how small a title in small capitals is measured
_ROMAN_SECTIONS = frozenset(f"{number}." for number in ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"))
_ROMAN_SECTIONS_MIN = 3
_SMALL_CAPITALS_RATIO = 0.75
_FIRST_OF_A_SECTION = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
# A title after a section number has this many words at most, and the text under it starts this many times its size
# below it at most
_SECTION_TITLE_WORDS = 12
_SECTION_TITLE_GAP = 2.0
# An initial before a name ('J. M. Salvany', 'M. Schmidt, W. Kessel'): a line of names, and its 'M.' no section number
_INITIALS = re.compile(r"(?:^|\s)[A-Z]\.\s+[A-Z]")


def _number_kind(text: str) -> tuple[str, int]:
    """The kind of a section number in front of a text, and how many numbers it has ('2.1' two): Arabic, a single letter
    ('B.', 'C.', 'I.': a list of letters reaches the Roman ones) or a Roman number of two letters or more ('II.')."""
    number = text.strip().split(maxsplit=1)[0].rstrip(".)")
    if number.replace(".", "").isdigit():
        return "arabic", number.count(".") + 1
    return ("letter" if len(number) == 1 else "roman"), 1


def _last_mark(paragraph: _Paragraph) -> str | None:
    """The first line of the last item of a paragraph, where it begins with a box or the mark of an item: its last line,
    or, where that line goes on from the one before, the nearest line above it with a mark (the Hangul document has a
    paragraph for each item, the page only lines). None for plain text."""
    for line in reversed(paragraph.lines):
        if starts_with_a_box(line.text) or _ITEM_OR_NOTE.match(line.text):
            return line.text
    return None


def _marked_headings(page: _Page, paragraphs: list[_Paragraph], body_size: float, cuts: dict[int, tuple[bool, bool]],
                     following: _Page | None = None) -> frozenset[int]:
    """The ids of the one-line paragraphs that are the head of a section by their mark (`_hangul.section_mark_title`:
    '□ 추진 배경', '부칙') and are not set smaller than the text: the readers of the Hangul formats write the same
    lines as headings, and the page shows nothing more of them than the document holds — the size of the text, often
    its weight. `cuts` says of a line tried on its own (`_paragraphs_with_heads`) whether it went on from the line above
    it and into the one under it.

    A head stands over something. By what stands under it: nothing at the end of the document heads
    nothing; over a line that begins with a box it is an item of a list or a choice of a form; a line that goes on
    into the next at the spacing of a paragraph is a head only over an item or a note ('○ …', '- …', '※ …') — over
    plain text the page does not say whether the text goes on from it. By what stands over it: right under a line like
    itself it is the next of them; right under another item that begins with a box, or going on from plain text (a
    choice under its question), it is a head only over an item of its own ('○ …', not a note) — the last short entry
    of a check list has a note, a date or a signature under it. A table or a picture that stands between two lines,
    over or under them and not beside, sets them apart ('□ 국가별' and '□ 품목별', each over its table). The last line
    of a page stands over the first of the next. A line with a few words to its left on its row is the value of a label (`_labels`).

    No size and no weight makes such a line a heading by another way (`_heading_shaped` refuses a line that begins with
    a bullet), so a bold row of choices is no row of titles, and it takes no rank among the heading sizes of the
    document: it is written at `_SECTION_MARK_LEVEL`, also set large, and in a document without any other heading.

    On the Korean documents judged twice (`docs/decisions/pdf.md`) the documents of the half the rule was found on rose
    from a mean F1 of 0.672 to 0.740 and none fell; on the other half, run and not read, from 0.629 to 0.668
    (Pinned by: test_pdf_section_marks.py)."""
    if not body_size:
        return frozenset()
    texts = [" ".join(paragraph.lines[0].text.split()) if len(paragraph.lines) == 1 else "" for paragraph in paragraphs]
    marked = [bool(text) and paragraph.lines[0].size >= body_size * _SECTION_MARK_SIZE and section_mark_title(text)
              for text, paragraph in zip(texts, paragraphs, strict=True)]
    if not any(marked):
        return frozenset()
    apart = _set_apart(page)
    found = set()
    for index, paragraph in enumerate(paragraphs):
        if not marked[index]:
            continue
        line = paragraph.lines[0]
        before = paragraphs[index - 1] if index else None
        after = paragraphs[index + 1] if index + 1 < len(paragraphs) else None
        over_an_object = apart(paragraph, after)
        under = after.lines[0].text if after is not None else None
        if after is None and not over_an_object:
            under, over_an_object = _top_of_the_page(following)
        if not over_an_object and (under is None or starts_with_a_box(under)):
            continue
        strict = over_an_object or (under is not None and heads_its_items(under))
        above, below = cuts.get(id(paragraph), (False, False))
        mark = _last_mark(before) if before is not None and not apart(before, paragraph) else None
        if mark is not None and starts_with_a_box(mark) and (section_mark_title(mark) or not strict):
            continue
        if above and mark is None and not strict:
            continue
        if below and not over_an_object and not _ITEM_OR_NOTE.match(under or ""):
            continue
        if any(_labels(other, line) for other in page.lines):
            continue
        found.add(id(paragraph))
    return frozenset(found)


# How long the label of a field of a form is at most, in characters ('신청 구분', '성명')
_FIELD_LABEL_MAX_CHARS = 12


def _set_apart(page: _Page) -> Callable[[_Paragraph, _Paragraph | None], bool]:
    """A function that tells whether a table or a picture of the page begins between two paragraphs (under the first,
    without a second) and stands over or under their lines, not beside them."""
    objects = sorted([(table.top, table.x0, table.x1) for table in page.tables]
                     + [(figure[1], figure[0], figure[2]) for figure in page.figures])
    tops = [top for top, _, _ in objects]

    def apart(first: _Paragraph, second: _Paragraph | None) -> bool:
        lines = (*first.lines, *(second.lines if second is not None else ()))
        left, right = min(line.x0 for line in lines), max(line.x1 for line in lines)
        for place in range(bisect_right(tops, first.top), len(objects)):
            top, x0, x1 = objects[place]
            if second is not None and top >= second.top:
                return False
            if x0 < right and x1 > left:
                return True
        return False

    return apart


def _labels(other: _Line, line: _Line) -> bool:
    """Whether `other` is the label of the field `line` is the value of: a few words on the same row, to its left
    ('신청 구분' and '□ 신규 신청'). A line of the column beside it stands a little higher or lower, or is a line of
    text: on a page set in two columns the heads of the right one were lost when any line beside counted."""
    return (other is not line and other.x1 <= line.x0 and abs(other.top - line.top) <= 2 and abs(other.bottom - line.bottom) <= 2
            and len(other.text.strip()) <= _FIELD_LABEL_MAX_CHARS)


def _top_of_the_page(page: _Page | None) -> tuple[str | None, bool]:
    """The first line of text of a page, and whether a table or a picture stands over it: what the last line of the
    page before stands over. (None, False) without a page that has its lines."""
    if page is None or page.simple or not page.lines:
        return None, False
    first = min(page.lines, key=lambda line: line.top)
    return first.text, any(top < first.top for top in (*(table.top for table in page.tables), *(figure[1] for figure in page.figures)))


def _raised_heads(paragraphs: list[_Paragraph], body_size: float, last_page: bool = False) -> frozenset[int]:
    """The ids of the one-line paragraphs that are Korean section titles by their mark and set a little larger than the
    text, though not at a heading size of their own (`_hangul.raised_mark_kind`). Like a head by its square they are
    written at `_SECTION_MARK_LEVEL` and take no rank among the heading sizes, so the readers of the Hangul formats and
    this one write the same document alike (`SizeHeadings._raised`). None of a run of them is one (`raised_alone`: the
    items of a list, the cells of a row), nor the last line of the document, which heads nothing
    (Pinned by: test_pdf_section_marks.py::TestRaisedMarks)."""
    if not body_size:
        return frozenset()
    raised = [raised_mark_kind(paragraph.lines[0].text) if len(paragraph.lines) == 1
              and body_size * _RAISED_SIZE_RATIO <= paragraph.lines[0].size < body_size * _HEADING_SIZE_RATIO
              and _heading_shaped(paragraph, body_size) and not _is_numbered_caption(paragraph) else None
              for paragraph in paragraphs]
    return frozenset(id(paragraphs[index]) for index in raised_alone(raised)
                     if not (last_page and index + 1 == len(paragraphs)))


def _letters_under_roman_numbers(pages: list[_Page], body_size: float) -> frozenset[str]:
    """The letters that number slanted lines of a document whose sections have Roman numbers and titles in capitals: 'I.
    INTRODUCTION' and 'II.' and one more at least. Nothing in any other document.

    An IEEE paper sets 'A. System Model' in the size and weight of its text, and the letter before or after it is often on
    another page (Pinned by: test_pdf_headings.py::TestTitlesUnderRomanNumbers)."""
    romans: set[str] = set()
    letters: set[str] = set()
    for page in pages:
        for line in page.lines:
            match = _SECTION_TITLE.match(line.text.strip()) if line.text.lstrip()[:1] in _FIRST_OF_A_SECTION else None
            if not match or not body_size * _SMALL_CAPITALS_RATIO <= line.size <= body_size * _HEADING_SIZE_RATIO:
                continue
            mark, title = line.text.split(maxsplit=1)[0], match["title"]
            if mark in _ROMAN_SECTIONS and title.isupper():
                romans.add(mark)
            elif line.italic and mark[1:] == "." and len(title.split()) <= _SECTION_TITLE_WORDS:
                letters.add(mark[0])
    return frozenset(letters) if len(romans) >= _ROMAN_SECTIONS_MIN and "I." in romans and "II." in romans else frozenset()


def _levels_under_roman_numbers(headings: list[tuple[_Page, _Paragraph, _HeadingKey | None]], levels: dict[_HeadingKey, int],
                                shift: int) -> None:
    """In a document of `_letters_under_roman_numbers`, a slanted 'A.' stands one level under 'II.', and a slanted '1)' one
    under 'A.', or under 'II.' where no letter stands between (kept on the page, `_Page.numbered_levels`). The sections
    stand where the outline has them, or where their style does; a heading the outline names keeps its level."""
    tops = Counter((outlined + shift) if (outlined := _outline_level(paragraph)) else levels[key]
                   for _, paragraph, key in headings if _roman_section(paragraph.lines[0]) and (_outline_level(paragraph) or key in levels))
    if not tops:
        return
    top = tops.most_common(1)[0][0]
    above = top
    for page, paragraph, _ in headings:
        line = paragraph.lines[0]
        mark = line.text.strip().partition(" ")[0]
        level = 0
        if _roman_section(line):
            level = above = top
        elif line.italic and len(mark) == 2 and mark[1] == "." and mark[0] in page.section_letters:
            level = above = top + 1
        elif line.italic and mark[-1:] == ")" and mark[:-1].isdecimal():
            level = above + 1
        if level and not _outline_level(paragraph):
            page.numbered_levels[id(line)] = min(level, _DEEPEST_LEVEL)


def _roman_section(line: _Line) -> bool:
    mark, _, title = line.text.strip().partition(" ")
    return mark in _ROMAN_SECTIONS and title.isupper()


def _numbered_headings(paragraphs: list[_Paragraph], body_size: float, section_letters: frozenset[str] = frozenset()) -> frozenset[int]:
    """The ids of the one-line paragraphs at about the body size that are numbered section titles: a section number and a
    short title with a capital first, no sentence, no value and no initial before a name, over a body paragraph that is not
    the next item of the same kind of number and does not go on in small letters; the title stands at the body's left edge
    or centred over it, and is set apart from it by capitals, a slanted or bold face or its place in the middle.

    The section titles of papers and reports are often at the size and weight of the body ('I. INTRODUCTION' centred,
    'A. Citizens Sourcing and Reporting' slanted): a paper had none of its 19 tagged headings (Pinned by:
    test_pdf_headings.py::TestNumberedTitlesAtTheBodySize)."""
    if not body_size:
        return frozenset()
    found = set()
    ieee = bool(section_letters)
    letters_found: list[tuple[int, str, str]] = []
    for index, paragraph in enumerate(paragraphs):
        if len(paragraph.lines) != 1 or index + 1 >= len(paragraphs):
            continue
        line = paragraph.lines[0]
        match = _SECTION_TITLE.match(line.text.strip())
        roman = ieee and _roman_section(line)
        if not match or not body_size * (_SMALL_CAPITALS_RATIO if roman else 0.9) <= line.size <= body_size * _HEADING_SIZE_RATIO:
            continue
        title = match.group("title").strip()
        words = title.split()
        if (len(words) > _SECTION_TITLE_WORDS or not title[0].isupper() or title[-1] in ".,;:" or not _has_letter(title)
                or _is_value_text(title) or _CAPTION_LABEL.match(line.text.lstrip()) or _INITIALS.search(title)):
            continue
        following = paragraphs[index + 1]
        first = following.lines[0]
        if first.top - line.bottom > line.size * _SECTION_TITLE_GAP:
            continue  # far over the text: a running head
        if _goes_on_small(first.text):
            continue  # the sentence goes on in the next line: an item of a list, wrapped
        # the next item of a numbered list: a number of the same kind right under it
        after = _SECTION_TITLE.match(first.text.strip())
        if after and _number_kind(line.text) == _number_kind(first.text):
            continue
        if roman and after and first.italic and first.text.strip()[0] in section_letters and first.top >= line.bottom - 1:
            found.add(id(paragraph))  # 'II. MODEL' with 'A. Notation' right under it
            continue
        if line.italic and abs(line.x0 - first.x0) <= line.size * 0.5 and first.top >= line.bottom - 1:
            under = [other.text.strip() for near in paragraphs[index + 1:index + 1 + _STACKED_TITLE_LINES] for other in near.lines[:2]]
            if _numbered_over_its_first(line.text.strip(), line.text, under):
                found.add(id(paragraph))  # '2.2. Modeling' slanted, with '2.2.1. Analysis' right under it
                continue
        if len(following.lines) < 2 and first.x1 - first.x0 < (line.x1 - line.x0) * 1.5:
            continue
        # the body is under the title, which stands at its left edge or at its middle: a numbered line set in from the
        # body is an item of a list, and one beside the next text a cell of a table
        left, right = min(body.x0 for body in following.lines), max(body.x1 for body in following.lines)
        if first.top < line.bottom - 1 or line.x1 <= left or line.x0 >= right:
            continue
        centred = abs((line.x0 + line.x1) - (left + right)) / 2 <= line.size
        # a paragraph of one line, or one that ends at the foot of the column, begins with its indent
        indented = ieee and line.italic and 0 < left - line.x0 <= line.size * 1.5
        if abs(line.x0 - left) > line.size * 0.5 and not centred and not indented:
            continue
        # and is set apart from the body by its letters: in capitals, slanted or centred over it. A numbered line in the
        # body's own letters at its left edge is an item of the text (`test_pdf_headings.py::TestBoldHeadings`)
        letters = [char for char in title if char.isalpha()]
        # a slanted line over slanted text (the statement of a theorem) is not set apart by its slant
        slanted = line.italic and not all(body.italic for body in following.lines)
        if not (line.bold or slanted or (centred and abs(line.x0 - left) > line.size * 0.5)
                or (len(letters) >= 4 and all(char.isupper() for char in letters))):
            continue
        found.add(id(paragraph))
        if _number_kind(line.text)[0] == "letter":
            letters_found.append((id(paragraph), line.text.strip()[0], title))
    # A letter is a section number only beside the next or the one before it on the page ('A.' and 'B.'): alone, it is the
    # initial of a name ('A. Johnson' under a title). 'I.' in capitals over a section is the first Roman number.
    marks = {letter for _, letter, _ in letters_found}
    # In a paper with Roman numbers they stand anywhere in it, but for a name over the first section
    opening = next((index for index, paragraph in enumerate(paragraphs) if ieee and paragraph.lines[0].text.startswith("I. ")
                    and _roman_section(paragraph.lines[0])), -1)
    before = {id(paragraph) for paragraph in paragraphs[:max(opening, 0)]}
    for key, letter, title in letters_found:
        if key not in before and {chr(ord(letter) - 1), chr(ord(letter) + 1)} & section_letters:
            continue
        if (chr(ord(letter) - 1) not in marks and chr(ord(letter) + 1) not in marks
                and not (letter in "IVXLC" and title.isupper())):
            found.discard(key)
    return frozenset(found)


# How many headings of one size and weight in a row are the labels of a chart, the items of a list or the cells of a
# table that was not found (`_label_runs`)
_LABEL_RUN_MIN = 4
# How far under a heading, in its sizes, what it stands over begins at most
_HEADED_TEXT_GAP = 3.0
# How many lines a paragraph beside a heading has at least to be the text the heading stands before: one line beside a
# label is the value of a field of a form
_HEADED_TEXT_BESIDE_LINES = 2
# How far from the top of a heading, in its sizes, the paragraph beside it begins at most
_HEADED_TEXT_LEVEL = 0.6
# How many paragraphs about a heading are looked at before it is taken to stand over one of them: a page with more in
# so little room is not walked for each of its headings
_HEADED_TEXT_WALK = 100
# How far the middles of the lines of a title set in several lines lie apart at most, in their sizes (and in points)
_TITLE_AXIS_SLACK = 0.15
_TITLE_AXIS_SLACK_POINTS = 2.0


def _label_runs(page: _Page, paragraphs: list[_Paragraph], keys: list[_HeadingKey | None]) -> frozenset[int]:
    """The indexes of the paragraphs that would be headings (`keys`, one for each paragraph, None for body text) and stand
    in a row with the same key and nothing between them (no paragraph of the text, no heading of another size, no table
    and no picture), `_LABEL_RUN_MIN` or more of them with nothing of their own. A heading stands over something; a row
    of them over nothing is the labels of a chart ('Q1', 'Q2', 'Q3', 'Q4'), the names on a diagram or an organisation
    chart, the fields of a form, the entries of a contents list, the items of a list set large or the cells of a table
    the page did not find. A title of the author's own (`_Line.outline_level`) is never one of them, and a paragraph
    none of whose lines is written (`_Line.gone`) is not there.

    Deliberate, each a case where the row is left as it was:

    - One of the row with something of its own (`_heads_something`) is a heading as before, and so is the whole row
      when fewer than `_LABEL_RUN_MIN` of it are left: the last label of a form's head ('Subject', 'Grade', 'Time',
      'Purpose') heads the text, and the heads of three columns are read one after the other before the columns under
      them.
    - A row whose lines all stand about one axis with different widths (`_one_axis`) is a title set in several lines on
      a cover ('CITY OF', 'ADVISORY BODIES', 'HANDBOOK'), far enough apart to be paragraphs of their own: labels stand
      where their marks are, not about the middle of each other.

    The row is found once for the document, by `_heading_levels`, which keeps it on the page (`_Page.labels`) for
    `_render_page`: found again there, among the keys that are left once a size has lost its level, the rows of labels of
    two sizes under each other would be the text of each other.

    Known and left: 'between' is by the tops, so a table at the head of the next column is not seen between a heading at
    the foot of one column and the headings under the table, and a picture beside a column of labels (a chart beside
    its legend) cuts the column in two, which leaves pieces of fewer than four as the headings they were; the keys are
    those `_heading_levels` finds, so a line a little larger than the text that is written as a heading only because
    its size is a heading's elsewhere (`_heading_key`) is text here, never one of a row; a title of several lines set
    flush to one side is a
    row of labels like any other; and so are four headings under each other at the foot of a page whose text begins on
    the next one (a part, its title, a section and its first clause). Counting the last of a page as standing over
    something, or one about the middle of the page as a title, gave back ten labels for each heading it kept on the
    same PDFs.

    On 611 PDFs whose authors tagged their headings, the lines written as headings that stood four or more in a row were
    tagged as headings 7 times in 100 (of the lines standing alone, 51 in 100), the rows about one axis 27 times in 100;
    three in a row are a chapter's number, its title and its first section, and stay
    (Pinned by: test_pdf_headings.py::TestRowsOfLabels)."""
    # An 'else' among the labels of a flow chart is no heading by its words (`_heading_shaped`) and does not cut their row
    live = [index for index, paragraph in enumerate(paragraphs) if not all(line.gone for line in paragraph.lines)
            and not _KEYWORD_OF_AN_ALGORITHM.fullmatch(" ".join(line.text for line in paragraph.lines).strip())]
    blocks = sorted([(table.top, table.x0, table.x1) for table in page.tables]
                    + [(figure[1], figure[0], figure[2]) for figure in page.figures])
    block_tops = [block[0] for block in blocks]
    about: _About | None = None
    found: set[int] = set()
    start = 0
    while start < len(live):
        key = keys[live[start]]
        end = start + 1
        if key is not None and not all(line.outline_level for line in paragraphs[live[start]].lines):
            while (end < len(live) and keys[live[end]] == key
                   and not all(line.outline_level for line in paragraphs[live[end]].lines)
                   and bisect_right(block_tops, paragraphs[live[end]].top) <= bisect_right(block_tops, paragraphs[live[end - 1]].top)):
                end += 1
            members = live[start:end]
            if len(members) >= _LABEL_RUN_MIN and not _one_axis([paragraphs[index] for index in members]):
                if about is None:  # by their tops: a page of labels alone is searched, not walked
                    texts = sorted((paragraphs[index].top, *_extent(paragraphs[index]), len(paragraphs[index].lines))
                                   for index in live if keys[index] is None)
                    heads = sorted((paragraphs[index].top, *_extent(paragraphs[index]), index) for index in live if keys[index])
                    about = (texts, heads, blocks, {})
                bare = [index for index in members if not _heads_something(index, paragraphs, keys, about)]
                if len(bare) >= _LABEL_RUN_MIN:
                    found.update(bare)
        start = end
    return frozenset(found)


def _labels_in_drawings(page: _Page, paragraphs: list[_Paragraph]) -> frozenset[int]:
    """The paragraphs that stand in the cells of a chart or a diagram that was found as a table (`_Page.drawings`): its labels,
    whatever size they are set in, are no headings (Pinned by: test_pdf_drawings.py::TestLabels)."""
    if not page.drawings and not page.named_figures:
        return frozenset()
    cells = _BoxIndex([*page.drawings, *page.named_figures])
    return frozenset(index for index, paragraph in enumerate(paragraphs) if _stand_in(cells, paragraph.lines))


# What stands on a page about its headings, each list by the tops: the paragraphs of the text (top, left, right, lines),
# the would-be headings (top, left, right, index) and the tables and pictures (top, left, right); and what `_stands_over`
# has answered for a paragraph (by its index), so that a heading asked about by each of its neighbours is looked at once
_About = tuple[list[tuple[float, float, float, int]], list[tuple[float, float, float, int]], list[tuple[float, float, float]],
               dict[int, bool]]


def _extent(paragraph: _Paragraph) -> tuple[float, float]:
    return min(line.x0 for line in paragraph.lines), max(line.x1 for line in paragraph.lines)


def _one_axis(paragraphs: list[_Paragraph]) -> bool:
    """Whether the paragraphs are centred on one axis: their middles within `_TITLE_AXIS_SLACK` of their size (and
    `_TITLE_AXIS_SLACK_POINTS` at least) of each other, while their left edges are not in one line (paragraphs of one
    width in a column have one middle as well)."""
    extents = [_extent(paragraph) for paragraph in paragraphs]
    size = max(line.size for paragraph in paragraphs for line in paragraph.lines)
    middles = [(x0 + x1) / 2 for x0, x1 in extents]
    lefts = [x0 for x0, _ in extents]
    return (max(middles) - min(middles) <= max(_TITLE_AXIS_SLACK_POINTS, size * _TITLE_AXIS_SLACK)
            and max(lefts) - min(lefts) > size)


def _heads_something(index: int, paragraphs: list[_Paragraph], keys: list[_HeadingKey | None], about: _About) -> bool:
    """Whether the would-be heading stands over or before something of its own:

    - a paragraph of the text, a table or a picture beginning under it (`_stands_over`);
    - a paragraph of the text beside it, level with its first line (within `_HEADED_TEXT_LEVEL` of its sizes) and of
      `_HEADED_TEXT_BESIDE_LINES` lines or more: a page set with its headings in the margin, each before its text;
    - a heading of another key (another size, or the same size and another weight) beside it that stands over something
      itself: the name of a section in the margin and the first line of its entry in bold ('Education' beside
      'Research assistant')."""
    texts, heads, _, _ = about
    heading = paragraphs[index]
    if _stands_over(index, paragraphs, about):
        return True
    x0, x1 = _extent(heading)
    reach = max(line.size for line in heading.lines) * _HEADED_TEXT_LEVEL
    first = bisect_left(texts, (heading.top - reach,))
    for place in range(first, len(texts)):
        top, left, right, lines = texts[place]
        if top > heading.top + reach:
            break
        if place - first >= _HEADED_TEXT_WALK:
            return True
        if lines >= _HEADED_TEXT_BESIDE_LINES and (left >= x1 - 1 or right <= x0 + 1):
            return True
    first = bisect_left(heads, (heading.top - reach,))
    for place in range(first, len(heads)):
        top, left, right, other = heads[place]
        if top > heading.top + reach:
            break
        if place - first >= _HEADED_TEXT_WALK:
            return True
        if keys[other] != keys[index] and (left >= x1 - 1 or right <= x0 + 1) and _stands_over(other, paragraphs, about):
            return True
    return False


def _stands_over(index: int, paragraphs: list[_Paragraph], about: _About) -> bool:
    """Whether a paragraph of the text, a table or a picture begins under the would-be heading: within `_HEADED_TEXT_GAP`
    of its sizes below its last line, under its width, and before the next would-be heading under it. What stands under
    the last of a column of labels is the last one's: counted for each label within reach, a column set close kept its
    last two as headings, and a row of five all of them, where the same labels set wider apart were labels."""
    texts, heads, blocks, answered = about
    if index not in answered:
        answered[index] = _begins_under(paragraphs[index], texts, heads, blocks)
    return answered[index]


def _begins_under(heading: _Paragraph, texts: list[tuple[float, float, float, int]], heads: list[tuple[float, float, float, int]],
                  blocks: list[tuple[float, float, float]]) -> bool:
    bottom = heading.lines[-1].bottom
    x0, x1 = _extent(heading)
    reach = bottom + max(line.size for line in heading.lines) * _HEADED_TEXT_GAP
    first = bisect_left(heads, (bottom - 1,))
    for place in range(first, len(heads)):
        top, left, right = heads[place][:3]
        if top > reach:
            break
        if place - first >= _HEADED_TEXT_WALK:
            return True
        if left < x1 and right > x0 and top > heading.top:  # the next one under it: what follows is that one's
            reach = top
            break
    for under in (texts, blocks):
        first = bisect_left(under, (bottom - 1,))
        for place in range(first, len(under)):
            top, left, right = under[place][:3]
            if top > reach:
                break
            if place - first >= _HEADED_TEXT_WALK or (left < x1 and right > x0):
                return True
    return False


def _heading_key(paragraph: _Paragraph, heading_levels: dict[_HeadingKey, int], body_size: float,
                 side_by_side: frozenset[int] = frozenset(), previous: _Paragraph | None = None,
                 numbered: frozenset[int] = frozenset()) -> _HeadingKey | None:
    """The level key of a paragraph that is a heading: its size when that is a heading size of the document, otherwise
    (size, True) when the document has bold headings at about the body size and the paragraph is one. None for body text."""
    if not _heading_shaped(paragraph, body_size) or any(id(line) in side_by_side for line in paragraph.lines) or _is_numbered_caption(paragraph):
        return None
    if _ends_with_an_east_asian_stop(paragraph):
        return None
    size = _heading_size(paragraph)
    if (size, False) in heading_levels:
        return None if _slightly_larger_text(paragraph, body_size) or _address_set_large(paragraph) else (size, False)
    if (size, True) in heading_levels and (_is_bold_heading(paragraph, body_size, side_by_side, previous) or id(paragraph) in numbered):
        return (size, True)
    return None


def _mark_the_title(paragraphs: list[_Paragraph], body_size: float, cited: frozenset[str] = frozenset()) -> _Paragraph | None:
    """Mark the title of a paper among the paragraphs of a page (`_pdf_paper_title._title_of_the_paper`) where it is
    longer than a heading may be (`_heading_shaped` refuses it): `_Line.title` on each of its lines, by which
    `_heading_shaped` forgives its length and `_slightly_larger_text` takes it for no sentence. The paragraph that
    was marked, None where none was.

    Deliberate: a title that is a heading by its shape is not marked, and stays what it was in everything. Marked, a
    bold title of 62 characters at 1.15 times the text was a heading by its size where it had been one by its weight,
    at the same level, and its size became a heading size of the document: eight labels of a drawing set at that size
    in half points (11.28 pt beside its 11.52) were headings, '## Co' and '## 1373 K' (Pinned by:
    test_pdf_paper_title.py::TestTheTitleOfAPaper::test_a_title_that_is_a_heading_by_its_shape_is_left_as_it_was)."""
    title = _title_of_the_paper(paragraphs, body_size, cited)
    if title is None or _heading_shaped(title, body_size):
        return None
    for line in title.lines:
        line.title = True
    return title


def _heading_levels(pages: list[_Page], body_size: float, line_gap: _LineGap) -> dict[_HeadingKey, int]:
    """Heading key (`_heading_key`) → level. The heading sizes in the document are mapped, largest first, to #, ## and ###
    (### from the fourth size onward); at the same size a bold heading at about the body size comes after a larger one, so
    those come last. In a book without an outline the sizes of its cover take none of these levels (`_levels_in_a_book`).
    Decimal section numbers, where the document has them, say more (`_levels_by_section_numbers`).

    Deliberate: the long title of a paper (`_mark_the_title`) on a page after the first headings of the document takes
    no part in this. Its size is the first level where no other heading has it, and the level of the others where
    one has (the papers of a volume, some with a short title). Ranked with them it stood alone on the first level and
    every other heading one deeper: the title in English on the last page of a paper in Greek, over its abstract, put
    the eleven sections before it under nothing. The title on the first page with headings is ranked as any other
    heading, and the sections stand under it (Pinned by: test_pdf_paper_title.py::TestATitleAfterTheFirstHeadings)."""
    bold_allowed = not _bold_body(pages)
    keys: set[_HeadingKey] = set()
    numbered_titles: list[_NumberedTitle] = []
    numbered_lines: list[_NumberedLine] = []
    styles: list[_Style] = []
    late: set[_HeadingKey] = set()
    unranked: set[_HeadingKey] = set()
    slanted: list[tuple[_Page, _Paragraph]] = []
    lettered: list[tuple[_Page, _Paragraph, _HeadingKey | None]] = []
    ordered: list[tuple[_Page, _Paragraph, _HeadingKey | None]] = []  # the headings, in order
    counted: list[tuple[_Page, _Paragraph, _HeadingKey | None, bool]] = []  # the headings, and the paragraphs that begin with a number
    named: list[_Named] = []
    over_the_break = False
    letters = _letters_under_roman_numbers(pages, body_size)
    # from the page of the first section on: a slanted 'A. Johnson' on the cover is the author
    first = next((number for number, page in enumerate(pages) if letters and any(
        line.text.startswith("I. ") and _roman_section(line) for line in page.lines)), 0)
    for page in pages[first:]:
        page.section_letters = letters
    for number, page in enumerate(pages):
        if page.simple:
            over_the_break = False
            continue
        # the paragraphs as they are written (`_render_page`): a head by its mark is one of its own, and text to the titles
        paragraphs, _, _ = _paragraphs_with_heads(page, line_gap, body_size, pages[number + 1] if number + 1 < len(pages) else None)
        title = _mark_the_title(paragraphs, body_size, page.journals)
        side_by_side = _side_by_side_lines(page.lines, paragraphs, body_size)
        previous = None
        # a document that sets its body in bold has no headings at the body size: a numbered one would open them to every bold line
        numbered = _numbered_headings(paragraphs, body_size, page.section_letters) if bold_allowed else frozenset()
        found: list[_HeadingKey | None] = []
        for paragraph in paragraphs:
            if _is_heading(paragraph, body_size, side_by_side):
                found.append((_heading_size(paragraph), False))
            elif (bold_allowed and _is_bold_heading(paragraph, body_size, side_by_side, previous)) or (
                    id(paragraph) in numbered and _heading_shaped(paragraph, body_size) and not _is_numbered_caption(paragraph)
                    and not any(id(line) in side_by_side for line in paragraph.lines)):
                found.append((_heading_size(paragraph), True))
            else:
                found.append(None)
            previous = paragraph
        labels = (_label_runs(page, paragraphs, found) | _labels_in_drawings(page, paragraphs) | _bylines(paragraphs, found)
                  | _names_of_the_journal(paragraphs, body_size, page.journals)
                  | {index for index, paragraph in enumerate(paragraphs) if paragraph.lines[0].after_a_sign})
        page.labels = frozenset(id(line) for index in labels for line in paragraphs[index].lines)
        page.section_heads = {}
        page.whole_titles = set()
        page.small_names = set()
        numbered_lines += _numbered_lines(page, paragraphs, body_size, over_the_break,
                                          frozenset(index for index, key in enumerate(found) if key is None and index not in labels))
        over_the_break = _number_at_the_foot(page, paragraphs)
        # an address set large is no heading (`_address_set_large`): a size only addresses are set in is no heading size
        # of the document, and a numbered one is no numbered title. Nor is a sentence of Japanese or Chinese
        headings = [(index, key) for index, key in enumerate(found) if key and index not in labels
                    and (key[1] or not _address_set_large(paragraphs[index])) and not _ends_with_an_east_asian_stop(paragraphs[index])]
        if title is not None and styles:
            late.update(key for index, key in headings if paragraphs[index] is title)
            headings = [(index, key) for index, key in headings if paragraphs[index] is not title]
        # a title told by its style alone has the level of its style, not of its size (`_levels_of_titles_by_style`): ranked,
        # its size put the headings smaller than it a level down
        styled = {index for index, _ in headings if paragraphs[index].lines[0].title_run and not _section_number(paragraphs[index].lines[0].text)}
        keys.update(key for index, key in headings if index not in styled)
        unranked.update(key for index, key in headings if index in styled)
        kept = dict(headings)
        # with the titles only the outline makes headings, which have no key
        titled = [(paragraph, kept.get(index)) for index, paragraph in enumerate(paragraphs) if index in kept or _outline_level(paragraph)]
        slanted += [(page, paragraph) for paragraph, key in titled
                    if (key[1] if key else _heading_size(paragraph) <= body_size * _HEADING_SIZE_RATIO) and _slanted(paragraph)]
        ordered += [(page, paragraph, key) for paragraph, key in titled]
        lettered += [(page, paragraph, key) for paragraph, key in titled if letters]
        counted += [(page, paragraph, kept.get(index), index in labels) for index, paragraph in enumerate(paragraphs)
                    if index in kept or _outline_level(paragraph)
                    or any(line.text[:1].isdigit() and _section_number(line.text) for line in paragraph.lines)]
        if bold_allowed:
            plain = frozenset(index for index, paragraph in enumerate(paragraphs)
                              if found[index] is None and index not in labels and not _outline_level(paragraph))
            named += _named_sections(page, paragraphs, plain, body_size)
        styles += [_style(None if index in styled else kept.get(index), paragraph, number) for index, paragraph in enumerate(paragraphs)
                   if index in kept and index not in styled or _outline_level(paragraph)]
        numbered_titles += [(page, paragraphs[index].lines[0], key, number, _outline_level(paragraphs[index]))
                            for index, key in headings if (number := _section_number(paragraphs[index].lines[0].text))]
    texts = [" ".join(entry.line.text.split()) for entry in numbered_lines]
    # A line inside a paragraph whose words stand on another numbered line too is an entry of a list of contents
    # without page numbers, not the title: it is no title, and does not make the title it names one met twice
    seen = Counter(text for text, entry in zip(texts, numbered_lines, strict=True) if entry.number is not None)
    numbers = [None if entry.inside and seen[text] > 1 else entry.number for text, entry in zip(texts, numbered_lines, strict=True)]
    for place in titles_among(numbers, [entry.typed for entry in numbered_lines], texts,
                              [entry.joined for entry in numbered_lines]):
        entry = numbered_lines[place]
        if entry.heads:
            entry.page.section_heads[id(entry.line)] = numbered_title_level(entry.number)
    ranked = sorted(keys, key=lambda key: (-key[0], key[1]))
    levels = {key: min(rank, _SIZE_LEVELS_MAX) for rank, key in enumerate(ranked, start=1)}
    marks = _levels_beside_the_outline(styles, ranked, levels)
    if not marks:
        levels.update(_levels_in_a_book(pages, [(page, key) for page, _, key in ordered], ranked, body_size))
    shift = min(marks, default=1) - 1
    for page in pages:
        page.outline_shift = shift
    # the title of the document, on the first level over the outline, is no section by a number it begins with
    # ('3 Online-Tools' over the outline of a chapter printed alone)
    numbered = [(*title[:4], title[4] and title[4] + shift) for title in numbered_titles if not shift or levels[title[2]] > 1]
    _levels_by_section_numbers(numbered, ranked, levels, marks)
    if marks:
        _levels_of_slanted_titles(slanted, shift)
    if letters:
        _levels_under_roman_numbers(lettered, levels, shift)
    for key in late:
        levels.setdefault(key, 1)
    for key in unranked:
        levels.setdefault(key, _SIZE_LEVELS_MAX)
    _levels_of_titles_by_style(pages, ordered, levels)
    _mark_skipped_sections(counted, levels, body_size)
    _mark_named_sections(pages, named, counted, levels)
    return levels


def _level_on_its_page(page: _Page, paragraph: _Paragraph, key: _HeadingKey | None, levels: dict[_HeadingKey, int]) -> int:
    """The level a heading is written on: that of the outline, of its number or of its key."""
    outlined = _outline_level(paragraph)
    if outlined:
        return outlined + page.outline_shift
    return page.numbered_levels.get(id(paragraph.lines[0]), levels.get(key, 0) if key else 0)


def _mark_named_sections(pages: list[_Page], named: list[_Named], counted: list[tuple[_Page, _Paragraph, _HeadingKey | None, bool]],
                         levels: dict[_HeadingKey, int]) -> None:
    """Keep the names of sections set smaller than the body (`_pdf_section_names._named_sections`) on their pages as
    headings (`_Page.section_heads`), where the other headings say so and on the level they say (`_level_of_names`)."""
    titles = [_Titled(page, paragraph, len(_section_number(paragraph.lines[0].text)), level) for page, paragraph, key, _ in counted
              if (level := _level_on_its_page(page, paragraph, key, levels))]
    for name, level in _level_of_names(named, titles, min(len(set(levels.values())) + 1, _SIZE_LEVELS_MAX), pages):
        name.page.small_names.add(id(name.paragraph.lines[0]))
        name.page.section_heads.setdefault(id(name.paragraph.lines[0]), min(level, _DEEPEST_LEVEL))


def _levels_of_titles_by_style(pages: list[_Page], titles: list[tuple[_Page, _Paragraph, _HeadingKey | None]],
                               levels: dict[_HeadingKey, int]) -> None:
    """Keep on their pages (`_Page.numbered_levels`) the levels of the titles told by their style (`_pdf_title_styles`)."""
    if not any(paragraph.lines[0].title_run for _, paragraph, _ in titles):
        return
    known = {id(paragraph.lines[0]): (page, paragraph, key) for page, paragraph, key in titles}
    headings = []
    for page in pages:
        for line in page.lines:
            if id(line) in known:
                if id(line) in page.section_heads:
                    page.numbered_levels.setdefault(id(line), page.section_heads[id(line)])
                level = _level_on_its_page(*known[id(line)], levels)
                headings.append(_Heading(line, level, own=(
                    line.title_run > 0 and not _outline_level(known[id(line)][1]) and id(line) not in page.numbered_levels
                    and len(_section_number(line.text)) < 2)))
            elif id(line) in page.section_heads:
                headings.append(_Heading(line, page.section_heads[id(line)], own=False))
    for line, level in _levels_under_the_others(headings).items():
        known[line][0].numbered_levels[line] = min(level, _DEEPEST_LEVEL)


def _mark_skipped_sections(counted: list[tuple[_Page, _Paragraph, _HeadingKey | None, bool]], levels: dict[_HeadingKey, int],
                           body_size: float) -> None:
    """Keep on their pages, as the numbered titles of a Korean document are kept (`_Page.section_heads`), the titles of
    the sections the numbered headings of the document skip (`_pdf_skipped_sections._skipped_sections`). `counted`: the
    paragraphs that begin with a decimal number, in order, each with its key as a heading and whether it is a label.

    Deliberate: a journal sets the titles of its sections in the size of the text, and what tells them from it fails for
    one of them: the next title stands right under it, the text goes on in the same line gap, a formula in the title.
    Of 1,534 papers 44 had a title as text whose number the headings skip ('2.3. Devices' between '2.2.' and '2.4.'),
    some of them titles right over their first subsection (`_opens_the_first_subsection`). The numbers of the others say
    that it is a title, whatever it is set in. Only where the headings of the document are numbered as sections are
    (`_numbers_are_sections`) (Pinned by: test_pdf_skipped_sections.py)."""
    numbered: list[_Numbered] = []
    for page, paragraph, key, label in counted:
        first = paragraph.lines[0]
        number = _section_number(first.text)
        outlined = _outline_level(paragraph)
        if key or outlined:
            numbered.append(_Numbered(page, paragraph, number, _level_on_its_page(page, paragraph, key, levels), outlined=outlined > 0))
            continue
        # a title right over its text is the first line of their paragraph, where its author ended it: not where the
        # title goes on in the next line, as one of two lines set in the middle does ('2.2. Devices Used for' / 'the …')
        alone = _ends_short(paragraph, 0) and not (len(paragraph.lines) > 1 and (
            _goes_on_small(paragraph.lines[1].text) or first.text.split()[-1].lower() in _MINOR_WORDS))
        title = _Paragraph([first]) if alone else paragraph
        inside = frozenset(_section_number(line.text) for line in paragraph.lines[1:] if line.text[:1].isdigit())
        numbered.append(_Numbered(page, title, number, 0, inside=inside - {()}, may_be_a_title=(
            bool(number) and not label and id(first) not in page.section_heads and not first.code and not first.among_entries
            and _reads_as_a_title(title, body_size, _ends_like_a_sentence))))
    found = _skipped_sections(numbered)
    # asked of the numbers with the gaps filled: '2.2' has no place under a '2' that is missing
    titles = {id(entry.line) for entry, _ in found}
    if not found or not _numbers_are_sections([entry.number for entry in numbered
                                               if entry.number and (entry.level or id(entry.line) in titles)]):
        return
    for entry, level in found:
        entry.page.section_heads[id(entry.line)] = min(level, _DEEPEST_LEVEL)
        if len(entry.paragraph.lines) > 1:
            entry.page.whole_titles.add(id(entry.line))


# The levels the sizes of a document are told apart for (`_heading_levels`: `###` from the third size on)
_SIZE_LEVELS_MAX = 3
# A heading as `_heading_levels` meets it, in the order of the document: its key (None for a paragraph that only the
# outline makes one), the depth the outline gives it (0 where it does not name it), its size and the place of its page
_Style = tuple[_HeadingKey | None, int, float, int]


def _style(key: _HeadingKey | None, paragraph: _Paragraph, page: int) -> _Style:
    """The heading of `paragraph` for `_levels_beside_the_outline`. Its size is that of its largest line, in the steps
    of `_heading_size` (the size of its key, where it has one); 0 when no line of it has a size that is a number, as a
    paragraph only the outline makes a heading may be, and such a heading tells nothing about the size of its depth.

    Deliberate: a slanted title at the size of the text ('2.1. System Model') has no say in the depth of its key, which it
    shares with the bold titles of the sections. There are more of them, and 'References', set like the sections and not
    named by the outline, stood under them (Pinned by:
    test_pdf_levels_beside_outline.py::TestHeadingsTheOutlineDoesNotName::test_one_set_like_the_sections_over_slanted_subsections)."""
    if key and key[1] and _outline_level(paragraph) and _slanted(paragraph):
        key = None
    size = max((line.size for line in paragraph.lines if math.isfinite(line.size)), default=0.0)
    return key, _outline_level(paragraph), round(size * 2) / 2, page


def _slanted(paragraph: _Paragraph) -> bool:
    return all(line.italic and not line.bold for line in paragraph.lines)


def _levels_of_slanted_titles(titles: list[tuple[_Page, _Paragraph]], shift: int) -> None:
    """A slanted title at the size of the text the outline leaves out ('C. Notation' beside 'A.' and 'B.') has the level most
    slanted titles it names have, not that of the bold ones (kept on its page, `_Page.numbered_levels`)."""
    named = Counter(level for _, paragraph in titles if (level := _outline_level(paragraph)))
    if not named:
        return
    level = min(min(named, key=lambda depth: (-named[depth], depth)) + shift, _DEEPEST_LEVEL)
    for page, paragraph in titles:
        if not _outline_level(paragraph):
            page.numbered_levels.setdefault(id(paragraph.lines[0]), level)


def _levels_beside_the_outline(styles: list[_Style], ranked: list[_HeadingKey],
                               levels: dict[_HeadingKey, int]) -> dict[int, float]:
    """Where the outline of a document names headings (`_pdf_outline`), the levels of the others are told from theirs,
    not from the rank of every size (`levels` is changed in place), and the size of the headings the outline names is
    returned for each level it has them on (the size most of them have): from the second level where the title of the
    document stands over the outline (`_title_over_the_outline`), else from the first. Nothing is returned where
    nothing is told from the outline.

    - A heading the outline does not name, set like headings it names (one key, `_heading_key`), has their level
      (`_depths_of_the_keys`): the 'References' of a paper stands level with its numbered sections, not under them.
    - Any other has the level of the first depth of the outline whose entries are no larger than it (the size most
      entries of the depth have, whether that size makes headings or only the outline does): level with the first
      depth when it is larger than that, between two depths with the smaller.
    - The sizes under every depth of the outline keep their order, one level each under the deepest, down to the third
      level: under an outline of three depths or more they stand level with the deepest, the sizes of a document being
      told apart for three levels as they are without an outline (`_SIZE_LEVELS_MAX`).

    Deliberate: nothing is told from an outline whose deeper depth is set larger than a shallower one. Its entries were
    found on other lines than its headings (the name of the chapter in the foot of the page), and every size above
    those lines would stand level with the chapters; the levels stay what they are without the rule (Pinned by:
    test_pdf_levels_beside_outline.py)."""
    first = next((place for place, style in enumerate(styles) if style[1]), None)
    sizes = _sizes_of_the_depths(styles)
    if first is None or 1 not in sizes or any(sizes[deep] > sizes[depth] for depth in sizes for deep in sizes if deep > depth):
        return {}
    title = _title_over_the_outline(styles, first, sizes)
    shift = int(title < math.inf)
    named = _depths_of_the_keys(styles, sizes)
    deepest, below = max(sizes), 0
    for key in ranked:
        depth = named.get(key) or min((depth for depth, size in sizes.items() if size <= key[0]), default=0)
        if not depth:
            below += 1
            depth = max(deepest, min(deepest + below, _SIZE_LEVELS_MAX))
        levels[key] = 1 if key[0] >= title else min(depth + shift, _DEEPEST_LEVEL)
    return {depth + shift: size for depth, size in sizes.items()}


def _title_over_the_outline(styles: list[_Style], first: int, sizes: dict[int, float]) -> float:
    """The size of the title of the document where it stands over the outline, else infinity: a heading the outline does
    not name, set larger than the entries of its first depth (the size most of them have), before the first heading it
    names (`first`, its place in `styles`). The outline of a paper begins at its sections and gives them the depth 1,
    which is the level of the title: the title is `#` and the first depth `##`, as in the same paper without an
    outline. A heading as large as the title is on the first level wherever it stands ('Supplementary material' set
    larger further on does not put the title under it).

    Deliberate: an outline with one heading at its first depth and the others under it holds the title itself, where
    that heading stands on the page of the larger line: the line is the name of the journal over the title of an
    article, and the title is not put under it."""
    front = [(key[0], page) for key, _, _, page in styles[:first] if key is not None and key[0] > sizes[1]]
    if not front:
        return math.inf
    title = max(size for size, _ in front)
    page = [page for size, page in front if size == title][-1]
    roots = [root for _, depth, _, root in styles if depth == 1]
    return math.inf if len(roots) == 1 and len(sizes) > 1 and roots[0] == page else title


def _depths_of_the_keys(styles: list[_Style], sizes: dict[int, float]) -> dict[_HeadingKey, int]:
    """The depth of the outline each key stands for: the depth most headings of the key have that the outline names
    (the shallower of two as common). Deliberate: a key smaller than the size of that depth (`sizes`) stands for none.
    It is an odd entry of the depth ('Literatur' set like the titles of the boxes among sections set larger), and what
    is set like it is not level with the depth."""
    depths: dict[_HeadingKey, Counter[int]] = {}
    for key, depth, _, _ in styles:
        if key is not None and depth:
            depths.setdefault(key, Counter())[depth] += 1
    named = {key: min(counts, key=lambda depth: (-counts[depth], depth)) for key, counts in depths.items()}
    return {key: depth for key, depth in named.items() if key[0] >= sizes[depth]}


def _sizes_of_the_depths(styles: list[_Style]) -> dict[int, float]:
    """The size most headings of each depth of the outline have (the larger of two as common; `_style`)."""
    counts: dict[int, Counter[float]] = {}
    for _, depth, size, _ in styles:
        if depth and size:
            counts.setdefault(depth, Counter())[size] += 1
    return {depth: max(sizes, key=lambda size: (sizes[size], size)) for depth, sizes in counts.items()}


class _NumberedLine(NamedTuple):
    """A line that begins with a typed number ('3. 신분증 사본 1부' as much as '3. 신청자격')."""

    page: _Page
    line: _Line
    typed: SectionNumber
    number: SectionNumber | None  # as the numbered title of a section in Korean (`_hangul.numbered_title`), or None
    heads: bool  # it can head a section where it stands
    joined: bool  # it stands right under the numbered line before it: nothing but its own lines between the two
    inside: bool = False  # a line of a paragraph of several, not a paragraph of its own


def _numbered_lines(page: _Page, paragraphs: list[_Paragraph], body_size: float, over_the_break: bool,
                    plain: frozenset[int] = frozenset()) -> list[_NumberedLine]:
    """The lines of a page that begin with a typed number, in order, to find the numbered titles of the sections of
    a Korean document at the size of its text ('1. 사업개요', '2) 신청 방법', '2.1 실험 방법'). The readers of the
    Hangul formats write such a title as a heading (`SizeHeadings._numbered`), and so does this one, by the same rule
    (`_hangul.titles_among`, asked in `_heading_levels` over all pages): its number goes on from the one before it in
    the document and it is no item of a list.

    A title is a line of its own, not set under 0.9 times the size of the text, that reads as one
    (`_hangul.numbered_title`) and has something to head (`_heads_what_is_under`): a paragraph of one line, or a
    line of a paragraph of text (`plain`: the paragraphs that are no heading and no label) that opens a paragraph
    (`_opens_a_paragraph`: no wrapped end of the sentence above) and ends short of the right edge of the others
    although the word after it had room there (`_ends_short`) — a title set at the spacing of its text, which the
    Hangul document has as a paragraph of its own (`_render_page` cuts the paragraph there). Such a line whose words
    stand on another numbered line too is an entry of a list of contents and no title (`_heading_levels`).
    A line that is a heading by its size or weight keeps that level, and a label of a run of them (`_label_runs`:
    the points of a slide set large) stays text. No larger size and no weight is asked: such a title has neither,
    and it takes no rank among the heading sizes of the document.

    Two numbered lines are joined, and so the items of a list when their numbers follow each other, as two lines of
    a paragraph or as the first lines of two paragraphs with no other paragraph, no table and no picture between
    them, however far apart they are set (the cells of a table that was not found are read one under the other
    too; the titles of a report of tables stand each over its table), and over the break of a page
    (`over_the_break`: the text of the page before ends with a numbered paragraph, `_number_at_the_foot`). They are
    not joined when lines of text stand between them and both end short: '1. 강사 모집' and '2. 계약 절차' each
    over its lines, where the first line of an item that goes on in the next line ('1. 신청서를 작성하여 …')
    reaches the edge (Pinned by: test_pdf_numbered_titles.py)."""
    apart = _set_apart(page)
    lines: list[_NumberedLine] = []
    ordered = sorted(page.lines, key=lambda line: line.top)
    tops = [line.top for line in ordered]
    # a single line over the text of the page (its number, a running header that was not removed) is not what the
    # first numbered line of the page stands under
    head = 1 if len(paragraphs) > 1 and len(paragraphs[0].lines) == 1 and typed_number(paragraphs[0].lines[0].text) is None else 0
    last: tuple[int, int] | None = None  # the paragraph and the line of the numbered line before, on this page
    for index, paragraph in enumerate(paragraphs):
        for place, line in enumerate(paragraph.lines):
            if line.code or (typed := typed_number(line.text)) is None:
                continue
            short = _ends_short(paragraph, place)
            inside = len(paragraph.lines) > 1
            title = line.size >= body_size * _SECTION_MARK_SIZE and (not inside or (
                index in plain and short and _opens_a_paragraph(paragraph, place)))
            number = numbered_title(line.text) if title else None
            after = (paragraph.lines[place + 1] if place + 1 < len(paragraph.lines)
                     else paragraphs[index + 1].lines[0] if index + 1 < len(paragraphs) else None)
            if last is None or last[0] < index - 1:
                joined = (over_the_break and index <= head) if place == 0 else not short
            elif last[0] == index:
                joined = last[1] == place - 1 or not (short and _ends_short(paragraph, last[1]))
            else:  # the numbered line before is of the paragraph before
                before = paragraphs[index - 1]
                with_text_between = place > 0 or last[1] + 1 < len(before.lines)
                joined = (not (short and _ends_short(before, last[1])) if with_text_between
                          else last[1] == 0 and not apart(before, paragraph))
                if place == 0 and last[1] > 0 and typed_number(before.lines[0].text) is None:
                    joined = False  # as it was: a paragraph that does not begin with a number is no item before this one
            lines.append(_NumberedLine(page, line, typed, number, joined=joined, inside=inside,
                                       heads=number is not None and _heads_what_is_under(page, line, after, ordered, tops)))
            last = (index, place)
    return lines


def _opens_a_paragraph(paragraph: _Paragraph, place: int) -> bool:
    """Whether the line at `place` begins a paragraph of its block: the first line, or one the line before ends its
    paragraph above (`_ends_its_paragraph`). A numbered line that is the wrapped end of the sentence above it ('… 붙인
    붙임' / '1. 사업 공고문 참조') opens nothing."""
    if place == 0:
        return True
    lines = paragraph.lines
    return _ends_its_paragraph(lines[place - 2] if place > 1 else None, lines[place - 1], lines[place], _block_of(lines))


def _ends_short(paragraph: _Paragraph, place: int) -> bool:
    """Whether the line at `place` of the paragraph ends where its author ended it, not where the line was full: it
    stops short of the right edge of the other lines by the room the first word of the next line would have taken
    (and by two of its sizes at least). A paragraph of one line ends so."""
    if len(paragraph.lines) == 1:
        return True
    line = paragraph.lines[place]
    room = max(other.x1 for other in paragraph.lines if other is not line) - line.x1
    need = 2.0
    if place + 1 < len(paragraph.lines):
        word = paragraph.lines[place + 1].text.split(None, 1)[0] if paragraph.lines[place + 1].text.strip() else ""
        need = max(need, sum(1.0 if char > "\u2e7f" else 0.6 for char in word) + 0.5)
    return room >= need * line.size


# How far under a numbered title, in its sizes, its text begins at most, and the next line of that text under the
# first; and how far under it a table or a picture begins at most (a line such as '(단위 : 억 원)' may stand between)
_TITLE_TEXT_REACH = 3.0
_TITLE_OBJECT_REACH = 4.0
# How many single lines under the last numbered paragraph of a page are its foot (the number of the page, a footer)
_FOOT_LINES_MAX = 2


def _object_under(page: _Page, line: _Line) -> bool:
    """Whether a table or a picture begins right under the line (within `_TITLE_OBJECT_REACH` sizes of it) and stands
    over or under it, not beside it. Not when another one ends over the line, nearer to it than this one begins: the
    line between two pictures is then the caption of the upper one ('1. 착공 전 전경' under each photograph of a
    sheet of them), where a title stands nearer to what it heads."""
    objects = [(table.top, table.bottom) for table in page.tables if table.x0 < line.x1 and table.x1 > line.x0]
    objects += [(figure[1], figure[3]) for figure in page.figures if figure[0] < line.x1 and figure[2] > line.x0]
    under = [top - line.bottom for top, _ in objects if line.top <= top <= line.bottom + line.size * _TITLE_OBJECT_REACH]
    return bool(under) and not any(0 <= line.top - bottom < min(under) for _, bottom in objects)


def _number_at_the_foot(page: _Page, paragraphs: list[_Paragraph]) -> bool:
    """Whether the text of a page ends with a paragraph that begins with a typed number, so that a numbered line at
    the top of the next page may go on from it: the last paragraph, or one with only single lines under it (the
    number of the page, a running footer that was not removed), and no table and no picture right under it (a title
    over its table)."""
    for paragraph in reversed(paragraphs[-1 - _FOOT_LINES_MAX:]):
        if typed_number(paragraph.lines[0].text) is not None:
            return not _object_under(page, paragraph.lines[0])
        if len(paragraph.lines) > 1:
            return False
    return False


def _heads_what_is_under(page: _Page, line: _Line, after: _Line | None, ordered: list[_Line], tops: list[float]) -> bool:
    """Whether the line, a numbered title by what it says, has something to head where it stands (`after`: the line
    read after it), told by the place of things on the page (`ordered`: its lines from the top, `tops` their tops). Deliberate,
    each built by a reviewer as a page that came out with false headings; asked in this order:
    - It is no value of a field: no short label stands to its left on its row (`_labels`).
    - It is no label of a field: the paragraph read after it does not begin on its row, to its right ('1. 행사명'
      and '2026년 지역 정책 토론회', set far enough apart to be two paragraphs, the value in a smaller size too; the
      last of such rows stands over whatever comes next, a table too). The text under a title is read before the
      column beside it.
    - A table or a picture begins right under it (`_object_under`: the titles of a report of tables), or two lines
      of text stand under it in its column, the first within `_TITLE_TEXT_REACH` sizes of it and the second of the
      first. The last line of a page or of a column heads nothing, and neither does the line over the number of the
      page or over the lines of a footer: a note at the foot of each page ('1) 한국은행 경제통계시스템' on the
      first, '2) …' on the second) counts up through the document as titles do. A table far down the page is not
      under it."""
    if any(_labels(other, line) for other in ordered[bisect_left(tops, line.top - 2):bisect_right(tops, line.top + 2)]):
        return False
    if after is not None and after.x0 >= line.x1 and after.top < line.bottom and after.bottom > line.top:
        return False
    if _object_under(page, line):
        return True
    reach = line.size * _TITLE_TEXT_REACH
    bottom = line.bottom  # of the line the next one is to stand under
    found = 0
    for other in ordered[bisect_left(tops, line.bottom - 1):]:
        if other.top - bottom > reach:
            return False
        if other.x0 < line.x1 and other.x1 > line.x0:
            found, bottom = found + 1, other.bottom
            if found == 2:
                return True
    return False


# The decimal number of a section in front of its title ('2', '2.', '2.1', '3.2.1.'), each part of one or two digits
_DECIMAL_NUMBER = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,4})\.?\s+\S")
# Section numbers give the depths of a document's headings when this many headings carry one ...
_NUMBERED_TITLES_MIN = 3
# ... at least this share of them follows the one before it in the order of counting (1, 1.1, 1.2, 2), and at least
# this share of the deeper ones has its place among the others (`_numbers_are_sections`): dates, times of day, amounts
# and the steps of several lists do not
_NUMBERS_IN_ORDER_MIN = 0.8
# A subsection may be this far past the last one seen under its section ('2.3' after '2.1': one heading not found)
_SECTION_STEP_MAX = 2
# The deepest level Markdown has
_DEEPEST_LEVEL = 6

# A heading that starts with a section number: its page, first line, key, number, and the level the document's outline
# gives it (0 for none)
_NumberedTitle = tuple[_Page, _Line, _HeadingKey, tuple[int, ...], int]


def _outline_level(paragraph: _Paragraph) -> int:
    """The level the outline of the document gives a paragraph (`_pdf_outline`), 0 when it names not all of its lines."""
    return min(line.outline_level for line in paragraph.lines) if all(line.outline_level for line in paragraph.lines) else 0


def _section_number(text: str) -> tuple[int, ...]:
    """The decimal section number a heading starts with, as its parts ('2.1 Method' → (2, 1)); () for none. '2.0' is
    the number of section 2, as documents that count '1.0, 2.0, 2.1' write it ('9.00' is a time of day, and stays)."""
    match = _DECIMAL_NUMBER.match(text.strip())
    if not match or not _has_letter(text):
        return ()
    parts = match.group(1).split(".")
    if len(parts) > 1 and parts[-1] == "0":
        parts.pop()
    return tuple(int(part) for part in parts)


def _numbers_are_sections(numbers: list[tuple[int, ...]]) -> bool:
    """Whether the decimal numbers in front of a document's headings, in reading order, are those of its sections: of
    two depths or more, counting upwards, and each deeper one in its place, under its section ('2.1' or '2.2' after
    '2') or after the subsection before it ('2.3' after '2.1' or '2.2'); the shallowest numbers of the document need
    no place ('4.2' and '4.3' over '4.3.1' in an excerpt). The times of a programme ('9.00', '9.30',
    '10.15') count upwards too, and so does '2.5 Million' before '3 Steps': none of them stands under its section."""
    if len(numbers) < _NUMBERED_TITLES_MIN:
        return False
    top = min(len(number) for number in numbers)
    deeper = sum(len(number) > top for number in numbers)
    if not deeper:
        return False
    if sum(first <= second for first, second in pairwise(numbers)) < _NUMBERS_IN_ORDER_MIN * (len(numbers) - 1):
        return False
    seen: set[tuple[int, ...]] = set()
    last: dict[tuple[int, ...], int] = {}  # the highest subsection met under each section
    placed = 0
    for number in numbers:
        parent = number[:-1]
        if len(number) > top and (parent in seen or parent in last):
            placed += number in seen or 0 < number[-1] - last.get(parent, 0) <= _SECTION_STEP_MAX
        if parent:
            last[parent] = max(last.get(parent, 0), number[-1])
        seen.add(number)
    return placed >= _NUMBERS_IN_ORDER_MIN * deeper


def _levels_by_section_numbers(titles: list[_NumberedTitle], ranked: list[_HeadingKey], levels: dict[_HeadingKey, int],
                               marks: dict[int, float] | None = None) -> None:
    """Where the headings of a document carry the decimal numbers of its sections (`_numbers_are_sections`), a numbered
    heading has the level its number says: the level most headings of the shallowest numbers have, by their size or
    by the outline of the document, and one more for each further part of the number (kept on its page,
    `_Page.numbered_levels`; a heading of the outline keeps the outline's level). A heading without a number that is
    set like the numbered ones of one depth has their level, no smaller style stands higher than a larger one, and no
    level is left empty between two (`levels` is changed in place).

    Beside an outline the levels are told from (`marks`: the size of its headings at each level,
    `_levels_beside_the_outline`), the outline says where the shallowest numbers stand with every numbered heading it
    names, '2.1' at its second depth as much as '2' at its first: '2.4.3', left out between '2.4.2' and '2.4.4', stands
    with them though more running heads than sections begin with a number. Deliberate: a line the outline does not
    name, set smaller than the headings it names at the level the number says, is not one of them. It is the running
    head of a section ('1.2 Basics' on every second page), an item of a list set bold ('1. Precision'), a line of the
    contents or of an algorithm ('16 else'), and keeps the level of its style: with the level of its number 19 of
    1,092 real documents had such lines level with their chapters or sections. It is one of them all the same where
    most numbered lines set like it (one key), with numbers of its depth, are headings the outline names at the level
    the number says: a section named after a command and set in the face of code ('8.1 spack compiler list' at 13 pt
    among sections of 14.5 pt, its entry of the outline found on the command line under it) stands with the 26
    sections set like it, not under them. Headings the outline names at another level than their numbers say tell
    nothing of it: the lines of a specification begin with the number of their paragraph ('65 2.2.6 Notations' at
    the third depth), and '71 Table 2' set like them is no chapter. And such a line has the level of its number
    without giving it to the lines set like it that have none: the notes and the lines of a synopsis in the face of
    those sections stay where their style has them (Pinned by:
    test_pdf_levels_beside_outline.py::TestSectionNumbersBesideTheOutline).

    The size alone gave '1.', '2.1' and '2.1.1' one level where they are set alike, and `###` to all of them from the
    fourth size of the document on: of 2,111 pairs of headings of different depths in 157 real documents, 1,294 were
    written at one level. Deliberate: only decimal numbers count. Letters, Roman numbers and the kinds of number one
    under another ('4.' over 'a.') were tried and told nothing reliably (Pinned by:
    test_pdf_heading_levels.py::TestLevelsBySectionNumbers)."""
    if not _numbers_are_sections([title[3] for title in titles]):
        return
    top = min(len(title[3]) for title in titles)
    # A number of the shallowest depth with no neighbour among the others ('18 sites' beside sections 1 to 3) is a
    # figure in a line set like a heading, not a section: it keeps the level of its size
    tops = {title[3] for title in titles if len(title[3]) == top}
    titles = [title for title in titles if len(title[3]) > top or title[3][-1] <= _SECTION_STEP_MAX
              or any((*title[3][:-1], title[3][-1] + step) in tops for step in (-2, -1, 1))]
    # Where the shallowest numbers stand: said by each of them, with the level the outline gives it or the level of its
    # size. Beside an outline the levels are told from, every numbered heading it names says it: its own level, less
    # one for each further part of its number
    marks = marks or {}
    at_the_top = [max(outlined - len(number) + top, 1) if outlined else levels[key] for _, _, key, number, outlined in titles
                  if len(number) == top or (outlined and marks)]
    if not at_the_top:
        return
    anchor = max(set(at_the_top), key=lambda level: (at_the_top.count(level), -level))
    # each title with its style: its key and the level its number says
    styled = [(title, (title[2], anchor + len(title[3]) - top)) for title in titles]
    named = Counter(style for title, style in styled if title[4] == style[1])
    alike = Counter(style for _, style in styled)
    large = {style for _, style in styled if style[0][0] >= marks.get(style[1], 0)}
    styled = [(title, style) for title, style in styled if style in large or 2 * named[style] > alike[style]]
    titles = [title for title, _ in styled]
    shallowest: dict[_HeadingKey, int] = {}
    for (_, line, key, number, outlined), style in styled:
        # beside an outline a slanted title says nothing of the bold ones that share its key (`_style`)
        if not outlined and style in large and not (marks and line.italic and not line.bold):
            shallowest[key] = min(shallowest.get(key, len(number)), len(number))
    floor = 0
    for key in ranked:
        if key in shallowest:
            levels[key] = anchor + shallowest[key] - top
        levels[key] = floor = max(levels[key], floor)
    by_number = {id(line): anchor + len(number) - top for _, line, _, number, outlined in titles if not outlined}
    # the levels in use, counted from the first with none left out: `#` is not followed by `###`. The levels of the
    # outline stay what they are
    outline = range(1, max((title[4] for title in titles), default=0) + 1)
    dense = {level: place for place, level in enumerate(sorted({*levels.values(), *by_number.values(), *outline}), start=1)}
    for key in ranked:
        levels[key] = min(dense[levels[key]], _DEEPEST_LEVEL)
    for page, line, *_ in titles:
        if id(line) in by_number:
            page.numbered_levels[id(line)] = min(dense[by_number[id(line)]], _DEEPEST_LEVEL)
