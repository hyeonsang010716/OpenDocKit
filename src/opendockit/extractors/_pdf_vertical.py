"""Pages written from top to bottom in columns that follow each other from right to left (Japanese 縦書き): the page is
turned a quarter to the left, so that its columns stand as lines of text, and read as any other page.
"""

from bisect import bisect_left
from collections.abc import Sequence
import statistics

from pdfplumber.page import DerivedPage, Page

from opendockit._compat import sum


# A page is read as vertical writing when at least this share of its visible characters, and this many, are drawn by a font
# that writes from top to bottom (`_is_vertical`).
_VERTICAL_SHARE = 0.9
_VERTICAL_LEAST = 20
# Characters belong to one column when their middles are closer than this share of the text size.
_COLUMN_REACH = 0.5
# A column is split where the next character is this many times the text size away, as pdfminer splits a line (`char_margin`), and
# a space is written where it is this far away (a blank of the width of a character in a title).
_SPLIT_GAP = 2.0
_SPACE_GAP = 0.6
_FALLING_SPACE_GAP = 0.2  # between two letters that lie on their side: a Latin space
# The same for the characters of a word that stands upright across the column (an Arabic number in vertical text).
_ACROSS_SPACE_GAP = 0.25
# Such a word is of a column when it is at most this wide, its middle is this near that of the column, and the next character of
# the column is this far above or below it (a number of a paragraph has a blank after it), all in text sizes; a gap above the
# last one parts two words of neighbouring columns.
_ACROSS_WIDTH = 1.6
_ACROSS_REACH = 0.8
_ACROSS_BLANK = 1.6
_ACROSS_PART_GAP = 0.4
# A horizontal line stands over (or under) the text when at most this share of the characters of the columns, and this many,
# reach past it, none of them in its own place across the page.
_PAST_SHARE = 0.03
_PAST_MOST = 100
# A rule divides the page into tiers (段) when it is this long relative to the text of the page.
_TIER_RULE_SHARE = 0.9
# More such rules than this are the lines of a sheet of writing paper or a drawing, no borders of tiers (a gazette has five).
_TIER_RULES_MAX = 20
_TIER_LEAST = 6  # (in text sizes)
# One rule or box that crosses it by this length (pt) on both sides, or two of this length (pt) that reach to within so much (pt) of it,
# make it a rule of a table.
_MEETING_RULE = 10.0
_MEETING_REACH = 3.0
# The forms of brackets and points made for vertical writing (U+FE10 to U+FE19, U+FE30 to U+FE44) and the same signs as they
# are written elsewhere.
_UPRIGHT_FORMS = str.maketrans({
    **dict(zip(range(0xFE10, 0xFE1A), "，、。：；！？〖〗…", strict=True)),
    **dict(zip(range(0xFE30, 0xFE45), "‥—–＿﹏（）｛｝〔〕【】《》〈〉「」『』", strict=True)),
    0xFE47: "［", 0xFE48: "］",
})


def _is_vertical(char: dict) -> bool:
    """Whether a font that writes from top to bottom draws the character (WMode 1), upright on the page: pdfminer moves down
    the page after such a character, so its advance is below zero."""
    a, b, c, d = char["matrix"][:4]
    # (pdfminer calls the width of such a character its size; an advance below zero alone is also that of a font set at a
    # negative size)
    if char["adv"] >= 0 or abs(char["x1"] - char["x0"] - char["size"]) > 0.01 * char["size"]:
        return False
    return a > 0 and d > 0 and abs(b) < a * 0.1 and abs(c) < d


def _falls(char: dict) -> bool:
    """Whether the character lies on its side and reads downwards: a Latin word in vertical text."""
    a, b, c, d = char["matrix"][:4]
    return b < 0 < c and abs(a) < -b * 0.1 and abs(d) < c * 0.1


def _is_flat(char: dict) -> bool:
    a, b = char["matrix"][:2]
    return a > 0 and abs(b) < a * 0.1


def _written_vertically(page: object) -> bool:
    """Whether the page is read as vertical writing. Deliberate: only from what the fonts state, and only where nearly every
    character is drawn so. A horizontal page with its chapter name set down the margin has at most half of its characters
    in such a font, and a page with any character at another angle is left as it was
    (Pinned by: test_pdf_vertical_writing.py::TestOtherPagesAreLeftAlone)."""
    if getattr(page, "rotation", 0) % 360:
        return False
    seen = [char for char in page.chars if char["text"].strip()]  # type: ignore[attr-defined]
    # (nearly every page ends here)
    vertical = sum(1 for char in seen if char["adv"] < 0)
    if vertical < _VERTICAL_LEAST or vertical < _VERTICAL_SHARE * len(seen):
        return False
    return all(_is_vertical(char) or _is_flat(char) or _falls(char) for char in seen) and _stands_in_columns(seen)


def _stands_in_columns(chars: list[dict]) -> bool:
    """Whether the characters follow each other down the page and not across it. A program can draw a horizontal line with a font that
    writes downwards by placing each character: such a page reads well as it is (Pinned by:
    test_pdf_vertical_writing.py::TestOtherPagesAreLeftAlone::test_horizontal_lines_drawn_with_a_font_that_writes_downwards)."""
    half = statistics.median(char["size"] for char in chars) / 2
    taken = {(round(char["x0"] / half), round(char["top"] / half)) for char in chars}
    down = sum(any((x + aside, y + 2) in taken for aside in (-1, 0, 1)) for x, y in taken)
    across = sum(any((x + 2, y + aside) in taken for aside in (-1, 0, 1)) for x, y in taken)
    return down >= across


class _TurnedPage(DerivedPage):
    """A page of vertical writing turned a quarter to the left: what stood at the right edge is at the top, the columns are
    lines. Above and below it are strips for the horizontal lines over and under the text (a running title, a page
    number), which are kept as they stand (Pinned by: test_pdf_vertical_writing.py::TestColumns)."""

    def __init__(self, page: Page) -> None:
        super().__init__(page)
        left, top, right, bottom = (float(value) for value in page.mediabox)
        chars = [char for char in page.chars if char["text"].strip()]
        upright = [char for char in chars if not _is_flat(char) or _is_vertical(char)]
        self.text_size = statistics.median(char["size"] for char in upright)
        columns = _Columns(upright, self.text_size)
        above, inside, below = [], [], []
        for run in _runs_across([char for char in chars if _is_flat(char) and not _is_vertical(char)], columns):
            {"above": above, "inside": inside, "below": below}[columns.side_of(run)].append(run)
        self.edge, self.start, self.across = right, top, right - left
        self.head = _strip_height(above)
        turned_chars = [_turned_char(char, self._laid(_box(char))) for char in upright]
        for run in inside:
            turned_chars += self._set_across(run, columns.middle_of(run))
        self.cuts = _tier_cuts(turned_chars, [self._laid(_box(shape)) for kind in ("rect", "line", "curve")
                                              for shape in page.objects.get(kind, ())], self.text_size)
        foot = self.head + self.across * (len(self.cuts) + 1)
        # Says to `_text_view` and `_clip_tables` that the boxes the document states are not those of this page
        self.rotation = 90
        self.root_page = self
        self.bbox = self.mediabox = self.cropbox = (0.0, 0.0, bottom - top, foot + _strip_height(below))
        self.initial_doctop = 0.0
        tiers: list[list[dict]] = [[] for _ in range(len(self.cuts) + 1)]
        for char in turned_chars:
            tiers[self._tier(_box(char))].append(_placed(char, self._stacked(_box(char))))
        lines = [*_strip(above, left, 0.0), *(line for tier in tiers for line in _lines(tier)),
                 *_strip(below, left, foot)]
        self._objects = {
            kind: [self._turned_shape(shape) for shape in shapes if self._within_a_tier(self._laid(_box(shape)))]
            for kind, shapes in page.objects.items() if kind in ("rect", "line", "curve", "image")}
        self._objects["char"] = [char for line in lines for char in line]
        self._objects["textlinehorizontal"] = [_layout_line(line) for line in lines]

    def _laid(self, box: Sequence[float]) -> tuple[float, float, float, float]:
        """(x0, top, x1, bottom) of such a box of the page as it was, the page turned but not yet divided into tiers."""
        x0, top, x1, bottom = box
        return top - self.start, self.head + self.edge - x1, bottom - self.start, self.head + self.edge - x0

    def _tier(self, box: Sequence[float]) -> int:
        return bisect_left(self.cuts, (box[0] + box[2]) / 2)

    def _within_a_tier(self, box: Sequence[float]) -> bool:
        return not any(box[0] < cut - 1 and box[2] > cut + 1 for cut in self.cuts)

    def _stacked(self, box: Sequence[float]) -> tuple[float, float, float, float]:
        """The place of a turned box with the tiers of the page under each other. Deliberate: side by side they were lines of
        one row to everything that looks for columns and tables, and the contents page of the gazette came out with words
        of three tiers in one table (Pinned by: test_pdf_vertical_writing.py::TestTiers)."""
        tier = self._tier(box)
        start, down = self.cuts[tier - 1] if tier else 0.0, tier * self.across
        return box[0] - start, box[1] + down, box[2] - start, box[3] + down

    def turned(self, box: Sequence[float]) -> tuple[float, float, float, float]:
        """(x0, top, x1, bottom) on this page of such a box of the page as it was."""
        return self._stacked(self._laid(box))

    def _turned_shape(self, shape: dict) -> dict:
        turned = _placed(shape, self.turned(_box(shape)))
        if "pts" in shape:
            right, down = turned["x0"] - shape["top"], turned["bottom"] + shape["x0"]
            turned["pts"] = [(y + right, down - x) for x, y in shape["pts"]]
        return turned

    def _set_across(self, run: list[dict], column: float | None) -> list[dict]:
        """The characters of a word set across its column: they share the height of the word, one after the other, on the middle
        of the `column` they belong to."""
        size = max(char["size"] for char in run)
        x0, top, _, bottom = self._laid((run[0]["x0"], min(char["top"] for char in run), run[-1]["x1"], 0.0))
        step = (max(char["bottom"] for char in run) - min(char["top"] for char in run)) / len(run)
        middle = (top + bottom) / 2 if column is None else self.head + self.edge - column
        return [_turned_char(char, (x0 + step * index, middle - size / 2, x0 + step * (index + 1), middle + size / 2))
                for index, char in enumerate(run)]


def _turned_page(page: Page) -> Page:
    """The page turned for reading when it is written vertically, otherwise the page itself."""
    return _TurnedPage(page) if _written_vertically(page) else page


class _Columns:
    """Where the characters that are written downwards stand on the page as it is drawn, for the horizontal ones among them."""

    def __init__(self, chars: list[dict], size: float) -> None:
        self.size = size
        self.half = size / 2
        # one character for each square of half a character, so that a search costs the same on any page
        self.squares = {(round((char["x0"] + char["x1"]) / 2 / self.half), round(edge / self.half)): char
                        for char in chars for edge in (char["top"], char["bottom"])}
        self.by_top = sorted(chars, key=lambda char: char["top"])
        self.by_bottom = sorted(chars, key=lambda char: -char["bottom"])

    def column_of(self, char: dict) -> float | None:
        """The middle of the column that goes on right above or right under `char`, None when there is none."""
        middle = (char["x0"] + char["x1"]) / 2
        found: list[tuple[float, float]] = []
        for edge in (char["top"], char["bottom"]):
            x, y = round(middle / self.half), round(edge / self.half)
            for square in ((x + i, y + j) for i in range(-2, 3) for j in range(-4, 5)):
                other = self.squares.get(square)
                if other is None:
                    continue
                column = (other["x0"] + other["x1"]) / 2
                apart = max(other["top"] - char["bottom"], char["top"] - other["bottom"])
                if abs(column - middle) <= self.size * _ACROSS_REACH and -self.half < apart <= self.size * _ACROSS_BLANK:
                    found.append((abs(column - middle), column))
        return min(found)[1] if found else None

    def middle_of(self, run: list[dict]) -> float | None:
        """The middle of the column that `run` is a word of: no wider than a character or so, and centred on the column."""
        if run[-1]["x1"] - run[0]["x0"] > self.size * _ACROSS_WIDTH:
            return None
        middle = (run[0]["x0"] + run[-1]["x1"]) / 2
        column = self.column_of({**run[0], "x0": middle, "x1": middle})
        return column if column is not None and abs(column - middle) <= self.half else None

    def side_of(self, run: list[dict]) -> str:
        """Whether a horizontal run stands above the text, below it or in it. A title or a side note that reaches past the run
        elsewhere on the page does not put it into the text."""
        if self.middle_of(run) is not None:
            return "inside"
        x0, x1 = run[0]["x0"] - self.half, run[-1]["x1"] + self.half
        middle = (run[0]["top"] + run[0]["bottom"]) / 2
        most = min(int(len(self.by_top) * _PAST_SHARE), _PAST_MOST)
        for side, chars, edge, way in (("above", self.by_top, "top", 1), ("below", self.by_bottom, "bottom", -1)):
            past = [char for char in chars[:most + 1] if (middle - char[edge]) * way >= 0]
            if len(past) <= most and not any(char["x0"] < x1 and char["x1"] > x0 for char in past):
                return side
        return "inside"


def _runs_across(chars: list[dict], columns: _Columns) -> list[list[dict]]:
    """Horizontal runs of characters, in the order of reading, with the spaces between their words. Two numbers set upright at one
    height in columns side by side are two runs."""
    runs: list[list[dict]] = []
    rows: list[list[dict]] = []
    for char in sorted(chars, key=lambda char: char["bottom"]):
        if rows and char["bottom"] - rows[-1][0]["bottom"] <= char["size"] * 0.3:
            rows[-1].append(char)
        else:
            rows.append([char])
    for row in rows:
        row.sort(key=lambda char: char["x0"])
        places = [columns.column_of(char) for char in row]
        for index, char in enumerate(row):
            before = row[index - 1] if index else None
            gap = char["x0"] - before["x1"] if before is not None else 0.0
            place, place_before = places[index], places[index - 1] if index else None
            if place is None and place_before is None:
                parted = gap > char["size"]
            else:
                parted = gap > char["size"] * _ACROSS_PART_GAP or (
                    place is not None and place_before is not None and abs(place - place_before) > columns.half)
            if before is None or parted:
                runs.append([char])
                continue
            if gap > _ACROSS_SPACE_GAP * char["size"]:
                runs[-1].append(_placed({**char, "text": " "}, (before["x1"], char["top"], char["x0"], char["bottom"])))
            runs[-1].append(char)
    return runs


def _strip_height(runs: list[list[dict]]) -> float:
    chars = [char for run in runs for char in run]
    if not chars:
        return 0.0
    return max(char["bottom"] for char in chars) - min(char["top"] for char in chars) + max(char["size"] for char in chars)


def _strip(runs: list[list[dict]], left: float, top: float) -> list[list[dict]]:
    """The horizontal runs over or under the text, moved to the strip that starts at `top`."""
    if not runs:
        return []
    first = min(char["top"] for run in runs for char in run)
    return [[_turned_char(char, (char["x0"] - left, char["top"] - first + top, char["x1"] - left, char["bottom"] - first + top))
             for char in run] for run in runs]


def _box(shape: dict) -> tuple[float, float, float, float]:
    return shape["x0"], shape["top"], shape["x1"], shape["bottom"]


def _placed(shape: dict, box: tuple[float, float, float, float]) -> dict:
    x0, top, x1, bottom = box
    return {**shape, "x0": x0, "x1": x1, "top": top, "bottom": bottom, "doctop": top, "y0": -bottom, "y1": -top,
            "width": x1 - x0, "height": bottom - top}


def _turned_char(char: dict, box: tuple[float, float, float, float]) -> dict:
    size = char["size"]
    return {**_placed(char, box), "text": char["text"].translate(_UPRIGHT_FORMS), "upright": True, "adv": box[2] - box[0],
            "falls": _falls(char),
            "matrix": (size, 0.0, 0.0, size, box[0], -box[3])}


def _tier_cuts(chars: list[dict], shapes: list[tuple[float, float, float, float]], size: float) -> list[float]:
    """Where the turned page is divided into tiers, each read from its first column to its last before the next one: at a rule
    about as long as the text is wide that no character stands on and no table hangs on (the rules of a table that fills the
    page are as long, and the borders of its rows cross them or end at them). A tier is no lower than `_TIER_LEAST` characters."""
    long_enough = (max(char["bottom"] for char in chars) - min(char["top"] for char in chars)) * _TIER_RULE_SHARE
    meeting = [(x0, x1) for x0, _, x1, _ in shapes if x1 - x0 >= _MEETING_RULE]
    places = sorted({round(x0, 1) for x0, top, x1, bottom in shapes if x1 - x0 < 2 and bottom - top >= long_enough})
    if len(places) > _TIER_RULES_MAX:
        return []
    places = [place for place in places
              if sum((start - _MEETING_REACH <= place <= end + _MEETING_REACH)
                     + (start < place - _MEETING_RULE and place + _MEETING_RULE < end) for start, end in meeting) < 2]
    if not places:
        return []
    ends = sorted((char["x0"], char["x1"]) for char in chars)
    starts = [start for start, _ in ends]
    widest = max(end - start for start, end in ends)
    cuts: list[float] = []
    lowest = max(end for _, end in ends) - _TIER_LEAST * size
    for place in places:
        if not (cuts[-1] if cuts else starts[0]) + _TIER_LEAST * size <= place <= lowest:
            continue
        before, after = bisect_left(starts, place - widest - 1), bisect_left(starts, place - 1)
        crossed = any(end > place + 1 for _, end in ends[before:after])
        if not crossed and 0 < after < len(ends) and (not cuts or after > bisect_left(starts, cuts[-1] - 1)):
            cuts.append(place)
    return cuts


def _lines(chars: list[dict]) -> list[list[dict]]:
    """The turned columns of one tier as lines, from the first column on, each split at its wide gaps. The sizes asked are those of
    the characters compared: small print stands in closer columns than the text of its page."""
    columns: list[tuple[float, float, list[dict]]] = []
    for char in sorted(chars, key=lambda char: char["top"] + char["bottom"]):
        middle = (char["top"] + char["bottom"]) / 2
        if columns and middle - columns[-1][0] < min(char["size"], columns[-1][1]) * _COLUMN_REACH:
            columns[-1][2].append(char)
        else:
            columns.append((middle, char["size"], [char]))
    lines = []
    for _, _, column in columns:
        column.sort(key=lambda char: char["x0"])
        line = [column[0]]
        for char in column[1:]:
            before = line[-1]
            size, gap = max(char["size"], before["size"]), char["x0"] - before["x1"]
            if gap >= size * _SPLIT_GAP:
                lines.append(line)
                line = [char]
                continue
            if gap >= size * (_FALLING_SPACE_GAP if char["falls"] and before["falls"] else _SPACE_GAP):
                line.append({**_placed(char, (before["x1"], char["top"], char["x0"], char["bottom"])), "text": " "})
            line.append(char)
        lines.append(line)
    return lines


def _layout_line(chars: list[dict]) -> dict:
    """A line as pdfplumber hands over one of pdfminer's."""
    box = (min(char["x0"] for char in chars), min(char["top"] for char in chars), max(char["x1"] for char in chars),
           max(char["bottom"] for char in chars))
    return _placed({"object_type": "textlinehorizontal", "page_number": chars[0].get("page_number"),
                    "text": "".join(char["text"] for char in chars)}, box)
