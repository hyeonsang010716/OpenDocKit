"""The names of columns that are set in the middle of a row as high as the longest of them: one has four lines, the next one alone,
and the lines of the two are level with none of each other's.
"""

import statistics

from opendockit.extractors._pdf_header_bands import _OVER_A_TABLE, _joined, _names_of, _Piece, _text_of
from opendockit.extractors._pdf_model import _Line, _Page, _Table
from opendockit.extractors._pdf_names_above import _BESIDE_ITS_COLUMN


# The lines of one name at most, and how far (line heights) one stands from the next.
_LINES_MAX = 7
_LINE_GAP = 0.8
# How far (pt) the middle of a name is from that of the others at most.
_OFF_THE_MIDDLE = 2.0
# How far (line heights) the lowest name ends over the table at most.
_OVER_THE_TABLE = 2.5
# The columns that have a name but the first, at least: the middle of two texts is no proof.
_COLUMNS_MIN = 3
# The characters of a name at most.
_NAME_MAX = 120

_Stack = list[tuple[_Line, _Piece]]


def _stacked_names_over(page: _Page, table: _Table) -> tuple[list[str], list[_Line], list[_Line]] | None:
    """The names of the columns in the lines over the table, read column by column, with these lines and no titles, as `_names_over` gives
    them; None unless every column but the first has one, all of them have their middle at one height, and some differ in their lines.
    Pinned by: test_pdf_stacked_names.py
    """
    height = statistics.median(line.height for line in table.lines[0])
    over = [line for line in page.lines if table.top - height * _LINES_MAX * 1.5 <= line.top and line.bottom <= table.top + 2
            and line.x0 < table.x1 and line.x1 > table.x0 and not (line.code or line.gone or _OVER_A_TABLE.match(line.text))]
    stacks = _stacks_of(table, over)
    if len(stacks) - 1 < _COLUMNS_MIN or not any(stacks):
        return None
    middle = _middle_of_all(stacks)
    stacks = [_up_to(stack, middle) for stack in stacks]
    taken = {id(line): line for stack in stacks for line, _ in stack}
    kept = [(line, piece) for stack in stacks for line, piece in stack]
    if (not all(stacks[1:]) or len({len(stack) for stack in stacks[1:]}) < 2
            or table.top - max(line.bottom for line in taken.values()) > height * _OVER_THE_TABLE
            or any(count != len(_names_of(line)) for line, count in _pieces_taken(kept))):
        return None
    header = []
    for stack in stacks:
        name = ""
        for _, piece in stack:
            name = _joined(name, _text_of(piece))
        header.append(name)
    return (header, list(taken.values()), []) if all(len(name) <= _NAME_MAX for name in header) else None


def _pieces_taken(kept: _Stack) -> list[tuple[_Line, int]]:
    """Each line with how many of its pieces were taken: one that is a name in part would lose the rest."""
    count: dict[int, int] = {}
    for line, _ in kept:
        count[id(line)] = count.get(id(line), 0) + 1
    return [(line, count[id(line)]) for line, _ in kept]


def _stacks_of(table: _Table, lines: list[_Line]) -> list[_Stack]:
    """The pieces over each column, from the top: those that stand near each other, counted from the lowest one."""
    middles = [(start + end) / 2 for start, end in table.spans]
    columns: list[_Stack] = [[] for _ in table.spans]
    for line in lines:
        for piece in _names_of(line):
            start, end = piece[0][0], piece[-1][1]
            column = min(range(len(middles)), key=lambda index: abs(middles[index] - (start + end) / 2))
            low, high = table.spans[column]
            if start < high + _BESIDE_ITS_COLUMN and end > low - _BESIDE_ITS_COLUMN:
                columns[column].append((line, piece))
    return [_from_the_lowest(sorted(stack, key=lambda named: named[0].top)) for stack in columns]


def _from_the_lowest(stack: _Stack) -> _Stack:
    for index in range(len(stack) - 1, 0, -1):
        above, line = stack[index - 1][0], stack[index][0]
        if not -line.height * _LINE_GAP / 2 < line.top - above.bottom < line.height * _LINE_GAP:
            return stack[index:]
    return stack


def _middle_of(stack: _Stack) -> float:
    return (stack[0][0].top + stack[-1][0].bottom) / 2


def _middle_of_all(stacks: list[_Stack]) -> float:
    """The height the most names have their middle at; one with a title over it has it higher until that is left out (`_up_to`)."""
    middles = [_middle_of(stack) for stack in stacks if stack]
    near = max(([other for other in middles if abs(other - middle) <= _OFF_THE_MIDDLE] for middle in middles), key=len)
    return statistics.median(near)


def _up_to(stack: _Stack, middle: float) -> _Stack:
    """The lines of a name whose middle is at this height, without the titles over it; none when there are no such lines."""
    return next((stack[first:] for first in range(len(stack)) if abs(_middle_of(stack[first:]) - middle) <= _OFF_THE_MIDDLE), [])
