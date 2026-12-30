"""The marks of check boxes in the cells of a table, in the row of the words beside them."""

from bisect import bisect_left, bisect_right

from opendockit.extractors._pdf_typed_ticks import _MARK_BOXES


_Box = tuple[float, float, float, float]  # x0, top, x1, bottom
# How far (points) the middle of a letter may be from the middle of a box it is level with
_LEVEL = 2.0
# Characters whose tops differ by this much at most (points) are one row of a cell (`_pdf_cell_text`)
_ONE_ROW = 3.0
# With more letters than this at the height of a box nothing is looked for: no cell of a form has them
_CROWDED = 300


class _Letters:
    """The letters of a cell by their middles, so that a box is compared with those at its height only."""

    def __init__(self, letters: list[dict]) -> None:
        self._letters = sorted(letters, key=_middle)
        self._middles = [_middle(letter) for letter in self._letters]
        self._reach = max((letter["bottom"] - letter["top"] for letter in letters), default=0.0) / 2

    def near(self, top: float, bottom: float) -> list[dict]:
        """Those that may overlap the heights from `top` to `bottom`."""
        return self._letters[bisect_left(self._middles, top - self._reach):bisect_right(self._middles, bottom + self._reach)]


def _with_marks_in_rows(page: object, chars: list[dict]) -> list[dict]:
    """The characters of one cell, the marks of check boxes among them at the height of the words beside their boxes.

    The rows of a cell are told by the tops of its characters, and many forms draw their boxes some points above or below the words:
    '\u2612 \u2610 \u2610' was a row of its own over 'Sex male female other', and nothing said which was ticked. How far
    away the words are does not matter, so that the boxes of a scale from 'none' to 'severe' stay in one row, but they are those
    of the cell: the words of the next one may stand nearer to the box and lower. The characters of the page
    stay as they are: the heights of its lines say in what order its parts are read.
    Pinned by: test_pdf_typed_ticks.py::test_boxes_drawn_higher_or_lower_than_their_labels_in_a_cell,
    ::test_the_boxes_of_a_scale_stay_in_one_row, ::test_the_words_of_the_next_cell_are_not_those_of_a_box
    """
    boxes = getattr(getattr(getattr(page, "root_page", page), "layout", None), _MARK_BOXES, None)
    if not boxes:
        return chars
    marks = [(index, box) for index, char in enumerate(chars) if (box := boxes.get((round(char["x0"], 2), round(char["top"], 2)))) is not None
             and char["text"] in "\u2610\u2611\u2612"]
    if not marks:
        return chars
    of_marks = {index for index, _ in marks}
    letters = _Letters([char for index, char in enumerate(chars) if index not in of_marks and char["text"].strip() and char.get("upright", True)])
    chars = list(chars)
    for index, box in marks:
        mark, labels = chars[index], _labels(box, letters)
        if any(abs(mark["top"] - label["top"]) <= _ONE_ROW for label in labels):
            continue  # it is in the row of the words on one side: larger ones on the other, a question before its answers, have another top
        if labels and not _is_taken(box, labels[0], letters):
            top, bottom = labels[0]["top"], labels[0]["bottom"]
            chars[index] = {**mark, "top": top, "bottom": bottom, "doctop": mark["doctop"] + top - mark["top"]}
    return chars


def _labels(box: _Box, letters: _Letters) -> list[dict]:
    """The nearest letter on either side of a box, however far away in the cell. The first says in what row its mark is.

    Where there is one on either side, the one level with the box (`_LEVEL`) is before a nearer one that is not: that is of another line,
    as a question in two lines before the box. Of the lines of a label it is the one the mark is read with: the first after the box,
    the last before it."""
    x0, top, x1, bottom = box
    x, y = (x0 + x1) / 2, (top + bottom) / 2
    before, after = [], []
    near = letters.near(top, bottom)
    if len(near) > _CROWDED:
        return []
    for letter in near:
        if letter["top"] <= y <= letter["bottom"] or top <= _middle(letter) <= bottom:
            (before if letter["x0"] + letter["x1"] < 2 * x else after).append(letter)
    found = []
    if before:
        end = max(letter["x1"] for letter in before)
        label = max((letter for letter in before if letter["x1"] >= end - letter["size"] / 4), key=_middle)
        found.append((abs(_middle(label) - y) > _LEVEL, x0 - end, label))
    if after:
        start = min(letter["x0"] for letter in after)
        label = min((letter for letter in after if letter["x0"] <= start + letter["size"] / 4), key=_middle)
        found.append((abs(_middle(label) - y) > _LEVEL, start - x1, label))
    return [label for _, _, label in sorted(found, key=lambda side: side[:2])]


def _is_taken(box: _Box, label: dict, letters: _Letters) -> bool:
    """Whether a word stands over or under a box in the row of its label: the mark would be put between its letters ('1\u26104')."""
    return any(2 * box[0] <= letter["x0"] + letter["x1"] <= 2 * box[2] and abs(letter["top"] - label["top"]) <= _ONE_ROW
               for letter in letters.near(label["top"], label["bottom"]))


def _middle(letter: dict) -> float:
    return (letter["top"] + letter["bottom"]) / 2
