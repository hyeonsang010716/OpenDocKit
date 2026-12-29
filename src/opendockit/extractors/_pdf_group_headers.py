"""The names over groups of columns ('2010' over 'Number' and 'Percent') of a table without a grid, and the names under them that
the search for aligned rows left above the table.
"""

from collections import Counter
from dataclasses import dataclass
from itertools import pairwise
import re
import statistics

from opendockit._compat import sum
from opendockit.extractors._pdf_bidi import _RIGHT_TO_LEFT
from opendockit.extractors._pdf_continued_tables import _YEAR_OR_DATE, _is_value_piece
from opendockit.extractors._pdf_header_bands import _OVER_A_TABLE, _is_over, _joined, _names_of, _Piece, _text_of
from opendockit.extractors._pdf_model import _Line, _original_lines_of, _Page, _Table, _visual_rows
from opendockit.markdown import render_table


# The rows of a header above the first row of values at most, and how far (line heights) one stands from the next,
# without a rule between them and with one.
_HEADER_ROWS_MAX = 7
_ROW_GAP = 1.7
_RULED_ROW_GAP = 2.7
# How far (pt) a line may reach past the sides of its table.
_PAST_THE_SIDE = 12.0
# The words of the name of a group, and the characters of the name of a column, at most.
_GROUP_WORDS_MAX = 8
_NAME_MAX = 60
# A number with what may stand around it, and what stands in the place of one.
_AMOUNT = re.compile(r"[(+\-\u2212\u00b1<>~]*\s*(?:US\$|[$\u20ac\u00a3\u00a5\u20a9])?\s*\d[\d\s.,]*\)?\s*"
                     r"(?:%|[$\u20ac\u00a3\u00a5\u20a9]|[A-Za-z\u00b5]{1,3})?\)?[*\u2020\u2021]*|[$\u20ac\u00a3\u00a5\u20a9\-\u2013\u2014]|(?i:n/?a)"
                     r"|(?:US\$|[$\u20ac\u00a3\u00a5\u20a9])\s*(?:\((?!0+\))[\d.,]+\)|[\-\u2013\u2014])|[\-\u2013\u2014]\s*%")
_AMOUNT_MAX = 30
# A line that says something about the table: a unit or a remark in brackets, a label with its value, a numbered note or heading.
_NOTE = re.compile(r"^[(\[\uff08].*[)\]\uff09]$|[:\uff1a]\s*\S|^\(?\d+[.)]\s|^[\uac00-\ud558]\.\s")
# How far from the middle of its columns a name without a rule stands at most, as a share of their width.
_OFF_THE_MIDDLE = 0.2
# The lines of one name stand no further apart than this share of their height.
_LINE_GAP = 0.8
# A rule over a group is this much (pt) longer than its name at least, or ends no further than this from the ends of the columns.
_PAST_THE_NAME, _WITH_THE_COLUMNS = 4.0, 6.0
# How far (pt) a rule may end short of the middle of a column it is over, and of the name over it, at most.
_RULE_SLACK = 2.0


@dataclass(slots=True)
class _Level:
    """One row of a header: its lines, and its names with the first and last column each stands over."""

    lines: list[_Line]
    names: list[tuple[str, int, int]]
    groups: int = 0


def _join_group_headers(page: _Page) -> None:
    """Put the names over groups of columns into the table they stand over, with the rows of names between them and its first
    row, and write the header with the spans of its names.

    The search for aligned rows takes a row for a row of the table when its pieces line up with the columns. A name over
    several columns lines up with none: it came out as a paragraph above the table, the names under it with it when they are
    set in several lines, or it stood in the table over the one column its middle falls in. Nothing then said which 'Number'
    was that of 2010. Pinned by: test_pdf_group_headers.py
    """
    if page.simple:
        return
    for table in page.tables:
        if (len(table.lines) < 2 or len(table.lines) != len(table.rows) or not all(table.lines) or len(table.spans) < 3
                or any(len(row) != len(table.spans) for row in table.rows) or table.formula or table.merges
                or table.cells or table.authors or table.stated or table.continued):
            continue
        above = _rows_above(page, table)
        found = None
        for inside in range(_header_rows_inside(table) + 1):
            if found is not None and _is_over(table.spans[0], _whole(table.lines[inside - 1][0])):
                break  # every column has its name: only the further lines of the names, beside an empty corner, are of the header
            header = _header_of(page, table, above, inside)
            if header is not None:
                found = header, inside
            elif found is not None:
                break
        if found is not None:
            _write_header(page, table, *found)


def _put_group_headers_on_top(page: _Page, table: _Table, rows: list[list[_Line]]) -> bool:
    """Put `rows`, those over the first rule inside a table read from its region (`_pdf_named_tables`), over its rows when they
    name groups of columns; whether they do."""
    if len(table.spans) < 3 or not table.lines or any(len(row) != len(table.spans) for row in table.rows) or not all(table.lines):
        return False
    header = _header_of(page, table, rows, 0)
    if header is None or sum(len(level.lines) for level in (*header[0], *header[1])) < sum(map(len, rows)):
        return False
    _write_header(page, table, header, 0)
    return True


def _header_rows_inside(table: _Table) -> int:
    """How many rows at the top of the table hold no value: the most its header may have, where a row under them has some."""
    for index, row in enumerate(table.lines[:_HEADER_ROWS_MAX]):
        if any(_is_amount(line.text) for line in row) and not _counts_up(row):
            return index
    return 0


def _is_amount(text: str) -> bool:
    """Whether a piece is a value: more than `_is_value_piece` takes for one, whose number may have a unit, a currency sign, a
    space in it or brackets around it ('61 kg', '$ 5 ,018', '(61)'), or stand for none ('n/a', '$'). A year is a name, and so is
    the unit '$(000)'."""
    text = text.strip()
    return _is_value_piece(text) or len(text) <= _AMOUNT_MAX and bool(_AMOUNT.fullmatch(text)) and not _YEAR_OR_DATE.match(text)


def _counts_up(row: list[_Line]) -> bool:
    """Whether the numbers of a row are names that count its columns ('PK | K | 1 | 2 | 3', '(1) | (2) | (3)')."""
    numbers = [line.text.strip().strip("()") for line in row if _is_amount(line.text)]
    return len(numbers) > 2 and all(number.isdecimal() and len(number) < 3 for number in numbers) and [
        int(number) for number in numbers] == list(range(int(numbers[0]), int(numbers[0]) + len(numbers)))


def _rows_above(page: _Page, table: _Table, wide_last: bool = False) -> list[list[_Line]]:
    """The rows of lines right above the table that may be its header, from the top down: each near the next one, within the
    sides of the table and no caption. With `wide_last` a line may reach past the right side where it begins over the last column."""
    lines = [line for line in page.lines if line.bottom <= table.top + 2 and line.x0 < table.x1 and line.x1 > table.x0]
    size = statistics.median(line.size for row in table.lines for line in row)
    rows: list[list[_Line]] = []
    top = table.top
    for row in reversed(_visual_rows(lines)):
        bottom = max(line.bottom for line in row)
        apart = _RULED_ROW_GAP if any(bottom - 2 <= y <= top + 2 for y, _, _ in page.rules) else _ROW_GAP
        if (len(rows) == _HEADER_ROWS_MAX or top - bottom > row[0].height * apart
                or any(_is_past_the_sides(table, line, wide_last) or line.code or line.gone
                       or line.size > size * 1.3 or _OVER_A_TABLE.match(line.text) or _RIGHT_TO_LEFT.search(line.text) for line in row)
                or any(other is not table and other.top < table.top and other.bottom > row[0].top and other.x0 < table.x1
                       and other.x1 > table.x0 for other in page.tables)):
            break
        rows.append(row)
        top = min(line.top for line in row)
    return rows[::-1]


def _is_past_the_sides(table: _Table, line: _Line, wide_last: bool) -> bool:
    if line.x0 < table.x0 - _PAST_THE_SIDE:
        return True
    return line.x1 > table.x1 + _PAST_THE_SIDE and not (
        wide_last and line.x0 > table.spans[-2][1] and _is_over(table.spans[-1], _whole(line)))


def _header_of(page: _Page, table: _Table, above: list[list[_Line]], inside: int) -> tuple[list[_Level], list[_Level]] | None:
    """The rows of the header from the highest one that names a group, and the rows under them that begin the table (a title of
    its first rows, that begins in the first column and stands alone); None when no row names one, one of them is no row of a
    header, or the names of the highest one begin in a line over it that does not come with them."""
    rows = [*above, *table.lines[:inside]]
    labels: list[_Level] = []
    while len(rows) > 1 and len(rows[-1]) == 1 and len(_names_of(rows[-1][0])) == 1 and rows[-1][0].x0 <= table.spans[0][0] + _PAST_THE_SIDE:
        labels.insert(0, _Level(rows[-1], [(rows.pop()[0].text, 0, 0)]))
    levels: list[_Level] = []
    highest, left_over = 0, None
    for row in reversed(rows):
        if levels and levels[0].groups and _with_the_line_over(page, table, row, levels[0]):
            left_over = None
            continue
        if highest == len(levels):
            left_over = row
        level = _level(page, table, row, levels)
        if level is None:
            break
        levels.insert(0, level)
        if level.groups:
            highest, left_over = len(levels), None
    levels = levels[-highest:] if highest else []
    if len(levels) < 2 or len(levels) + len(labels) < inside:
        return None
    if left_over is not None and _begins_a_name(page, table, left_over, levels[0]):
        return None
    lowest = max(index for index, level in enumerate(levels) if level.groups)
    named = {column for level in levels[lowest + 1:] for _, column, _ in level.names}
    if not all(named.issuperset(range(first, last + 1)) for level in levels[:lowest + 1] for _, first, last in level.names if last > first):
        return None
    return levels, labels


def _goes_on_in(page: _Page, row: list[_Line], level: _Level) -> bool:
    """Whether a row stands over a level as the lines of one text do: close to it, with no rule between."""
    bottom, top = max(line.bottom for line in row), min(line.top for line in level.lines)
    return top - bottom < row[0].height * _LINE_GAP and not any(
        bottom - 2 <= y <= top + 2 and left < line.x1 and right > line.x0 for y, left, right in page.rules for line in row)


def _with_the_line_over(page: _Page, table: _Table, row: list[_Line], level: _Level) -> bool:
    """Put the pieces of a row over the highest level so far before the names they begin ('Three months ended' over 'June 30,',
    which has the rule); whether the row is the upper line of those names, one of a group among them."""
    if not _goes_on_in(page, row, level):
        return False
    names = list(level.names)
    of_a_group = False
    for piece in (piece for line in row for piece in _names_of(line)):
        middle = (piece[0][0] + piece[-1][1]) / 2
        index = next((index for index, (_, first, last) in enumerate(names)
                      if table.spans[first][0] - _RULE_SLACK <= middle <= table.spans[last][1] + _RULE_SLACK), None)
        text = _text_of(piece)
        if index is None:
            first, last = _columns_over(table, piece)
            if first != last or any(left <= first <= right for _, left, right in names):
                return False
            names.append((text, first, first))
            continue
        lower, first, last = names[index]
        if (names[index] != level.names[index] or _is_amount(text) or len(text) + len(lower) >= _NAME_MAX * 2
                or len(text.split()) + len(lower.split()) > _GROUP_WORDS_MAX * 2
                or piece[0][0] < table.spans[first][0] - _PAST_THE_SIDE or piece[-1][1] > table.spans[last][1] + _PAST_THE_SIDE):
            return False
        names[index] = _joined(text, lower), first, last
        of_a_group = of_a_group or last > first
    if not of_a_group:
        return False
    level.names = sorted(names, key=lambda name: name[1])
    level.lines = [*row, *level.lines]
    return True


def _begins_a_name(page: _Page, table: _Table, row: list[_Line], level: _Level) -> bool:
    """Whether a row left over the header begins a name in it: it stands right over it, and a line of it that begins after the
    first column (one that begins there is a title or a sentence) reaches over a group, or one ends in the middle of a word.
    Half a name in the table and half over it is worse than all of it over the table."""
    if not _goes_on_in(page, row, level):
        return False
    groups = [(table.spans[first][0], table.spans[last][1]) for _, first, last in level.names if last > first]
    return any(line.text.endswith("-") or line.x0 > table.spans[0][1] and any(line.x0 < right and line.x1 > left for left, right in groups)
               for line in row)


def _whole(line: _Line) -> _Piece:
    return [(line.x0, line.x1, line.text)]


def _level(page: _Page, table: _Table, row: list[_Line], under: list[_Level]) -> _Level | None:
    """The names of a row of lines over the columns of the table, or None when it is no row of its header."""
    pieces = [part for line in row for piece in _names_of(line) for part in _repeated(table, piece)]
    if sum(_is_amount(_text_of(piece)) for piece in pieces) * 2 > len(pieces) and not _counts_up(row):
        return None
    if len(pieces) == 1 and under and _NOTE.search(_text_of(pieces[0])):
        return None
    bottom = max(line.bottom for line in row)
    height = row[0].height
    ruled = [_ruled_columns(page, table, piece, pieces, bottom, height) for piece in pieces]
    over = [columns or _columns_over(table, piece) for columns, piece in zip(ruled, pieces, strict=True)]
    if not any(ruled) and under and (groups := _groups_of_the_same_names(table, pieces, under[0])):
        ruled = over = groups
    elif any(ruled) and not _stand_over_their_columns(table, pieces, over):
        return None
    if any(columns and columns[0] == 0 for columns in ruled):
        # The first column holds the names of the rows. A name over it and others is that of one of two tables set side by
        # side, a title, the head of a letter or a field of a form.
        return None
    if len(pieces) == 1 and ruled[0] and not _is_a_lone_group(page, table, pieces[0], ruled[0], bottom, under):
        return None
    names: list[tuple[str, int, int]] = []
    for piece, proved, (first, last) in zip(pieces, ruled, over, strict=True):
        text = _text_of(piece)
        if last > first and (proved is None or len(text.split()) > _GROUP_WORDS_MAX) or len(text) > _NAME_MAX:
            return None
        names.append((text, first, last))
    if any(left[2] >= right[1] for left, right in pairwise(names)):
        return None
    return _Level(row, names, sum(last > first for _, first, last in names))


def _repeated(table: _Table, piece: _Piece) -> list[_Piece]:
    """The piece cut into the names it says one after another ('September 30, September 30,'), each over a column of its own."""
    words = [word[2] for word in piece]
    for length in range(1, len(words) // 2 + 1):
        if len(words) % length == 0 and words == words[:length] * (len(words) // length):
            parts = [piece[start:start + length] for start in range(0, len(words), length)]
            over = [[index for index, span in enumerate(table.spans) if _is_over(span, part)] for part in parts]
            if all(len(columns) == 1 for columns in over) and len({columns[0] for columns in over}) == len(parts):
                return parts
    return [piece]


def _ruled_columns(page: _Page, table: _Table, piece: _Piece, row: list[_Piece], bottom: float, height: float) -> tuple[int, int] | None:
    """The first and last of the columns under the short rule right under a name, two or more and not all, where no other name
    of the row stands over that rule; None without one. A rule as long as the name is a line under its words (an underlined
    title), unless it begins and ends with the columns."""
    start, end = piece[0][0], piece[-1][1]
    for y, left, right in page.rules:
        if not (-2 <= y - bottom <= height and left <= start + _RULE_SLACK and end - _RULE_SLACK <= right):
            continue
        if any(other is not piece and other[0][0] < right and other[-1][1] > left for other in row):
            continue
        columns = [index for index, (low, high) in enumerate(table.spans) if left - _RULE_SLACK <= (low + high) / 2 <= right + _RULE_SLACK]
        if 1 < len(columns) < len(table.spans) and (
                (right - left) - (end - start) >= _PAST_THE_NAME
                or max(abs(left - table.spans[columns[0]][0]), abs(right - table.spans[columns[-1]][1])) <= _WITH_THE_COLUMNS):
            return columns[0], columns[-1]
    return None


def _is_a_lone_group(page: _Page, table: _Table, piece: _Piece, columns: tuple[int, int], bottom: float, under: list[_Level]) -> bool:
    """Whether the only name of a row, with a rule under it, names a group, and is no title, note or date with a line under it: it
    stands at the middle of its columns or of its rule, and near the names under it."""
    if not under or min(line.top for line in under[0].lines) - bottom > (under[0].lines[0].height * _ROW_GAP):
        return False
    middle = (piece[0][0] + piece[-1][1]) / 2
    return _stands_at_the_middle(table, piece, *columns) or any(
        -2 <= y - bottom <= under[0].lines[0].height and abs(left + right - 2 * middle) / 2 <= (right - left) * _OFF_THE_MIDDLE / 2
        for y, left, right in page.rules if left < middle < right)


def _stand_over_their_columns(table: _Table, pieces: list[_Piece], over: list[tuple[int, int]]) -> bool:
    """Whether each name without a rule, in a row where others have one, stands over the one column it is given: one between two
    columns that no other name is over names both ('special offices' over '2017 | 2016'), and nothing shows how many."""
    taken = {column for first, last in over for column in range(first, last + 1)}
    centres = [sum(span) / 2 for span in table.spans]
    of_groups = {_text_of(piece) for piece, (first, last) in zip(pieces, over, strict=True) if last > first}
    for piece, (first, last) in zip(pieces, over, strict=True):
        middle = (piece[0][0] + piece[-1][1]) / 2
        beside = first - 1 if middle < centres[first] else first + 1
        if first == last and _text_of(piece) in of_groups:
            return False  # the name of a group in this very row
        if (first == last and 0 < beside < len(centres) and beside not in taken and abs(piece[0][0] - table.spans[first][0]) > _PAST_THE_NAME
                and abs(middle - centres[first]) > abs(centres[beside] - centres[first]) * _OFF_THE_MIDDLE):
            return False
    return True


def _columns_over(table: _Table, piece: _Piece) -> tuple[int, int]:
    """The first and last of the columns a name lies over, else the nearest one."""
    over = [index for index, span in enumerate(table.spans) if _is_over(span, piece)]
    over = over or [min(range(len(table.spans)), key=lambda index: abs(sum(table.spans[index]) - piece[0][0] - piece[-1][1]))]
    return over[0], over[-1]


def _groups_of_the_same_names(table: _Table, pieces: list[_Piece], under: _Level) -> list[tuple[int, int]] | None:
    """The columns of each of the names (two or more) of a row without rules, when they are the names of groups: the columns say
    the same names again under each ('2009 | 2010 | 2009 | 2010'), none of them the first column, and each name stands at the
    middle of its columns. None otherwise."""
    count, width = len(pieces), len(table.spans)
    for each in range(2, (width - 1) // count + 1 if count > 1 else 0):
        for start in range(1, width - each * count + 1):
            groups = [(first, first + each - 1) for first in range(start, start + each * count, each)]
            if _same_names(groups, under) and all(_stands_at_the_middle(table, piece, *columns)
                                                  for piece, columns in zip(pieces, groups, strict=True)):
                return groups
    return None


def _stands_at_the_middle(table: _Table, piece: _Piece, first: int, last: int) -> bool:
    left, right = table.spans[first][0], table.spans[last][1]
    return left - _PAST_THE_SIDE <= piece[0][0] and piece[-1][1] <= right + _PAST_THE_SIDE and (
        abs(piece[0][0] + piece[-1][1] - left - right) / 2 <= (right - left) * _OFF_THE_MIDDLE)


def _same_names(groups: list[tuple[int, int]], under: _Level) -> bool:
    """Whether the columns of each of two groups or more have the same names, two or more different ones."""
    by_column = {column: text for text, column, last in under.names if column == last}
    said = [tuple(by_column.get(column) for column in range(first, last + 1)) for first, last in groups]
    return len(said) > 1 and None not in said[0] and len(set(said[0])) > 1 and Counter(said)[said[0]] == len(said)


def _write_header(page: _Page, table: _Table, header: tuple[list[_Level], list[_Level]], inside: int) -> None:
    """Put the rows of the header over the rows of the table: as one row of names ('2010 Number') in `rows`, and as they stand, with
    what each name spans, in `unmerged_header` and `merges`."""
    levels, labels = header
    width = len(table.spans)
    lowest = max(index for index, level in enumerate(levels) if level.groups) + 1
    grid = [[""] * width for _ in range(lowest + 1)]
    merges = []
    for index, level in enumerate(levels):
        for text, first, last in level.names:
            place = min(index, lowest)
            grid[place][first] = _joined(grid[place][first], text)
            if last > first:
                merges.append((place, first, 1, last - first + 1))
    covered = {column for _, first, _, count in merges for column in range(first, first + count)}
    for column in set(range(width)) - covered:
        # a name beside the groups is one cell over all rows of the header
        text = ""
        for row in grid:
            text, row[column] = _joined(text, row[column]), ""
        grid[0][column] = text
    kept = [index for index, row in enumerate(grid) if any(row)]  # a line of a name beside the groups was all of its row
    grid = [grid[index] for index in kept]
    merges = [(kept.index(row), first, *size) for row, first, *size in merges]
    merges += [(0, column, len(grid), 1) for column in set(range(width)) - covered if grid[0][column]]
    flat = [""] * width
    for index, row in enumerate(grid):
        spans = {first: count for at, first, _, count in merges if at == index}
        for column, text in enumerate(row):
            for covered_column in range(column, column + spans.get(column, 1)) if text else ():
                flat[covered_column] = _joined(flat[covered_column], text)
    band = [line for level in (*levels, *labels) for line in level.lines]
    top, bottom = min(line.top for level in levels for line in level.lines), max(line.bottom for level in levels for line in level.lines)
    size = statistics.median(line.size for line in band)
    table.rows = [flat, *([level.names[0][0], *[""] * (width - 1)] for level in labels), *table.rows[inside:]]
    table.lines = [[_Line(top=top, bottom=bottom, x0=low, x1=high, text=cell, size=size)
                    for cell, (low, high) in zip(flat, table.spans, strict=True) if cell],
                   *(level.lines for level in labels), *table.lines[inside:]]
    table.unmerged_header = (tuple(flat), *map(tuple, grid))
    table.merges = tuple(sorted(merges))
    table.top = min(table.top, top)
    table.text = render_table(table.rows)
    used = {id(original) for line in band for original in _original_lines_of(line)}
    page.lines = [line for line in page.lines if id(line) not in used]
