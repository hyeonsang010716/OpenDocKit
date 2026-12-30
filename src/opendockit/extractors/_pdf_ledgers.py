"""Lists of transactions without a grid: a date, what it was in one line or several, and amounts in columns."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import pairwise
import math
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
_STEP = 2.0  # how far apart (pt) two places may be that are the same: the feet of the lines of one row, the left ends of a column
_BETWEEN = 3.0  # heights of a line between two rows
_WRAPPED = 1.0  # height of a line between two lines of one description
_CLOSER = 0.3  # pt: two spaces between lines are the same within this
_HEAD_ABOVE = 2.5  # heights of a line between the names of the columns and the first row
_HEAD_LEADING = 0.6  # of the height of a line between two lines of names, or half of it for one name alone
_UNDER = 0.5  # of the narrower of a name and its amounts: what lies over the other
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
    """One transaction: its date, the pieces of each of its lines of words, its amounts, and whether they are on its first line."""

    date: str
    texts: list[list[_Piece]]
    amounts: list[_Piece]
    at_once: bool = True


def _extract_ledgers(page: _Page) -> None:
    """Makes a table of a list of transactions, as statements of a bank or a card print it, and takes its lines out of the text.

    The searches for a table without a grid look for rows that line up. In such a list a description goes on over two to four
    lines, a date stands once for all rows of a day, and most cells of the columns of amounts are empty: nothing lined up for
    long, and the page came out as a column of descriptions and columns of amounts whose rows nobody could tell.

    An amount under the wrong name, or beside the wrong transaction, is worse than a list that is not read. So the names stand
    over the columns with one over the dates, each column of amounts lies under one name or right behind it, and the space
    between the lines never says that a line belongs to the row below. Where one of these is in doubt the lines are left to the
    other searches, as is a list with one line and a date for every row. A line with a date begins a row, and so does one with an
    amount unless the row before has none yet; a line of words alone goes on in the row above.
    Pinned by: test_pdf_ledgers.py
    """
    if page.simple or not _MIN_ROWS < len(page.lines) <= _MAX_LINES:
        return
    rows = _rows(page.lines)
    seen = Counter(round(piece.x1) for row in rows for piece in row.pieces if _AMOUNT.fullmatch(piece.text.strip()))
    if sum(seen.values()) < _MIN_ROWS:
        return
    start = 0
    while start < len(rows):
        found = _ledger(rows, start, seen)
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


def _ledger(rows: list[_Row], start: int, seen: Counter[int]) -> tuple[_Table, list[_Row], int] | None:
    """The table whose names stand in `rows[start]`, the rows it takes and the number of the first row after it."""
    if not _is_head(rows[start]):
        return None
    heads = rows[start].pieces
    body = _body(rows, start, heads, seen)
    if sum(bool(row.amounts) for row in body) < _MIN_ROWS or not any(row.date and _DATE.match(row.date.text) for row in body):
        return None
    entries = _entries(body)
    if entries is None or sum(bool(entry.amounts) for entry in entries) < max(_MIN_ROWS, _FULL * len(entries)):
        return None
    amounts = _places([piece for entry in entries for piece in entry.amounts], heads, range(1, len(heads)), behind=True)
    if amounts is None:
        return None
    others = [index for index in range(1, len(heads)) if index not in amounts.values()]
    words = _places([piece for entry in entries for pieces in entry.texts for piece in pieces], heads, others, behind=False)
    if words is None:
        return None
    over = _over(rows, start, heads)
    grid = [[" ".join([*(piece.text for row in over for piece in row.pieces if piece.x0 < head.x1 and piece.x1 > head.x0), head.text])
             for head in heads]]
    for entry in entries:
        cells: list[list[str]] = [[entry.date], *([] for _ in heads[1:])]
        for pieces in entry.texts:
            written: dict[int, str] = {}
            for piece in pieces:
                place = words[id(piece)]
                written[place] = f"{written[place]} {piece.text}" if place in written else piece.text
            for place, text in written.items():
                cells[place].append(text)
        for piece in entry.amounts:
            if cells[amounts[id(piece)]]:
                return None  # two amounts of one transaction under one name
            cells[amounts[id(piece)]].append(piece.text.strip())
        grid.append(["\n".join(cell) for cell in cells])
    taken = [*over, rows[start], *body]
    lines = [line for row in taken for line in row.lines]
    table = _Table(top=min(line.top for line in lines), text=render_table(grid), bottom=max(line.bottom for line in lines),
                   x0=min(line.x0 for line in lines), x1=max(line.x1 for line in lines), rows=grid,
                   spans=tuple((head.x0, head.x1) for head in heads))
    return table, taken, start + 1 + len(body)


def _body(rows: list[_Row], start: int, heads: list[_Piece], seen: Counter[int]) -> list[_Row]:
    """The rows under the names in `rows[start]` as far as they are those of the list, with their dates and amounts told."""
    second = heads[1].x0

    def near(piece: _Piece) -> int:
        return sum(seen[round(piece.x1) + step] for step in (-1, 0, 1))

    def is_amount(piece: _Piece) -> bool:
        text = piece.text.strip()
        return piece.x0 > second and bool(_AMOUNT.fullmatch(text) or _SMALL.fullmatch(text) and near(piece))

    body: list[_Row] = []
    told = False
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
            row.pieces[0:1] = [_Piece(max(second, row.date.x1), first.x1, rest)] if rest else []
            if rest and first.x1 > heads[2].x0:
                break  # one text with the date, it may hold more than what is under the second name
        elif first.x0 < second - _STEP and any(first.x0 < head.x1 and first.x1 > head.x0 for head in heads[:1]):
            # 'Opening balance' or 'Total' in the place of a date, with its amounts under the others
            if not row.amounts or any(near(piece) < 2 for piece in row.amounts):
                break
            row.date = row.pieces.pop(0)
        limit = _HEAD_ABOVE if not body else _BETWEEN if row.date or row.amounts else _WRAPPED
        told = told or bool(row.date or row.amounts)
        if gap > limit * height or not told and len(body) >= _MAX_REST:
            break
        body.append(row)
        previous = row
    return body


def _entries(body: list[_Row]) -> list[_Entry] | None:
    """The transactions of the rows, which lose those under the last one that are no more of it. None where the lines do not say
    for sure which of them belong together."""
    begins = [index for index, row in enumerate(body) if row.date or row.amounts]
    starts = {piece.x0 for index in begins for piece in body[index].pieces}
    gaps = [math.inf, *(below.top - above.bottom for above, below in pairwise(body)), math.inf]
    alone = [index for index in range(len(body)) if index not in set(begins)]
    if not alone and all(row.date for row in body):
        return None  # a row for every line: the other searches read it
    between = min((gaps[index] for index in begins if index), default=math.inf)
    within = min((gaps[index] for index in alone if index), default=math.inf)
    apart = within < between - _CLOSER  # the lines of a row are set closer than the rows
    if alone and alone[0] < begins[0] and not apart:
        return None  # the rest of a row of the page before, or the first lines of one whose date stands lower
    entries: list[_Entry] = []
    for index, row in enumerate(body[:]):
        if index in alone and (gaps[index] > gaps[index + 1] + _CLOSER or apart and gaps[index] > within + (between - within) / 2
                               or not _is_set_under(row, starts)) and index:
            if index > begins[-1]:
                del body[index:]  # what stands under the list
                break
            return None  # it belongs to the row below, or is a title between two rows
        if not row.date and not row.pieces and index < len(body) - 1:
            return None  # amounts that stand higher or lower than what they are for
        if row.date or index in (0, begins[0]) or row.amounts and entries[-1].amounts:
            entries.append(_Entry(row.date.text if row.date else "", [row.pieces] if row.pieces else [], row.amounts))
            continue
        entry = entries[-1]
        if row.amounts:
            entry.amounts, entry.at_once = row.amounts, False
        if row.pieces:
            entry.texts.append(row.pieces)
    ended = sum(not entry.at_once for entry in entries)
    if ended and (ended < 2 or not all(entry.date for entry in entries) or any(entry.at_once and len(entry.texts) > 1 for entry in entries)):
        return None  # amounts that end their rows do so in all of them, and a date tells where the next one begins
    return entries


def _is_set_under(row: _Row, starts: Iterable[float]) -> bool:
    """Whether a line of words begins where the words of a row do."""
    return any(abs(row.pieces[0].x0 - start) <= _STEP for start in starts)


def _places(pieces: list[_Piece], heads: list[_Piece], names: Iterable[int], *, behind: bool) -> dict[int, int] | None:
    """The number of its name in `heads` for the id of each piece. Pieces that stand over each other are one column, which is
    under the one name it shares its place with; `behind`: or behind the last name before it, when none is over it. Without a
    single name for a column the pieces have to begin where a name does. None where that leaves a doubt."""
    names = list(names)
    placed: dict[int, int] = {}
    taken: set[int] = set()
    column: list[_Piece] = []
    end = -math.inf
    for piece in [*sorted(pieces, key=lambda piece: piece.x0), None]:
        if piece is not None and piece.x0 < end:
            column.append(piece)
            end = max(end, piece.x1)
            continue
        if column:
            x0, x1 = column[0].x0, end
            over = [name for name in names if min(heads[name].x1, x1) - max(heads[name].x0, x0)
                    >= _UNDER * min(heads[name].x1 - heads[name].x0, x1 - x0)]
            if behind and not over:
                before = [name for name in names if heads[name].x0 <= x0 and all(other.x0 >= x1 for other in heads[name + 1:name + 2])]
                over = before[-1:]
            if len(over) == 1:
                numbers = over * len(column)
            elif behind:
                return None
            else:
                numbers = [next((name for name in names if abs(heads[name].x0 - own.x0) <= _STEP), -1) for own in column]
            if -1 in numbers or taken & set(numbers):
                return None
            taken |= set(numbers)
            placed.update((id(own), number) for own, number in zip(column, numbers, strict=True))
        if piece is not None:
            column, end = [piece], piece.x1
    return placed


def _over(rows: list[_Row], start: int, heads: list[_Piece]) -> list[_Row]:
    """The lines of names on several lines over the last one ('Deposits/' over 'Additions')."""
    over: list[_Row] = []
    below = rows[start]
    for row in reversed(rows[:start]):
        leading = _HEAD_LEADING * (below.bottom - below.top) * (1 if len(row.pieces) > 1 else 0.5)
        if (below.top - row.bottom > leading or abs(row.lines[0].size - below.lines[0].size) > 0.5
                or any(sum(piece.x0 < head.x1 and piece.x1 > head.x0 for head in heads) != 1 for piece in row.pieces)):
            break
        over.insert(0, row)
        below = row
    return over
