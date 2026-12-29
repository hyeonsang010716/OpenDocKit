"""Currency signs of a table without a grid that stand apart from their amounts: columns that hold nothing else, and signs read
as the end of the amount before.
"""

from dataclasses import replace
from itertools import pairwise
import re

from opendockit._compat import sum
from opendockit.extractors._pdf_bidi import _RIGHT_TO_LEFT
from opendockit.extractors._pdf_model import _Line, _Page, _Table
from opendockit.markdown import render_table


# A currency sign.
_SIGN = re.compile(r"(?:US|A|C|NZ|HK|S|R)?\$|[\u20ac\u00a3\u00a5\u20a9]")
# What stands at its right: an amount of money, the dash of none or what is written for none. No share ('19 %').
_AMOUNT = re.compile(r"[(+\-\u2212\u2013\u2014]*\s?\d(?:\s?[\d.,])*(?:\s?\))?|[-\u2212\u2013\u2014]+|(?i:n/?[am]|n\.[am]\.|nil|none)")
# The mark of a note behind it ('82,300*', '82,300 (1)').
_NOTE_MARK = re.compile(r"\s?(?:[*\u2020\u2021]+|\(\d\)|\([a-z]\))$")
# An amount with a sign behind it: its own, or that of the next one.
_SIGN_BEHIND = re.compile(rf"(?P<amount>(?:(?:{_SIGN.pattern})\s?)?(?:{_AMOUNT.pattern}))\s?(?P<sign>{_SIGN.pattern})")
# Characters of an amount at most.
_AMOUNT_MAX = 40


def _join_sign_columns(page: _Page) -> None:
    """Put each currency sign that stands apart from its amount, at the left edge of a column of amounts, into its cell.

    A statement sets the sign at the left edge of the column and the amount at its right edge, in its first row and its
    totals alone. The search for aligned rows took the signs for a column of their own, which can have no name, so no column
    of the table got one (`_pdf_names_above` puts names over a table only when every column has its own).
    Pinned by: test_pdf_sign_columns.py"""
    for table in page.tables:
        if len(table.spans) > 2 and not (table.formula or table.cells or table.merges or table.authors or table.stated or table.continued):
            _join(table)


def _join(table: _Table) -> None:
    count = len(table.spans)
    if any(len(row) != count for row in table.rows) or table.lines and len(table.lines) != len(table.rows):
        return
    if any(_RIGHT_TO_LEFT.search(cell) for row in table.rows for cell in row):
        return
    rows, lines, spans = [list(row) for row in table.rows], [list(row) for row in table.lines], list(table.spans)
    given = _give_signs_back(rows)
    signs = [column for column in range(1, count - 1) if _is_of_signs(rows, column)]
    if not all(_sign_before_the_first(row) for column in signs for row in rows if row[column]) and (
            len(signs) < 2 or any(not _is_sparse(rows, column) or _is_nearer_to_the_left(spans, column) for column in signs)):
        return  # the signs may as well be those of the amounts at their left ('1.204,00 | € | 1.100,00 | €')
    if not signs and not given or _all_signs([row[-1] for row in rows]):
        return
    if lines:
        # the steps after this one read the pieces of the rows as well: the names of groups, the header of the next page
        joined = [_with_joined_signs(row, [spans[column] for column in signs], [spans[column] for column in given.get(index, ())])
                  for index, row in enumerate(lines)]
        if None in joined:
            return
        lines = [row for row in joined if row is not None]
    for row in rows:
        for column in reversed(signs):
            sign = row.pop(column)
            row[column] = f"{sign} {row[column]}" if sign else row[column]
    # the amounts of a column end where those do that had no sign of the next behind them
    for column in {column for columns in given.values() for column in columns}:
        ends = [line.x1 for row in table.lines for line in row if line.text and spans[column][0] <= _middle(line) <= spans[column][1]
                and not _behind(line.text)]
        if ends:
            spans[column] = spans[column][0], max(ends)
    for column in reversed(signs):
        start, _ = spans.pop(column)
        spans[column] = min(start, spans[column][0]), spans[column][1]
    table.rows, table.lines, table.spans = rows, lines, tuple(spans)
    table.text = render_table(rows)


def _give_signs_back(rows: list[list[str]]) -> dict[int, list[int]]:
    """Give each sign that was read as the end of an amount to the next amount of its row, and return the
    columns they stood in, by the number of the row.

    '$ | 80,453 $ | 79,537 $ | 78,186': the sign at the left edge of a column stands nearer to the amount before it. Where a
    currency is written behind its amount ('207,607 €') the last one of the row has it behind it too, and the first none
    before; signs of several currencies in a row stay."""
    columns: dict[int, list[int]] = {}
    for number, row in enumerate(rows):
        values = [column for column in range(1, len(row)) if row[column] and not _is_sign(row[column])]
        behind = {column: found for column in values if (found := _behind(row[column]))}
        if not behind or values[-1] in behind:
            continue
        before, after = _sign_before_the_first(row), dict(pairwise(values))
        if before is None or any(found["sign"] != before for found in behind.values()) or not all(
                _is_amount(behind[after[column]]["amount"] if after[column] in behind else row[after[column]]) for column in behind):
            continue
        for column, found in behind.items():
            row[column] = found["amount"].strip()
        for column, found in behind.items():
            row[after[column]] = f"{found['sign']} {row[after[column]]}"
        columns[number] = list(behind)
    return columns


def _is_of_signs(rows: list[list[str]], column: int) -> bool:
    """Whether a column holds signs of one currency alone, each beside an amount at its right. Currencies that differ from row
    to row are values themselves."""
    signs = {row[column].strip() for row in rows if row[column]}
    return len(signs) == 1 and all(map(_is_sign, signs)) and all(_is_amount(row[column + 1]) for row in rows if row[column])


def _is_sparse(rows: list[list[str]], column: int) -> bool:
    """Whether half of the amounts at the right of a column of signs or fewer have one: a statement writes them in its first row
    and its totals, also where the first column of values counts shares and has none. A currency behind its amount is in every row, or nearly always."""
    beside = [row for row in rows if _is_amount(row[column + 1])]
    return sum(bool(row[column]) for row in beside) * 2 <= len(beside)


def _is_nearer_to_the_left(spans: list[tuple[float, float]], column: int) -> bool:
    """Whether a column of signs stands nearer to the amounts at its left than to those at its right."""
    return spans[column][0] - spans[column - 1][1] < spans[column + 1][0] - spans[column][1]


def _with_joined_signs(row: list[_Line], columns: list[tuple[float, float]], given: list[tuple[float, float]]) -> list[_Line] | None:
    """The pieces of a row with the signs in `columns` in the pieces of their amounts, and those behind the amounts in the columns
    `given` in the next ones; None when a sign has no piece at its right."""
    pieces = sorted((line for line in row if line.text or not _is_in(line, columns)), key=lambda line: line.x0)
    signs = [(index, found["sign"]) for index, line in enumerate(pieces) if _is_in(line, given) and (found := _behind(line.text))]
    for index, sign in signs:
        line, following = pieces[index], _next_to(pieces, index)
        if following is None:
            return None
        text, after = line.text.strip().removesuffix(sign).rstrip(), pieces[following]
        # where the sign began is not kept: about as far as its characters say
        pieces[index] = _built(line, line.x0, line.x0 + (line.x1 - line.x0) * len(text) / len(line.text.strip()), text, line)
        pieces[following] = _built(after, after.x0, after.x1, f"{sign} {after.text}", after)
    for index in range(len(pieces) - 1, -1, -1):
        sign_piece = pieces[index]
        if not _is_sign(sign_piece.text) or not _is_in(sign_piece, columns):
            continue
        following = _next_to(pieces, index)
        if following is None:
            return None
        amount = pieces.pop(following)
        # a page whose signs stayed in columns of their own is fitted with the two of them (`_pdf_continued_tables._regrid`)
        parts = ((sign_piece.x0, sign_piece.x1, sign_piece.text), (amount.x0, amount.x1, amount.text))
        pieces[index] = replace(_built(amount, sign_piece.x0, amount.x1, f"{sign_piece.text.strip()} {amount.text}", sign_piece, amount), parts=parts)
    return pieces


def _is_in(line: _Line, columns: list[tuple[float, float]]) -> bool:
    return any(start <= _middle(line) <= end for start, end in columns)


def _next_to(pieces: list[_Line], index: int) -> int | None:
    """The first piece with text at the right of one, on its height."""
    line = pieces[index]
    return next((other for other in range(index + 1, len(pieces)) if pieces[other].text
                 and min(line.bottom, pieces[other].bottom) - max(line.top, pieces[other].top) > line.height / 2), None)


def _built(line: _Line, x0: float, x1: float, text: str, *of: _Line) -> _Line:
    originals = tuple(original for one in of for original in (one, *one.joined))
    return replace(line, x0=x0, x1=x1, text=text, parts=(), fine_parts=(), words=(), links=(), first_word=None, joined=originals)


def _sign_before_the_first(row: list[str]) -> str | None:
    """The sign before the first value of a row, in a cell of its own or in that of the value. The dash of none has no sign."""
    first = next((cell for cell in row[1:] if _SIGN.match(cell) or _is_amount(cell) and any(map(str.isdigit, cell))), "")
    found = _SIGN.match(first)
    return found[0] if found else None


def _all_signs(cells: list[str]) -> bool:
    filled = [cell for cell in cells if cell]
    return bool(filled) and all(map(_is_sign, filled))


def _is_sign(text: str) -> bool:
    return bool(_SIGN.fullmatch(text.strip()))


def _is_amount(text: str) -> bool:
    text = _squeezed(text)
    return bool(_AMOUNT.fullmatch(text) or _AMOUNT.fullmatch(_NOTE_MARK.sub("", text)))


def _behind(text: str) -> re.Match[str] | None:
    return _SIGN_BEHIND.fullmatch(_squeezed(text))


def _squeezed(text: str) -> str:
    """The text with single spaces, or none of it when it is too long for an amount."""
    text = " ".join(text.split())
    return text if len(text) <= _AMOUNT_MAX else ""


def _middle(line: _Line) -> float:
    return (line.x0 + line.x1) / 2
