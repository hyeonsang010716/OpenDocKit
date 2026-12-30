"""Lists of transactions without a grid: a date, what it was in one line or several, and amounts in columns."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
import re

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _Line, _Page, _Table
from opendockit.markdown import render_table


_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]{0,6}\.?"
_DATE = re.compile(rf"(?:\d{{1,4}}[/.\-]\d{{1,2}}(?:[/.\-]\d{{2,4}})?\.?|{_MONTH}\s\d{{1,2}}(?:,?\s\d{{4}})?"
                   rf"|\d{{1,2}}[\s\-]{_MONTH}(?:[\s\-]\d{{2,4}})?)(?=\s|$)", re.IGNORECASE)
_AMOUNT = re.compile(r"[(+\-\u2212\u2013]?\s?[$\u20ac\u00a3\u00a5\u20a9]?\s?[+\-\u2212\u2013]?\s?"
                     r"(?:\d{1,3}(?:[,.' ]\d{3})+(?:[.,]\d{2})?|\d+[.,]\d{2})\s?[)\-+\u2212]?(?:\s?(?:CR|DR|\u20ac))?")
_SMALL = re.compile(r"[+\-\u2212]?\s?\d{1,3}|[\-\u2212\u2013\u2014]")  # an amount only where one ends right above or below it
_MAX_LINES = 1500
_MIN_ROWS = 4  # rows that hold an amount
_FULL = 0.8  # of the rows hold an amount
_STEP = 2.0  # how far apart (pt) the right ends of one column of amounts may be, and the tops of the lines of one row
_BETWEEN = 3.0  # heights of a line between two rows
_WRAPPED = 1.0  # height of a line between two lines of one description
_HEAD_ABOVE = 2.5  # heights of a line between the names of the columns and the first row
_HEAD_LEADING = 0.6
_MAX_REST = 4  # lines under the names that go on with the last row of the page before


@dataclass(slots=True)
class _Piece:
    x0: float
    x1: float
    text: str


@dataclass(slots=True)
class _Row:
    """The lines at one height, in pieces from left to right."""

    lines: list[_Line]
    pieces: list[_Piece]
    date: _Piece | None = None
    amounts: list[_Piece] = field(default_factory=list)

    top = property(lambda self: min(line.top for line in self.lines))
    bottom = property(lambda self: max(line.bottom for line in self.lines))


@dataclass(slots=True)
class _Entry:
    """One transaction: its date, the pieces of its lines, and its amounts by column."""

    date: str
    texts: list[list[_Piece]]
    amounts: dict[int, str]


def _extract_ledgers(page: _Page) -> None:
    """Makes a table of a list of transactions, as statements of a bank or a card print it, and takes its lines out of the text.

    The searches for a table without a grid look for rows that line up. In such a list a description goes on over two to four
    lines, a date stands once for all rows of a day, and most cells of the columns of amounts are empty: nothing lined up for
    long, and the page came out as a column of descriptions and columns of amounts whose rows nobody could tell.

    Read only where every part is there: names over the columns with one over the dates, dates below it at one left end, amounts
    at the right whose ends line up under those names, and nothing between them that is neither. A line with a date begins a
    row, and so does one with an amount unless the row before has none yet; a line of words alone goes on in the row above.
    The opening balance or a total in the place of a date is a row too.
    Pinned by: test_pdf_ledgers.py
    """
    if page.simple or not _MIN_ROWS < len(page.lines) <= _MAX_LINES:
        return
    rows = _rows(page.lines)
    start = 0
    while start < len(rows):
        found = _ledger(rows, start)
        if found is None:
            start += 1
            continue
        table, taken, start = found
        own = {id(line) for row in taken for line in row.lines}
        page.lines = [line for line in page.lines if id(line) not in own]
        page.tables.append(table)


def _rows(lines: list[_Line]) -> list[_Row]:
    rows: list[_Row] = []
    for line in sorted(lines, key=lambda line: (line.bottom, line.x0)):
        if rows and abs(line.bottom - rows[-1].lines[0].bottom) <= _STEP:
            rows[-1].lines.append(line)
        else:
            rows.append(_Row([line], []))
    for row in rows:
        row.pieces = sorted((_Piece(*part) for line in row.lines for part in (line.parts or ((line.x0, line.x1, line.text),))),
                            key=lambda piece: piece.x0)
    return rows


def _is_head(row: _Row) -> bool:
    """Whether a row can be the names of the columns: three pieces or more, words without a digit."""
    return len(row.pieces) >= 3 and all(any(map(str.isalpha, piece.text)) and not any(map(str.isdigit, piece.text))
                                        for piece in row.pieces)


def _ledger(rows: list[_Row], start: int) -> tuple[_Table, list[_Row], int] | None:
    """The table whose names stand in `rows[start]`, the rows it takes and the number of the first row after it."""
    if not _is_head(rows[start]):
        return None
    heads = rows[start].pieces
    body = _body(rows, start, heads)
    if sum(bool(row.amounts) for row in body) < _MIN_ROWS or not any(row.date and _DATE.match(row.date.text) for row in body):
        return None
    ends = _columns(piece.x1 for row in body for piece in row.amounts)
    left = min(piece.x0 for row in body for piece in row.amounts)
    reach = max((piece.x1 for row in body for piece in _words(row)), default=heads[0].x1)
    if reach >= left:
        return None
    placed = _heads_of_amounts(heads, ends, body, reach)
    if placed is None:
        return None
    first, places = placed
    entries = _entries(body, ends, places)
    if entries is None or sum(bool(entry.amounts) for entry in entries) < max(_MIN_ROWS, _FULL * len(entries)):
        return None
    over = _over(rows, start, heads)
    names = [" ".join([*(piece.text for row in over for piece in row.pieces if piece.x0 < head.x1 and piece.x1 > head.x0), head.text])
             for head in heads]
    middle = heads[1:first]
    grid = [names]
    for entry in entries:
        cells: list[list[str]] = [[] for _ in middle]
        for pieces in entry.texts:
            written: dict[int, str] = {}
            for piece in pieces:
                place = max((index for index, head in enumerate(middle) if head.x0 <= piece.x0 + _STEP), default=0)
                written[place] = f"{written[place]} {piece.text}" if place in written else piece.text
            for place, text in written.items():
                cells[place].append(text)
        grid.append([entry.date, *("\n".join(cell) for cell in cells), *(entry.amounts.get(place, "") for place in range(first, len(heads)))])
    taken = [*over, rows[start], *body]
    lines = [line for row in taken for line in row.lines]
    spans = tuple((head.x0, head.x1) for head in heads)
    table = _Table(top=min(line.top for line in lines), text=render_table(grid), bottom=max(line.bottom for line in lines),
                   x0=min(line.x0 for line in lines), x1=max(line.x1 for line in lines), rows=grid, spans=spans)
    return table, taken, start + 1 + len(body)


def _words(row: _Row) -> list[_Piece]:
    """The pieces of a row that are what the transaction was."""
    return [piece for piece in row.pieces if piece is not row.date and not any(piece is amount for amount in row.amounts)]


def _body(rows: list[_Row], start: int, heads: list[_Piece]) -> list[_Row]:
    """The rows under the names in `rows[start]` as far as they are those of the list, with their dates and amounts told."""
    second = heads[1].x0
    body: list[_Row] = []
    told = False
    seen = Counter(round(piece.x1) for row in rows[start + 1:] for piece in row.pieces if _AMOUNT.fullmatch(piece.text.strip()))

    def is_amount(piece: _Piece) -> bool:
        text = piece.text.strip()
        return piece.x0 > second and bool(_AMOUNT.fullmatch(text) or _SMALL.fullmatch(text) and any(
            seen[round(piece.x1) + step] for step in (-1, 0, 1)))

    previous = rows[start]
    for row in rows[start + 1:]:
        height = row.bottom - row.top
        gap = row.top - previous.bottom
        row = _Row(row.lines, list(row.pieces))
        while row.pieces and is_amount(row.pieces[-1]):
            row.amounts.insert(0, row.pieces.pop())
        first = row.pieces[0] if row.pieces else row.amounts[0]
        if first.x0 < second - _STEP and (match := _DATE.match(first.text)):
            row.date = _Piece(first.x0, first.x0 + (first.x1 - first.x0) * match.end() / len(first.text), match[0])
            rest = first.text[match.end():].strip()
            row.pieces[0:1] = [row.date, _Piece(max(second, row.date.x1), first.x1, rest)] if rest else [row.date]
        elif first.x0 < second - _STEP:
            # 'Opening balance' or 'Total' in the place of a date, with its amounts under the others
            if not row.amounts or any(sum(seen[round(piece.x1) + step] for step in (-1, 0, 1)) < 2 for piece in row.amounts):
                break
            row.date = first
        row.pieces += row.amounts
        limit = _HEAD_ABOVE if not body else _BETWEEN if row.date or row.amounts else _WRAPPED
        told = told or bool(row.date or row.amounts)
        if not told and len(body) >= _MAX_REST:
            break  # the rest of a row of the page before is a few lines
        if gap > limit * height:
            break
        body.append(row)
        previous = row
    return body


def _columns(ends: Iterable[float]) -> list[float]:
    """The right ends of the columns of amounts."""
    columns: list[float] = []
    for end in sorted(ends):
        if not columns or end - columns[-1] > _STEP:
            columns.append(end)
    return columns


def _column_of(piece: _Piece, ends: list[float]) -> int:
    return min(range(len(ends)), key=lambda number: abs(ends[number] - piece.x1))


def _heads_of_amounts(heads: list[_Piece], ends: list[float], body: list[_Row], reach: float) -> tuple[int, list[int]] | None:
    """The number of the first name over amounts, and for each column of amounts that of its name: in turn when there are as
    many of them, else the one over it, or, where the names stand to the left of their amounts, the last one before them."""
    starts = [min(piece.x0 for row in body for piece in row.amounts if _column_of(piece, ends) == number) for number in range(len(ends))]
    behind = [index for index, head in enumerate(heads) if index and head.x0 > reach]
    over = [[index for index, head in enumerate(heads) if index and head.x0 < x1 and head.x1 > x0] for x0, x1 in zip(starts, ends, strict=True)]
    if len(behind) == len(ends):
        places = behind
    elif all(len(names) == 1 for names in over):
        places = [names[0] for names in over]
    else:
        places = [max((index for index in behind if heads[index].x0 <= x0), default=-1) for x0 in starts]
        if any(place + 1 < len(heads) and heads[place + 1].x0 < x1 for place, x1 in zip(places, ends, strict=True)):
            return None
    if -1 in places or len(set(places)) < len(places):
        return None
    first = min([places[0], *behind])
    return (first, places) if first >= 2 else None


def _over(rows: list[_Row], start: int, heads: list[_Piece]) -> list[_Row]:
    """The lines of names on several lines over the last one ('Deposits/' over 'Additions')."""
    over: list[_Row] = []
    below = rows[start]
    for row in reversed(rows[:start]):
        if (below.top - row.bottom > _HEAD_LEADING * (below.bottom - below.top) or abs(row.lines[0].size - below.lines[0].size) > 0.5
                or any(sum(piece.x0 < head.x1 and piece.x1 > head.x0 for head in heads) != 1 for piece in row.pieces)):
            break
        over.insert(0, row)
        below = row
    return over


def _entries(body: list[_Row], ends: list[float], places: list[int]) -> list[_Entry] | None:
    entries: list[_Entry] = []
    for row in body:
        amounts = {places[_column_of(piece, ends)]: piece.text.strip() for piece in row.amounts}
        if len(amounts) < len(row.amounts):
            return None
        words = _words(row)
        if row.date or not entries or amounts and entries[-1].amounts:
            entries.append(_Entry(row.date.text if row.date else "", [words] if words else [], amounts))
            continue
        entries[-1].amounts.update(amounts)
        if words:
            entries[-1].texts.append(words)
    return entries
