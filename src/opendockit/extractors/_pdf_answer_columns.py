"""Questions whose answers are boxes under the heads of columns, 'Yes' and 'No', on a page without a grid."""

from dataclasses import dataclass, field
import re
import unicodedata

from opendockit.extractors._pdf_model import _Line, _Page, _Table
from opendockit.markdown import render_table


_MARKS = frozenset("\u2610\u2611\u2612\u25a0\u25a1\u2713\u2714\u2717\u2718")
_MAX_LINES, _MAX_ROWS = 1500, 200
_MAX_HEADS = 6
_MAX_HEAD = 14  # characters of one head
_ASIDE = 0.9  # of the size of a letter: how far the middle of a box may stand from the middle of its head
_WRAPPED = 0.35  # of the height of a line: the white between two lines of one question
_NEXT = 4.0  # heights of a line between two rows of boxes
_HEAD_ABOVE = 1.5  # heights of a line between the heads and the first row
_HEAD_LEADING = 0.6  # of the height of a line: the white over the heads, unless they are on two lines
_BESIDE = 2.0  # sizes of a letter: text this near behind the boxes may be what they stand for
_MAX_WRAPPED = 4  # lines of one question
_FAR = 8.0  # sizes of a letter: a question farther from its boxes needs other rows that agree
_SURE_ROWS = 3
_WORDS = 3  # of a question that stands with fewer rows
_ENDED = re.compile(r"[?!.:;]$")
_NUMBERED = re.compile(r"(\d+|[A-Za-z])[.)]\s")


@dataclass
class _Row:
    """The boxes of one question: the lines that hold them, their signs and middles, and the question."""

    lines: list[_Line]
    marks: list[str]
    middles: list[float]
    label: list[_Line] = field(default_factory=list)
    label_text: str = ""  # of a question that is one line with its boxes

    top = property(lambda self: min(line.top for line in self.lines))
    bottom = property(lambda self: max(line.bottom for line in self.lines))
    x0 = property(lambda self: self.middles[0] - (self.middles[1] - self.middles[0]) / 2)
    x1 = property(lambda self: max(line.x1 for line in self.lines))


def _extract_answer_columns(page: _Page) -> None:
    """Makes a table of the questions of a form whose answers are boxes in columns, and takes their lines out of the text.

    On the appraisal report of Fannie Mae and Freddie Mac 'Yes' and 'No' stand once, over two columns of boxes far to the right
    of the questions. Read as text, the questions came first and then eight lines of '\u2610 \u2611', and which answer
    belonged to which question was lost.

    Every part has to be there: two boxes or more in a row and nothing else in their line, a head of one word over each of
    them, and a question to the left in each row. The lines of a question on two lines are told by the white between them. Where
    a line could belong to two questions, or other text stands in the way, the lines stay as they are: a box written beside
    another question is worse than one that stands alone. So a table with a column behind the boxes ('Comments') is left to the
    other searches, and so are heads on two lines and text that runs from the right. Boxes with a word of their own
    ('\u2610 Yes \u2611 No') are not these.
    Pinned by: test_pdf_answer_columns.py
    """
    if page.simple or not 3 <= len(page.lines) <= _MAX_LINES:
        return
    bare = [line for line in page.lines if _signs(line.text)]
    if not bare or len(bare) > _MAX_ROWS:
        return
    rows = sorted(_rows(page.lines, bare), key=lambda row: (row.top, row.x0))
    used: set[int] = set()
    for first in rows:
        if any(id(line) in used for line in first.lines):
            continue
        heads = _heads(page.lines, first)
        if not heads:
            continue
        found = _table(page.lines, heads, _rows_below(page.lines, rows, first))
        if found is not None:
            table, taken = found
            page.tables.append(table)
            used.update(map(id, taken))
    if used:
        page.lines = [line for line in page.lines if id(line) not in used]


def _signs(text: str) -> list[str]:
    """The boxes of a text that holds nothing else."""
    signs = text.split()
    return signs if signs and all(len(sign) == 1 and sign in _MARKS for sign in signs) else []


def _runs_leftwards(text: str) -> bool:
    return any(unicodedata.bidirectional(letter) in ("R", "AL") for letter in text)


def _middles(line: _Line, words: list[str]) -> list[float]:
    """About where the middle of each of the words of a line is."""
    if len(words) == 1:
        return [(line.x0 + line.x1) / 2]
    if _signs(line.text):
        half = min(line.bottom - line.top, (line.x1 - line.x0) / len(words)) / 2
        step = (line.x1 - line.x0 - 2 * half) / (len(words) - 1)
        return [line.x0 + half + number * step for number in range(len(words))]
    letters = len(" ".join(words))
    place, found = 0, []
    for word in words:
        found.append(line.x0 + (place + len(word) / 2) / letters * (line.x1 - line.x0))
        place += len(word) + 1
    return found


def _level(line: _Line, other: _Line) -> bool:
    """Whether two lines stand at one height."""
    middle, beside = (line.top + line.bottom) / 2, (other.top + other.bottom) / 2
    return other.top <= middle <= other.bottom and line.top <= beside <= line.bottom


def _in_row(line: _Line, other: _Line) -> bool:
    """Whether two lines are set alike and at the same height to a hair: the cells of one row, and not a line of the other half of
    the page, which has a pace of its own."""
    return abs(line.size - other.size) <= 0.3 and abs(line.bottom - other.bottom) <= 0.6


def _rows(lines: list[_Line], bare: list[_Line]) -> list[_Row]:
    """The boxes at one height with no other text between them."""
    rows, seen = [], set()
    for line in bare:
        if id(line) in seen:
            continue
        beside = sorted((other for other in lines if _level(line, other)), key=lambda other: other.x0)
        run: list[_Line] = []
        for other in [*beside, None]:
            if other is not None and _signs(other.text):
                run.append(other)
                continue
            if any(member is line for member in run):
                break
            run = []
        seen.update(map(id, run))
        marks = [sign for member in run for sign in _signs(member.text)]
        if 2 <= len(marks) <= _MAX_HEADS:
            rows.append(_Row(run, marks, [middle for member in run for middle in _middles(member, _signs(member.text))]))
    return rows


def _heads(lines: list[_Line], first: _Row) -> list[tuple[_Line, list[str]]]:
    """The lines right over the first row of boxes, when they hold one word over each box and nothing else."""
    height = min(line.bottom - line.top for line in first.lines)
    over = [line for line in lines if line.x1 > first.x0 and line.x0 < first.x1 and line.top < first.top
            and first.top - line.bottom <= height * _HEAD_ABOVE]  # (boxes too: over a row that is not the first)
    if not over:
        return []
    lowest = max(over, key=lambda line: line.bottom)
    leading = _HEAD_LEADING * (lowest.bottom - lowest.top)
    if any(not _level(line, lowest) and abs(line.size - lowest.size) <= 0.3 and lowest.top - line.bottom < leading for line in over):
        return []  # 'Not' over 'met'
    heads = [(line, line.text.split()) for line in sorted(over, key=lambda line: line.x0) if _level(line, lowest)]
    words = [word for _, held in heads for word in held]
    middles = [middle for line, held in heads for middle in _middles(line, held)]
    if (len(words) != len(first.marks) or len(set(words)) < len(words)
            or not all(len(word) <= _MAX_HEAD and any(map(str.isalpha, word)) and not _runs_leftwards(word) for word in words)
            or any(abs(middle - box) > _ASIDE * lowest.size for middle, box in zip(middles, first.middles, strict=True))):
        return []
    return heads


def _rows_below(lines: list[_Line], rows: list[_Row], first: _Row) -> list[_Row]:
    """The first row and those in its columns that follow it, also one whose question reaches up to its boxes and is a line with them."""
    size = first.lines[0].size
    found = [first]
    joined = []
    for line in lines:
        words = line.text.split()
        signs = words[-len(first.marks):]
        if len(words) > len(signs) and _signs(" ".join(signs)) and words[-len(signs) - 1] not in _MARKS and abs(line.x1 - first.x1) <= size / 2:
            joined.append(_Row([line], signs, first.middles, label_text=" ".join(words[:-len(signs)])))
    for row in sorted([*rows, *joined], key=lambda row: row.top):
        last = found[-1]
        if row.top <= last.top or len(row.marks) != len(first.marks):
            continue
        if any(abs(middle - other) > size / 2 for middle, other in zip(row.middles, first.middles, strict=True)):
            continue
        if row.top - last.bottom > _NEXT * (last.bottom - last.top) or _heads(lines, row):
            break
        found.append(row)
    return found


def _table(lines: list[_Line], heads: list[tuple[_Line, list[str]]], rows: list[_Row]) -> tuple[_Table, list[_Line]] | None:
    """The table of the rows with the lines it takes, or None where a question is missing or not sure."""
    behind = []  # the text before each question at its height, for a column between the two
    for row in rows:
        beside = [line for line in lines if any(_level(line, box) for box in row.lines) and not any(line is box for box in row.lines)]
        if any(0 <= line.x0 - row.x1 <= _BESIDE * line.size for line in beside):
            return None
        if row.label_text:
            row.label = list(row.lines)
            before = [line for line in beside if line.x1 <= row.label[0].x0]
        else:
            before = sorted((line for line in beside if line.x1 <= row.x0 + line.size), key=lambda line: line.x0)
            if not before or _signs(before[-1].text):
                return None
            row.label = [before.pop()]
            row.label_text = row.label[0].text.strip()
        behind.append(bool(before))
    if not all(_is_question(row.label_text) for row in rows) or not _belong_together(lines, heads, rows):
        return None
    left = min(row.label[0].x0 for row in rows)
    if len(rows) > 1 and all(behind) or any(row.label[0].x0 > rows[0].x0 - 2 * row.label[0].size for row in rows):
        return None
    if not _wrap(lines, heads, rows, left):
        return None
    taken = [line for line, _ in heads] + [line for row in rows for line in {id(line): line for line in (*row.label, *row.lines)}.values()]
    top, bottom = min(line.top for line in taken), max(line.bottom for line in taken)
    right = max(line.x1 for line in taken)
    own = set(map(id, taken))
    if any(id(line) not in own and top < (line.top + line.bottom) / 2 < bottom and line.x1 > left and line.x0 < right for line in lines):
        return None
    grid = [["", *(word for _, words in heads for word in words)], *([row.label_text, *row.marks] for row in rows)]
    return _Table(top=top, text=render_table(grid), bottom=bottom, x0=left, x1=right, rows=grid), taken


def _is_question(text: str) -> bool:
    """Whether a text can be what is asked: words, and none of a script that runs from the right."""
    return any(map(str.isalpha, text)) and not _runs_leftwards(text)


def _belong_together(lines: list[_Line], heads: list[tuple[_Line, list[str]]], rows: list[_Row]) -> bool:
    """Whether the text to the left of the boxes is their question, and the boxes are the last column.

    In a form set in two halves the address in the left one can stand at the height of boxes in the right one, whose question
    is over the heads or under the boxes. A few rows need their question near, then, and no text of the right half next to
    the boxes that could be it."""
    first, last = rows[0], rows[-1]
    end = max(line.x1 for line, _ in heads)
    behind_heads = [line for line in lines if line.x0 >= end and any(_in_row(line, head) for head, _ in heads)]
    if any(line.x0 >= row.x1 and _level(line, row.lines[0]) and line.x0 < head.x1 and head.x0 < line.x1
           for head in behind_heads for row in rows for line in lines):
        return False
    size = first.lines[0].size
    if len(rows) > 1 and all(any(row.x1 <= line.x0 <= row.x1 + _FAR * size and _in_row(line, row.label[0]) for line in lines) for row in rows):
        return False
    if len(rows) >= _SURE_ROWS:
        return True
    if any(len(row.label_text.split()) < _WORDS for row in rows):
        return False  # a value behind its name
    if all(row.x0 - row.label[0].x1 > _FAR * size for row in rows if row.label[0] is not row.lines[0]):
        return False
    start = max(row.label[0].x1 for row in rows)
    top, height = min(line.top for line, _ in heads), last.bottom - last.top
    return not any(line.x0 >= start and line.x1 > first.x0 and line.x0 < first.x1
                   and (0 <= top - line.bottom < height or 0 <= line.top - last.bottom < height) for line in lines)


def _goes_on(row: _Row, line: _Line) -> bool | None:
    """Whether a line right under a question is more of it: the question broke because its next word had no room before the boxes.
    None where nothing says so and nothing speaks against it."""
    last = row.label[-1]
    if (_ENDED.search(last.text.strip()) or line.bold != last.bold or abs(line.size - last.size) > 0.5
            or abs(line.x0 - row.label[0].x0) > 2 * last.size or _NUMBERED.match(line.text)):
        return False
    width = (line.x1 - line.x0) * len(line.text.split()[0]) / len(line.text)
    return last.x1 + width >= row.x0 - 2 * last.size or None


def _wrap(lines: list[_Line], heads: list[tuple[_Line, list[str]]], rows: list[_Row], left: float) -> bool:
    """Gives each question its further lines, those nearer to it than to the next one; False where that is not told by the white
    between them."""
    boxes = {id(line) for row in rows for line in (*row.lines, *row.label)} | {id(line) for line, _ in heads}
    loose = sorted((line for line in lines if id(line) not in boxes and line.x0 >= left - 1 and line.x0 < rows[0].x0 and line.x1 <= rows[0].x1),
                   key=lambda line: line.top)
    first = rows[0].label[0]
    if any(line.top < first.top and first.top - line.bottom <= _WRAPPED * (first.bottom - first.top) for line in loose):
        return False
    for row, following in zip(rows, [*rows[1:], None], strict=True):
        for line in loose:
            last = row.label[-1]
            if line.top < last.top or line is last or _level(line, last) or following is not None and line.top >= following.label[0].top:
                continue
            gap, height = line.top - last.bottom, last.bottom - last.top
            more = gap <= _WRAPPED * height and _goes_on(row, line)
            if not more:
                if following is None and more is False:
                    break
                return False
            if following is not None and following.label[0].top - line.bottom <= gap + 0.05 * height or len(row.label) == _MAX_WRAPPED:
                return False
            row.label.append(line)
            row.label_text = f"{row.label_text} {line.text.strip()}"
    return True
