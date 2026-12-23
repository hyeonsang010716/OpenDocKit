"""The header of a table without a grid, read from the band between its top rule and the rule under the header, where the search
for aligned rows began below it.
"""

from bisect import bisect_right
from itertools import pairwise
import re
import statistics

from opendockit._compat import sum
from opendockit.extractors._pdf_banded_tables import _RULES_MAX, _rule_groups
from opendockit.extractors._pdf_bidi import _RIGHT_TO_LEFT
from opendockit.extractors._pdf_continued_tables import _is_value_piece
from opendockit.extractors._pdf_model import _Line, _original_lines_of, _Page, _Table, _visual_rows
from opendockit.markdown import render_table


# How far (pt) a rule may end short of the text of the table it belongs to.
_SHORT_OF_THE_TEXT = 6.0
# The rule under a header lies within this many line heights of the first row under it.
_RULE_OVER_A_ROW = 1.5
# A header is this many line heights high at most, and the text of one of its cells this long.
_HEADER_MAX_HEIGHT = 7.0
_HEADER_CELL_MAX = 60
# How far (pt) under a rule the lines of a header stand at most: seven lines of 11pt.
_HEADER_REACH = 80.0
# Words further apart than this share of the size of the text are two names: a space is a third of it at most.
_BETWEEN_NAMES = 0.5
# Within one piece the names stand this much further apart than the words of a name.
_WIDER_THAN_A_SPACE = 1.15
# A line alone in its row and this much larger than the text of the table is a title.
_LARGER_THAN_THE_TABLE = 1.15
# How far (pt) from the end of a rule a vertical line is the side of a box.
_SIDE_OF_A_BOX = 3.0
# What stands over a table and is not its header: a caption, the title of a part of it, a source ('Table 3', '<표 3>', '[표 3-1]',
# 'Panel B.').
_OVER_A_TABLE = re.compile(r"^[<\[(【〈《]?\s*(?:(?i:table|tab\.|tableau|tabelle|tabla|tabela|tabella|exhibit|panel|figure|fig\.)"
                           r"\s*(?:\d|[IVXA-Z]+\b)|(?i:source|sources|note|notes)\s*:|(?:표|그림)\s*(?:\d|[IVXA-Z]+\b)"
                           r"|(?:자료|출처)\s*:|[表図图]\s*\d)")


# The words of one piece of a header line: where each starts and ends, and its text.
_Piece = list[tuple[float, float, str]]


def _may_be_a_header(rule_tops: list[float], top: float) -> bool:
    """Whether a line at the height `top` may be the header of a table between rules (`rule_tops`, from the top down)."""
    index = bisect_right(rule_tops, top)
    return 2 <= len(rule_tops) <= _RULES_MAX and 0 < index < len(rule_tops) and top - rule_tops[index - 1] <= _HEADER_REACH


def _join_headers_between_rules(page: _Page) -> None:
    """Put the lines between the top rule of a table without a grid and the rule under them into it as its header row.

    A paper sets a table with a rule above its header, one under it and one at its end. Where the names stand close together
    pdfminer reads several as one line, too long for a cell, and where they stand over groups of columns they line up with
    nothing: the search for aligned rows then began with the first row of values, which became the header, and the names
    came out as paragraphs, some as headings, above it. Pinned by: test_pdf_header_bands.py
    """
    if page.simple or not 2 <= len(page.rules) <= _RULES_MAX or not page.tables:
        return
    groups = _rule_groups(page.rules)
    for table in page.tables:
        if len(table.lines) < 2 or not all(table.lines) or not table.spans or table.formula or table.merges or len(table.spans) != len(table.rows[0]):
            continue
        for left, right, tops in groups:
            if left > table.x0 + _SHORT_OF_THE_TEXT or right < table.x1 - _SHORT_OF_THE_TEXT:
                continue
            found = _top_rule(table, tops)
            if found is None:
                continue
            upper, lower = found
            two_levels = lower > table.top
            if _is_boxed(page, left, right, upper, max(lower, table.top)):
                continue
            band = _lines_of_band(page, table, left, right, upper)
            if any((line.top + line.bottom) / 2 > lower for line in band):
                continue  # a line between the rule and the first row found: a row of the table that was not
            header = _header_cells(page, table, band, two_levels) if band else None
            if header is not None:
                _put_on_top(table, header, band, two_levels)
                used = {id(original) for line in band for original in _original_lines_of(line)}
                page.lines = [line for line in page.lines if id(line) not in used]
                break


def _row_top(table: _Table, index: int) -> float:
    return min(line.top for line in table.lines[index])


def _top_rule(table: _Table, tops: list[float]) -> tuple[float, float] | None:
    """The rule over the header that `table` lacks and the one under it, among the rules of one width (`tops`, from the top
    down); None when it lacks none.

    The rule under the header lies right over the first row, or, where the last line of the header was found as the first row
    of the table, right under that row, which then holds no value. A table with a rule over its first row and one under it has
    its header, and the rule further up is the end of another table; so has one whose first row alone holds no value. In a
    table with a rule between all its rows the rows above the first are rows of its own.
    """
    height = statistics.median(line.height for row in table.lines for line in row)
    above = [y for y in tops if y < table.top + 1]
    second = _row_top(table, 1)
    under = next((y for y in tops if table.top + 1 < y < second + height / 2), None)
    valued = [any(_is_value_piece(line.text) for line in row) for row in table.lines]
    if above and table.top - above[-1] < height * _RULE_OVER_A_ROW:
        if under is not None or not valued[0] and all(valued[1:]):
            return None
        under = above.pop()
    elif under is None or valued[0]:
        return None
    if not above or table.top - above[-1] > height * _HEADER_MAX_HEIGHT:
        return None
    if len(above) > 1 and above[-1] - above[-2] < (table.top - above[-1]) * _RULE_OVER_A_ROW:
        return None
    return above[-1], under


def _is_boxed(page: _Page, left: float, right: float, upper: float, lower: float) -> bool:
    """Whether a vertical line stands at an end of the rules between the two heights: the side of a form, whose rows the search
    for ruled tables reads. The lines between the columns of a table without sides are no such side."""
    return any(min(abs(x - left), abs(x - right)) <= _SIDE_OF_A_BOX and top < lower - 1 and bottom > upper + 1
               for x, top, bottom in page.uprights)


def _lines_of_band(page: _Page, table: _Table, left: float, right: float, upper: float) -> list[_Line]:
    """The lines between the rule `upper` and the table, none when one reaches past the ends of the rule or another table
    stands there."""
    if any(other is not table and other.top < table.top and other.bottom > upper + 1 and other.x0 < right and other.x1 > left
           for other in page.tables):
        return []
    band = [line for line in page.lines if upper < (line.top + line.bottom) / 2 < table.top + 1 and line.x0 < right and line.x1 > left]
    if any(line.x0 < left - _SHORT_OF_THE_TEXT or line.x1 > right + _SHORT_OF_THE_TEXT or line.code or line.gone for line in band):
        return []
    return band


def _header_cells(page: _Page, table: _Table, band: list[_Line], two_levels: bool) -> list[str] | None:
    """The cells of the header row the lines of `band` make over the columns of `table`, or None when they are no header: a
    caption or a title (larger than the table), rows of values or with one word twice in a column, a formula, text from the first
    column over others that is not several names, names of more columns than were found, or names for less than half of
    the columns. Text read from the right is left as it is too."""
    own = [line for row in table.lines for line in row]
    large = statistics.median(line.size for line in own) * _LARGER_THAN_THE_TABLE
    if (any(_OVER_A_TABLE.match(line.text) or _RIGHT_TO_LEFT.search(line.text) for line in band)
            or any(len(row) == 1 and row[0].size > large for row in _visual_rows(band))):
        return None
    cells = [""] * len(table.spans)
    named: set[tuple[int, str]] = set()
    rows = [[piece for line in row for piece in _names_of(line)] for row in _visual_rows(band)]
    bottoms = [row[0].bottom for row in _visual_rows(band)]
    under = [[_columns_under(page, table, piece, pieces, bottom) for piece in pieces]
             for pieces, bottom in zip(rows, bottoms, strict=True)]
    for index, (pieces, places) in enumerate(zip(rows, under, strict=True)):
        texts = [_text_of(piece) for piece in pieces]
        if sum(map(_is_value_piece, texts)) * 2 > len(texts) or any(text.startswith("=") for text in texts):
            return None
        # Names over no column whose nearest has its own: columns of the table were not found. A single one is the first word of
        # a name set over two pieces ('Function' / 'ID').
        beside = [columns[0] for piece, columns in zip(pieces, places, strict=True) if not _is_over(table.spans[columns[0]], piece)]
        if sum(sum(column in columns for columns in places) > 1 for column in beside) > 1:
            return None
        lower = {column for row in under[index + 1:] for columns in row for column in columns}
        for piece, text, columns in zip(pieces, texts, places, strict=True):
            grouped = two_levels or lower.issuperset(columns)
            names = _names_by_column(table, piece, columns, grouped) if len(columns) > 1 else None
            # Text over several columns whose words have no certain places may be several names
            if names is None and len(columns) > 1 and (columns[0] == 0 or not grouped and len(piece) == 1 and " " in text):
                return None
            for column in columns:
                name = names[column] if names else text
                if (column, name) in named:
                    return None  # rows of a table say one thing twice ('Left' under 'Left'), the lines of a name do not
                named.add((column, name))
                cells[column] = _joined(cells[column], name)
    if sum(map(bool, cells)) * 2 < len(cells) or any(len(cell) > _HEADER_CELL_MAX for cell in cells):
        return None
    return cells


def _joined(upper: str, lower: str) -> str:
    """Two lines of a name as one; a word divided at the end of the first keeps its hyphen and has no space in it."""
    return f"{upper}{lower}" if upper.endswith("-") and upper[-2:-1].isalpha() and lower[:1].islower() else f"{upper} {lower}".strip()


def _names_of(line: _Line) -> list[_Piece]:
    """The words of a line of the header, those further apart than words are (`_BETWEEN_NAMES`) as separate pieces. A line whose
    words have no certain places is split where the page leaves room for a cell."""
    if not line.words:
        return [[piece] for piece in line.fine_parts or line.parts or ((line.x0, line.x1, line.text),)]
    pieces = [[line.words[0]]]
    for previous, word in pairwise(line.words):
        if word[0] - previous[1] > line.size * _BETWEEN_NAMES:
            pieces.append([])
        pieces[-1].append(word)
    return pieces


def _text_of(piece: _Piece) -> str:
    return " ".join(text.strip() for _, _, text in piece)


def _columns_under(page: _Page, table: _Table, piece: _Piece, row: list[_Piece], bottom: float) -> list[int]:
    """The columns of the table a piece of a line of its header (`row`) names: those over which the short rule right under it
    runs (`\\cmidrule`), shared with the other pieces over that rule, else those its text lies over, else the nearest."""
    start, end = piece[0][0], piece[-1][1]
    height = statistics.median(line.height for line in table.lines[0])
    for y, left, right in page.rules:
        if -2 <= y - bottom <= height and left <= start + 2 and end - 2 <= right and right - left < (table.x1 - table.x0) * 0.9:
            others = [other for other in row if left <= other[0][0] + 2 and other[-1][1] - 2 <= right]
            under = [index for index, (low, high) in enumerate(table.spans) if left - 2 <= (low + high) / 2 <= right + 2
                     and min(others, key=lambda other: abs(other[0][0] + other[-1][1] - low - high)) is piece]
            if under:
                return under
    over = [index for index, span in enumerate(table.spans) if _is_over(span, piece)]
    if any(table.spans[left][1] > table.spans[right][0] for left, right in pairwise(over)):
        # a cell over two columns makes the first one as wide as both: the name is over the one it shares a side with, or,
        # as near to both, the narrower
        over = [min(over, key=lambda index: (round(min(abs(table.spans[index][0] - start), abs(table.spans[index][1] - end))),
                                             table.spans[index][1] - table.spans[index][0]))]
    return over or [min(range(len(table.spans)), key=lambda index: abs(sum(table.spans[index]) - start - end))]


def _is_over(span: tuple[float, float], piece: _Piece) -> bool:
    """Whether a piece of a header lies over a column, by more than 30 % of the narrower of the two."""
    (low, high), start, end = span, piece[0][0], piece[-1][1]
    return min(high, end) - max(low, start) > min(high - low, end - start) * 0.3


def _names_by_column(table: _Table, piece: _Piece, columns: list[int], grouped: bool) -> dict[int, str] | None:
    """The words of a piece over several columns by the column each stands over, or None when they are one name. They are several
    when every column gets words and those of two columns stand further apart than those of one; where no column gets two
    words, unless they are the name of a group (`grouped`: each of the columns has its own name under them)."""
    places = [min(columns, key=lambda index: abs(sum(table.spans[index]) - start - end)) for start, end, _ in piece]
    if set(places) != set(columns) or places != sorted(places):
        return None
    gaps: dict[bool, list[float]] = {True: [], False: []}
    for (before, word), (first, second) in zip(pairwise(piece), pairwise(places), strict=True):
        gaps[first == second].append(word[0] - before[1])
    if grouped if not gaps[True] else min(gaps[False]) < max(gaps[True]) * _WIDER_THAN_A_SPACE:
        return None
    return {column: " ".join(word[2] for word, place in zip(piece, places, strict=True) if place == column) for column in columns}


def _put_on_top(table: _Table, header: list[str], band: list[_Line], two_levels: bool) -> None:
    """Put the cells of the header (`header`, read from the lines `band`) over the rows of the table, or, when its first row is
    the lower level of the header, before the cells of that row ('Vision-based' over 'Time (s)': 'Vision-based Time (s)')."""
    top, bottom = min(line.top for line in band), max(line.bottom for line in band)
    size = statistics.median(line.size for line in band)
    rest = 1 if two_levels else 0
    if two_levels:
        header = [_joined(upper, lower) for upper, lower in zip(header, table.rows[0], strict=True)]
        bottom = max(line.bottom for line in table.lines[0])
    table.rows = [header, *table.rows[rest:]]
    table.lines = [[_Line(top=top, bottom=bottom, x0=low, x1=high, text=cell, size=size)
                    for cell, (low, high) in zip(header, table.spans, strict=True) if cell], *table.lines[rest:]]
    table.top = top
    table.text = render_table(table.rows)
