"""The boxes that answer a question of a form ('Yes', 'No') set at the right end of its row: read with the question."""

from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Iterable
import math
import re

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _Line, _Page


_MARKS = "\u2610\u2611\u2612"
_MARK = re.compile(f"[{_MARKS}]")
# One or more boxes, each with a label of a few words behind it, or each with it before
_ANSWERS = re.compile(rf"(?:[{_MARKS}] ?[^{_MARKS}]{{1,30}})+|(?:[^{_MARKS}]{{1,30}}[{_MARKS}] ?)+")
_NUMBERED = re.compile(r"\(?(?:\d{1,3}|[A-Za-z]|[ivx]{1,4})(?:\.\w{1,2})*[.)](?:\s|$)|[\u2022\u25aa\u25cf-]\s")
# How a question ends, and how far (in sizes) from its answers a line may end that does not end so: the label of another field stands there
_ENDS = re.compile("[?:.!\u2026\uff1f\uff1a\u3002\u061f][)\"'\u201d\u2019\u00bb]*$")
_NEAR = 6.0
_ASKS = ("?", ":", "\uff1f", "\uff1a", "\u061f")
_APART = 10.0  # sizes between one answer and the next of a question at most
# The height of the lines looked at (points), and how many may stand within `_BAND` points of each other: a page with more is no form
_TALLEST = 30.0
_TEXT = 4  # lines that follow each other are a text and no question from this many on
_BAND, _CROWDED = 36.0, 300


class _Sorted:
    """Lines by a height or a side of theirs, so that one is compared with those near it and not with all of the page."""

    def __init__(self, lines: Iterable[_Line], place: Callable[[_Line], float]) -> None:
        self._lines = sorted(lines, key=place)
        self._places = [place(line) for line in self._lines]

    def is_crowded(self) -> bool:
        return any(later - place <= _BAND for place, later in zip(self._places, self._places[_CROWDED:], strict=False))

    def all(self) -> list[_Line]:
        return self._lines

    def within(self, low: float, high: float) -> list[_Line]:
        return self._lines[bisect_left(self._places, low):bisect_right(self._places, high)]


def _read_answers_with_questions(page: _Page) -> None:
    """Puts the answers of a question behind its last line: 'Have you ever kept bees? \u2610 Yes \u2611 No'.

    Many forms set the questions at the left and the boxes at the right end of the row. That looks like a page in two columns, and the
    answers were read after all the questions, or after the foot of the page: which of them was answered 'Yes' was lost.
    Behind a heading, and where the box stands after its label ('Yes \u2610 No \u2611'), they stay lines of their own.
    (Pinned by: test_pdf_answers.py)
    """
    if page.simple:
        return
    lines = [line for line in page.lines if line.size > 0 and line.height <= _TALLEST and not line.gone and not line.code]
    marked = [line for line in lines if _ANSWERS.fullmatch(line.text.strip())]
    if not marked:
        return
    by_middle = _Sorted(lines, _middle)
    rows = [] if by_middle.is_crowded() else _answer_rows(marked, by_middle)
    if not rows:
        return
    in_answers = {id(line): number for number, row in enumerate(rows) for line in row}
    others = [line for line in lines if id(line) not in in_answers]
    by_other, by_top = _Sorted(others, _middle), _Sorted(others, lambda line: line.top)
    before_words = _before_their_words(rows, in_answers, by_middle)
    asking: dict[int, _Line] = {}  # the number of a run -> its question
    for number in sorted(range(len(rows)), key=lambda number: rows[number][0].x0):
        question = _question_of(rows[number], by_other)
        if (question is not None and _is_free(question, rows, asking, in_answers, by_middle)
                and number not in before_words):
            asking[number] = question
    under_words = _under_other_words(rows, asking, by_top)
    asked = Counter(map(id, asking.values()))
    # Two runs of answers beside one line are a grid of boxes, no question
    found = [(question, rows[number], _last_line(question, rows[number], by_top, by_middle, asked))
             for number, question in asking.items() if asked[id(question)] == 1 and number not in under_words]
    labels = Counter(map(_labels, rows))
    # The answers that stand under each other are read alike: with those of one row at its question and the others where they were,
    # a list that was read row by row was torn. Options no other row has ('Letter', 'Fax') may be a list of their own beside a text
    columns = _Sorted((row[0] for question, row, last in found if labels[_labels(row)] > 1 and _is_answered(question, row[0], last)
                       and not _is_of_a_text(question, row[0], last, by_top, _TEXT)),
                      lambda line: line.x0)
    sizes = Counter(line.size for line in lines)
    body = max(sizes, key=lambda size: sizes[size])
    place = {id(line): number for number, line in enumerate(page.lines)}
    questions = sorted(place[key] for key in asked)
    taken: set[int] = set()
    behind: dict[int, list[_Line]] = {}
    for question, row, last in found:
        if labels[_labels(row)] > 1:
            if not columns.within(row[0].x0 - 1, row[0].x0 + 1):
                continue
        elif not _is_answered(question, row[0], last) or _is_of_a_text(question, row[0], last, by_top, 2):
            continue
        taken.update(id(line) for line in row)
        if bisect_right(questions, place[id(last)]) > bisect_right(questions, place[id(question)]):
            last = question  # read row by row, the last line of this question stands behind the next question
        # In one line 'Yes \u2610 No \u2612' says nothing sure about which of the two is ticked, and a heading is known by its own text
        if question.bold and last.bold or last.size > body + 0.5 or any(line.text.strip()[0] not in _MARKS for line in row):
            behind.setdefault(id(last), []).extend(row)
        else:
            _join(last, row)
    if taken:
        page.lines = [line for kept in page.lines if id(kept) not in taken for line in (kept, *behind.get(id(kept), ()))]


def _join(last: _Line, row: list[_Line]) -> None:
    for line in row:
        before = last.text.rstrip() + " "
        moved = len(before) - (len(line.text) - len(line.text.lstrip()))
        last.links += tuple((text, address, place + moved) for text, address, place in line.links)
        last.strikes += tuple((text, place + moved) for text, place in line.strikes)
        last.text = before + line.text.strip()
    last.parts, last.fine_parts, last.words, last.space_at_end = (), (), (), None


def _labels(row: Iterable[_Line]) -> str:
    return " ".join(_MARK.sub(" ", " ".join(line.text for line in row)).split())


def _is_answered(question: _Line, answer: _Line, last: _Line) -> bool:
    """Whether the words before an answer are its question: three or more that end as one does, or near it."""
    return len(question.text.split()) >= 3 and (answer.x0 - question.x1 <= question.size * _NEAR or _ENDS.search(last.text.rstrip()) is not None)


def _is_of_a_text(question: _Line, answer: _Line, last: _Line, by_top: _Sorted, least: int) -> bool:
    """Whether the line before the answers is one of a text of `least` lines or more that happens to stand beside them, and no question:
    it neither ends as one nor is of a numbered item."""
    if last.text.rstrip().endswith(_ASKS):
        return False
    first, lines = question, 1 if last is question else 2
    while (above := next((line for line in by_top.within(first.top - first.height * 1.5, first.top) if _goes_on(line, first)
                          and line.x1 <= answer.x0 and not line.text.rstrip().endswith(_ASKS)), None)) is not None and lines < _TEXT:
        first, lines = above, lines + 1
    below = last
    while least > 2 and lines < _TEXT and (after := next((line for line in by_top.within(below.top, below.top + below.height * 1.5)
                                            if _goes_on(below, line)), None)) is not None:
        below, lines = after, lines + 1
    if lines < least or _NUMBERED.match(first.text):
        return False
    return not any(line.x1 <= first.x0 + 1 and _level(line, first) and _NUMBERED.fullmatch(line.text.strip())
                   for line in by_top.within(first.top - first.height, first.top + first.height))


def _goes_on(line: _Line, below: _Line) -> bool:
    """Whether `below` is set as the next line of a text `line` is of."""
    return (line.top < below.top <= line.top + line.height * 1.5 and abs(below.size - line.size) <= 0.5
            and (below.bold == line.bold or below.text[:1].islower() or below.text.rstrip().endswith(("?", "\uff1f", "\u061f")))
            and below.x0 < line.x1 and below.x1 > line.x0 and not _level(below, line))


def _middle(line: _Line) -> float:
    return (line.top + line.bottom) / 2


def _level_with(line: _Line, lines: _Sorted) -> list[_Line]:
    """Those of `lines` at the height of `line`, by their middles (`lines` are indexed by these)."""
    reach = line.height / 2
    return [other for other in lines.within(_middle(line) - reach, _middle(line) + reach) if _level(other, line)]


def _level(line: _Line, other: _Line) -> bool:
    return abs(_middle(line) - _middle(other)) <= min(line.height, other.height) / 2


def _answer_rows(marked: list[_Line], lines: _Sorted) -> list[list[_Line]]:
    """The answers in runs from left to right, of two boxes or more. Other words end a run: 'By mail? \u2611 Yes \u2610 No By phone? \u2610 Yes
    \u2611 No' are two questions in one row."""
    rows: dict[int, list[_Line]] = {}  # the run of each line that is the last of one so far
    answers = {id(line) for line in marked}
    # The last answer can hold what is written behind it: '\u2610 Unknown If No, go to the next page'
    longer = [line for line in lines.all() if id(line) not in answers and line.text.lstrip()[:1] in tuple(_MARKS)]
    for line in sorted([*marked, *longer], key=lambda line: line.x0):
        before = max((other for other in _level_with(line, lines) if other is not line and other.x0 < line.x0),
                     key=lambda other: other.x1, default=None)
        if (before is not None and id(before) in rows and -1 <= line.x0 - before.x1 <= line.size * _APART
                and _labels([line]) not in map(_labels, zip(rows[id(before)]))):  # 'Yes' a second time is of the next question
            rows[id(line)] = [*rows.pop(id(before)), line]
        elif id(line) in answers:
            rows[id(line)] = [line]
    return [row for row in rows.values() if sum(len(_MARK.findall(line.text)) for line in row) > 1]


def _question_of(row: list[_Line], others: _Sorted) -> _Line | None:
    """The line that ends nearest before the answers at their height, where it can be a question."""
    question = max((line for line in _level_with(row[0], others) if line.x1 <= row[0].x0 + 1), key=lambda line: line.x1, default=None)
    return None if question is None or _MARK.search(question.text) else question


def _is_free(question: _Line, rows: list[list[_Line]], asking: dict[int, _Line], in_answers: dict[int, int], by_middle: _Sorted) -> bool:
    """Whether the boxes at the left of a question are the answers of another one. Where they are not they are its own:
    '\u2610 Yes \u2611 No Do you keep bees?   \u2611 Yes \u2610 No Do you sell honey?'."""
    before = max((line for line in _level_with(question, by_middle) if line.x1 <= question.x0 + 1), key=lambda line: line.x1, default=None)
    number = None if before is None else in_answers.get(id(before))
    return number is None or number in asking


def _before_their_words(rows: list[list[_Line]], in_answers: dict[int, int], by_middle: _Sorted) -> set[int]:
    """The runs of boxes that belong to the words behind them, which begin nearer to them than the words before them end:
    '\u2611 Yes \u2610 No Do you smoke?'. Not where these words have boxes of their own behind them, nor where they are a remark: they name one
    of the answers ('If No, go to the next page'), stand in brackets, or stand behind other answers too ('go to 7')."""
    single = {_labels([line]) for row in rows for line in row if _ANSWERS.fullmatch(line.text.strip())}
    behind: dict[int, tuple[str, _Line | None]] = {}  # what stands behind the boxes of a run, and the first line behind that
    for number, row in enumerate(rows):
        label = _labels(row[-1:])
        beside = sorted((line for line in _level_with(row[-1], by_middle) if line.x0 >= row[-1].x1 - 1), key=lambda line: line.x0)
        own = next((one for one in single if label.startswith(one + " ") and len(_words(label[len(one):])) > 2), None)
        if own is not None:  # the words were read as one line with the last answer
            words, beside, label = label[len(own):], [None, *beside], own
        else:
            before = max((line.x1 for line in _level_with(row[0], by_middle) if line.x1 <= row[0].x0 + 1), default=-math.inf)
            if not beside or id(beside[0]) in in_answers or beside[0].x0 - row[-1].x1 > min(beside[0].size * _NEAR, row[0].x0 - before):
                continue
            words = beside[0].text
        if not words.lstrip().startswith("(") and not {*_words(_labels(row[:-1])), *_words(label)} & {*_words(words)}:
            behind[number] = re.sub(r"\d+", "", words).strip(), beside[1] if len(beside) > 1 else None
    found: set[int] = set()
    # Runs that stand under each other are treated alike: the words behind a few of them are fields or notes ('Since when:')
    for column in _under_each_other(rows):
        near = [behind[number][0] for number in column if number in behind]
        if len(set(near)) * 2 <= len(near):
            continue  # the same few words behind them all are remarks
        before_words = set()
        for number in column:
            _, following = behind.get(number, ("", None))
            has_boxes = following is not None and _MARK.search(following.text) is not None and in_answers.get(id(following)) not in found
            if number in behind and not has_boxes:
                before_words.add(number)
        if len(before_words) * 2 >= len(column):
            found.update(column)
    return found


def _under_each_other(rows: list[list[_Line]]) -> list[list[int]]:
    """The numbers of the runs that begin at the same place across the page, from the rightmost place to the left."""
    columns: list[list[int]] = []
    for number in sorted(range(len(rows)), key=lambda number: -rows[number][0].x0):
        if columns and rows[columns[-1][-1]][0].x0 - rows[number][0].x0 <= 1:
            columns[-1].append(number)
        else:
            columns.append([number])
    return columns


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _under_other_words(rows: list[list[_Line]], asking: dict[int, _Line], by_top: _Sorted) -> set[int]:
    """The runs of answers with words over them that do not belong to the question: they are of the column they stand in, and so are
    the runs that follow under them. Not where the words ask nothing ('Tick one box') and the same answers stand farther down without
    them: these are the head of all of them."""
    under: set[int] = set()
    headed: list[int] = []
    lowest: list[_Line] = []  # the first answers of those right above
    for number in sorted(asking, key=lambda number: rows[number][0].top):
        first, end, question = rows[number][0], rows[number][-1].x1, asking[number]
        lowest = [above for above in lowest if first.top - above.top <= first.height * 2.5]
        over = [line for line in by_top.within(first.top - first.height * 2.5, first.top)
                if line.x0 < end and line.x1 > first.x0 and line.top < first.top and not _level(line, first)
                and line.x0 > question.x0 + question.size * 3]
        if over or any(abs(above.x0 - first.x0) <= 1 for above in lowest):
            under.add(number)
            lowest.append(first)
        if over and not any(line.text.rstrip().endswith(_ASKS) for line in over):
            headed.append(number)
    below = {(round(rows[number][0].x0), _labels(rows[number])) for number in asking if number not in under}
    return under - {number for number in headed if (round(rows[number][0].x0), _labels(rows[number])) in below}


def _last_line(question: _Line, row: list[_Line], by_top: _Sorted, by_middle: _Sorted, asked: Counter[int]) -> _Line:
    """The last line of the question that begins or goes on at `question`."""
    last = question
    while not last.text.rstrip().endswith(_ASKS):
        below = next((line for line in by_top.within(last.top, last.top + last.height * 1.5) if _goes_on(last, line)), None)
        if below is None or id(below) in asked or _MARK.search(below.text) or below.x0 < question.x0 - question.size:
            break
        if _NUMBERED.match(question.text) and _NUMBERED.match(below.text) and below.x0 <= question.x0 + question.size:
            break  # the next item. Further in, or where the question has no number, it goes on: 'in Item Numbers', '43.b. - 43.c.?'
        if any(below.x1 <= line.x0 < row[-1].x1 and not _level(line, row[0]) for line in _level_with(below, by_middle)):
            break  # something of its own stands where the answers of the question do
        last = below
    return last
