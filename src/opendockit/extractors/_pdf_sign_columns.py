"""Columns of a table without a grid that hold nothing but the currency signs of the amounts beside them."""

from itertools import pairwise
import re

from opendockit.extractors._pdf_model import _Page, _Table
from opendockit.markdown import render_table


# A currency sign set apart from its amount, at the left edge of the column.
_SIGN = re.compile(r"(?:US|A|C|NZ|HK|S|R)?\$|[\u20ac\u00a3\u00a5\u20a9]")
# What stands at its right: an amount, or the dash of none.
_AMOUNT = re.compile(r"[(+\-\u2212\u2013\u2014]*\s*\d[\d\s.,]*\)?\s*%?\)?|[-\u2212\u2013\u2014]+")
# An amount with a sign behind it: its own, or that of the next one.
_SIGN_BEHIND = re.compile(rf"(?P<amount>(?:{_SIGN.pattern})?\s*(?:{_AMOUNT.pattern}))\s*(?P<sign>{_SIGN.pattern})")


def _join_sign_columns(page: _Page) -> None:
    """Join each column of currency signs to the column of amounts at its right.

    A statement sets the sign at the left edge of the column and the amount at its right edge, in its first row and its
    totals alone. The search for aligned rows took the signs for a column of their own, which can have no name, so no column
    of the table got one (`_pdf_names_above` puts names over a table only when every column has its own).
    Pinned by: test_pdf_sign_columns.py"""
    for table in page.tables:
        if len(table.spans) > 2 and not (table.formula or table.cells or table.merges or table.authors or table.stated or table.continued):
            _join(table)


def _join(table: _Table) -> None:
    count = len(table.spans)
    if any(len(row) != count for row in table.rows):
        return
    given_back = _give_signs_back(table.rows)
    signs = [column for column in range(1, count - 1) if _is_of_signs(table.rows, column)]
    if not signs and not given_back:
        return
    for row in table.rows:
        for column in reversed(signs):
            sign = row.pop(column)
            row[column] = f"{sign} {row[column]}" if sign else row[column]
    spans = list(table.spans)
    for column in given_back:  # the amounts of a column end where those do that had no sign of the next behind them
        ends = [line.x1 for pieces in table.lines for line in pieces
                if spans[column][0] <= (line.x0 + line.x1) / 2 <= spans[column][1] and not _SIGN_BEHIND.fullmatch(line.text.strip())]
        if ends:
            spans[column] = spans[column][0], max(ends)
    for column in reversed(signs):
        start, _ = spans.pop(column)
        spans[column] = min(start, spans[column][0]), spans[column][1]
    table.spans = tuple(spans)
    table.text = render_table(table.rows)


def _give_signs_back(rows: list[list[str]]) -> set[int]:
    """Give each sign that was read as the end of an amount to the next amount of its row, and return the columns they stood in.

    '$ | 80,453 $ | 79,537 $ | 78,186': the sign at the left edge of a column stands nearer to the amount before it. Where a
    currency is written behind its amount ('207,607 €') the last one of the row
    has it behind it too, and the first none before; signs of several currencies in a row stay."""
    columns: set[int] = set()
    for row in rows:
        filled = [column for column in range(1, len(row)) if row[column]]
        amounts = [column for column in filled if not _SIGN.fullmatch(row[column])]
        behind = {column: found for column in amounts if (found := _SIGN_BEHIND.fullmatch(row[column]))}
        if not behind or amounts[-1] in behind:
            continue
        before = _SIGN.match(row[filled[0]])
        after = dict(pairwise(amounts))
        if before is None or any(found["sign"] != before[0] for found in behind.values()) or not all(
                _AMOUNT.fullmatch(behind[after[column]]["amount"] if after[column] in behind else row[after[column]]) for column in behind):
            continue
        for column, found in behind.items():
            row[column] = row[column][:found.start("sign")].rstrip()
        for column, found in behind.items():
            row[after[column]] = f"{found['sign']} {row[after[column]]}"
        columns.update(behind)
    return columns


def _is_of_signs(rows: list[list[str]], column: int) -> bool:
    """Whether a column holds currency signs alone, each with an amount at its right."""
    signs = [row for row in rows if row[column]]
    return bool(signs) and all(_SIGN.fullmatch(row[column]) and _AMOUNT.fullmatch(row[column + 1]) for row in signs)
