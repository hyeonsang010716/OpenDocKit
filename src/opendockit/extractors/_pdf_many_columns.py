"""Three or more columns of running text side by side: the page of a newspaper, a gazette, a report or a leaflet.

The layout analysis joins the text boxes that lie nearest to each other, which on such a page are often those of two
columns, and lines of several columns that stand level look like the rows of a table without a grid. Here the columns are
found from the lines themselves, before the tables are looked for, and read one after the other between the headings, tables
and rules that cross them. Two columns, and pages whose tables the document names, are left to `_pdf_reading_order`
(docs/decisions/pdf-flow.md). Pinned by: test_pdf_many_columns.py.
"""

from bisect import bisect_left
from dataclasses import dataclass, field
from itertools import pairwise
import math
import re
from statistics import median

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _Line, _Page, _visual_rows
from opendockit.extractors._pdf_reading_order import _read_columns_in_turn


_COLUMNS_MIN = 3  # two columns are those of `_pdf_reading_order`
_COLUMN_ROWS_MIN = 6  # the lines of a column at least, and the heights at which as many columns have a line
# The width of a line of a column: at least so many times its size (a number, a label is narrower), at most this share of the page
_COLUMN_WIDTH_MIN = 5.0
_COLUMN_WIDTH_MAX = 0.45
_EDGE = 2.5  # the left edges of the lines of a column lie this close
_FULL_LINE = 0.8  # a line as wide as this share of the column fills it
_WIDTHS_MAX = 3  # columns of so many widths may start at one left edge
_FULL_SHARE = 0.5  # the share of the lines of a column that fill it
_PROSE_SHARE = 0.7  # the share of those that are words of a text: so many words with a letter, or letters of a script without spaces
_WORDS_MIN = 3
_UNSPACED_MIN = 8
_UNSPACED_LETTER = re.compile("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff]")
_SENTENCE_ENDS_INSIDE = re.compile("[.!?\u061f\u06d4][)\\]\"\u201d\u2019\u00bb]*\\s+\\S|[\u3002\uff01\uff1f]\\S")
# The same with a space after a Chinese or Japanese full stop, as in lines spread to the width of their column
_ENDS_BEFORE_A_SPACE = re.compile(_SENTENCE_ENDS_INSIDE.pattern + "|[\u3002\uff01\uff1f]\\s+\\S")
_ENDS_MIN = 2  # of the lines of a text, the number and the share that hold the end of a sentence and the start of the next
_ENDS_SHARE = 0.02
# Of the lines of a text, the share that begins with a small letter (27% and more in the columns measured, none in the tables
# of phrases of the tests), and the share broken where the next word had no room (91% and more in scripts without small letters)
_SMALL_STARTS = 0.2
_FULL_BREAKS = 0.8
# A gap over all the columns of more than this share of a line lies between two rows of a table; text with a gap for so many of its
# lines, or for fewer, is a table (`_are_rows`)
_ROW_GAP = 0.6
_ROWS_BETWEEN_GAPS = 6
# The columns of a table are without a full line at one height so many times as often as chance has it (1.6 times and more
# in 98 of 100 tables made for it); those of a text about as often (0.8 to 0.94 in newspapers, magazines and leaflets)
_TOGETHER = 1.2
_TOGETHER_MIN = 0.01  # and of the height at least this share: full columns side by side are nowhere without a line
_RULES_MIN = 3  # rules across the columns with so many lines between them, or fewer, are those of the rows of a table
_LINES_BETWEEN_RULES = 6
_NEXT_LINE = 1.5  # of the height of a line: how far below a line of a column the next one follows
# What stands over the first line of a column and under its last belongs to it up to this many heights of a line, under it only
# when it is no larger than the text (a heading there is that of what follows)
_HEAD_GAP = 3.0
_FOOT_GAP = 3.0
_HEAD_SIZE = 1.1
_TITLE_SIZE = 1.4  # a line this much larger than the text, over one column alone, is the title of the page
_NOTE_SIZE = 0.92  # a note is smaller than this share of the text
_NOTE_MARK = re.compile(r"\s*(?:\[?\^?\d{1,3}\b|[*\u2020\u2021\u00a7])")
_LINES_MAX = 3000
_MARK_REACH = 2.5  # of its size: how wide a mark or a number beside a column is, and how far from it
_SHEET_WIDTH = 1.2  # of its height: how wide a sheet with two pages is at least
_OTHER_ROWS_MIN = 3  # rows of lines that stand side by side across the columns: a part set in columns of its own


_Rules = list[tuple[float, float, float]]  # top, left, right


@dataclass(slots=True)
class _Column:
    x0: float
    x1: float
    lines: list[_Line]  # those that fill the column
    top: float = 0.0
    bottom: float = 0.0


@dataclass(slots=True)
class _Section:
    """A part of the page, from `first` to `last`, set in `columns`."""
    columns: list[_Column]
    first: float
    last: float
    apart: list[_Line] = field(default_factory=list)  # its lines no table is looked for in


@dataclass(slots=True)
class _Cut:
    """What crosses columns: a line of text, or a table, a picture or a rule (without a line)."""
    top: float
    bottom: float
    first: int
    last: int
    line: _Line | None = None


def _is_prose(text: str) -> bool:
    """Whether `text` holds words with letters: '3.5 3.3 3.6' is a row of numbers (Pinned by:
    TestWhatIsNoColumn::test_columns_of_numbers_are_a_table)."""
    return sum(any(map(str.isalpha, word)) for word in text.split()) >= _WORDS_MIN or len(_UNSPACED_LETTER.findall(text)) >= _UNSPACED_MIN


def _text_columns(page_lines: list[_Line], width: float, rules: _Rules) -> list[_Column]:
    """The columns of running text of a page, left to right, when there are three or more side by side."""
    if not _COLUMNS_MIN * _COLUMN_ROWS_MIN <= len(page_lines) <= _LINES_MAX:
        return []
    wide = [line for line in page_lines if line.size and _COLUMN_WIDTH_MIN * line.size <= line.x1 - line.x0 <= _COLUMN_WIDTH_MAX * width]
    groups: list[list[_Line]] = []
    for line in sorted(wide, key=lambda line: line.x0):
        if groups and line.x0 - groups[-1][0].x0 <= _EDGE:
            groups[-1].append(line)
        else:
            groups.append([line])
    found = [column for group in groups for column in _columns_from(group)]
    # one story in two columns and one in three share a left edge: the columns of most lines are tried first, then the narrowest
    a_table = False  # as the columns tried first look: others of the same page are not excused for their gaps then
    for order in (lambda column: -len(column.lines), lambda column: column.x1 - column.x0):
        kept = _side_by_side(sorted(found, key=order))
        if len(kept) < _COLUMNS_MIN or not (_run_on(kept) or _run_on_with_spaces(kept)) or not _stand_side_by_side(kept, page_lines):
            continue
        a_table = _are_rows(kept) and (a_table or _fall_short_together(kept))
        if not a_table and not _are_ruled_rows(kept, rules):
            return kept
    return []


def _side_by_side(found: list[_Column]) -> list[_Column]:
    """The columns that do not lie over one before them in `found`, left to right."""
    kept: list[_Column] = []
    for column in found:
        if all(column.x1 <= other.x0 + 0.5 or column.x0 >= other.x1 - 0.5 for other in kept):
            kept.append(column)
    return sorted(kept, key=lambda column: column.x0)


def _columns_from(group: list[_Line]) -> list[_Column]:
    """The columns that start at the left edge of `group`: the widest lines, and the ones left when those are taken away."""
    columns: list[_Column] = []
    for _ in range(_WIDTHS_MAX):
        if len(group) < _COLUMN_ROWS_MIN:
            break
        column, full = _filled(group)
        if column is not None:
            columns.append(column)
        group = [line for line in group if line.x1 - line.x0 < _FULL_LINE * full]
    return columns


def _filled(group: list[_Line]) -> tuple[_Column | None, float]:
    """The column that so many lines of `group` fill, None when they are too few or no text, and how wide its lines are."""
    widths = sorted(line.x1 - line.x0 for line in group)
    full = widths[int(len(widths) * 0.85)]
    lines = [line for line in group if _FULL_LINE * full <= line.x1 - line.x0 <= 1.1 * full]
    # a line as wide as a wider column with the same left edge is none of this one
    others = sum(line.x1 - line.x0 > 1.1 * full for line in group)
    if len(lines) < max(_COLUMN_ROWS_MIN - 1, _FULL_SHARE * (len(group) - others)) or (
            sum(_is_prose(line.text) for line in lines) < _PROSE_SHARE * len(lines)):
        return None, full
    return _Column(group[0].x0, max(line.x1 for line in lines), sorted(lines, key=lambda line: line.top),
                   min(line.top for line in lines), max(line.bottom for line in lines)), full


def _run_on(columns: list[_Column], sentence_ends: re.Pattern[str] = _SENTENCE_ENDS_INSIDE) -> bool:
    """Whether the lines of the columns are broken where the column is full, in the middle of a sentence: so many begin with a
    small letter or, in a script without small letters, the next word had no room on the line before. And a sentence ends inside
    a line here and there, with the next one after it: a cell holds one sentence or none, also where it goes on in a second
    line or the lines of a script without spaces are as long as each other (test_pdf_many_columns.py::TestWhatIsNoColumn). The cells of a table of
    phrases each begin anew ('Maths with Mr Lee' over 'French with Ms Roy'), however wide they are (Pinned by:
    test_pdf.py::TestProseInTheColumnsOfANewspaper, TestBorderlessTableOfPhrases)."""
    lines = [line for column in columns for line in column.lines]
    ends = sum(sentence_ends.search(line.text) is not None for line in lines)
    if ends < max(_ENDS_MIN, _ENDS_SHARE * len(lines)):
        return False
    cased = [line.text.lstrip()[0] for line in lines if line.text.lstrip()[:1].isalpha() and any(map(str.islower, line.text))]
    if len(cased) * 2 >= len(lines):
        return sum(map(str.islower, cased)) >= _SMALL_STARTS * len(cased)
    full = following = 0
    for column in columns:
        for line, after in pairwise(column.lines):
            if after.top - line.bottom <= _NEXT_LINE * line.height:
                letter = (after.x1 - after.x0) / max(len(after.text), 1)
                word = after.text.split()[0] if after.text.split() else ""
                following += 1
                full += line.x1 + (len(word) + 1) * letter > column.x1
    return full >= _FULL_BREAKS * following


def _run_on_with_spaces(columns: list[_Column]) -> bool:
    """Whether the columns run on when a space may stand after a Chinese or Japanese full stop. A table may hold such sentences
    too, so the columns must not fall short together either, however few the gaps over all of them are."""
    return _run_on(columns, _ENDS_BEFORE_A_SPACE) and not _fall_short_together(columns)


def _stand_side_by_side(columns: list[_Column], lines: list[_Line]) -> bool:
    """Whether so many lines stand level with a line of two other columns at least."""
    inside = [sorted((line.top, line.bottom) for line in lines if line.x0 >= column.x0 - _EDGE and line.x1 <= column.x1 + _EDGE)
              for column in columns]
    level = 0
    for top, bottom in max(inside, key=len):
        middle = (top + bottom) / 2
        level += sum(any(above <= middle <= below for above, below in spans) for spans in inside) >= _COLUMNS_MIN
    return level >= _COLUMN_ROWS_MIN


def _are_rows(columns: list[_Column]) -> bool:
    """Whether the columns are those of a table of texts: its rows end at one height in all of them.

    Deliberate: text set with a double space between its lines looks the same when the lines of its columns stand level,
    and is left as it was (Pinned by: TestWhatIsNoColumn::test_a_table_of_texts_whose_rows_end_together_stays_one)."""
    top, bottom = max(column.top for column in columns), min(column.bottom for column in columns)
    if bottom <= top:
        return False
    lines = sorted((line for column in columns for line in column.lines if line.bottom > top and line.top < bottom), key=lambda line: line.top)
    gaps, reach = 0, lines[0].bottom
    for line in lines[1:]:
        gaps += line.top - reach > _ROW_GAP * line.height
        reach = max(reach, line.bottom)
    rows = max(sum(line.bottom > top and line.top < bottom for line in column.lines) for column in columns)
    return gaps * _ROWS_BETWEEN_GAPS > rows


def _fall_short_together(columns: list[_Column]) -> bool:
    """Whether the columns are without a full line at the same heights more often than chance has it (`_TOGETHER`).

    The cells of a row end together, and the last line of each is short, with little space under it or none. The paragraphs of
    columns of text end each at a height of its own: with many short ones, some place in five columns of notices is always without
    a full line in any of them (Pinned by: test_pdf_many_columns.py::TestTheNoticesOfANewspaper)."""
    top, bottom = max(column.top for column in columns), min(column.bottom for column in columns)
    if bottom <= top:
        return False
    by_column = [[((line.top + line.bottom) / 2, 0.8 * line.height) for line in column.lines] for column in columns]
    bare = [1 - _covered(lines, top, bottom) for lines in by_column]
    together = 1 - _covered([line for lines in by_column for line in lines], top, bottom)
    return together >= max(_TOGETHER * math.prod(bare), _TOGETHER_MIN)


def _covered(lines: list[tuple[float, float]], top: float, bottom: float) -> float:
    """The share of the height from `top` to `bottom` that lines reach over, given as their middles and how far they reach from it."""
    covered, reached = 0.0, top
    for middle, reach in sorted(lines):
        first, last = max(middle - reach, reached), min(middle + reach, bottom)
        if last > first:
            covered += last - first
            reached = last
    return covered / (bottom - top)


def _sections(lines: list[_Line], width: float, rules: _Rules) -> list[_Section]:
    """The sections of a page set in three or more columns, top to bottom. What stands over and under one is looked at by
    itself, for another. Where the lines of a part of a section stand across its columns side by side, that part is set in
    columns of its own (two articles of a newspaper) and looked at by itself (Pinned by: TestPartsWithColumnsOfTheirOwn)."""
    columns = _text_columns(lines, width, rules)
    if not columns:
        return []
    first, last = _extent(lines, columns)
    others = _rows_of_other_columns([line for line in lines if line.bottom > first and line.top < last], columns)
    if len(others) >= _OTHER_ROWS_MIN:
        top, bottom = others[0][0], others[-1][1]
        if top - first >= last - bottom:
            last = top
        else:
            first = bottom
        left = sum(first <= line.top and line.bottom <= last for column in columns for line in column.lines)
        if last <= first or left < _COLUMN_ROWS_MIN * _COLUMNS_MIN:
            return []
    above, below = [line for line in lines if line.bottom <= first], [line for line in lines if line.top >= last]
    return [*_sections(above, width, rules), _Section(columns, first, last), *_sections(below, width, rules)]


def _rows_of_other_columns(lines: list[_Line], columns: list[_Column]) -> list[tuple[float, float]]:
    """The heights (top, bottom) at which two lines stand side by side that both cross columns."""
    crossing = sorted((line for line in lines if _column_of(line, columns) is None and _crossed(line.x0, line.x1, columns)),
                      key=lambda line: line.top)
    return [(first.top, second.bottom) for first, second in pairwise(crossing)
            if second.top < _middle(first) and (second.x0 >= first.x1 or first.x0 >= second.x1)]


def _are_ruled_rows(columns: list[_Column], rules: _Rules) -> bool:
    """Whether rules across all the columns part them into rows of a few lines."""
    top, bottom = min(column.top for column in columns), max(column.bottom for column in columns)
    tops = {round(rule) for rule, x0, x1 in rules if top < rule < bottom and x0 <= columns[0].x0 + _EDGE and x1 >= columns[-1].x0}
    return len(tops) >= _RULES_MIN and max(len(column.lines) for column in columns) <= _LINES_BETWEEN_RULES * (len(tops) + 1)


def _set_columns_apart(page: _Page) -> list[_Section]:
    """Take the lines of the page's columns of text out of its lines, so that no table is looked for in them."""
    if page.simple or page.before_turning is not None and not page.on_its_head:
        return []
    sections = _sections(page.lines, page.width, page.rules)
    taken: set[int] = set()
    for section in sections:
        inside: list[list[_Line]] = [[] for _ in section.columns]
        for line in page.lines:
            # a line that lies across the border of two sections is in the first of them
            if id(line) not in taken and line.bottom > section.first and line.top < section.last:
                number = _column_of(line, section.columns)
                if number is not None:
                    inside[number].append(line)
        for column, lines in zip(section.columns, inside, strict=True):
            for row in _stacks(_visual_rows(lines), {id(line) for line in column.lines}):
                taken.update(map(id, row))
                section.apart.extend(row)
    if taken:
        page.lines = [line for line in page.lines if id(line) not in taken]
    return sections


def _stacks(rows: list[list[_Line]], full: set[int]) -> list[list[_Line]]:
    """The rows of one line that follow a full line of the column, or are followed by one, line by line."""
    kept: list[list[_Line]] = []
    stack: list[list[_Line]] = []
    for row in [*rows, []]:
        if row and len(row) == 1 and (not stack or row[0].top - stack[-1][0].bottom <= _NEXT_LINE * row[0].height):
            stack.append(row)
            continue
        if any(id(line) in full for each in stack for line in each):
            kept += stack
        stack = [row] if len(row) == 1 else []
    return kept


def _column_of(line: _Line, columns: list[_Column]) -> int | None:
    """The column a line stands in, None for one that crosses the space between two."""
    for number, column in enumerate(columns):
        left = columns[number - 1].x1 if number else -1e9
        right = columns[number + 1].x0 if number + 1 < len(columns) else 1e9
        if line.x0 >= left - 0.5 and line.x1 <= right + 0.5 and line.x1 > column.x0 and line.x0 < column.x1:
            return number
    if line.x1 <= columns[0].x0:
        return 0
    if line.x0 >= columns[-1].x1:
        return len(columns) - 1
    for number, column in enumerate(columns[1:], 1):  # wholly between two columns: a bullet, a mark
        if columns[number - 1].x1 <= line.x0 and line.x1 <= column.x0:
            return number
    return None


def _place(line: _Line, columns: list[_Column]) -> tuple[int, int]:
    """The first and the last place a line stands in. A page of columns 0, 1, 2 … has the places 1, 3, 5 …, and 0, 2, 4 … for
    what stands beside or between them. A bullet or a number right beside a column is in the column."""
    number = _column_of(line, columns)
    if number is None:
        crossed = _crossed(line.x0, line.x1, columns)
        if crossed:
            return crossed
        number = max(range(len(columns)), key=lambda n: min(line.x1, columns[n].x1) - max(line.x0, columns[n].x0))
    column = columns[number]
    if min(line.x1, column.x1) > max(line.x0, column.x0):
        return 2 * number + 1, 2 * number + 1
    near = _MARK_REACH * max(line.size, 1.0)
    if line.x1 - line.x0 <= near and max(column.x0 - line.x1, line.x0 - column.x1) <= near:
        return 2 * number + 1, 2 * number + 1
    side = 2 * number if line.x1 <= column.x0 else 2 * number + 2
    return side, side


def _crossed(x0: float, x1: float, columns: list[_Column]) -> tuple[int, int] | None:
    """The places of the first and the last column that something from `x0` to `x1` crosses, None for fewer than two."""
    crossed = [number for number, column in enumerate(columns)
               if min(x1, column.x1) - max(x0, column.x0) > 0.1 * (column.x1 - column.x0)]
    return (2 * crossed[0] + 1, 2 * crossed[-1] + 1) if len(crossed) > 1 else None


def _read_many_columns_in_turn(page: _Page, sections: list[_Section]) -> bool:
    """Put the lines set apart back (`_set_columns_apart`) and all the lines of the page in the order of the columns."""
    if not sections:
        return False
    page.lines += [line for section in sections for line in section.apart]
    page.prose_lines.update(id(line) for section in sections for line in section.apart)
    middle = _middle_of_a_sheet(page)
    halves = [page.lines] if middle is None else [[line for line in page.lines if line.x1 <= middle],
                                                  [line for line in page.lines if line.x1 > middle]]
    if page.leftwards:
        halves.reverse()
    page.lines = [line for half in halves for line in _read_sections(page, sections, half)]
    return True


def _middle_of_a_sheet(page: _Page) -> float | None:
    """The middle of a page wider than high that no line, table or rule crosses, None for any other: two pages printed on a
    sheet, the left one read to its end first. Looser than `_pdf_reading_order._two_pages_on_a_sheet`, for the columns of a page
    that is one after all are read in the same order (Pinned by: TestPartsWithColumnsOfTheirOwn::test_two_pages_on_a_sheet)."""
    if page.width < _SHEET_WIDTH * page.height:
        return None
    middle = page.width / 2
    spans = [*((line.x0, line.x1) for line in page.lines), *((table.x0, table.x1) for table in page.tables),
             *((left, right) for _, left, right in page.rules)]
    return None if any(left < middle < right for left, right in spans) else middle


def _read_sections(page: _Page, sections: list[_Section], rest: list[_Line]) -> list[_Line]:
    ordered: list[_Line] = []
    for section in sections:
        above = [line for line in rest if line.bottom <= section.first]
        inside = [line for line in rest if line.bottom > section.first and line.top < section.last]
        rest = [line for line in rest if line.bottom > section.first and line.top >= section.last]
        ordered += [*_in_two_columns(page, above), *_read_section(page, section, inside)]
    return [*ordered, *_in_two_columns(page, rest)]


def _in_two_columns(page: _Page, lines: list[_Line]) -> list[_Line]:
    """The lines of a part of the page beside a section, read in turn when they are two columns."""
    page.lines = lines
    _read_columns_in_turn(page)
    return page.lines


def _read_section(page: _Page, section: _Section, lines: list[_Line]) -> list[_Line]:
    columns = section.columns
    cells: list[list[_Line]] = [[] for _ in range(2 * len(columns) + 1)]
    crossing: list[tuple[int, int, _Line]] = []
    for line in lines:
        start, end = _place(line, columns)
        if start == end:
            cells[start].append(line)
        else:
            crossing.append((start, end, line))
    cuts: list[_Cut] = []
    levels = [sorted((line.top, line.bottom) for line in cell) for cell in cells]
    # the value at the end of a row that crosses the columns is none of the lines of the last
    text = [sorted((line.top, line.bottom) for line in cell
                   if line.x1 - line.x0 >= _COLUMN_WIDTH_MIN * line.size and any(map(str.isalpha, line.text))) for cell in cells]
    size = median(line.size for column in columns for line in column.lines)
    for start, end, line in crossing:
        # text set around a caption or a box stands beside it: the columns that have a line of their own there are not crossed
        while start < end and _has_a_line_at(text[start], _middle(line)):
            start += 2
        while start < end and _has_a_line_at(text[end], _middle(line)):
            end -= 2
        if start < end and line.size > _HEAD_SIZE * size:
            # a heading of the whole section, shorter than it is wide: the columns beside it stop at its height as well
            while start > 1 and not _has_a_line_beside(levels[start - 2], line):
                start -= 2
            while end < 2 * len(columns) - 1 and not _has_a_line_beside(levels[end + 2], line):
                end += 2
        if start >= end:
            cells[min(start, 2 * len(columns) - 1)].append(line)
        else:
            cuts.append(_Cut(line.top, line.bottom, start, end, line))
    for top, bottom, x0, x1 in [*((table.top, table.bottom, table.x0, table.x1) for table in page.tables),
                                *((figure[1], figure[3], figure[0], figure[2]) for figure in page.figures)]:
        crossed = _crossed(x0, x1, columns)
        # text that stands on a picture says that the picture lies behind the columns
        if crossed and section.first < top < section.last and not any(
                _has_a_line_between(level, top, bottom) for level in levels[crossed[0]:crossed[1] + 1]):
            cuts.append(_Cut(top, bottom, *crossed))
    for top, x0, x1 in page.rules:
        crossed = _crossed(x0, x1, columns)
        if crossed and section.first < top < section.last and all(_parts_at(level, top) for level in levels[crossed[0]:crossed[1] + 1:2]):
            cuts.append(_Cut(top, top, *crossed))
    if page.leftwards:  # an Arabic or a Hebrew page is read from its rightmost column
        cells.reverse()
        for cut in cuts:
            cut.first, cut.last = len(cells) - 1 - cut.last, len(cells) - 1 - cut.first
    ordered = [[line for row in _visual_rows(cell) for line in row] for cell in cells]
    notes = [note for cell in ordered for note in _notes_under(cell, size)]
    return [*_in_turn(ordered, cuts), *notes]


def _notes_under(cell: list[_Line], size: float) -> list[_Line]:
    """Take the notes at the foot of a column out of its lines: read there, they cut the sentence that goes on in the next
    column. They are smaller than the text (`size`), and the first begins with its mark."""
    start = len(cell)
    while start and cell[start - 1].size < _NOTE_SIZE * size:
        start -= 1
    while start < len(cell) and not _NOTE_MARK.match(cell[start].text):
        start += 1
    notes = cell[start:]
    del cell[start:]
    return notes


def _has_a_line_at(level: list[tuple[float, float]], height: float) -> bool:
    index = bisect_left(level, (height,))
    return any(top <= height <= bottom for top, bottom in level[max(index - 3, 0):index])


def _has_a_line_beside(level: list[tuple[float, float]], line: _Line) -> bool:
    index = bisect_left(level, (line.bottom,))
    return any(bottom > line.top for _, bottom in level[max(index - 3, 0):index])


def _has_a_line_between(level: list[tuple[float, float]], top: float, bottom: float) -> bool:
    index = bisect_left(level, (top,))
    return any(top < (above + below) / 2 < bottom for above, below in level[max(index - 1, 0):index + 2])


def _parts_at(level: list[tuple[float, float]], height: float) -> bool:
    """Whether the lines of a column leave more than the space between two lines at a height (that of a rule)."""
    index = bisect_left(level, (height,))
    if not 0 < index < len(level):
        return True
    (top, bottom), (following, _) = level[index - 1], level[index]
    return following - bottom > _ROW_GAP * (bottom - top) and bottom <= height + 1


def _extent(lines: list[_Line], columns: list[_Column]) -> tuple[float, float]:
    """The height at which the columns begin, with the headings right above their text, and the one at which they end."""
    inside: list[list[_Line]] = [[] for _ in columns]
    crossing = []
    for line in lines:
        number = _column_of(line, columns)
        (crossing if number is None else inside[number]).append(line)
    tops = [column.top for column in columns]
    bottoms = [column.bottom for column in columns]
    sizes = [median(line.size for line in column.lines) for column in columns]
    titles: list[tuple[int, _Line]] = []
    for number, column in enumerate(columns):
        height = median(line.height for line in column.lines)
        for line in sorted(inside[number], key=lambda line: -line.top):
            if line.top >= tops[number]:
                continue
            # a line of the size of the text that stands apart is no heading of the column: the name of the paper, the page number
            if tops[number] - line.bottom > (_HEAD_GAP if line.size > _HEAD_SIZE * sizes[number] else _NEXT_LINE) * height or any(
                    other.top < line.bottom and other.bottom > line.top for other in crossing):
                break
            if line.size > _TITLE_SIZE * sizes[number]:
                titles.append((number, line))
            tops[number] = line.top
        for line in sorted(inside[number], key=lambda line: line.top):
            if line.bottom > bottoms[number]:
                if line.top - bottoms[number] > _FOOT_GAP * height or line.size > _HEAD_SIZE * sizes[number]:
                    break
                bottoms[number] = line.bottom
    for number, title in titles:
        # a large title over one column alone, higher than the text of the others, is that of the page
        others = [top for other, top in enumerate(tops) if other != number]
        if title.bottom <= min(others):
            tops[number] = max(tops[number], title.bottom)
    return min(tops), max(bottoms)


def _in_turn(cells: list[list[_Line]], cuts: list[_Cut]) -> list[_Line]:
    """The lines of the places of a page (`cells`) in the order they are read, between what crosses them (`cuts`): what crosses
    is read after everything above it in the places it crosses and before everything below it there, and of what may be
    read next the leftmost comes first (T. Breuel, High performance document layout analysis, 2003)."""
    cuts = sorted(cuts, key=lambda cut: (cut.top, cut.first))
    waiting = [[number for number, cut in enumerate(cuts) if cut.first <= place <= cut.last] for place in range(len(cells))]
    waiting = [numbers[::-1] for numbers in waiting]
    rest = [cell[::-1] for cell in cells]
    ordered: list[_Line] = []

    def read_down(place: int) -> None:
        """What stands in the place above the next cut of it."""
        limit = cuts[waiting[place][-1]] if waiting[place] else None
        while rest[place] and (limit is None or _middle(rest[place][-1]) < (_middle(limit) if limit.line else limit.top)):
            ordered.append(rest[place].pop())

    place = 0
    while place < len(cells):
        read_down(place)
        if not waiting[place]:
            place += 1
            continue
        cut = cuts[waiting[place][-1]]
        # the places it crosses are read down to it from the left; one that waits for a cut higher up is read first
        behind = next((other for other in range(cut.first, cut.last + 1) if cuts[waiting[other][-1]] is not cut), None)
        if behind is not None:
            place = behind
            continue
        for other in range(cut.first, cut.last + 1):
            read_down(other)
            waiting[other].pop()
        if cut.line:
            ordered.append(cut.line)
        place = 0
    return ordered


def _middle(block: _Line | _Cut) -> float:
    return (block.top + block.bottom) / 2
