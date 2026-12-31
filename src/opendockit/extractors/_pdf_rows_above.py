"""The first rows of a table without a grid that the search for aligned rows left over it, between its names and the rows it found."""

from dataclasses import replace
import re

from opendockit.extractors._pdf_group_headers import _RIGHT_TO_LEFT, _ROW_GAP, _RULED_ROW_GAP, _is_amount
from opendockit.extractors._pdf_header_bands import _OVER_A_TABLE, _is_over, _names_of, _text_of
from opendockit.extractors._pdf_model import _Line, _Page, _Table, _visual_rows


# The rows left over a table at most, titles included.
_ROWS_MAX = 12
# How far (line heights) the title of the rows begins before them at most: they are indented under it.
_INDENT = 3.0
# A text larger than the rows by this much is no title of theirs, nor a bold one by the second.
_LARGER = 1.15
_BOLD_AND_LARGER = 1.05
_NOT_MEANINGFUL = re.compile(r"(?i:n\.?\s?[am]\.?|n/[am])")
_SIGN = r"(?:US\$|[$\u20ac\u00a3\u00a5\u20a9])"
_IS_SIGN, _SIGN_BEHIND = re.compile(_SIGN), re.compile(rf"(?<=[\d)\-\u2013\u2014])\s+({_SIGN})$")
_IS_DASH = re.compile(r"[\-\u2013\u2014]")
# The amounts of a piece that holds several: a space may stand before the bracket that closes one ('(8,123 )').
_AMOUNTS = re.compile(rf"{_SIGN}|\([^()\s]+\s?\)%?|[^\s()]+")


def _with_the_rows_above(page: _Page, table: _Table) -> tuple[_Table, list[_Line], list[_Line]] | None:
    """The table with the rows of values that stand right over it, the lines they were read from and the titles among these; None
    when there are none and no title of its rows begins before them.

    A row with a value missing, or with signs of a currency between its amounts, lines up with no other: the search began under
    it. The names are looked for over what this returns, and it is thrown away when they are not found.
    Pinned by: test_pdf_rows_above.py
    """
    lines = [line for line in page.lines if line.bottom <= table.top + 2 and line.x0 < table.x1 and line.x1 > table.x0 - line.height * _INDENT]
    size, start = max(line.size for line in table.lines[0]), table.spans[0][0]
    rows: list[list[_Line]] = []
    taken: list[_Line] = []
    titles: list[_Line] = []
    among: list[_Line] = []
    top = table.top
    for row in reversed(_visual_rows(lines)):
        bottom, height = max(line.bottom for line in row), row[0].height
        ruled = any(bottom - 2 <= y <= top + 2 for y, _, _ in page.rules)
        if (len(rows) + len(titles) >= _ROWS_MAX or top - bottom > height * (_RULED_ROW_GAP if ruled else _ROW_GAP)
                or any(line.size > size * (_BOLD_AND_LARGER if line.bold else _LARGER) or line.code or line.gone
                       or _RIGHT_TO_LEFT.search(line.text) for line in row)
                or any(other is not table and other.top < table.top and other.bottom > row[0].top and other.x0 < table.x1
                       and other.x1 > table.x0 for other in page.tables)):
            break
        if _is_a_title(table, row, height):
            titles.insert(0, row[0])
        elif cells := _cells_of(table, row):
            rows = [cells, *([line] for line in titles), *rows]
            taken += [*row, *titles]
            among = [*titles, *among]
            titles = []
        elif _may_be_of_the_table(table, row):
            return None
        else:
            break
        top = min(line.top for line in row)
    start = min([start, *(line.x0 for line in (*taken, *titles))])
    if not rows and start == table.spans[0][0]:
        return None
    spans = ((start, max([table.spans[0][1], *(row[0].x1 for row in rows if row[0].x1 < table.spans[1][0])])), *table.spans[1:])
    return replace(table, rows=[*(_texts_of(row, spans) for row in rows), *table.rows], lines=[*rows, *table.lines], spans=spans,
                   x0=min(table.x0, start), top=min([table.top, *(line.top for line in taken)])), taken, among


def _is_a_title(table: _Table, row: list[_Line], height: float) -> bool:
    """Whether a row is one short text over the first column, or begins a little before it."""
    return (len(row) == 1 and len(_names_of(row[0])) == 1 and not _is_amount(row[0].text) and not _OVER_A_TABLE.match(row[0].text)
            and table.x0 - height * _INDENT <= row[0].x0 <= table.x0 + height * _INDENT and row[0].x1 < table.spans[1][0])


def _may_be_of_the_table(table: _Table, row: list[_Line]) -> bool:
    """Whether a row that is none of values has a bare number beside its label: a row of the table with a text in it ('Closing | 4,071 |
    see note') and names ('Pieces | 1,000 | 5,000 | 10,000 or more') look the same."""
    texts = [_text_of(piece) for line in sorted(row, key=lambda line: line.x0) for piece in _names_of(line)]
    return (min(line.x0 for line in row) < table.spans[0][1] and not _is_amount(texts[0])
            and any(_is_amount(text) and any(map(str.isdigit, text)) and not any(map(str.isalpha, text)) for text in texts[1:]))


def _cells_of(table: _Table, row: list[_Line]) -> list[_Line] | None:
    """The cells of a row of the table: a text in the first column and amounts, each over a column of its own; None
    when it is no such row. A sign of a currency goes to the amount at its right, also from behind the amount before it."""
    pieces = sorted(((piece[0][0], piece[-1][1], _text_of(piece)) for line in row for piece in _names_of(line)), key=lambda piece: piece[0])
    pieces = [*pieces[:1], *(part for piece in pieces[1:] for part in _amounts_of(table, piece))]
    top, bottom, size = min(line.top for line in row), max(line.bottom for line in row), row[0].size
    if len(pieces) < 2 or _is_amount(pieces[0][2]) or pieces[0][1] >= table.spans[1][0] or pieces[0][0] < table.x0 - row[0].height * _INDENT:
        return None
    cells = [_Line(top=top, bottom=bottom, x0=pieces[0][0], x1=pieces[0][1], text=pieces[0][2], size=size)]
    waiting: tuple[float, str] | None = None
    first = next((text for _, _, text in pieces[1:] if not _IS_DASH.fullmatch(text)), "")
    signed = bool(_IS_SIGN.match(first))
    for x0, x1, text in pieces[1:]:
        if _IS_SIGN.fullmatch(text):
            if waiting:
                return None
            waiting = x0, text
            continue
        begin = x0
        if waiting:
            begin, text, waiting = waiting[0], f"{waiting[1]} {text}", None
        if signed and (behind := _SIGN_BEHIND.search(text)):
            end = x0 + (x1 - x0) * behind.start() / len(text)
            text, waiting, x1 = text[:behind.start()], (x1, behind[1]), end
        if not _is_amount(text) and not _NOT_MEANINGFUL.fullmatch(text):
            return None
        cells.append(_Line(top=top, bottom=bottom, x0=begin, x1=x1, text=text, size=size))
    columns = [_column_of(table, cell) for cell in cells[1:]]
    return cells if waiting is None and None not in columns and len(set(columns)) == len(columns) >= 1 else None


def _amounts_of(table: _Table, piece: tuple[float, float, str]) -> list[tuple[float, float, str]]:
    """The amounts of a piece that holds several with the signs of a currency before them ('$ 14,276 $ 8,516 $'), whose words stand too
    near each other to be told apart: one for each column whose middle the piece runs over, else the piece as it is. A sign at its end
    is that of the amount after it.
    Pinned by: test_pdf_rows_above.py::test_amounts_with_signs_between_them_are_as_many
    """
    x0, x1, text = piece
    parts = _AMOUNTS.findall(text)
    amounts = [index for index, part in enumerate(parts) if not _IS_SIGN.fullmatch(part)]
    columns = [span for span in table.spans[1:] if x0 < (span[0] + span[1]) / 2 < x1]
    if len(amounts) < 2 or len(amounts) == len(parts) or len(amounts) != len(columns) or not all(_is_amount(parts[index]) for index in amounts):
        return [piece]
    found: list[tuple[float, float, str]] = []
    for index, (low, high) in zip(amounts, columns, strict=True):
        signs = parts[amounts[len(found) - 1] + 1 if found else 0:index]
        if len(signs) > 1:
            return [piece]
        found.append((low, high, " ".join([*signs, parts[index]])))
    behind = parts[amounts[-1] + 1:]
    return [piece] if len(behind) > 1 else [*found, *((x1, x1, sign) for sign in behind)]


def _column_of(table: _Table, cell: _Line) -> int | None:
    over = [index for index, span in enumerate(table.spans) if index and _is_over(span, [(cell.x0, cell.x1, cell.text)])]
    return over[0] if len(over) == 1 else None


def _texts_of(row: list[_Line], spans: tuple[tuple[float, float], ...]) -> list[str]:
    texts = [row[0].text.strip(), *[""] * (len(spans) - 1)]
    for cell in row[1:]:
        texts[max(range(1, len(spans)), key=lambda index: min(spans[index][1], cell.x1) - max(spans[index][0], cell.x0))] = cell.text
    return texts
