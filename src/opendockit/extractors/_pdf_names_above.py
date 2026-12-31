"""The names of the columns that the search for aligned rows left over a table without a grid, whose first row is then a row of
values, and the parts of such a table under titles of their own, which have no names at all.
"""

from collections.abc import Collection
from itertools import pairwise
import re
import statistics

from opendockit._compat import sum
from opendockit.extractors._pdf_banded_tables import _append_rows, _has_uprights
from opendockit.extractors._pdf_continued_tables import _same_columns
from opendockit.extractors._pdf_group_headers import _NOTE, _PAST_THE_SIDE, _RULE_SLACK, _YEAR_OR_DATE, _is_amount, _repeated, _rows_above
from opendockit.extractors._pdf_header_bands import _LARGER_THAN_THE_TABLE, _OVER_A_TABLE, _is_over, _joined, _names_of, _Piece, _put_on_top, _text_of
from opendockit.extractors._pdf_model import _Line, _original_lines_of, _Page, _Table
from opendockit.extractors._pdf_outline import _SECTION_NUMBER, _squeezed
from opendockit.extractors._pdf_rows_above import _NOT_MEANINGFUL, _with_the_rows_above
from opendockit.markdown import render_table


_CLOCK_OR_DAY = re.compile(r"\d\s?[ap]\.?m\b|^\d{1,2}\.\s?\d{1,2}\.\s?\d{2,4}$"
                           r"|^\d{1,2}\.?\s(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", re.IGNORECASE)
# A row over the names goes on in them when it stands nearer than this share of its height.
_LINE_GAP = 0.8
# How far (pt) a side or the middle of a name is from that of its column at most.
_OFF = 5.0
# How far (pt) a name is from the column it stands beside at most, in a row that names every column.
_BESIDE_ITS_COLUMN = 12.0
# The same of two lines of one name.
_SAME_PLACE = 2.0
# Two lines this near (pt) in height are level.
_LEVEL = 1.0
# Two lines stand beside each other when they share this much of their height.
_BESIDE = 0.2
# Numbers in equal steps are the names of columns when there are this many.
_COUNTED_MIN = 4
# The characters of the name of a column at most, all its lines together.
_NAME_MAX = 90
# A line that is no title of the rows under it: a sentence, a mark of a list, a note, a page number, an address, a part of a document.
_NO_TITLE = re.compile(r"[.\u3002]$|^\W|^(?!(?:19|20)\d\d\s)\d+(?:\.\d+)*[.)]?\s|=|www\.|://|^(?i:page|see|schedule|appendix|annex)\b")
_ENDS_A_SENTENCE = re.compile(r"[.\u3002]$")
_NUMBERED = re.compile(r"(?!(?:19|20)\d\d\s)\d+(?:\.\d+)*[.)]?\s+\D")
# What a table says of all its values over its right side: their unit, that nobody audited them, a date, the page.
_IS_A_NOTE = re.compile(r"^[(\[\uff08].*[)\]\uff09]$|[:\uff1a]\s*\S|^(?i:un)?(?i:audited)$|^(?i:page|p\.)\s?\d|^\d{1,2}\.?\s\w+\.?\s\d{2,4}$"
                        r"|^\w+\s\d{1,2},\s\d{4}$|^\d{1,4}[./-]\d{1,2}[./-]\d{1,4}$|^(?i:in\s)?(?:[$\u20ac\u00a3\u00a5\u20a9]|(?:US|EUR|USD|GBP|KRW|JPY|CNY|CHF)\b)"
                        r"|(?i:\b(?:thousands?|millions?|billions?)$)|^(?:\ub2e8\uc704|\u5358\u4f4d|\u5355\u4f4d|\u55ae\u4f4d)")
_UNIT = re.compile(r"\(?(?i:(?:amounts |dollars |[$\u20ac\u00a3\u00a5] )?in )(?i:\w+ )?(?i:thousands|millions|billions)\b[^()]*\)?")
# The number in a cell that steps up from cell to cell where the cells are names ('36 | 37 | 38', '1st | 2nd', '10 mm | 20 mm').
_STEP = re.compile(r"\(?(\d+(?:[.,]\d+)?)(?:st|nd|rd|th|\)|\s?[A-Za-z%]{1,2})?$")
# A text this near (line heights) to the side of two parts is of their table.
_BESIDE_THE_TABLE = 4.0
# A name set with its words or letters apart has none longer than this.
_WORD_MAX = 20
# The titles between two parts of a table at most, and how far (line heights) one line stands from the next.
_TITLES_MAX = 3
_TITLE_GAP = 4.0
# Two titles of one kind differ less than this in size; over a table without names, where nothing else tells, than the second.
_SAME_SIZE = 0.5
_OTHER_SIZE = 1.5


def _join_names_above(page: _Page, stated: Collection[str] = ()) -> bool:
    """Put the names that stand over the columns of a table without a grid into it, where it begins with a row of values, and
    the parts of the table that follow under titles of their own.

    A name set in two lines, over a column of amounts wider than it or with a unit under it lines up with no cell: the search
    began with the first row of values, which became the header, and the names came out as paragraphs over the table. A
    title within a statement ('Liabilities') ended the table, and the part under it began with values again. Returns whether a
    table got names. A title of the outline on the page (`stated`) stays a heading.
    Pinned by: test_pdf_names_above.py
    """
    if page.simple:
        return False
    named = False
    for table in page.tables:
        if _begins_with_values(table) or _begins_with_a_row_like_the_next(table):
            found = _names_over(page, table, stated) or _names_over_the_rows_above(page, table, stated)
            if found is not None and _is_under_names(table.rows[0], found[1]) and (
                    _is_of_values(table.rows[0]) or _are_names_over_texts(table, *found[:2])):
                _put_names(page, table, *found)
                named = True
        elif _is_plain(table) and not table.merges and _has_names(table) and _is_of_values(table.rows[1]):
            named = _put_the_upper_lines(page, table, stated) or named
    _join_parts_under_titles(page, stated)
    return named


def _names_over_the_rows_above(page: _Page, table: _Table, stated: Collection[str]) -> tuple[list[str], list[_Line], list[_Line]] | None:
    """`_names_over` for a table whose first rows were left over it, which it gets when they have the names over them."""
    more = _with_the_rows_above(page, table)
    if more is None:
        return None
    whole, taken, titles = more
    if _are_stated(titles, stated) or not all(_says_of_rows(line.text.strip()) for line in titles):
        return None
    found = _names_over(page, whole, stated)
    if found is None or not _is_under_names(whole.rows[0], found[1]):  # asked before anything is taken from the page
        return None
    table.rows, table.lines, table.spans, table.x0, table.top = whole.rows, whole.lines, whole.spans, whole.x0, whole.top
    _take(page, taken)
    return found


def _is_under_names(row: list[str], band: list[_Line]) -> bool:
    """Whether the first row is one of values under the names. Over the days of a week, which step up, stand the names of its days,
    or in several lines the week before."""
    return any(map(str.isalpha, row[0])) or not _steps_up(row) or _are_level(band)


def _is_plain(table: _Table) -> bool:
    """Whether a table was found by its aligned rows and nothing else is known of it."""
    return (len(table.spans) > 2 and len(table.lines) > 1 and len(table.lines) == len(table.rows) and all(table.lines)
            and all(len(row) == len(table.spans) for row in table.rows)
            and not (table.formula or table.cells or table.authors or table.stated or table.continued))


def _begins_with_values(table: _Table) -> bool:
    """Whether the first row of a table is one of values: an amount in two columns or more, nothing else but in the first."""
    return _is_plain(table) and not table.merges and _is_of_values(table.rows[0])


def _begins_with_a_row_like_the_next(table: _Table) -> bool:
    """Whether the first row of a table with texts among its values is a row of it as the second is, and none of names."""
    return _is_plain(table) and not table.merges and _goes_on_in_kind(table.rows[1:2], table.rows[0])


def _are_names_over_texts(table: _Table, header: list[str], band: list[_Line]) -> bool:
    """Whether what was found over a table with texts is names: none of them an amount, as in a row of the table that lines up with no
    other, and no longer text beside the name of the first column, as the text of the column of the page next to it."""
    first = sorted((line for line in band if line.x1 < table.spans[1][0]), key=lambda line: line.x0)
    return not any(map(_is_amount, header[1:])) and not any(
        _side_by_side([one], [other]) and max(len(one.text), len(other.text)) > _WORD_MAX for one, other in pairwise(first))


def _goes_on_in_kind(rows: list[list[str]], row: list[str]) -> bool:
    """Whether a row may be the next of these rows: a name, an amount under an amount, and no amount under a text or a text under an
    amount. A row of names is none, nor one of numbers that name columns, nor one that leaves more than half of them empty."""
    if not row[0] or row == rows[0] or _steps_up(row) or sum(not cell for cell in row) * 2 > len(row):
        return False
    pairs = [(_is_amount(above), _is_amount(cell)) for above, cell in zip(rows[-1][1:], row[1:], strict=True) if above and cell]
    return (True, True) in pairs and all(above == below for above, below in pairs)


def _is_of_values(row: list[str]) -> bool:
    values = [cell for cell in row[1:] if cell]
    return len(values) > 1 and all(map(_is_amount, values))


def _names_over(page: _Page, table: _Table, stated: Collection[str]) -> tuple[list[str], list[_Line], list[_Line]] | None:
    """The names of the columns in the rows of lines right above the table, the lines they were read from and the titles between
    them and the table; None unless every column but the first gets one, and each piece stands over one column. A row may name the
    columns in turn; what is found without that is not lost when a line over such a row speaks against it."""
    return _read_names_over(page, table, stated, True) or _read_names_over(page, table, stated, False)


def _read_names_over(page: _Page, table: _Table, stated: Collection[str], in_turn: bool) -> tuple[list[str], list[_Line], list[_Line]] | None:
    rows = _rows_above(page, table, wide_last=True)
    titles: list[_Line] = []
    while (len(rows) > 1 and _is_title(table, rows[-1]) and not _ENDS_A_SENTENCE.search(rows[-1][0].text.strip())
           and not _is_of_the_names(page, rows[-1][0], rows[-2], titles[0].top if titles else table.top)):
        titles.insert(0, rows.pop()[0])
    unit = rows.pop() if len(rows) > 1 and _is_the_unit_of_all(table, rows[-1]) else []
    names: list[list[_Piece]] = [[] for _ in table.spans]
    band: list[_Line] = []
    left_out: list[_Line] = []
    noted = False
    loose = False  # whether names stand where one alone would not be taken for that of its column
    for index in range(len(rows) - 1, -1, -1):
        row = rows[index]
        pieces = [piece for line in row for piece in _pieces_of(table, line)]
        columns = [_column_under(table, piece) for piece in pieces]
        if in_turn and None in columns and (found := _columns_in_turn(table, pieces) or _columns_of_the_names_under(names, pieces)):
            if not loose and all(names[1:]) and not _covers(names, found) and (
                    _may_name_groups(names, found, pieces) or not _goes_on_in_the_names(names, found, pieces, row, band)):
                break  # the names under it were found without these rules, and stay
            columns, loose = found, True
        of_values = _is_a_row_of_the_table(pieces, columns) or sum(_is_amount(_text_of(piece)) for piece in pieces) * 2 > len(pieces)
        counted = _count_the_columns(names, columns, pieces) and not (index and _names_every_column(table, rows[index - 1]))
        loose = loose or counted  # a text in the middle over all of them is their title ('Months of development')
        if (None in columns or of_values and not counted
                or not any(columns) and not any(_side_by_side(row, other) for other in rows[max(index - 1, 0):index + 2] if other is not row)):
            break
        if set(columns) == {0} and any(_is_a_heading(_text_of(piece), stated) for piece in pieces):
            left_out += row  # beside the names
            continue
        if all(names[1:]) and not _covers(names, columns):
            named = [(column, _text_of(piece)) for column, piece in zip(columns, pieces, strict=True) if column]
            if len(named) == 1 and _IS_A_NOTE.search(named[0][1]):
                if named[0][0] < len(names) - 1:
                    return None  # over a column within the table: of the column or of all the values
                left_out += row
                noted = True
                break
            ruled = _columns_under_a_rule_of(page, table, pieces, row, band)
            if len(pieces) == 1 and (loose and _is_a_title_of_all(names, pieces[0]) or ruled == len(names) - 1):
                left_out += row
                break
            if ruled > 1:  # the title of a group, that is over its middle name alone: without it the names must differ
                if len({" ".join(map(_text_of, name)) for name in names[1:]}) < len(names) - 1:
                    return None
                left_out += row
                break
            if loose and _may_name_groups(names, columns, pieces) or not _goes_on_in_the_names(names, columns, pieces, row, band):
                return None  # half a name is worse than none
        if _are_names_of_two_columns(columns, pieces, row[0].height):
            return None
        # each before the lines under it: the last of the row first, where several stand over one column (a name with its letters apart)
        for column, piece in sorted(zip(columns, pieces, strict=True), key=lambda named: named[1][0][0], reverse=True):
            names[column or 0].insert(0, piece)
        band = [*row, *band]
    if not all(names[1:]) or _goes_on_above(page, table, names if loose else None, band, left_out):
        return None
    if _are_stated(titles, stated) or any(line.top >= min(name.top for name in band) for line in left_out):
        return None  # a heading beside the names, lower than they begin, would come after the table that has them
    header = [unit[0].text.strip() if unit else "", *[""] * (len(names) - 1)]
    band += unit
    for column, pieces in enumerate(names):
        for piece in pieces:
            header[column] = _joined(header[column], _text_of(piece))
    if all(name.startswith("(") and name.endswith(")") for name in header[1:]) or noted and header[-1] in header[1:-1]:
        return None  # the units of names that were not found, or what sets the last column apart from another ('EUR' over a year said twice)
    return (header, band, titles) if all(len(name) <= _NAME_MAX for name in header) else None


def _is_a_row_of_the_table(pieces: list[_Piece], columns: list[int | None]) -> bool:
    """Whether a row over the table has a label and nothing but amounts, however few ('Closing | 4,071'): it is no line of the names.
    A text beside the numbers ('Fund | 1 yr | 5 yr | Since launch') or a letter in each of them ('Dose | 5 mg') makes them names."""
    values = [_text_of(piece) for column, piece in zip(columns, pieces, strict=True) if column]
    return (0 in columns and all(_is_amount(value) or _NOT_MEANINGFUL.fullmatch(value) for value in values)
            and any(any(map(str.isdigit, value)) and not any(map(str.isalpha, value)) for value in values))


def _count_the_columns(names: list[list[_Piece]], columns: list[int | None], pieces: list[_Piece]) -> bool:
    """Whether the numbers of a row name the columns, each over its own and as much over the last ('12 | 24 | 36 | 48' months): no row of
    values is so. Four at least, one for every column but the first.
    Pinned by: test_pdf_names_above.py::test_numbers_in_equal_steps_are_names
    """
    named = sorted((column, _text_of(piece)) for column, piece in zip(columns, pieces, strict=True) if column)
    if len(named) < _COUNTED_MIN or [column for column, _ in named] != list(range(1, len(names))) or not all(text.isdecimal() for _, text in named):
        return False
    steps = {int(after) - int(before) for (_, before), (_, after) in pairwise(named)}
    return len(steps) == 1 and min(steps) > 0


def _names_every_column(table: _Table, row: list[_Line]) -> bool:
    """Whether a row has a text over each column but the first: the numbers under it are values, however even their steps."""
    columns = [_column_under(table, piece) for line in row for piece in _pieces_of(table, line)]
    return set(columns) >= set(range(1, len(table.spans)))


def _covers(names: list[list[_Piece]], columns: list[int | None]) -> bool:
    return set(columns) >= set(range(1, len(names)))


def _goes_on_in_the_names(names: list[list[_Piece]], columns: list[int | None], pieces: list[_Piece], row: list[_Line], band: list[_Line]) -> bool:
    """Whether a row over some of the names, when every column has one, is their upper line: it stands near, and each piece begins
    where the piece under it begins, has the same middle, or, when there are several, ends where it ends."""
    if min(line.top for line in band) - max(line.bottom for line in row) >= row[0].height * _LINE_GAP:
        return False
    several = sum(bool(column) for column in columns) > 1
    for column, piece in zip(columns, pieces, strict=True):
        under = names[column or 0][:1]
        if column == 0 and not under and _side_by_side(row, band):
            continue  # the name of the first column, at the middle of the two lines of the others
        if not under:
            return False
        (start, end), (low, high) = (piece[0][0], piece[-1][1]), (under[0][0][0], under[0][-1][1])
        if min(abs(start - low), abs(start + end - low - high) / 2, abs(end - high) if several else _SAME_PLACE + 1) > _SAME_PLACE:
            return False
    return True


def _are_names_of_two_columns(columns: list[int | None], pieces: list[_Piece], height: float) -> bool:
    """Whether two texts of one row stand over one column but the first, further apart than the words of a name: one of them is that of a
    column without a value, which was not found ('Note | 2024' over amounts alone).
    Pinned by: test_pdf_names_over_cells.py::test_the_name_of_an_empty_column_is_not_joined_to_the_next
    """
    placed = sorted((column, piece[0][0], piece[-1][1]) for column, piece in zip(columns, pieces, strict=True) if column)
    return any(column == other and start - end > height for (column, _, end), (other, start, _) in pairwise(placed))


def _columns_under_a_rule_of(page: _Page, table: _Table, pieces: list[_Piece], row: list[_Line], band: list[_Line]) -> int:
    """The most columns but the first that one rule between a row and the names under it runs over, with one piece of the row alone on it:
    that is said of all of them, though it may stand over the middle name alone.
    Pinned by: test_pdf_names_over_cells.py::test_a_title_over_a_rule_over_all_names_is_no_part_of_the_middle_one
    """
    bottom, top = max(line.bottom for line in row), min(line.top for line in band)
    return max((sum(left < (low + high) / 2 < right for low, high in table.spans[1:]) for y, left, right in page.rules
                if bottom - _RULE_SLACK <= y <= top + _RULE_SLACK
                and sum(piece[0][0] < right and piece[-1][1] > left for piece in pieces) == 1), default=0)


def _names_under(names: list[list[_Piece]], piece: _Piece) -> int:
    return sum(bool(name) and name[0][0][0] < piece[-1][1] and name[0][-1][1] > piece[0][0] for name in names[1:])


def _is_a_title_of_all(names: list[list[_Piece]], piece: _Piece) -> bool:
    """Whether a text over the names is said of all of them, or of all but the first (a total before its parts): it stands in their
    middle, over three names or more. Over one name alone it may be the upper line of that, unless it is a year, and over one
    that begins with a small letter it is ('Number of employees at' over 'year end')."""
    middle = piece[0][0] + piece[-1][1]
    if any(name and 2 * name[0][0][0] < middle < 2 * name[0][-1][1] and _text_of(name[0])[:1].islower() for name in names[1:]):
        return False
    return ((_names_under(names, piece) > 1 or bool(_YEAR_OR_DATE.match(_text_of(piece))))
            and any(len(names) - first > 2 and abs(middle - names[first][0][0][0] - names[-1][0][-1][1]) / 2 <= _OFF for first in (1, 2)))


def _may_name_groups(names: list[list[_Piece]], columns: list[int | None], pieces: list[_Piece]) -> bool:
    """Whether one of the texts over some of the names may be that of a group of columns: it is over two names, or over one between
    two that no text is over, or the names without a text say the same twice ('Actual | Budget | Actual | Budget'). One said over
    every second name ('As a share of') is of these, and one over a name that alone begins with a small letter is its upper line. So are
    two in the middle of names with one name between them ('Greater' over 'China', 'Rest of' over 'Asia Pacific'): as groups both would
    have that name.
    Pinned by: test_pdf_names_above.py::test_two_upper_lines_with_one_name_between_them_are_no_groups
    """
    small = [bool(name) and _text_of(name[0])[:1].islower() for name in names]
    texts = {column: _text_of(piece) for column, piece in zip(columns, pieces, strict=True) if column}
    centred = {column for column, piece in zip(columns, pieces, strict=True) if column and _is_centred_over(names[column][:1], piece)}
    others = [" ".join(map(_text_of, names[column])) for column in range(1, len(names)) if column not in texts]
    return (any(_names_under(names, piece) > 1 for piece in pieces) or len(set(others)) < len(others)
            or any(1 < column < len(names) - 1 and column - 1 not in texts and column + 1 not in texts
                   and text not in (texts.get(column - 2), texts.get(column + 2)) and not {column, column + 2} <= centred
                   and not {column - 2, column} <= centred and small[column - 1:column + 2] != [False, True, False]
                   for column, text in texts.items()))


def _is_centred_over(under: list[_Piece], piece: _Piece) -> bool:
    """Whether a text has the middle of the one under it and neither of its sides: one that shares a side may begin a group there."""
    if not under:
        return False
    (start, end), (low, high) = (piece[0][0], piece[-1][1]), (under[0][0][0], under[0][-1][1])
    return abs(start + end - low - high) / 2 <= _SAME_PLACE < min(abs(start - low), abs(end - high))


def _pieces_of(table: _Table, line: _Line) -> list[_Piece]:
    """The names a line says. One name said several times ('September 30, September 30,') is as many: where its words stand is
    kept for a line under a rule alone, and each is taken to be as wide as the others."""
    pieces = [part for piece in _names_of(line) for part in _repeated(table, piece)]
    words = line.text.split()
    if len(pieces) > 1 or line.words:
        return pieces
    for times in range(len(words) // 2, 1, -1) if len(words) > 3 else ():
        length = len(words) // times
        if words == words[:length] * times:
            width = (line.x1 - line.x0) / times
            return [[(line.x0 + width * place, line.x0 + width * (place + 1), " ".join(words[:length]))] for place in range(times)]
    return pieces


def _is_title(table: _Table, row: list[_Line]) -> bool:
    """Whether a row of lines is one short text within the first column: the title of the rows under it."""
    return (len(row) == 1 and len(_names_of(row[0])) == 1 and row[0].x0 <= table.spans[0][0] + _PAST_THE_SIDE
            and row[0].x1 < table.spans[1][0] and not _OVER_A_TABLE.match(row[0].text))


def _is_the_unit_of_all(table: _Table, row: list[_Line]) -> bool:
    """Whether a row of lines under the names is the unit of all the values ('(in millions)'), in their middle and over no column alone.
    Pinned by: test_pdf_names_above.py::test_the_unit_under_the_names_is_said_of_the_table
    """
    line = row[0]
    return (len(row) == 1 and bool(_UNIT.fullmatch(line.text.strip()))
            and abs(line.x0 + line.x1 - table.spans[1][0] - table.spans[-1][1]) / 2 <= (table.spans[-1][1] - table.spans[1][0]) / 4
            and _column_under(table, [(line.x0, line.x1, line.text)]) is None)


def _is_a_title_of_rows(table: _Table, line: _Line, size: float) -> bool:
    """Whether a line right over a part of a table, whose text has this size, may be the title of its rows."""
    return ((_is_title(table, [line]) or _is_in_the_middle_of_the_names(table, line)) and _says_of_rows(line.text.strip())
            and line.size <= size * _LARGER_THAN_THE_TABLE and not (line.gone or line.code))


def _is_in_the_middle_of_the_names(table: _Table, line: _Line) -> bool:
    """Whether a line is one text in the middle of the first column, where a statement sets the titles of its sections."""
    start, end = table.spans[0]
    return (len(_names_of(line)) == 1 and line.x0 >= start - _RULE_SLACK and line.x1 < table.spans[1][0] and line.text.isupper()
            and not _OVER_A_TABLE.match(line.text) and (line.x0 + line.x1) / 2 < max(end, (start + table.spans[1][0]) / 2))


def _says_of_rows(text: str) -> bool:
    """Whether a text between two tables may be a title of rows: no sentence or its end, note, number, date or numbered heading."""
    return not (_is_amount(text) or _NO_TITLE.search(text) or _NOTE.search(text) or _IS_A_NOTE.search(text)
                or text[:1].islower() and not text.endswith(":"))


def _is_a_heading(text: str, stated: Collection[str]) -> bool:
    return bool(_NUMBERED.match(text)) or _is_stated(text, stated)


def _is_stated(text: str, stated: Collection[str]) -> bool:
    """Whether a text is a title of the outline, which may give it without the number of its section ('B. Costs')."""
    number = _SECTION_NUMBER.match(text)
    return _squeezed(text) in stated or number is not None and _squeezed(text[number.end():]) in stated


def _are_stated(titles: list[_Line], stated: Collection[str]) -> bool:
    """Whether a title of the outline is among the lines, on one of them or on several."""
    return bool(stated) and any(_is_stated(" ".join(line.text.strip() for line in titles[first:last]), stated)
                                for first in range(len(titles)) for last in range(first + 1, len(titles) + 1))


def _is_of_the_names(page: _Page, line: _Line, over: list[_Line], below: float) -> bool:
    """Whether a text over the first column is the name of that column and no title under the names: it stands beside them, or
    over the rule under them."""
    return _side_by_side([line], over) or any(
        line.bottom - _RULE_SLACK <= y <= below + _RULE_SLACK and left < line.x1 and right > line.x0 for y, left, right in page.rules)


def _are_level(lines: list[_Line]) -> bool:
    return max(line.top for line in lines) - min(line.top for line in lines) < _LEVEL


def _side_by_side(row: list[_Line], other: list[_Line]) -> bool:
    return any(min(line.bottom, beside.bottom) - max(line.top, beside.top) > line.height * _BESIDE for line in row for beside in other)


def _column_under(table: _Table, piece: _Piece) -> int | None:
    """The one column a piece of a name stands over; None when it is over several or over none, or stands beside the middle of the
    column with neither side in line: the name of a group over a gap between two columns."""
    over = [index for index, span in enumerate(table.spans) if _is_over(span, piece)]
    if len(over) != 1:
        return None
    (low, high), start, end = table.spans[over[0]], piece[0][0], piece[-1][1]
    inside = start <= low + _OFF and end >= high - _OFF or start >= low - _OFF and end <= high + _OFF
    return over[0] if inside or min(abs(start - low), abs(end - high), abs(start + end - low - high) / 2) <= _OFF else None


def _columns_in_turn(table: _Table, pieces: list[_Piece]) -> list[int | None] | None:
    """The columns of the names of a row that says one for each column but the first, which may have one too: from left to right,
    each over its column or beside it, and over no other. Names set in the middle of a column wider than its amounts stand
    further from these than `_column_under` allows for one name alone."""
    missing = len(table.spans) - len(pieces)
    if missing not in (0, 1) or [piece[0][0] for piece in pieces] != sorted(piece[0][0] for piece in pieces):
        return None
    for column, piece in enumerate(pieces, start=missing):
        (low, high), start, end = table.spans[column], piece[0][0], piece[-1][1]
        if any(_is_over(span, piece) for index, span in enumerate(table.spans) if index != column):
            return None
        if max(low - end, start - high) > _BESIDE_ITS_COLUMN:
            return None
    return list(range(missing, len(table.spans)))


def _columns_of_the_names_under(names: list[list[_Piece]], pieces: list[_Piece]) -> list[int | None] | None:
    """The columns of the names right under the pieces, when each has the side or the middle of one of them and is over no other: the
    title of a group has the middle of the name in its middle, and reaches over those beside it."""
    columns: list[int | None] = []
    for piece in pieces:
        start, end = piece[0][0], piece[-1][1]
        over = [column for column, under in enumerate(names) if under and under[0][0][0] < end and under[0][-1][1] > start]
        if len(over) != 1:
            return None
        low, high = names[over[0]][0][0][0], names[over[0]][0][-1][1]
        if min(abs(start - low), abs(end - high), abs(start + end - low - high) / 2) > _SAME_PLACE:
            return None
        columns.append(over[0])
    return columns if len(set(columns)) == len(columns) else None


def _goes_on_above(page: _Page, table: _Table, names: list[list[_Piece]] | None, band: list[_Line], left_out: list[_Line]) -> bool:
    """Whether a line that is none of the names stands over them as the upper line of a text does: near, without a rule between,
    and beginning after the first column (one that begins there is a title or a sentence). Several over no column of their own are
    the names of groups of columns, and leave the names under them whole."""
    highest, taken = min(line.top for line in band), {id(line) for line in (*band, *left_out)}
    above = []
    for line in page.lines:
        # how far it is from the names it stands over: that of the first column may begin higher than the others
        top = min((name.top for name in band if name.x0 < line.x1 and name.x1 > line.x0), default=highest)
        if (-line.height * _BESIDE <= top - line.bottom < line.height * _LINE_GAP and line.x0 > table.spans[0][1] and line.x0 < table.x1
                and id(line) not in taken and not _is_ruled_between(page, [line], top)):
            above.append(line)
    pieces = [piece for line in above for piece in _pieces_of(table, line)]
    if names and len(pieces) == 1:
        return not _is_a_title_of_all(names, pieces[0])
    return bool(pieces) and (len(pieces) < 2 or any(
        _column_under(table, piece) is not None or names and _columns_of_the_names_under(names, [piece]) for piece in pieces))


def _is_ruled_between(page: _Page, lines: list[_Line], below: float) -> bool:
    """Whether a rule runs under one of the lines, over what begins at the height `below`."""
    bottom = max(line.bottom for line in lines)
    return any(bottom - _RULE_SLACK <= y <= below + _RULE_SLACK and left < line.x1 and right > line.x0
               for y, left, right in page.rules for line in lines)


def _put_names(page: _Page, table: _Table, header: list[str], band: list[_Line], titles: list[_Line]) -> None:
    _put_titles_on_top(table, titles)
    _put_on_top(table, header, band, False)
    _take(page, [*band, *titles])


def _put_the_upper_lines(page: _Page, table: _Table, stated: Collection[str]) -> bool:
    """Put the upper lines of the names into the first row of the table, where the search took the last line of the names alone
    ('Actual | Actual' under '2019 | 2020'): they stand near over it, one over every column but the first. The row after it is one
    of values: a grid of texts (the names of people, the lines of a listing) has no header to add to."""
    found = _names_over(page, table, stated)
    if found is None or found[2]:
        return False
    header, band, _ = found
    bottom, top = max(line.bottom for line in band), min(line.top for line in table.lines[0])
    if top - bottom >= table.lines[0][0].height * _LINE_GAP or _is_ruled_between(page, band, top) or any(
            len(_joined(upper, lower)) > _NAME_MAX for upper, lower in zip(header, table.rows[0], strict=True)):
        return False
    # a text in the first column level with the row, and none over it, may be a row of the table that holds no number ('Audited | Yes')
    first = table.lines[0]
    apart = bool(table.rows[0][0]) and not header[0] and abs(first[0].top - first[-1].top) < _LEVEL
    _put_on_top(table, header, band, not apart)
    _take(page, band)
    return True


def _put_titles_on_top(table: _Table, titles: list[_Line]) -> None:
    table.rows = [*([line.text, *[""] * (len(table.spans) - 1)] for line in titles), *table.rows]
    table.lines = [*([line] for line in titles), *table.lines]


def _take(page: _Page, lines: list[_Line]) -> None:
    used = {id(original) for line in lines for original in _original_lines_of(line)}
    page.lines = [line for line in page.lines if id(line) not in used]


def _join_parts_under_titles(page: _Page, stated: Collection[str]) -> None:
    """Put the rows of a table without names into the one right above it that has the same columns and has them, with the titles
    that stand between the two."""
    kept: list[_Table] = []
    joined: dict[int, _Table] = {}
    taken: list[_Line] = []
    for table in sorted(page.tables, key=lambda table: table.top):
        upper = None
        if _begins_with_values(table) and table.rows[0][0] and not _steps_up(table.rows[0]):
            upper = max((other for other in kept if other.bottom <= table.top + _RULE_SLACK and other.x0 < table.x1 and other.x1 > table.x0),
                        key=lambda other: other.bottom, default=None)
        titles = _titles_between(page, upper, table, stated) if upper is not None else None
        if upper is None or titles is None:
            kept.append(table)
            continue
        _put_titles_on_top(table, titles)
        _append_rows(upper, table)
        joined[id(upper)] = upper
        taken += titles
    for table in joined.values():  # written once, however many parts it had
        table.text = render_table(table.rows)
    if joined:
        whole = {id(table) for table in kept}
        page.tables = [table for table in page.tables if id(table) in whole]
        _take(page, taken)


def _steps_up(row: list[str]) -> bool:
    """Whether the numbers of a row are names: each as much over the last ('36 | 37 | 38', '1st | 2nd | 3rd', '(1) | (2) | (3)')."""
    if any(_CLOCK_OR_DAY.search(cell) for cell in row[1:]):
        return True
    found = [_STEP.match(cell) for cell in row[1:] if cell]
    if len(found) < 3 or not all(found):
        return False
    numbers = [float(match[1].replace(",", ".")) for match in found if match]
    steps = {second - first for first, second in pairwise(numbers)}
    return min(steps) > 0 and (len(steps) == 1 or all(match and match[0] != match[1] for match in found))


def _titles_between(page: _Page, upper: _Table, lower: _Table, stated: Collection[str]) -> list[_Line] | None:
    """The titles between two parts of one table, which may be none; None when they are no parts of one."""
    if (len(upper.spans) != len(lower.spans) or not _is_plain(upper) or upper.merges and not upper.unmerged_header
            or not _has_names(upper) or not _is_of_values(upper.rows[-1]) or not _same_columns(upper.spans, lower.spans)):
        return None
    between = _titles_between_parts(page, upper, lower, stated)
    return between if between or between is not None and _ends_with_subtotals(page, upper, lower) else None


def _titles_between_parts(page: _Page, upper: _Table, lower: _Table, stated: Collection[str]) -> list[_Line] | None:
    """The titles of rows between two tables with the same columns; None where something else stands there, or they are told apart."""
    left, right = min(upper.x0, lower.x0), max(upper.x1, lower.x1)
    between = sorted((line for line in page.lines if upper.bottom - _RULE_SLACK < (line.top + line.bottom) / 2 < lower.top + _RULE_SLACK
                      and line.x0 < right and line.x1 > left), key=lambda line: line.top)
    size = statistics.median(line.size for row in lower.lines for line in row)
    height = statistics.median(line.height for row in lower.lines for line in row)
    if (len(between) > _TITLES_MAX or not all(_is_a_title_of_rows(lower, line, size) for line in between)
            or _are_stated(between, stated)):
        return None
    bottom = upper.bottom
    for top, end in [*((line.top, line.bottom) for line in between), (lower.top, lower.top)]:
        if top - bottom > height * _TITLE_GAP:
            return None
        bottom = end
    return between if _are_of_one_table(page, upper, lower) and not (
        between and _has_a_title_like(page, upper, between[0], height)) else None


def _has_a_title_like(page: _Page, table: _Table, title: _Line, height: float) -> bool:
    """Whether a line set like the title of a part stands over the table itself: the parts are then tables of their own ('Men' over
    the one, 'Women' over the other), and a title of the lower one in the table would leave the upper one's over both. Over a table
    without names a longer or slightly larger line is one too: the lower part would get no names for being joined."""
    named = _has_names(table)
    return any(-_RULE_SLACK <= table.top - line.bottom < height * _TITLE_GAP and line.bold == title.bold
               and abs(line.size - title.size) < (_SAME_SIZE if named else _OTHER_SIZE) and _is_set_like(table, line, title, named)
               for line in page.lines)


def _is_set_like(table: _Table, line: _Line, title: _Line, named: bool) -> bool:
    """Whether a line begins where a title does or, when both are in capitals, has the same middle. One longer than the first column
    is a title only over a table without names, when it is one text that may be one, and in capitals it is like any other."""
    longer = line.x1 >= table.spans[1][0]
    if longer and (named or len(_names_of(line)) > 1 or not _says_of_rows(line.text.strip())):
        return False
    return abs(line.x0 - title.x0) < _PAST_THE_SIDE or line.text.isupper() and title.text.isupper() and (
        longer or abs(line.x0 + line.x1 - title.x0 - title.x1) / 2 < _PAST_THE_SIDE)


def _are_of_one_table(page: _Page, upper: _Table, lower: _Table) -> bool:
    """Whether nothing drawn or written about two parts tells them apart: two rules between them (the last of one table and the first
    of the next), a line down the page or a text beside them (`_pdf_banded_tables._are_one_table`)."""
    left, right = min(upper.x0, lower.x0), max(upper.x1, lower.x1)
    between = _rules_between(page, upper, lower)
    whole = dict.fromkeys((round(y) for y, _, _ in between), 0.0)
    for y, start, end in between:
        whole[round(y)] += min(end, right) - max(start, left)
    first = sum(lower.spans[0]) / 2
    # one drawn cell by cell is as long as its pieces together; the lines under the amounts leave out the first column
    if sum(length >= (right - left) / 2 and any(round(y) == at and start <= first <= end for y, start, end in between)
           for at, length in whole.items()) > 1:
        return False
    return not (_has_uprights(page, left, right, [upper.top, lower.bottom])
                or any(upper.top < (line.top + line.bottom) / 2 < lower.bottom and (line.x0 >= right or line.x1 <= left)
                       and min(abs(line.x0 - right), abs(left - line.x1)) < line.height * _BESIDE_THE_TABLE for line in page.lines))


def _ends_with_subtotals(page: _Page, upper: _Table, lower: _Table) -> bool:
    """Whether the upper of two parts ends with a line under each amount, as a subtotal does: they are of one table without a title."""
    half = (max(upper.x1, lower.x1) - min(upper.x0, lower.x0)) / 2
    between = _rules_between(page, upper, lower)
    return all(any(start <= (low + high) / 2 <= end and end - start < half for _, start, end in between) for low, high in lower.spans[1:])


def _rules_between(page: _Page, upper: _Table, lower: _Table) -> list[tuple[float, float, float]]:
    left, right = min(upper.x0, lower.x0), max(upper.x1, lower.x1)
    return [(y, start, end) for y, start, end in page.rules
            if upper.lines[-1][0].top < y < lower.top + _RULE_SLACK and start < right and end > left]


def _has_names(table: _Table) -> bool:
    """Whether every column but the first has a name in the first row, none of them an amount."""
    return all(cell and not _is_amount(cell) for cell in table.rows[0][1:])
