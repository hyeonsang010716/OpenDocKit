"""Pieces of one row drawn apart: fragments of a row joined, equation numbers, leader dots between a title and its page
number, list markers, and pairs of lines that stand side by side.
"""

from bisect import bisect_left, bisect_right
from itertools import pairwise
import re
import statistics
from typing import NamedTuple

from opendockit._compat import sum
from opendockit.extractors._pdf_bidi import _RIGHT_TO_LEFT
from opendockit.extractors._pdf_label_values import _label_value_rows, _near
from opendockit.extractors._pdf_model import (
    _BARE_NUMBER,
    _LONE_BULLET,
    _MARKER_GAP_RATIO,
    _TABLE_CELL_MAX_RATIO,
    _TABLE_MIN_COLUMNS,
    _TABLE_MIN_ROWS,
    _TABLE_ROW_TOLERANCE,
    _Line,
    _Page,
    _visual_rows,
)
from opendockit.extractors._pdf_reading_order import _is_letter_spaced
from opendockit.extractors._pdf_table_rows import _has_one_wide_cell_at_most, _is_separate


# List number placed apart from the item text ('1.', '2)', '(3)', '가.', 'IV.', '①'). A bare number ('1') is only ever taken as a
# footnote number (`_marker_rows`).
_LIST_NUMBER = re.compile(r"^(?:\(?(?:\d{1,3}|[가나다라마바사아자차카타파하]|[A-Za-z]|[IVX]{2,5}|[ivx]{2,5})[.)]"
                          r"|\((?:\d{1,3}|[가나다라마바사아자차카타파하])\)|[①-⑳Ⅰ-Ⅻ])$")


# Two columns of text about the middle of a page (`_gutter_of_text`)
_TEXT_LINE_WIDTH = 0.25   # of the page: a line of a column of text
_TEXT_COLUMN_LINES = 12   # on each side
_GUTTER_SLACK = 6.0       # points a column may reach over the middle


# The number of a step of an algorithm, '7:', set as far before the step as it is indented (`_marker_rows`)
_STEP_NUMBER = re.compile(r"^\d{1,3}:$")
_STEP_INDENT_RATIO = 12.0   # in heights of the number
_STEP = re.compile(r"^\d{1,3}:(?:\s|$)")
_STEPS_MIN = 3
_STEP_EDGE = 1.0    # in sizes: '9:' and '10:' end at one edge
_STEP_APART = 8.0   # in sizes: a step of several lines stands between two numbers


# The number of a section set a gap before its title on the same line, with no mark after it: '12', '4.3.1', 'B.4',
# 'IV' (`_marker_rows`, `_heads_a_title`), or of two parts or more with a full stop ('2.4.'). One part with its mark ('3.') is a
# list number above. A roman numeral is one
# from I to XXXIX as it is written: any run of the letters took 'CIVIL', 'XL' and 'C' (a grade) for numbers.
_SECTION_NUMBER = re.compile(r"^(?:[1-9]\d{0,2}(?:(?:\.\d{1,3}){1,4}\.?)?|[A-Z](?:\.\d{1,3}){1,4}\.?|(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3}))$")
# The title such a number heads: it starts with a capital letter or a letter that has no case, and is this long at most
_SECTION_TITLE_MAX = 120
# Behind a number of two parts or more the title may also start with a small letter, a figure or one of these (the name of a
# command, a quotation, a bracket) when it holds a word (`_heads_a_title`)
_SECTION_TITLE_OPENS = "\\\"'([\u201c\u2018\u00ab\u300c\u300e\u3008\u300a"
_WORD = re.compile(r"[^\W\d_]{2}")
# A number of two parts or more may be set smaller than its title by this share of the title's size ('4.2.1' at 9pt
# before 'Location of crossing' at 11pt), never larger: a large figure before a label is the figure of a chart
# (`_heads_a_title`)
_SECTION_NUMBER_SMALLER = 0.25
# The bar some publishers set between the number and the title ('2.1 | Study design')
_BAR_BEFORE_A_TITLE = re.compile(r"^\|\s*(?=\S)")
# A number and a title that are not bold: the title is in capitals, with a word of this many letters at least, the two have one
# size (within a tenth of a point) and stand this many heights apart at most; a number of one part is larger than the text by
# this ratio, one of more parts no smaller than it (`_heads_a_title_in_capitals`)
_CAPITALS_WORD = re.compile(r"[^\W\d_]{5}")
_CAPITALS_GAP = 2.0
_CAPITALS_LARGER = 1.15
# ... and a number whose last part is greater than this, or starts with a nought, is a price ('4.50', '4.05')
_CAPITALS_PART_MAX = 30


_EQUATION_NUMBER = re.compile(r"^\(\d{1,3}(?:[.\-]\d{1,3})?[a-z]?\)$")  # equation number '(1)', '(2.3)', '(4a)'


# An equation number at the right edge of a column of text (`_marker_rows`): this many lines end where it ends (within
# `_TABLE_ROW_TOLERANCE`), each at least this many times as wide as it is high
_COLUMN_EDGE_LINES = 3
_COLUMN_EDGE_WIDTH_RATIO = 10.0


# Minimum gap between two table-like rows (`_aligned_pair`) (multiple of the first row's line height). Table rows are apart by the
# cell padding, while a label wrapped onto two lines inside a box sits as close as the line spacing (0.2–0.8×).
_PAIR_ROW_GAP_RATIO = 1.0


# A line ending in the dot leader of a table of contents or price list (5 or more periods/middle dots, or 2 or more ellipses, in a
# row) and the short value placed separately at its right end (page number, amount). The value starts within `_LEADER_GAP_RATIO` ×
# the character size from the end of the leader and is at most `_LEADER_VALUE_MAX_RATIO` × the character size wide (`_leader_rows`).
# A run of dots is tried only from its first dot (the look-behinds): tried from every dot, each time to the end of the run and back,
# a piece with a long run that does not end the text took time with the square of the run — 18 seconds for 20,000 dots followed by
# a word (Pinned by: test_audit_pdf_tail.py::TestLongDotRunInsideALine). A match from inside a run is also one from its start.
_LEADER_END = re.compile(r"(?:(?<![.·∙・])[.·∙・]{5,}|(?<![…‥])[…‥]{2,})$")  # scattered dots of an OCR text layer ('... .. . .') are not a dot leader
_LEADER_GAP_RATIO = 3.0
_LEADER_VALUE_MAX_RATIO = 10.0
# End of a table-of-contents line whose dot leader and page number are one piece with the item text ('서론 ....... 1') (`_leader_rows`).
_LEADER_TAIL = re.compile(r"(?:(?<![.·∙・])[.·∙・]{5,}|(?<![…‥])[…‥]{2,})\s*\S{1,12}$")


# The end of a line a footnote mark may stand at: a word of four letters or more (two in Korean, Japanese and Chinese), or one of
# three with a mark that closes a sentence or a quotation behind it. A shorter word is a variable or a unit, and the number its
# power ('\u03c3 d', 'km', 'mol')
_CLOSING = "[.,;:!?)\\]\"'\u00bb\u2019\u201d\u3002\u3001]"
_ENDS_IN_A_WORD = re.compile(f"(?:[^\\W\\d_]{{4}}{_CLOSING}*|[^\\W\\d_]{{3}}{_CLOSING}+|[\uac00-\ud7a3\u3040-\u30ff\u4e00-\u9fff]{{2}}{_CLOSING}*)$")
_RAISED_NUMBER = re.compile(r"^\d{1,3}$")
_RAISED_NUMBER_SIZE = 0.85   # of the size of the line at most
_RAISED_NUMBER_GAP = 0.35    # in sizes of the line: how far behind its end the number may start
_RAISED_NUMBERS_MAX = 200    # on a page; each is looked for among all its lines


def _put_raised_numbers_back(page: _Page) -> None:
    """Write a small raised number that stands alone right behind the end of a line at that end, as a superscript ('.^{33}').

    pdfminer puts two characters on one line only when their boxes overlap by half the smaller height, so a footnote mark
    raised further became a line of its own, and then a paragraph of its own, often far from its sentence. Only behind a word
    (`_ENDS_IN_A_WORD`): the powers of a formula are left as they are, like the pieces of one
    (`_pdf_pieces._footnote_mark_piece`) (Pinned by: test_pdf_footnotes.py::TestRaisedNumberBehindALine).

    The line itself is changed, not replaced: the page knows the lines of its columns by their identity (`prose_lines`)."""
    if page.simple:
        return
    numbers = [line for line in page.lines if line.size > 0 and _RAISED_NUMBER.match(line.text.strip())]
    if not numbers or len(numbers) > _RAISED_NUMBERS_MAX:
        return
    ends = [line for line in page.lines if line.size > 0 and _ENDS_IN_A_WORD.search(line.text.rstrip()[-12:])]
    taken = set()
    for number in numbers:
        line = next((line for line in ends if number.size <= line.size * _RAISED_NUMBER_SIZE
                     and -1.0 <= number.x0 - line.x1 <= line.size * _RAISED_NUMBER_GAP
                     and number.top < line.top < number.bottom < line.bottom), None)
        if line is None:
            continue
        mark = number.text.strip()
        line.text = line.text.rstrip() + (f"^{mark}" if len(mark) == 1 else f"^{{{mark}}}")
        line.x1, line.space_at_end, line.parts, line.fine_parts = number.x1, None, (), ()
        ends = [other for other in ends if other is not line]
        taken.add(id(number))
    if taken:
        page.lines = [line for line in page.lines if id(line) not in taken]


def _join_row_fragments(page: _Page) -> None:
    """Join fragments that sit at the same height but were split apart by pdfminer into one line of the body flow (not a table).

    - Letter-spaced title ('제 안 서'): every character became a line, giving a run of one-character paragraphs. A row
      of same-size single Hangul/Hanja character fragments at even intervals is joined into one line without spaces.
    - 'label  value' two-column layout: pdfminer grouped the labels and the values separately, so the pairs were split
      like '연락처\n주소\n\n010-…\n서울…'. Joined into one 'label value' line only when rows of two fragments continue
      for 2 or more rows, the left fragment is short (by the table cell criterion), the starts of the two columns (for
      values the ends are accepted too) match row by row, the two columns are close (`_LABEL_GAP_RATIO`; a column of
      right-aligned numeric values may be far — `_right_aligned_numbers`), and the right column does not continue in
      the row right above or below the group.
      Even when the left column of a two-column layout has a few short lines, the right column continues above and
      below, so they are not joined. Three or more fragments use the borderless table criteria unchanged (Deliberate,
      conservative criterion). Pinned by: test_pdf.py::TestFlowJoins.
    - Groups of table-like rows that did not become a table (`_table_like_rows`): the fragments of each row are joined
      left to right into one line.
    - A page number or amount set apart from the end of the dot leader in a table of contents or price list
      (`_leader_rows`): appended to the leader line.
    - The page number of an entry of a table of contents set without leaders (`_page_number_rows`): appended to the entry.
    - An equation and the equation number '(1)' set apart to its right (`_equation_number_rows`): appended to the equation.
    - A list number, bullet or footnote number set apart from the item text (`_marker_rows`): prepended to the first
      line of the item starting at the same height, and placed at the position of the item text.
    """
    if page.simple or len(page.lines) < 2:
        return
    rows = _visual_rows(page.lines)
    gutter = _gutter_of_text(page)
    joined: list[list[_Line]] = [row for row in rows if _is_letter_spaced(row)]
    labelled = [row for row in _label_value_rows(rows, page.width, page.prose_lines) if not gutter.parts(row)]
    joined += labelled
    joined += _equation_number_rows([part for row in rows for part in gutter.parts(row) or [row]], {id(line) for row in joined for line in row})
    joined += _leader_rows(rows, {id(line) for row in joined for line in row})
    columns = _page_number_columns(rows, {id(line) for row in joined for line in row})
    # The short entries of a contents page are joined as labels and values already: counted in, the column reaches as
    # far as its entries do for what stands among them (`_mark_the_entries`). Only a column this rule joins a row of: a
    # menu, a data sheet or a ranking is rows of labels and rising numbers too, and the heads of its groups are headings
    # (Pinned by: test_pdf_toc_and_checkboxes.py::TestLinesAmongEntriesAreNoHeadings::test_the_heads_of_a_list_of_labels_and_values_stay_headings)
    labels = {id(line) for row in labelled for line in row}
    own = {id(row) for column in columns for row in column}
    entries = [column for column in (_page_number_columns(rows, {id(line) for row in joined for line in row} - labels)
                                     if labelled and columns else []) if any(id(row) in own for row in column)]
    joined += [row for column in columns for row in column]
    order = {id(line): index for index, line in enumerate(page.lines)}
    # Where to put each joined line (the position of its fragment that came first in the flow). A group of table-like
    # rows was read scattered column by column, so within a group the positions are handed out from the front in
    # top-to-bottom row order.
    places = [min(order[id(line)] for line in row) for row in joined]
    cells: set[int] = set()  # Fragments of table-like rows
    # Not the lines of columns of prose dropped as a table: joined row by row, the columns came out merged line by line
    # (Pinned by: test_pdf.py::TestProseInThreeColumns::test_columns_of_prose_are_read_column_by_column)
    for run in _table_like_rows(rows, page.width, {id(line) for row in joined for line in row} | page.prose_lines):
        run = [row for row in run if not gutter.parts(row)]
        joined += run
        places += sorted(min(order[id(line)] for line in row) for row in run)
        cells.update(id(line) for row in run for line in row)
    marked = [pair for pair in _marker_rows(page.lines, {id(line) for row in joined for line in row}) if not gutter.parts(pair)]
    joined += marked
    # The numbers come bunched together before the item text in the flow. Put them at the position of the item text
    places += [order[id(item)] for _, item in marked]
    markers = {id(marker) for marker, _ in marked}
    if not joined:
        return

    # Line id → the line to put in its place (None removes it)
    replaced: dict[int, _Line | None] = {id(line): None for row in joined for line in row}
    for row, place in zip(joined, places, strict=True):
        separator = "" if _is_letter_spaced(row) else " "
        # The size of a table-like row is the median of its fragments. Following the largest fragment (a big ∑ sign in
        # an equation) turned the row into a heading (public paper PDF).
        sizes = [line.size for line in row]
        size = statistics.median_low(sizes) if id(row[0]) in cells else row[-1].size if id(row[0]) in markers else max(sizes)
        # A number or a bullet joined to its item is the item: it keeps the weight of the item's text and what that line
        # says of the space at its end, as it keeps its size. '3.' set apart from a bold title made the line a new one
        # without a weight, and the title body text (Pinned by:
        # test_pdf_headings.py::TestBoldHeadings::test_a_bold_title_whose_number_is_set_apart_is_a_heading). Rows of cells
        # and of a label beside a value are no titles and stay without one.
        item = row[-1] if id(row[0]) in markers else None
        if item is None:
            row = _from_the_right(row)
        replaced[id(page.lines[place])] = _Line(top=min(line.top for line in row), bottom=max(line.bottom for line in row),
                                                x0=min(line.x0 for line in row), x1=max(line.x1 for line in row),
                                                text=_row_text(row, separator), size=size,
                                                bold=item.bold if item is not None else False,
                                                face=item.face if item is not None else None,
                                                space_at_end=item.space_at_end if item is not None else None,
                                                gone=all(line.gone for line in row))
    page.lines = [replaced.get(id(line), line) for line in page.lines if replaced.get(id(line), line) is not None]
    for column in [*columns, *entries]:
        _mark_the_entries(column, page.lines)
    if any(_STEP_NUMBER.match(marker.text) for marker, _ in marked):
        _put_steps_in_order(page)


def _mark_the_entries(column: list[list[_Line]], lines: list[_Line]) -> None:
    """Mark as lines of a table of contents (`_Line.among_entries`) the lines from the first entry of a joined column
    of page numbers (`_page_number_rows`) to its last, between the left edge of the entries (the title of a part may
    start `_PART_TITLE_OUTDENT` of the column's width to the left of them) and the right edge of the numbers: the
    entries, joined by this rule or another, and the lines among them — the title of a part, the second line of a long
    entry. None of them is a heading of the document (`_pdf_paragraphs._heading_shaped`).

    A line after which the page numbers start again from a lower one is left unmarked: the head of the next list
    ('List of Figures' under the contents) is a heading.

    Deliberate: a contents page sets the titles of its parts in bold and often its entries larger than the body of the
    document, and each became a heading ('## Part I. Chapter One', '### Introduction 1'): a reader of the Markdown
    met every title of the document twice, the first time over nothing but page numbers (Pinned by:
    test_pdf_toc_and_checkboxes.py::TestLinesAmongEntriesAreNoHeadings)."""
    top, bottom = column[0][0].top, column[-1][0].top
    left, right = min(row[0].x0 for row in column), max(row[1].x1 for row in column)
    pages = [(row[0].top, _page_of(row[1].text.strip())) for row in column]
    restarts = [(before[0], after[0]) for before, after in zip(pages, pages[1:], strict=False) if before[1] > after[1]]
    for line in lines:
        if (top - 1 <= line.top <= bottom + 1 and left - (right - left) * _PART_TITLE_OUTDENT <= line.x0 and line.x1 <= right + 1
                and not any(above < line.top < below for above, below in restarts)):
            line.among_entries = True


def _equation_number_rows(rows: list[list[_Line]], used: set[int]) -> list[list[_Line]]:
    """The rows of two fragments whose right fragment is an equation number ('(1)', '(2.3)', `_EQUATION_NUMBER`) lying
    more than a line height away from the left fragment (the equation) — excluding lines in `used`.

    A centred equation and the equation number at the right edge are lines beside each other, so an equation read
    after the paragraph below could not be moved up into place (a line with a line beside it is not moved,
    `_read_lone_lines_in_place`) and the numbers were grouped separately and bunched at the end of the page (Pinned
    by: test_pdf_reading_order.py::TestEquationNumbers). Joined into one line, the equation and its number go into
    place together.
    """
    return [row for row in rows if len(row) == 2 and not any(id(line) in used for line in row)
            and _EQUATION_NUMBER.match(row[1].text.strip()) and not _EQUATION_NUMBER.match(row[0].text.strip())
            and row[1].x0 - row[0].x1 > row[0].height]


def _row_text(row: list[_Line], separator: str) -> str:
    """Join the text of a row's fragments. A fragment starting below the middle of the previous one (a wrapped line of
    a value cell, `_with_wrapped_values`) is joined with a line break — line breaks inside a paragraph are not joined
    with a space (docs/decisions/pdf.md)."""
    text = row[0].text

    for previous, line in zip(row, row[1:], strict=False):
        text += ("\n" if line.top > previous.top + previous.height / 2 else separator) + line.text
    return text


def _from_the_right(row: list[_Line]) -> list[_Line]:
    """The fragments of a row in the order they are read when the row holds Hebrew or Arabic text: those at one height
    from right to left. A fragment starting below the middle of the one before it (`_row_text`) stays after it. A row
    without such text is returned as it is.

    Deliberate: the fragments of a row are joined from left to right, the order of the page, and a label to the right
    of its value or the number to the right of its list item came after it ('البند الأول: مقدمة. 1.'). The order within a
    fragment is that of its text already (`_pdf_bidi._logical`) (Pinned by: test_pdf_right_to_left.py::TestListNumbers)."""
    if not any(_RIGHT_TO_LEFT.search(line.text) for line in row):
        return row
    levels: list[list[_Line]] = [[row[0]]]
    for previous, line in zip(row, row[1:], strict=False):
        if line.top > previous.top + previous.height / 2:
            levels.append([])
        levels[-1].append(line)
    return [line for level in levels for line in sorted(level, key=lambda line: -line.x1)]


def _leader_rows(rows: list[list[_Line]], used: set[int]) -> list[list[_Line]]:
    """Groups made of a line ending in a dot leader (`_LEADER_END`), the short value fragment (page number, amount)
    that ends the row right next to it (within font size × `_LEADER_GAP_RATIO`), and the fragments continuing to the
    left of the leader line within the same distance (item text set apart). Only the same row (`_visual_rows`) and the
    same font size are considered (groups containing a line in `used` are excluded). Without including the item text,
    a table of contents whose leaders are drawn separately was split into two lines, '제1장 서론' and '…… 3'
    (test_dot_leaders_drawn_apart_from_the_titles_stay_on_one_line).

    A one-digit page number in a table of contents is further from the end of the leader than twice the character
    width (pdfminer char_margin), so it was grouped separately, and in the text box flow the numbers alone bunched
    after the items as '…\n\n1\n2\n3', so one could not tell which item each page belonged to. The same happened with
    a right-aligned amount in a price list ('3,000원') (Pinned by:
    test_pdf_toc_and_checkboxes.py::TestDotLeaderPageNumbers). A value close to the leader is already joined by pdfminer.

    A single fragment that includes the page number after the leader ('서론 ……… 1', `_LEADER_TAIL`) is also treated as
    the end fragment, and joining extends to a short (at most the same width) same-size fragment set apart to the left
    within font size × `_LEADER_VALUE_MAX_RATIO` (a chapter/section number column, '제1장', '1.1') — in a table of
    contents whose number column is more than 3 times the font size away from the item text, the numbers alone bunched
    separately (Pinned by: test_pdf_toc_and_checkboxes.py::
    test_section_numbers_set_apart_from_the_titles_of_a_table_of_contents_stay_on_their_lines).
    """
    pairs = []

    for row in rows:
        if len(row) < 2:
            continue
        line, following = row[-2], row[-1]
        size = max(line.size, 1.0)
        if (_LEADER_END.search(line.text) and following.x1 - following.x0 <= size * _LEADER_VALUE_MAX_RATIO
                and abs(line.size - following.size) <= 0.5 and 0 <= following.x0 - line.x1 <= size * _LEADER_GAP_RATIO):
            start = len(row) - 2
        elif _LEADER_TAIL.search(following.text) and not _LEADER_END.search(line.text):
            start, size = len(row) - 1, max(following.size, 1.0)  # Item text, leader and page number in one fragment
        else:
            continue

        # In a table of contents with separately drawn leaders ('제1장 서론' + '……' + '3'), also join the item text
        # continuing closely to the left. Not an entry read whole (the entry of the column before, on a contents page in
        # two columns), nor a long line before an entry of a column of page numbers (`_join_leader_entries`): the line
        # of a column of text beside the contents
        while (start > 0 and 0 <= row[start].x0 - row[start - 1].x1 <= size * _LEADER_GAP_RATIO
               and not _whole_entry(row[start - 1])
               and not (row[start].among_entries and row[start - 1].x1 - row[start - 1].x0 > size * _LEADER_VALUE_MAX_RATIO)):
            start -= 1

        # A chapter/section number column set further apart ('제1장', '1.1') is also joined if short and the same size
        while (start > 0 and 0 <= row[start].x0 - row[start - 1].x1 <= size * _LEADER_VALUE_MAX_RATIO
               and row[start - 1].x1 - row[start - 1].x0 <= size * _LEADER_VALUE_MAX_RATIO
               and abs(row[start - 1].size - size) <= 0.5 and not _LEADER_TAIL.search(row[start - 1].text)):
            start -= 1

        if start < len(row) - 1 and not any(id(piece) in used for piece in row[start:]):
            pairs.append(row[start:])
    return pairs


# The entries of a table of contents with leaders, joined before the tables are looked for (`_join_leader_entries`): how far
# one piece of a leader may stand behind the one before it, in character sizes; how many dots a leader has at least (as
# `_LEADER_END`); how far the size of a dot may be from that of its entry (the dots are set in the font of the text: under an
# entry in bold or in Hangul they measure a tenth or two more or less); and how far below the last entry, or above the first,
# an entry without a leader may stand, in sizes (a chapter is set off by a blank line)
_SPACED_LEADER_GAP = 1.5
_SPACED_LEADER_DOTS = 5
_SPACED_LEADER_SIZES = 1.4
_ENTRY_ROW_STEP = 4.0
# An entry without a leader: how much larger than the entries with leaders it may be set (a part, in a size above the
# chapters); how far above the line with its leader the first line of a long entry stands, in sizes; and how far past the
# highest page of the column the number of a row under the contents may be
_CHAPTER_ROW_LARGER = 1.25
_ENTRY_FIRST_LINE = 1.6
_PAGES_AFTER_THE_LAST = (4, 50)   # four times the highest page and fifty: the references of a paper stand far behind
# How much larger than the entries a line among them is set that is the title of the next list ('List of Tables' in the
# size of a section, 1.44 times the text in LaTeX, or 13pt over 10pt), not the title of a part (1.2 times): larger than
# a chapter may be. And how many lines a column of the page beside the entries has between their rows for each line
# that stands behind one of their numbers (the columns beside the contents of a page in four columns: 2.9 to 36 on
# two real documents; the cells of a table that run over two or three lines, or its rows without a leader: under two)
_LIST_TITLE_LARGER = _CHAPTER_ROW_LARGER
_LINES_OF_A_COLUMN_BESIDE = 2
_MAY_HOLD_A_LEADER = re.compile(r"^\s*\.|\.\s?\.")
# A piece of a leader: dots, and the number of the page a blank behind the last of them ('.75' is a fraction, not a page)
_LEADER_PIECE = re.compile(r"^(\.(?:\s*\.)*)(?:\s+(\S+))?$")

# An entry of a table of contents as `_join_leader_entries` holds it: (its pieces from left to right, the text of the line
# they make, the number of its page). An entry read whole is one piece, the line itself
_ContentsEntry = tuple[list[_Line], str, str]


def _leader_piece(text: str) -> tuple[int, str] | None:
    """(the number of its dots, the number of the page after them or '') of a piece that is nothing but dots of a leader, or
    such dots and the number of the page they lead to ('. . . 57', '. vii'); None for any other piece."""
    match = _LEADER_PIECE.match(text.strip())
    if match is None or (match.group(2) and not _PAGE_LABEL.match(match.group(2))):
        return None
    return match.group(1).count("."), match.group(2) or ""


def _without_leader_dots(text: str) -> tuple[str, int]:
    """The text of an entry without the dots of the leader that were read with it, and how many they were ('Summary . .',
    'Summary.....'). One full stop right behind the last word ends the entry itself and stays ('Physical parameters. . .')."""
    body = text.rstrip(". \t")
    tail = text[len(body):]
    own = 1 if tail[:1] == "." and tail[1:2] != "." else 0
    return body + tail[:own], tail[own:].count(".")


def _join_leader_entries(page: _Page) -> None:
    """Join the pieces of an entry of a table of contents with a leader into one line, 'Entry .......... 12', before the
    tables are looked for: the entry, the dots of its leader where they were read as pieces of their own (written
    without blanks, as pdfminer reads them where they stand close), and the number of its page set apart behind them.

    LaTeX sets the dots of a leader half a size apart, each in a box of its own (`\\@dottedtocline`), which is the very
    distance at which pdfminer starts a new line (`char_margin`): one entry is read whole, the next in forty pieces of
    one dot. The dots of all leaders of a page stand on one grid, so the pieces of two entries line up as the columns of
    a table do, and the entries became a table with a dot in each cell (`_extract_aligned_tables`), or, where the last
    pieces before the number are single dots (no `_LEADER_END`), a paragraph of one dot each with the numbers of the
    pages after them. Where every leader was read whole, the entries, the numbers of their pages and the words of the
    chapters set without a leader were the three columns of a table. The rows of a leader are lines, as a price list's
    (`_leader_rows`), so they are joined before a table can take them.

    - A piece joins the one before it when it is nothing but dots, or dots and a page number a blank behind them
      (`_leader_piece`: '.75' is a price), starts within `_SPACED_LEADER_GAP` sizes behind it and is about as large.
      The first piece is the entry and holds a letter; the leader has `_SPACED_LEADER_DOTS` dots or more and leads to
      the number of a page (`_PAGE_LABEL`), read with its last dots or set behind them as `_leader_rows` takes it
      (`_entries_with_leaders`). The dots of a formula lead to a letter and the blank of a form to nothing.
    - The numbers stand in a column of a table of contents (`_columns_of_pages`, `_contents_column`): three entries
      or more whose numbers end at one edge, the entries read whole in one line among them, that count upwards down
      the page as `_column_of_page_numbers` asks, with nothing beside them in their rows but the contents or the
      other columns of a page in columns, and no rows among them whose dots lead elsewhere. The rows of a table with a
      leader behind its labels, the missing values of a table (a dot in five cells before the last), the sums of a
      balance, the answers of a key ('C', 'V', 'I') and a price list are no such column, and their rows are left as
      they were: joined row by row, the rows that happened to end in a number were lines and the others lost their
      values. A list of one or two entries is taken when the page holds no other dots and no row of labels and
      values stands next to it (`_short_list`).
    - A short piece close before the entry, and the number of its section in a column of its own, are joined as
      `_leader_rows` joins them (`_start_of_the_entry`); a long one is a line of the column of text beside the contents.
    - An entry set without a leader and its number (a chapter: '1 Introduction' and '5') is joined where it stands
      among the entries of a column with a number no smaller than the one above nor larger than the one below, or
      in the rows that follow the column up or down the page (`_ENTRY_ROW_STEP`, no line between) and count on from
      it, when its number ends at the edge of the column (`_PAGE_LABEL_EDGE`; `_entries_without_leaders`), the
      chapters of two columns that stand in one row each with its own (`_rows_of_the_columns`). Left as pieces,
      such rows were the labels and values of a form, or headings with the numbers of their pages after them, once
      the rows around them were lines.

    A row with Hebrew or Arabic letters is left as it is: its entry stands to the right of its leader. A page none of
    whose entries is in pieces is not touched. The lines made are plain ones, as those of `_join_row_fragments` are,
    and the lines among the entries of a column are no headings (`_mark_the_column`)
    (Pinned by: test_pdf_toc_and_checkboxes.py::TestEntriesWithLeadersBeforeTables)."""
    if page.simple or not any(_MAY_HOLD_A_LEADER.search(line.text) for line in page.lines):
        return
    rows = _visual_rows(page.lines)
    found = [entry for row in rows for entry in _entries_with_leaders(row)]
    if not found:
        return
    taken = {id(piece) for pieces, _, _ in found for piece in pieces}
    # the entries read whole, 'Entry . . . . 12' in one line: entries of the page as those in pieces are
    whole = [([line], line.text, number) for line in page.lines if id(line) not in taken and (number := _page_of_a_whole_entry(line))]
    columns = _columns_of_pages([*found, *whole], rows)
    if not any(len(pieces) > 1 for column in columns for pieces, _, _ in column):
        return
    taken = {id(piece) for column in columns for pieces, _, _ in column for piece in pieces}
    parts = _rows_of_the_columns(rows, columns)
    lines = sorted((piece for row in rows for piece in row), key=lambda piece: piece.top)
    for column in columns:
        column += _entries_without_leaders(parts, column, taken, lines)
    order = {id(line): index for index, line in enumerate(page.lines)}
    replaced: dict[int, _Line | None] = {}
    marked: list[list[list[_Line]]] = []
    for column in columns:
        marked.append([])
        for pieces, text, number in column:
            line = pieces[0]
            if len(pieces) > 1:
                line = _Line(top=min(piece.top for piece in pieces), bottom=max(piece.bottom for piece in pieces),
                             x0=pieces[0].x0, x1=pieces[-1].x1, text=text, size=max(piece.size for piece in pieces))
                replaced.update((id(piece), None) for piece in pieces)
                replaced[id(min(pieces, key=lambda piece: order[id(piece)]))] = line
            label = _Line(top=line.top, bottom=line.bottom, x0=line.x1 - 1.0, x1=line.x1, text=number, size=line.size)
            marked[-1].append([line, label])
    page.lines = [replaced.get(id(line), line) for line in page.lines if replaced.get(id(line), line) is not None]
    rows = _visual_rows(page.lines)
    for column in marked:
        _mark_the_column(sorted(column, key=lambda row: row[0].top), page.lines, rows)


def _mark_the_column(column: list[list[_Line]], lines: list[_Line], rows: list[list[_Line]]) -> None:
    """Mark the entries of a column of `_join_leader_entries` ([line, the number of its page], from the top down) as
    lines of a table of contents, and the lines among them as a column of page numbers is marked on a page whose
    leaders were read whole (`_mark_the_entries`: the title of a part, the first line of a long entry), when:

    - the entries are `_PAGE_LABEL_SHARE` of the rows they stand among, as `_column_of_page_numbers` asks, the rows
      that end in the number of a page at their edge counted with them. Three lines with a leader among the text of
      a page are lines, and the heads between them are headings;
    - the line is not set larger than a chapter may be (`_LIST_TITLE_LARGER`): the title of the list of tables
      that follows the contents on its page is a heading, and so is the head of a course on a menu."""
    size = statistics.median(row[0].size for row in column)
    entries = {id(row[0]) for row in column}
    top, bottom = column[0][0].top, column[-1][0].top
    left, right = min(row[0].x0 for row in column), max(row[1].x1 for row in column)
    apart = max(_TABLE_ROW_TOLERANCE, size * _PAGE_LABEL_EDGE)
    among = numbered = 0
    for row in rows:
        inside = [line for line in row if top - 1.0 <= line.top <= bottom + 1.0 and line.x0 < right and line.x1 > left]
        among += bool(inside)
        numbered += bool(inside) and (any(id(line) in entries for line in inside) or bool(
            abs(inside[-1].x1 - right) <= apart and _PAGE_LABEL.match((inside[-1].text.split() or [""])[-1])))
    if numbered < among * _PAGE_LABEL_SHARE:
        for row in column:
            row[0].among_entries = True
        return
    _mark_the_entries(column, lines)
    for line in lines:
        if line.among_entries and id(line) not in entries and line.size > size * _LIST_TITLE_LARGER:
            line.among_entries = False


def _whole_entry(line: _Line) -> bool:
    """Whether a line is an entry with its leader and the number of its page."""
    return bool(_page_of_a_whole_entry(line))


def _page_of_a_whole_entry(line: _Line) -> str:
    """The number of the page of an entry that was read whole with its leader, 'Entry . . . . . 12' in one line; '' for
    any other line."""
    head, _, last = line.text.rstrip().rpartition(" ")
    if line.gone or line.code or not _PAGE_LABEL.match(last):
        return ""
    text, dots = _without_leader_dots(head)
    return last if dots >= _SPACED_LEADER_DOTS and any(char.isalpha() for char in text) else ""


def _entries_with_leaders(row: list[_Line]) -> list[_ContentsEntry]:
    """The entries with a leader of a row that are in pieces (`_join_leader_entries`), from left to right."""
    if len(row) < 2 or any(_RIGHT_TO_LEFT.search(piece.text) or piece.gone or piece.code for piece in row):
        return []
    found: list[_ContentsEntry] = []
    index = floor = 0
    while index < len(row):
        text, dots = _without_leader_dots(row[index].text.strip())
        if _leader_piece(row[index].text) or not any(char.isalpha() for char in text):
            index += 1
            continue
        end, dots, number = _leader_behind(row, index, dots)
        # a leader leads to the number of a page: the dots of a formula lead to a letter, those of a question to its
        # answers and the blank of a form to nothing
        if dots < _SPACED_LEADER_DOTS or not number:
            index += 1
            continue
        start = _start_of_the_entry(row, index, floor)
        before = [piece.text.strip() for piece in row[start:index] if piece.text.strip()]
        found.append((row[start:end + 1], " ".join([*before, text, "." * dots, number]), number))
        index = floor = end + 1
    return found


def _leader_behind(row: list[_Line], index: int, dots: int) -> tuple[int, int, str]:
    """(the index of its last piece, the number of its dots, the number of the page it leads to or '') of the leader
    behind the entry `row[index]`, `dots` of which were read with the entry."""
    entry, end, number = row[index], index, ""
    while end + 1 < len(row) and not number:
        before, piece = row[end], row[end + 1]
        leader = _leader_piece(piece.text)
        if (leader is None or not -1.0 <= piece.x0 - before.x1 <= max(piece.size, 1.0) * _SPACED_LEADER_GAP
                or not entry.size <= piece.size * _SPACED_LEADER_SIZES or not piece.size <= entry.size * _SPACED_LEADER_SIZES):
            break
        dots, number, end = dots + leader[0], leader[1], end + 1
    if number or dots < _SPACED_LEADER_DOTS or end + 1 == len(row):
        return end, dots, number
    last, behind = row[end], row[end + 1]
    if (_PAGE_LABEL.match(behind.text.strip()) and 0 <= behind.x0 - last.x1 <= max(last.size, 1.0) * _LEADER_GAP_RATIO
            and min(entry.size, last.size) * _PAGE_LABEL_SMALLEST <= behind.size <= max(entry.size, last.size) + 0.5):
        return end + 1, dots, behind.text.strip()
    return end, dots, ""


def _start_of_the_entry(row: list[_Line], index: int, floor: int) -> int:
    """The index of the first piece of the entry whose text with its leader is `row[index]`, no piece before `floor`:
    the short pieces close before it and the number of its section in a column of its own, as `_leader_rows` takes
    them. A long piece close before it is a line of the column of text beside the contents, and an entry read whole
    is the entry of the column before."""
    start, size = index, max(row[index].size, 1.0)

    def short(piece: _Line) -> bool:
        return piece.x1 - piece.x0 <= size * _LEADER_VALUE_MAX_RATIO and not _whole_entry(piece)

    while start > floor and 0 <= row[start].x0 - row[start - 1].x1 <= size * _LEADER_GAP_RATIO and short(row[start - 1]):
        start -= 1
    while (start > floor and 0 <= row[start].x0 - row[start - 1].x1 <= size * _LEADER_VALUE_MAX_RATIO and short(row[start - 1])
           and abs(row[start - 1].size - size) <= 0.5 and not _LEADER_TAIL.search(row[start - 1].text)):
        start -= 1
    return start


def _columns_of_pages(entries: list[_ContentsEntry], rows: list[list[_Line]]) -> list[list[_ContentsEntry]]:
    """The entries with leaders of a page as the columns of a table of contents (`_join_leader_entries`), each from the
    top down: the entries whose numbers end at one edge (`_PAGE_LABEL_EDGE`), when they are a column of page numbers
    (`_contents_column`) or, with one or two entries, a short list beside no other dots (`_short_list`). The entries
    of no such column are left out."""
    columns: list[list[_ContentsEntry]] = []
    for entry in sorted(entries, key=lambda entry: entry[0][-1].x1):
        number = entry[0][-1]
        if columns and number.x1 - columns[-1][0][0][-1].x1 <= max(_TABLE_ROW_TOLERANCE, number.size * _PAGE_LABEL_EDGE):
            columns[-1].append(entry)
        else:
            columns.append([entry])
    for column in columns:
        column.sort(key=_top_of_an_entry)
    where = {id(piece): row for row in rows for piece in row}
    held = {id(piece) for column in columns for pieces, _, _ in column for piece in pieces}
    long = [column for column in columns if len(column) >= _PAGE_LABEL_ROWS]
    places = [_place_of_a_column(column) for column in long]
    kept = [column for column, place in zip(long, places, strict=True)
            if _contents_column(column, rows, where, held, [other for other in places if other is not place])]
    # the dots of the page that are no part of a column, nor an entry read whole: beside them, one or two rows that end
    # in a number are rows of the form or of the table those dots belong to
    in_columns = {id(piece) for column in kept for pieces, _, _ in column for piece in pieces}
    loose = {id(piece) for row in rows for piece in row if id(piece) not in in_columns
             and _MAY_HOLD_A_LEADER.search(piece.text) and not (id(piece) in held and _whole_entry(piece))}
    return kept + [column for column in columns if len(column) < _PAGE_LABEL_ROWS and _short_list(column, rows, where, held, places, loose)]


def _place_of_a_column(column: list[_ContentsEntry]) -> tuple[float, float, float, float]:
    """Where the entries of a column stand: from where they start to where their numbers end, and from the first to
    the last."""
    return (min(pieces[0].x0 for pieces, _, _ in column), max(pieces[-1].x1 for pieces, _, _ in column),
            _top_of_an_entry(column[0]), _top_of_an_entry(column[-1]))


def _contents_column(column: list[_ContentsEntry], rows: list[list[_Line]], where: dict[int, list[_Line]], held: set[int],
                     others: list[tuple[float, float, float, float]]) -> bool:
    """Whether three entries with leaders or more whose numbers end at one edge, from the top down, are a column of a
    table of contents. Joined row by row, whatever a leader led to, the rows of tables, forms and price lists that
    happened to end in a number were lines and the rest of their tables was scattered (three independent reviews with
    built pages), so all of this holds:

    - their numbers count upwards, one in `_PAGE_LABEL_ROWS_A_FALL` falling at most, as `_column_of_page_numbers`
      asks (on a long page another list starts under the contents). The sums of a balance and the answers of a key
      ('C', 'V', 'I') fall;
    - nothing stands behind the number of an entry in its row that is no part of the contents (`_beside`): in a
      table with a leader behind its labels the values do ('Oslo', '1 250', a note of ten words), in one row or in
      all. Unless many more lines stand there between the rows of the entries (`_column_beside`): the column of text
      or of code beside the contents of a page in columns;
    - no more than half of the entries have a short piece before them that is no part of the entry: the column
      before the labels of a table (the years before the names of a list of winners);
    - no more rows among them than may fall hold dots that lead to no number of a page at their edge
      (`_other_rows`): the rows of a price list whose price is no whole number ('. 3.50') would lose it once the
      others were lines."""
    pages = [_page_of(number) for _, _, number in column]
    astray = len(column) // _PAGE_LABEL_ROWS_A_FALL
    if sum(before > after for before, after in zip(pages, pages[1:], strict=False)) > astray:
        return False
    sides = [_beside(pieces, where, held, others) for pieces, _, _ in column]
    behind = [piece for pieces, _ in sides for piece in pieces]
    if sum(before for _, before in sides) * 2 > len(column) or (behind and not _column_beside(column, behind, rows, where)):
        return False
    edge = column[0][0][-1]
    apart = max(_TABLE_ROW_TOLERANCE, edge.size * _PAGE_LABEL_EDGE)
    return sum(1 for row in _other_rows(column, rows, held) if any(_MAY_HOLD_A_LEADER.search(piece.text) for piece in row)
               and not (abs(row[-1].x1 - edge.x1) <= apart and _PAGE_LABEL.match((row[-1].text.split() or [""])[-1]))) <= astray


def _column_beside(column: list[_ContentsEntry], behind: list[_Line], rows: list[list[_Line]], where: dict[int, list[_Line]]) -> bool:
    """Whether what stands behind the numbers of a column of entries (`behind`) is a column of the page of its own,
    the text or the code beside the contents: its lines stand at their own step, more than
    `_LINES_OF_A_COLUMN_BESIDE` between the rows of the entries for each that happens to stand behind a number. The
    values of a table stand in its rows, and those that run over a second line, or stand in rows of their own
    between the rows with a leader, are no more than the rows are."""
    left = min(piece.x0 for piece in behind) - 1.0
    top, bottom = _top_of_an_entry(column[0]), _top_of_an_entry(column[-1])
    of_entries = {id(where[id(pieces[-1])]) for pieces, _, _ in column if id(pieces[-1]) in where}
    between = sum(1 for row in rows if id(row) not in of_entries for piece in row if piece.x0 >= left and top < piece.top < bottom)
    return between > len(behind) * _LINES_OF_A_COLUMN_BESIDE


def _short_list(column: list[_ContentsEntry], rows: list[list[_Line]], where: dict[int, list[_Line]], held: set[int],
                others: list[tuple[float, float, float, float]], loose: set[int]) -> bool:
    """Whether one or two entries with leaders whose numbers end at one edge are a list of their own (the list of tables
    of a thesis with two tables, the last entry of the contents on a page of its own): the second counts on from the
    first, nothing stands beside them (`_beside`), their dots stand close (`_leader_set_close`), no row stands
    among them, no row next to them ends in a value where their numbers stand (`_values_next_to`: a running head in
    two parts right over them is such a row too), and the page holds no dots but theirs and those of its columns of
    contents (`loose`): beside the blanks of a form or the rows of a sheet of labels and values, two rows that end
    in a number are rows of that form or sheet."""
    pages = [_page_of(number) for _, _, number in column]
    mine = {id(piece) for pieces, _, _ in column for piece in pieces}
    return (pages == sorted(pages) and len(loose) == sum(piece in loose for piece in mine)
            and all(_leader_set_close(pieces) for pieces, _, _ in column)
            and not any(any(_beside(pieces, where, held, others)) for pieces, _, _ in column)
            and not _other_rows(column, rows, held) and not _values_next_to(column, rows, held))


def _values_next_to(column: list[_ContentsEntry], rows: list[list[_Line]], held: set[int]) -> bool:
    """Whether a row of two pieces or more right above or below a list of one or two entries is a row of labels and
    values as they would be: it starts where the entries start, or ends where their numbers stand, and ends in
    something that is no number of a page nor the end of an entry (in `held`). The rows of a sheet of labels and
    values, two of which have a leader ('Weight in kg . . . . 14' over 'Maker' and 'Nordwerk')."""
    top, bottom = _top_of_an_entry(column[0]), _top_of_an_entry(column[-1])
    first, number = column[0][0][0], column[0][0][-1]
    step, apart = number.size * _ENTRY_ROW_STEP, max(_TABLE_ROW_TOLERANCE, number.size * _PAGE_LABEL_EDGE)
    return any(len(row) > 1 and (top - step <= row[-1].top < top - 1.0 or bottom + 1.0 < row[-1].top <= bottom + step)
               and (abs(row[0].x0 - first.x0) <= apart or (row[-1].x0 < number.x1 + apart and row[-1].x1 > number.x0 - apart))
               and id(row[-1]) not in held and not _PAGE_LABEL.match(row[-1].text.strip()) for row in rows)


def _beside(pieces: list[_Line], where: dict[int, list[_Line]], held: set[int],
            others: list[tuple[float, float, float, float]]) -> tuple[list[_Line], bool]:
    """What stands in the row of an entry and may make it a row of a table: (the pieces behind its number, whether a
    short piece stands before the entry that was not joined to it, `_start_of_the_entry`). No part of the contents
    is such a thing: a piece of an entry (in `held`), or a piece that stands where another column of entries does
    (`others`: the first line of a long entry of the column beside, a chapter of it). Nor is a line of a listing
    (`_Line.code`), or a long line before the entry, a line of the column of text to the left."""
    first, number = pieces[0], pieces[-1]
    size = max(number.size, 1.0)
    behind, before = [], False
    for piece in where.get(id(number), ()):
        if id(piece) in held or piece.code or not piece.text.strip():
            continue
        if any(left - size * _LEADER_VALUE_MAX_RATIO <= piece.x0 and piece.x1 <= right + 1.0
               and top - size * _ENTRY_ROW_STEP <= piece.top <= bottom + 1.0 for left, right, top, bottom in others):
            continue
        if piece.x0 >= number.x1 - 1.0:
            behind.append(piece)
        elif piece.x1 <= first.x0 + 1.0 and piece.x1 - piece.x0 <= size * _LEADER_VALUE_MAX_RATIO:
            before = True
    return behind, before


def _other_rows(column: list[_ContentsEntry], rows: list[list[_Line]], held: set[int]) -> list[list[_Line]]:
    """The rows from the first entry of a column to its last that hold no piece of its entries, each as its pieces
    between where the entries start and where their numbers end. The entries of other columns are no part of them."""
    left, right, top, bottom = _place_of_a_column(column)
    mine = {id(piece) for pieces, _, _ in column for piece in pieces}
    others = []
    for row in rows:
        inside = [piece for piece in row if top - 1.0 <= piece.top <= bottom + 1.0 and piece.x0 < right and piece.x1 > left]
        if inside and not any(id(piece) in mine for piece in inside):
            inside = [piece for piece in inside if id(piece) not in held]
            if inside:
                others.append(inside)
    return others


def _leader_set_close(pieces: list[_Line]) -> bool:
    """Whether the dots of an entry in pieces stand as close as LaTeX sets those of a leader, no farther apart than their
    size: the cells of a narrow table that hold a dot each stand farther."""
    return all(after.x0 - before.x1 <= max(after.size, 1.0) for before, after in zip(pieces, pieces[1:], strict=False)
               if _leader_piece(after.text))


def _top_of_an_entry(entry: _ContentsEntry) -> float:
    return min(piece.top for piece in entry[0])


def _rows_of_the_columns(rows: list[list[_Line]], columns: list[list[_ContentsEntry]]) -> list[list[_Line]]:
    """The rows of a page as its columns of entries hold them (`_entries_without_leaders`): each row without the
    pieces of the entries, cut behind them and behind a number of a page that ends where the numbers of a column
    do. On a page of two columns whose lines are level, the chapter of one column stands in the row of a chapter or
    an entry of the other: read as one row, '1 Introduction', '1', '4 Results' and '91' were no chapter, and the
    two were left without their pages among entries that had theirs. A row that ends in something else is not
    cut: what stands behind the number of a page there is the value of a table."""
    taken = {id(piece) for column in columns for pieces, _, _ in column for piece in pieces}
    edges = [(min(pieces[-1].x1 for pieces, _, _ in column), max(pieces[-1].x1 for pieces, _, _ in column)) for column in columns]

    def ends_a_part(piece: _Line) -> bool:
        apart = max(_TABLE_ROW_TOLERANCE, piece.size * _PAGE_LABEL_EDGE)
        return id(piece) in taken or bool(
            _PAGE_LABEL.match(piece.text.strip()) and any(low - apart <= piece.x1 <= high + apart for low, high in edges))

    parts: list[list[_Line]] = []
    for row in rows:
        if not ends_a_part(row[-1]) or not any(ends_a_part(piece) for piece in row[:-1]):
            parts.append(row)
            continue
        part: list[_Line] = []
        for piece in row:
            if id(piece) not in taken:
                part.append(piece)
            if part and ends_a_part(piece):
                parts.append(part)
                part = []
    return parts


def _entries_without_leaders(rows: list[list[_Line]], column: list[_ContentsEntry], taken: set[int],
                             lines: list[_Line]) -> list[_ContentsEntry]:
    """The entries set without a leader that are joined with the number of their page (`_join_leader_entries`): among
    the entries of a column of page numbers (`_columns_of_pages`), each with a number no smaller than that of the entry
    above it and no larger than that of the entry below, and in the rows that follow the column without a break, up
    and down the page (`_rows_that_follow`). No row set larger than `_CHAPTER_ROW_LARGER` times the entries, and
    under the column only a row in the size of one of its entries or chapters: the head of what stands under the
    contents has a number at the right edge too. `rows` are those of `_rows_of_the_columns`, `lines` the lines of the
    page from the top down. Their pieces are added to `taken`."""
    edges = [pieces[-1].x1 for pieces, _, _ in column]
    size = statistics.median(pieces[-1].size for pieces, _, _ in column)
    placed = [(_top_of_an_entry(entry), _page_of(entry[2])) for entry in column]
    first, last = placed[0], placed[-1]
    rows = sorted((row for row in rows if not any(id(piece) in taken for piece in row) and _entry_without_leader(row, edges)
                   and row[-2].size <= size * _CHAPTER_ROW_LARGER), key=lambda row: row[0].top)
    joined = []
    for row in rows:
        top, page = row[0].top, _page_of(row[-1].text.strip())
        if not first[0] < top < last[0]:
            continue
        at = bisect_left(placed, (top,))
        above, below = placed[at - 1], placed[at]
        # the front matter is counted in roman numerals, and a thesis counts its back matter so too: only two numbers
        # of one kind say which comes first. Where the entry below counts on from a lower number than the one above,
        # another list starts between the two (the list of figures under the contents) and says nothing
        if _falls(above[1], page) or (_falls(page, below[1]) and not _falls(above[1], below[1])):
            continue
        placed.insert(at, (top, page))
        joined.append(row)
    highest = max((page[1] for _, page in placed if page[0]), default=0)
    joined += _rows_that_follow([row for row in reversed(rows) if row[0].top < first[0]], first, column[0][0][0], lines, 0, None)
    # under the last entry only a row of the size of a chapter or an entry of this column: the references, an
    # appendix. The head of what follows the contents has a number at the right edge too ('Results of the year', '24')
    sizes = {round(line.size * 2) for line in [*(row[-2] for row in joined), *(pieces[0] for pieces, _, _ in column)]}
    joined += _rows_that_follow([row for row in rows if row[0].top > last[0]], last, column[-1][0][0], lines, highest, sizes)
    taken.update(id(piece) for row in joined for piece in row)
    return [(row, " ".join(piece.text.strip() for piece in row), row[-1].text.strip()) for row in joined]


def _rows_that_follow(rows: list[list[_Line]], end: tuple[float, tuple[int, int]], entry: _Line, lines: list[_Line],
                      highest: int, sizes: set[int] | None) -> list[list[_Line]]:
    """The first of `rows` (entries set without a leader, in the order they stand away from the column) that follow the
    last entry of a column down the page, or its first entry up the page (`end`: its top and the number of its page;
    `entry`: its first piece): each no farther from the one before than a chapter is set off (`_ENTRY_ROW_STEP`), with
    no line between the two where the row stands (`_line_between`: the head of what stands under the contents),
    and counting on from it, down the page no farther past the highest page of the column than
    `_PAGES_AFTER_THE_LAST` (a year is no page of a document of 400 pages). With `sizes` (those of the entries the
    column has already, with a leader or without, in half points), only a row in one of them.

    The run ends at the first row that does not count on. Where one row was taken before it and that row is set as
    it is, in its size and weight, the two are rows of one kind and neither is taken ('Volume 32' over 'Issue 3'). A
    row of another kind is the running head over the chapters, and two rows or more that count on are chapters
    whatever follows them (the title of a report with its year, set as its chapters are): the chapters are taken.
    `lines` are those of the page from the top down."""
    tops = [line.top for line in lines]
    run: list[list[_Line]] = []
    near, page = end
    for row in rows:
        top, number = row[0].top, _page_of(row[-1].text.strip())
        if (abs(top - near) > row[-1].size * _ENTRY_ROW_STEP or _line_between(row, near, entry, lines, tops)
                or (sizes is not None and not sizes & {round(row[-2].size * 2) + step for step in (-1, 0, 1)})):
            break
        beyond = highest and number[0] and number[1] > highest * _PAGES_AFTER_THE_LAST[0] + _PAGES_AFTER_THE_LAST[1]
        if (_falls(page, number) if top > near else _falls(number, page)) or beyond:
            return [] if len(run) == 1 and _set_alike(row[-2], entry) else run
        run.append(row)
        near, page, entry = top, number, row[-2]
    return run


def _set_alike(line: _Line, other: _Line) -> bool:
    """Whether two lines are set in one size and weight, upright or slanted both."""
    return abs(line.size - other.size) <= 0.5 and line.bold == other.bold and line.italic == other.italic


def _line_between(row: list[_Line], near: float, entry: _Line, lines: list[_Line], tops: list[float]) -> bool:
    """Whether a line of the page stands between a row and the entry it would follow (at `near`), where the row
    stands. Over an entry, a line right above it (`_ENTRY_FIRST_LINE`) that is set as the entry is, in its size and
    weight, is the first line of that entry, which runs over two lines, and no line between; the title of the
    contents is set larger."""
    top, half = row[0].top, row[-1].size / 2
    low, high = min(near, top), max(near, top)
    for line in lines[bisect_right(tops, low + half):bisect_left(tops, high - half)]:
        if line.x0 >= row[-1].x1 or line.x1 <= row[0].x0:
            continue
        if not (top < near and line.top >= near - entry.size * _ENTRY_FIRST_LINE and _set_alike(line, entry)):
            return True
    return False


def _falls(before: tuple[int, int], after: tuple[int, int]) -> bool:
    """Whether the number of a page (`_page_of`) is lower than the one before it, both roman numerals or both digits."""
    return before[0] == after[0] and before[1] > after[1]


def _entry_without_leader(row: list[_Line], edges: list[float]) -> bool:
    """Whether a row is an entry set without a leader and the number of its page, on a page whose numbers behind a
    leader end at `edges`: a pair as `_page_number_columns` takes it, with or without the number of its section in a
    column of its own before it (as `_leader_rows` takes that)."""
    if not 2 <= len(row) <= 3 or any(_RIGHT_TO_LEFT.search(piece.text) or piece.gone or piece.code for piece in row):
        return False
    entry, number = row[-2], row[-1]
    size = max(entry.size, 1.0)
    apart = max(_TABLE_ROW_TOLERANCE, number.size * _PAGE_LABEL_EDGE)
    return bool(_PAGE_LABEL.match(number.text.strip()) and not _PAGE_LABEL.match(entry.text.strip()) and number.x0 > entry.x1
                and entry.size * _PAGE_LABEL_SMALLEST <= number.size <= entry.size + 0.5
                and any(abs(number.x1 - edge) <= apart for edge in edges)
                and (len(row) == 2 or (0 <= entry.x0 - row[0].x1 <= size * _LEADER_VALUE_MAX_RATIO
                                       and row[0].x1 - row[0].x0 <= size * _LEADER_VALUE_MAX_RATIO and abs(row[0].size - size) <= 0.5)))


# The number of a page as a table of contents gives it: digits, or a roman numeral in small or capital letters
_PAGE_LABEL = re.compile(r"^(?:\d{1,4}(?:[-\u2013]\d{1,4})?|[ivxlc]{1,7}|[IVXLC]{1,7})$")   # '12', '12\u201313', 'xiv'
_SHORT_WITH_A_DIGIT = re.compile(r"^(?=\S*\d)\S{1,12}$")
_PAGE_LABEL_ROWS = 3
_PAGE_LABEL_SHARE = 0.4
_PAGE_LABEL_ROWS_A_FALL = 8
_PAGE_LABEL_SMALLEST = 0.6
_PART_TITLE_OUTDENT = 0.1
_PAGE_LABEL_EDGE = 0.5
_PROSE_LOWER_SHARE = 0.3
_PROSE_WIDTH_IN_SIZES = 20.0   # about 40 Latin letters, 20 Korean or Chinese characters: counted in characters, a full line of Korean was short
_PROSE_WIDTH_SHARE = 0.8
_ENDS_IN_A_LEADER = re.compile(r"(?:[.\u00b7_-]\s?){2,}$|[\u2026\u2025]\s?\.{0,3}$")   # looser than `_LEADER_END`: two dots are enough
_ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


def _page_of(label: str) -> tuple[int, int]:
    """(0, n) for a roman numeral and (1, n) for digits: the front matter of a book is numbered in roman numerals and
    comes before its first page."""
    if label[0].isdigit():
        return 1, int(re.split("[-\u2013]", label)[0])   # of a range of pages, the first
    values = [_ROMAN[letter] for letter in label.lower()]
    return 0, sum(-value if value < following else value for value, following in zip(values, [*values[1:], 0], strict=True))


def _page_number_rows(rows: list[list[_Line]], used: set[int]) -> list[list[_Line]]:
    """The [entry, page number] rows of a table of contents set without leaders: the number stands far to the right
    of its entry, and pdfminer reads the numbers as a column of their own, so they came out bunched after the entries
    ('Introduction', 'Section 1.1: …' and then 'v', 'vi', '1', '3', '5') and nobody could tell which page an entry is on.

    The rows of an entry and one page number to its right, no larger than it, are put into columns: numbers that stand over
    one another, however far down the page. A column is joined whole or not at all, since with some numbers left out
    those left over can no longer be matched to their entries even by counting. It is joined when

    - it has `_PAGE_LABEL_ROWS` rows or more, and its numbers all end at one right edge, all start at one left edge
      or all stand about one middle
      (within `_PAGE_LABEL_EDGE` of their size: the side bearings of digits differ);
    - the numbers do not fall from one row to the next, roman numerals before digits (one fall for every
      `_PAGE_LABEL_ROWS_A_FALL` rows is let pass: an entry out of its order, the running foot of the page);
    - no date or sum stands in the column among them: a column of values of another kind;
    - its rows are most of the rows they stand among (`_PAGE_LABEL_SHARE`), and those rows are no running text
      (`_running_text`): the lines of a statute numbered in the margin are no entries.

    Rows with leaders are `_leader_rows`'; rows a line of `used` stands in are left and not counted (Pinned by:
    test_pdf_toc_and_checkboxes.py::TestPageNumbersWithoutLeaders)."""
    return [row for column in _page_number_columns(rows, used) for row in column]


def _page_number_columns(rows: list[list[_Line]], used: set[int]) -> list[list[list[_Line]]]:
    """The columns of `_page_number_rows` that are joined, each from the top down."""
    pairs = [row for row in rows if len(row) == 2 and not any(id(piece) in used for piece in row)
             and _PAGE_LABEL.match(row[1].text.strip()) and not _PAGE_LABEL.match(row[0].text.strip())
             and row[1].x0 > row[0].x1 and row[0].size * _PAGE_LABEL_SMALLEST <= row[1].size <= row[0].size + 0.5]
    pairs.sort(key=lambda row: row[1].x0)
    found: list[list[list[_Line]]] = []
    column: list[list[_Line]] = []
    reach = 0.0
    for row in [*pairs, None]:
        if column and (row is None or row[1].x0 > reach):
            column.sort(key=lambda row: row[0].top)
            if _column_of_page_numbers(column, rows, used):
                found.append(column)
            column = []
        if row is not None:
            reach = max(reach, row[1].x1) if column else row[1].x1
            column.append(row)
    return found


def _column_of_page_numbers(column: list[list[_Line]], rows: list[list[_Line]], used: set[int]) -> bool:
    """Whether the rows of `column`, from the top down, are the entries of a table of contents and their page numbers:
    the conditions of `_page_number_rows`."""
    if len(column) < _PAGE_LABEL_ROWS:
        return False
    apart = max(_TABLE_ROW_TOLERANCE, min(row[1].size for row in column) * _PAGE_LABEL_EDGE)
    astray = len(column) // _PAGE_LABEL_ROWS_A_FALL   # as many rows may stand off the edge as numbers may fall
    if all(_off_the_middle(edges, apart) > astray
           for edges in ([row[1].x1 for row in column], [row[1].x0 for row in column],
                         [(row[1].x0 + row[1].x1) / 2 for row in column])):
        return False
    pages = [_page_of(row[1].text.strip()) for row in column]
    if sum(before > after for before, after in zip(pages, pages[1:], strict=False)) > len(column) // _PAGE_LABEL_ROWS_A_FALL:
        return False
    top, bottom = column[0][0].top, column[-1][0].top
    among = [row for row in rows if top <= row[0].top <= bottom and not any(id(piece) in used for piece in row)]
    low, high = min(row[1].x0 for row in column), max(row[1].x1 for row in column)
    members = {id(row) for row in column}
    others = [row for row in among if id(row) not in members and row[-1].x0 <= high and low <= row[-1].x1]
    if any(len(row) > 1 and _SHORT_WITH_A_DIGIT.match(row[-1].text.strip()) and not _PAGE_LABEL.match(row[-1].text.strip())
           for row in others):
        return False   # a date '17-04-2020', a sum '1,250.00': a real report has the numbers of its paragraphs and their dates there
    # an entry that is no pair is left as it is and is a numbered row: one with its number before it or its leader in
    # pieces, one read with its page number as one line ('1.1 Scalar fields . . . . 11')
    numbered = len(column) + sum(1 for row in others if _PAGE_LABEL.match(row[-1].text.split()[-1] if row[-1].text.split() else ""))
    return numbered >= len(among) * _PAGE_LABEL_SHARE and not _running_text(column, among)


def _off_the_middle(values: list[float], apart: float) -> int:
    """How many of `values` stand more than `apart` from the middle one of them."""
    middle = sorted(values)[len(values) // 2]
    return sum(abs(value - middle) > apart for value in values)


def _running_text(column: list[list[_Line]], among: list[list[_Line]]) -> bool:
    """Whether the rows a column of numbers stands beside are the lines of running text and not entries: a statute, a
    contract or a report with its lines or paragraphs numbered in the margin, whose numbers were written into the
    sentences ('…free of every charge and claim, and the 6'). Never when most of the numbered lines end in a leader.
    Else two signs, either enough:

    - `_PROSE_LOWER_SHARE` of the rows start with a small letter: a sentence runs on from the line before, and an
      entry of a table of contents does not start so;
    - the numbered lines are long (`_PROSE_WIDTH_IN_SIZES` times their size on average) and all about as wide (the narrowest
      `_PROSE_WIDTH_SHARE` of the widest), and do not end in a leader: lines set to one measure."""
    entries = [row[0] for row in column]
    if sum(bool(_ENDS_IN_A_LEADER.search(entry.text.rstrip())) for entry in entries) * 2 > len(entries):
        return False   # entries with their leaders: the second line of a long entry starts with a small letter too
    starts = [row[0].text.lstrip()[:1] for row in among]
    if sum(start.islower() for start in starts) >= len(starts) * _PROSE_LOWER_SHARE:
        return True
    widths = [entry.x1 - entry.x0 for entry in entries]
    return (sum(widths) >= _PROSE_WIDTH_IN_SIZES * sum(entry.size for entry in entries)
            and min(widths) >= max(widths) * _PROSE_WIDTH_SHARE)


class _Gutter(NamedTuple):
    """The gutter of a page of two columns of text: where the left one ends, and the lines (by id) of running text."""

    left: float
    running: frozenset[int]

    def parts(self, row: list[_Line]) -> list[list[_Line]]:
        """The two parts of a row that reaches over the gutter with a line of running text on one side, otherwise none."""
        before = [line for line in row if line.x1 <= self.left]
        behind = [line for line in row if line.x0 > self.left]
        if before and behind and len(before) + len(behind) == len(row) and any(id(line) in self.running for line in row):
            return [before, behind]
        return []


def _gutter_of_text(page: _Page) -> _Gutter:
    """The gutter of the page where it has two columns of text about its middle, otherwise one no row reaches over.

    A legend, the ticks of a chart, a step of an algorithm or the number of an equation stands at the height of a line of
    the other column, and the joins of `_join_row_fragments` made one line of the two: 'Lanzuisi+09 (23) Moreover, the
    redshift distribution …'. Two columns are `_TEXT_COLUMN_LINES` lines of text or more on each side; a line of running
    text has another one right over or under it at its left edge. Deliberate: the rows themselves are not parted for the
    rules that look at them. Parted, they were other rows to the search for labels and values and for rows of a table, and
    headings and price lists of pages that had nothing wrong were lost. Only what is joined is asked (`_Gutter.parts`)
    (Pinned by: test_pdf_rows_within_columns.py)."""
    middle = page.width / 2
    wide = [line for line in page.lines if line.x1 - line.x0 > page.width * _TEXT_LINE_WIDTH]
    sides = ([line for line in wide if line.x1 <= middle + _GUTTER_SLACK], [line for line in wide if line.x0 >= middle - _GUTTER_SLACK])
    if min(map(len, sides)) < _TEXT_COLUMN_LINES:
        return _Gutter(0.0, frozenset())
    running: set[int] = set()
    for side in sides:
        side.sort(key=lambda line: line.top)
        for above, line in pairwise(side):
            if abs(above.x0 - line.x0) <= _TABLE_ROW_TOLERANCE and line.top - above.top <= line.height * 2:
                running.update((id(above), id(line)))
    return _Gutter(max(line.x1 for line in sides[0]) + 1, frozenset(running))


def _put_steps_in_order(page: _Page) -> None:
    """Put the steps of an algorithm in the order they are counted in, with the lines among them, from the top down.

    pdfminer groups the steps by their indent: '5: end if' came before '4: …', and the second line of a step behind the
    last one. `_STEPS_MIN` numbers or more that count up at one edge say where the algorithm is; the lines that start
    left of where most of its steps end are its own. Deliberate: not of where the longest ends. A step that was joined to
    the line of the next column beside it reached over that column, and its text was read into the algorithm
    (Pinned by: test_pdf_algorithm_steps.py)."""
    steps = sorted((line for line in page.lines if _STEP.match(line.text)), key=lambda line: line.top)
    runs: list[list[_Line]] = []
    for line in steps:
        number = int(line.text.partition(":")[0])
        run = next((run for run in runs if int(run[-1].text.partition(":")[0]) + 1 == number
                    and abs(run[-1].x0 - line.x0) <= line.size * _STEP_EDGE
                    and line.top - run[-1].bottom <= line.size * _STEP_APART), None)
        if run is None:
            runs.append([line])
        else:
            run.append(line)
    for run in runs:
        if len(run) < _STEPS_MIN:
            continue
        left, top, bottom = min(line.x0 for line in run), run[0].top, run[-1].bottom
        right = sorted(line.x1 for line in run)[len(run) * 3 // 4]
        held = [line for line in page.lines if left - 1 <= line.x0 <= right and top - 1 <= line.top and line.bottom <= bottom + 1]
        ordered = [line for row in _visual_rows(held) for line in row]
        if ordered == held or len(ordered) != len(held):
            continue
        members = {id(line) for line in held}
        place = next(index for index, line in enumerate(page.lines) if id(line) in members)
        rest = [line for line in page.lines if id(line) not in members]
        page.lines = [*rest[:place], *ordered, *rest[place:]]


def _marker_rows(lines: list[_Line], used: set[int]) -> list[list[_Line]]:
    """The [marker, first line] pairs of a list number or bullet set apart from its item text and the first line of
    that item (excluding lines in `used`).

    A PDF exported by LibreOffice from Word lists (List Number, List Bullet) places the numbers apart from the item
    text, so pdfminer grouped the numbers together, giving '1.\n\n2.\n\n3.\n\n<all the item text>'. The numbers in the
    footnote area behaved the same ('1\n2\n3\n\nK-IFRS …'). The line that starts close to the right of the marker
    (`_LIST_NUMBER`, `_LONE_BULLET`; within `_MARKER_GAP_RATIO` times the line height) at the same height (vertical
    centres differ by at most half the smaller line height) is the first line of that item. A bare number is accepted
    only as a footnote number: the previous or next number sits right above or below at the same left edge
    (`_numbered_in_turn`). If no line starts at the same height as the marker (figure tick labels, a number between
    lines) it is left alone (Pinned by: test_pdf.py::TestListMarkers). Beside Hebrew or Arabic text the marker stands
    to the right of its item, and the line that ends close to its left is the item (Pinned by:
    test_pdf_right_to_left.py::TestListNumbers).

    The number of a step of an algorithm ('7:', `_STEP_NUMBER`) stands as far before its step as the step is indented
    (`_STEP_INDENT_RATIO`). It is taken only where the number before or after it stands right above or below (Pinned by:
    test_pdf_algorithm_steps.py).

    A number shaped like an equation number ('(1)') that ends where the lines of a column of text end is the number of an
    equation of that column, not of the line of the next column beside it (Pinned by:
    test_pdf_reading_order.py::TestEquationNumbersBesideAColumn). The number of a list item seldom stands there: it starts
    its column, and the lines of the column before it end to its left.
    """
    def is_marker(line: _Line) -> bool:
        return bool(_LIST_NUMBER.match(line.text) or _LONE_BULLET.match(line.text) or _BARE_NUMBER.match(line.text)
                    or _STEP_NUMBER.match(line.text))

    # A bold line that is the number of a section may head a title (`_heads_a_title`). It is looked at before the other
    # markers and stays a line like any other when it heads none: as a marker whatever stood beside it, 'IV' and 'XL'
    # were no longer the items of the bullets before them.
    numbers = [line for line in lines if id(line) not in used and not is_marker(line) and _SECTION_NUMBER.match(line.text)
               and (line.bold or "." in line.text)]
    markers = [*numbers, *(line for line in lines if id(line) not in used and is_marker(line))]
    texts = sorted((line for line in lines if id(line) not in used and not is_marker(line)) if markers else (),
                   key=lambda line: line.top)
    tops = [line.top for line in texts]
    ends = sorted(line.x1 for line in texts if line.x1 - line.x0 >= line.height * _COLUMN_EDGE_WIDTH_RATIO)
    found: list[list[_Line]] = []
    taken: set[int] = set()
    heading = {id(line) for line in numbers}
    text_size = _size_of_the_text(lines) if markers else 0.0

    for marker in markers:
        if id(marker) in taken:
            continue
        middle = (marker.top + marker.bottom) / 2
        step = _STEP_NUMBER.match(marker.text) is not None
        # Excludes lines more than 10 times the marker height
        near = texts[bisect_left(tops, middle - marker.height * 6):bisect_right(tops, middle + marker.height)]
        item = min((line for line in near if id(line) not in taken
                    and marker.x1 - 1 <= line.x0 <= marker.x1 + marker.height * (_STEP_INDENT_RATIO if step else _MARKER_GAP_RATIO)
                    and abs((line.top + line.bottom) / 2 - middle) <= min(line.height, marker.height) / 2),
                   key=lambda line: line.x0, default=None)
        if item is not None and _EQUATION_NUMBER.match(marker.text) and (
                bisect_right(ends, marker.x1 + _TABLE_ROW_TOLERANCE) - bisect_left(ends, marker.x1 - _TABLE_ROW_TOLERANCE)
                >= _COLUMN_EDGE_LINES):
            item = None
        if item is None:
            # In text written from right to left the number stands to the right of its item, which ends close to it
            item = max((line for line in near if id(line) not in taken and _RIGHT_TO_LEFT.search(line.text)
                        and marker.x0 - marker.height * _MARKER_GAP_RATIO <= line.x1 <= marker.x0 + 1
                        and abs((line.top + line.bottom) / 2 - middle) <= min(line.height, marker.height) / 2),
                       key=lambda line: line.x1, default=None)
        if item is None or (not _heads_a_title(marker, item, text_size) and (
                id(marker) in heading or (step or _BARE_NUMBER.match(marker.text)) and not _numbered_in_turn(marker, lines))):
            continue
        taken.add(id(marker))
        found.append([marker, item])
        taken.add(id(item))
    return found


def _size_of_the_text(lines: list[_Line]) -> float:
    """The size most of the letters of the lines are set in (to half a point)."""
    letters: dict[float, int] = {}
    for line in lines:
        size = round(line.size * 2) / 2
        letters[size] = letters.get(size, 0) + len(line.text)
    return max(letters, key=lambda size: (letters[size], size), default=0.0)


def _heads_a_title_in_capitals(marker: _Line, item: _Line, text_size: float) -> bool:
    """Whether a number that is not bold heads the title `item`, in capitals and as large as it ('1' and 'INTRODUCTION').

    Papers of several conferences set the titles of their sections in small capitals, larger than the text and not bold.
    pdfminer measures the gap between two letters by the wider one, and 'I' is narrow: of all the titles of such a paper
    '1 INTRODUCTION' alone came apart (Pinned by: test_pdf_headings.py::TestSectionNumberSetApart)."""
    last = marker.text.rstrip(".").rpartition(".")
    if last[1] and (int(last[2]) > _CAPITALS_PART_MAX or last[2].startswith("0")):
        return False
    size = text_size * (_CAPITALS_LARGER if "." not in marker.text else 1.0)
    return (abs(marker.size - item.size) <= 0.1 and marker.size >= size - 0.1 > 0
            and item.x0 - marker.x1 <= marker.height * _CAPITALS_GAP
            and item.text.upper() == item.text and _CAPITALS_WORD.search(item.text) is not None
            and item.text[0].isalpha() and len(item.text) <= _SECTION_TITLE_MAX)


def _heads_a_title(marker: _Line, item: _Line, text_size: float) -> bool:
    """Whether `marker` is the number of a section set a gap before its title `item`: both in bold, the number at the
    size of the title, or a little smaller when it has two parts or more (`_SECTION_NUMBER_SMALLER`), the title short
    and starting like one.

    A book and a paper set the number of a section a tab or an em before its title, with no mark after it: '12
    Conclusion', 'B.4  Instruction Tuning'. pdfminer reads the two as lines of their own, and the number came out as
    a paragraph of its own before a heading that had lost it ('12' and '# Conclusion'), or as a heading of its own
    ('# B.4' and '# Instruction Tuning'): six of the 57 documents with headings of the half of the benchmark that may
    be read. A number with its mark ('3.') was joined already (`_LIST_NUMBER`). Only in bold: a number in the weight
    of the body beside a line is the tick of an axis, a value beside its label, a line number
    (Pinned by: test_pdf_headings.py::TestSectionNumberSetApart). A report sets the number a size or two under its
    title ('4.2.1' at 9pt before 'Location of crossing' at 11pt): held to one size, the number stayed a paragraph
    before each such heading. A number larger than the line beside it is the figure of a chart, and stays. A smaller
    number of one part does too: on 3,939 real PDFs it was the number of a page before the first heading under it
    ('15' and 'Artikel 16') and the figure of a chart as often as the number of a section.

    The title of a section does not always start with a capital: the name of a function or a command ('2.1 sNCA()',
    '4.1 \\rpRead'), a figure ('6.5 5 steps'), a quotation ('2.2 \u201cGenerics for the Masses\u201d'), a word in small
    letters before Korean ones ('3.2 pandas 사용법'). Behind a number of two parts or more such a line is its title when
    it holds a word (`_SECTION_TITLE_OPENS`, `_WORD`): two figures side by side ('381.8' and '256.4') are the values of a
    chart, and behind a number of one part a line that starts small is the rest of a row of figures ('3' and 'per cent
    of the total'). A bar may stand before the title, as one publisher sets it ('2.1 | Study design',
    `_BAR_BEFORE_A_TITLE`). Without bold only a title in capitals has its number (`_heads_a_title_in_capitals`)."""
    if not _SECTION_NUMBER.match(marker.text):
        return False
    if not marker.bold and not item.bold:
        return _heads_a_title_in_capitals(marker, item, text_size)
    title = _BAR_BEFORE_A_TITLE.sub("", item.text.lstrip())
    parts = "." in marker.text
    smaller = item.size * _SECTION_NUMBER_SMALLER if parts else 0.0
    return bool(marker.bold and item.bold
                and -0.5 <= item.size - marker.size <= max(0.5, smaller)
                and title and len(title) <= _SECTION_TITLE_MAX
                and (title[0].isalpha() and title[0] == title[0].upper()
                     or parts and (title[0].isalnum() or title[0] in _SECTION_TITLE_OPENS) and _WORD.search(title)))


def _numbered_in_turn(marker: _Line, lines: list[_Line]) -> bool:
    """Whether a line right above or below the bare number `marker` at the same left edge (within 3 line heights) is,
    or starts with, the previous or next number."""
    number = int(marker.text.rstrip(":"))
    mark = marker.text[len(marker.text.rstrip(":")):]
    neighbors = {f"{number - 1}{mark}", f"{number + 1}{mark}"}
    return any(line is not marker and abs(line.x0 - marker.x0) <= _TABLE_ROW_TOLERANCE
               and abs(line.top - marker.top) <= marker.height * 3 and line.text.partition(" ")[0] in neighbors
               for line in lines)


def _table_like_rows(rows: list[list[_Line]], page_width: float, used: set[int]) -> list[list[list[_Line]]]:
    """Groups of rows that did not become a table but are laid out like one: rows of 3 or more fragments continue at
    row spacing for `_TABLE_MIN_ROWS` rows or more. With only two rows the cells must line up column by column
    (`_aligned_pair`).

    A table that missed the borderless table criteria because one cell is wide was grouped by pdfminer into one text
    box per column and scattered column by column like '번호 1 2 3 … 품명 … 수량 …'. It is not made into a table (the
    conservative criterion stays); each row is only joined into one line. Conditions (the same idea as 'label value'
    in `_join_row_fragments`):
    - The fragments of a row do not overlap and at most one is wide (over the maximum table cell width). Side-by-side
      body columns have two or more wide lines.
    - If the row right above or below the group has a wide line with the same left edge as a wide fragment of the
      group, the group is not joined. That is the body of the neighbouring column continuing above and below (an
      equation and equation number in the left column + a body line in the right column).
    - Below the cell rows, two-fragment 'label | value spanning several cells' rows aligned to the left edges of the
      first two cells of the first row may follow (`_spanning_row`; only when the group starts with a cell row, has
      `_TABLE_MIN_ROWS` rows or more in total, and the cell rows have no wide fragment). The '참석자 | (list of names
      spanning three cells)' row in the head of meeting minutes cut the group and the '일시·참석자·작성자' labels all
      fell to the end of the page (Pinned by: test_pdf_label_value_rows.py::TestLabelGridWithASpanningRow).
    Pinned by: test_pdf.py::TestBorderlessTableWithWideCells.
    """
    max_cell = page_width * _TABLE_CELL_MAX_RATIO

    def is_cells(row: list[_Line]) -> bool:
        return (len(row) >= _TABLE_MIN_COLUMNS and _has_one_wide_cell_at_most(row, max_cell)
                and not any(id(line) in used for line in row))

    def joins(run: list[list[_Line]], row: list[_Line]) -> bool:
        if run and not _near(run, row):
            return False
        if is_cells(row):
            return True
        # Label-value rows only below a grid whose cells are all short — with a row holding a wide fragment (a notice
        # box beside a list) the table-like shape is a coincidence
        return (bool(run) and not any(id(line) in used for line in row) and _spanning_row(row, run[0], max_cell)
                and all(line.x1 - line.x0 <= max_cell for other in run if is_cells(other) for line in other))

    found: list[list[list[_Line]]] = []
    index = 0
    while index < len(rows):
        run: list[list[_Line]] = []
        while index + len(run) < len(rows) and joins(run, rows[index + len(run)]):
            run.append(rows[index + len(run)])
        cells = [row for row in run if is_cells(row)]
        neighbors = [rows[position] for position in (index - 1, index + len(run)) if 0 <= position < len(rows)]
        beyond = {id(rows[position]): rows[position + step] for position, step in ((index - 1, -1), (index + len(run), 1))
                  if 0 <= position < len(rows) and 0 <= position + step < len(rows)}
        if (len(cells) >= _TABLE_MIN_ROWS or len(cells) < len(run) >= _TABLE_MIN_ROWS
                or (len(run) == 2 and _aligned_pair(run, neighbors, max_cell, beyond))):
            wide = [line.x0 for row in run for line in row if line.x1 - line.x0 > max_cell]
            continued = any(line.x1 - line.x0 > max_cell and abs(line.x0 - x0) <= _TABLE_ROW_TOLERANCE
                            for row in neighbors if _near(run, row) for line in row for x0 in wide)
            if not continued and not _is_beside_a_list(run, neighbors, max_cell):
                found.append(run)
        index += max(len(run), 1)
    return found


def _spanning_row(row: list[_Line], first: list[_Line], max_cell: float) -> bool:
    """Whether `row` is a two-fragment 'label | value' row whose left edges align with the first two cells of the
    first row (`first`) of a group of table-like rows (`_table_like_rows`). The label is short and at least two
    characters. The value may span into later cells or fit inside the second cell (a row whose later cells are empty)."""
    if len(row) != 2 or not _is_separate(row):
        return False
    label, value = row
    return (label.x1 - label.x0 <= max_cell and len(label.text.replace(" ", "")) >= 2
            and abs(label.x0 - first[0].x0) <= _TABLE_ROW_TOLERANCE and abs(value.x0 - first[1].x0) <= _TABLE_ROW_TOLERANCE)


def _aligned_pair(run: list[list[_Line]], neighbors: list[list[_Line]], max_cell: float,
                  beyond: dict[int, list[_Line]] | None = None) -> bool:
    """Whether two table-like rows (`run`) line up cell by cell: they have the same number of fragments, all short (at
    most the maximum table cell width), each fragment of the second row matches the fragment at the same position in
    the first row by left edge, right edge or centre, the rows are at least `_PAIR_ROW_GAP_RATIO` times the first
    row's line height apart, and the first cell is not a text column continuing above and below — that is, a row right
    above or below (`neighbors`) is a single fragment with the same left edge as the first cell that ends before the
    second cell, and such a row exists on both sides or continues in the same shape beyond that row (`beyond`,
    neighbouring row id → the row beyond it).
    A short one-line paragraph like that on one side only ('아래 문단.') does not block it — a two-row table with cell
    padding scattered column by column and that paragraph slipped in between the first and second columns (Pinned by:
    test_pdf_round45.py::TestTwoRowTableNextToAShortParagraph).

    A borderless 2-row table ('적용일 | 날짜 | 한도' in an official letter, the last two rows of a financial statement
    carried over to the next page) falls short of the minimum number of table-like rows and scattered column by column
    (Pinned by:
    test_pdf.py::TestBorderlessTableWithWideCells::test_two_aligned_rows_of_short_pieces_are_read_row_by_row).
    With only two rows it is hard to tell them from fragments that happen to sit at the same height, so they are
    joined into rows only when the cells line up column by column (short fragments placed out of line stay as they
    are, Pinned by: test_two_rows_of_short_pieces_out_of_line_are_left_as_read). Labels wrapped onto two lines in each
    of several side-by-side boxes are not joined even though the cells line up, because the rows are only a line
    spacing apart — joining split the two lines of each box (Pinned by:
    test_two_line_labels_of_boxes_side_by_side_are_left_as_read).
    Two lines of the left column of a two-column table of contents and the right-column items beside them also line
    up, but the left column continues above and below (Pinned by:
    test_two_rows_beside_a_column_continuing_above_them_are_left_as_read). If the row above or below has several
    fragments (another row of the table) or is a single fragment placed at the second cell or later (wrapped cell
    text), it does not block.
    Known accepted gap: a 2-row table whose rows touch without cell padding (the default padding of a Word table) is
    still read column by column. Not making it a table is the same as for 3 rows or more (conservative criterion).
    """
    def aligned(upper: _Line, lower: _Line) -> bool:
        return min(abs(upper.x0 - lower.x0), abs(upper.x1 - lower.x1),
                   abs(upper.x0 + upper.x1 - lower.x0 - lower.x1) / 2) <= _TABLE_ROW_TOLERANCE

    first, second = run

    def continues_first_cell(row: list[_Line], reference: list[list[_Line]]) -> bool:
        return (_near(reference, row) and len(row) == 1 and abs(row[0].x0 - first[0].x0) <= _TABLE_ROW_TOLERANCE
                and row[0].x1 < first[1].x0)

    gap = min(line.top for line in second) - max(line.bottom for line in first)
    column = [row for row in neighbors if continues_first_cell(row, run)]
    beyond = beyond or {}
    return (len(first) == len(second) and gap >= max(line.height for line in first) * _PAIR_ROW_GAP_RATIO
            and all(line.x1 - line.x0 <= max_cell for line in (*first, *second))
            and all(aligned(upper, lower) for upper, lower in zip(first, second, strict=True))
            and not (len(column) == 2 or any(id(row) in beyond and continues_first_cell(beyond[id(row)], [row])
                                             for row in column)))


def _is_beside_a_list(run: list[list[_Line]], neighbors: list[list[list[_Line]]], max_cell: float) -> bool:
    """Whether a group of table-like rows (`run`) is a box placed beside a list: the rows right above and below the
    group both continue, without a wide fragment, at the same left edges as the narrow fragments of the group (the
    list continues outside the group and only the wide fragments are at the group's height).

    A notice box placed beside a few rows of a '제N조 제목' (Article N, title) list became the third fragment of those
    rows and slipped in line by line between the list rows, like '제2조 정의 이 규정은 2026년…' (Pinned by:
    test_pdf.py::TestBorderlessTableWithWideCells::
    test_side_note_beside_part_of_a_two_column_list_is_not_joined_into_its_rows). Looking at only one of above/below
    would catch a table with a total row ('합계 … 금액') attached below, so both sides are checked. A group that is
    caught is left in pdfminer's flow as before (`_table_like_rows` did not exist).
    """
    narrow = [line.x0 for row in run for line in row if line.x1 - line.x0 <= max_cell]

    def continues_list(row: list[_Line]) -> bool:
        return (len(row) >= 2 and _near(run, row) and all(line.x1 - line.x0 <= max_cell for line in row)
                and all(any(abs(line.x0 - x0) <= _TABLE_ROW_TOLERANCE for x0 in narrow) for line in row))

    return len(neighbors) == 2 and all(continues_list(row) for row in neighbors)
