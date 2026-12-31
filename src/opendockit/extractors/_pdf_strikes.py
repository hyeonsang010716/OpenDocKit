"""Struck-through text of a PDF page, written `~~text~~` as every other reader writes it.

A PDF does not say that text is struck: it draws a thin line, or a flat filled rectangle, through the letters. The line is
told from an underline by its height over the baseline, and from the rule of a table by its ends, which are those of the
letters. The places are found from the page as it was read and touch nothing of how its lines and tables are made: like the
links (`_pdf_links`) they are marks on a line, written where the paragraphs and tables are rendered.

A reviewer strikes text with the tool of a viewer: an annotation (`/StrikeOut`) that says where it stands, one box for each line
(`_boxes_of_annotations`). What it covers is struck without a doubt.
"""

from bisect import bisect_left, bisect_right
from itertools import pairwise
import math
import re

from pdfminer.pdftypes import resolve1

from opendockit._compat import sum
from opendockit.extractors._inline import mark_strike, resolve_strikes
from opendockit.extractors._pdf_chars import _RIGHT_TO_LEFT, _text_from_chars
from opendockit.extractors._pdf_forms import _is_unseen, _page_corners
from opendockit.extractors._pdf_formulas import _as_written, _letters_read
from opendockit.extractors._pdf_links import _ANNOTATIONS_MAX, _name, _places_in_table, _without_overlaps
from opendockit.extractors._pdf_model import _fill_colour, _is_a_formula, _Line


# How high over the baseline a line strikes the text, in parts of the size of its letters. Of 60 documents with a line
# through or under their text the struck ones had it at 0.20 to 0.36, underlines at 0.09 and less
_STRIKE_LOW, _STRIKE_HIGH = 0.17, 0.42
# A line thicker than this part of the size of the letters is a bar and no strike
_STRIKE_THICKNESS = 0.15
# How far the ends of the line may lie from the ends of the letters, in parts of their size: a space struck with the word
# before it is not seen. `_STRIKE_CLOSE` where there is more reason to doubt (`_struck_letters`)
_STRIKE_STARTS, _STRIKE_ENDS, _STRIKE_CLOSE = 0.35, 0.6, 0.1
# Lines of one height whose ends are this near (pt) are one line: programs draw one for each word and each space
_JOINED_GAP = 1.0
# Strokes and characters of a page looked at, at most; a page with more strokes is a drawing
_STROKES_MAX = 2000
_WORK_MAX = 2_000_000
# A struck text has two letters or digits; one letter alone may be a letter with a bar, and is struck only on a page with
# other struck text
_WORDS = re.compile(r"[^\W_].*[^\W_]")
# A gap this wide (in parts of the size) is between two cells of a row: a line through the row strikes each of them
_CELL_GAP = 1.0
# How low in the box of a letter a strike lies at least, in parts of its height: a letter raised by the program (`Ts`) keeps
# the baseline of its line, and its underline stood at the height of a strike
_LOWEST_IN_BOX = 0.15
# Where the middle of a letter is over its baseline, in parts of its size: it says in which box of an annotation the letter stands,
# for the boxes of two lines may overlap
_MIDDLE = 0.3
# The rectangle around an annotation on one line is no higher than this, in sizes of its letters
_LINE_HIGH = 2.5
# A page with more boxes of struck lines than this is read without them
_BOXES_MAX = 5000
# A letter smaller than this part of the size of those beside it, whose base lies within `_SCRIPT_REACH` of that size from theirs, is
# raised or lowered. Bases that differ by less than `_SAME_BASE` of the size are one: Chinese journals set the digits 0.13 of it under the
# line and the marks 0.04 over it
_SCRIPT, _SCRIPT_REACH, _SAME_BASE = 0.85, 0.6, 0.25
# How far the letters counted before a struck text may be from those written before it in its line
_COUNT_OFF = 3

# A struck text: the text, `_STRUCK`, x0, x1, top, bottom, and where the letters of its line start and end
_Entry = tuple[str, str, float, float, float, float, tuple[tuple[float, float], ...]]
_STRUCK = "struck"
# The box of an annotation (x0, top, x1, bottom), and whether it can only say one line
_Box = tuple[float, float, float, float, bool]
# A line: its height from the top of the page, where it starts and ends, how thick it is, and its colour as the page says it
_Stroke = tuple[float, float, float, float, object]


def _red_green_blue(colour: object) -> tuple[float, float, float]:
    """A colour as red, green and blue; black for one that is not known (a pattern) or has another number of parts."""
    parts = _fill_colour(colour) or (0.0,)
    return parts if len(parts) == 3 else (parts[0],) * 3 if len(parts) == 1 else (0.0, 0.0, 0.0)


def _strokes(page: object) -> list[_Stroke]:
    """The thin level lines of a page, those that go on in one another joined."""
    found = []
    for shape in [*page.lines, *page.rects]:
        x0, x1, top, bottom = shape["x0"], shape["x1"], shape["top"], shape["bottom"]
        if not math.isfinite(x0 + x1 + top + bottom) or bottom - top > 3 or x1 - x0 < 2 * (bottom - top):
            continue
        thick = bottom - top or shape.get("linewidth") or 0.0
        colour = shape.get("non_stroking_color" if shape.get("fill") else "stroking_color")
        found.append((round((top + bottom) / 2, 1), x0, x1, thick, colour))
        if len(found) > _STROKES_MAX:
            return []
    joined: list[_Stroke] = []
    for y, x0, x1, thick, colour in sorted(found, key=lambda stroke: stroke[:4]):
        if joined and joined[-1][0] == y and joined[-1][4] == colour and x0 - joined[-1][2] <= _JOINED_GAP:
            joined[-1] = (y, joined[-1][1], max(x1, joined[-1][2]), max(thick, joined[-1][3]), colour)
        else:
            joined.append((y, x0, x1, thick, colour))
    return [stroke for stroke in joined if stroke[2] - stroke[1] >= 3]


def _letters_by_baseline(page: object) -> tuple[list[float], list[dict]]:
    """The visible upright letters of a page ordered by their baseline, and these baselines (from the top of the page)."""
    found = []
    for char in _letters_read(page):
        matrix = char.get("matrix")
        if not char["text"].strip() or char["text"].startswith("(cid:") or not char.get("upright") or not matrix or not char.get("size"):
            continue
        baseline = char["bottom"] - (matrix[5] - char["y0"])
        if math.isfinite(baseline + char["x0"] + char["x1"]):
            found.append((baseline, char))
    found.sort(key=lambda entry: (entry[0], entry[1]["x0"]))
    return [baseline for baseline, _ in found], [char for _, char in found]


def _struck_letters(stroke: _Stroke, near: range, baselines: list[float],
                    letters: list[dict]) -> tuple[list[dict], bool]:
    """The letters of one line of text that a stroke runs through at the height of a strike, and whether it strikes them: its
    ends are theirs. Those of the rule of a table, the axis of a chart or a line of music are not."""
    y, x0, x1, thick, colour = stroke
    struck = [letters[index] for index in near
              if x0 <= (letters[index]["x0"] + letters[index]["x1"]) / 2 <= x1
              and _STRIKE_LOW <= (baselines[index] - y) / letters[index]["size"] <= _STRIKE_HIGH
              and letters[index]["bottom"] - y > _LOWEST_IN_BOX * (letters[index]["bottom"] - letters[index]["top"])]
    if not struck:
        return [], False
    struck = _once(struck)
    size = max(char["size"] for char in struck)
    before, after = struck[0]["x0"] - x0, x1 - max(char["x1"] for char in struck)
    if (thick > size * _STRIKE_THICKNESS or abs(before) > size * _STRIKE_STARTS
            or not -_STRIKE_STARTS * size <= after <= size * _STRIKE_ENDS
            or max(char["bottom"] for char in struck) - min(char["top"] for char in struck) > 2 * size):
        return struck, False
    # Through one letter, or in another colour than the text: only a line just as wide as the text
    doubted = len(struck) == 1
    text_colour = struck[0].get("non_stroking_color")
    if colour != text_colour:  # one ink may be stated in a space of its own, where 1.0 is no white
        line, text = _red_green_blue(colour), _red_green_blue(text_colour)
        if any(abs(one - two) > 0.2 for one, two in zip(line, text, strict=True)):
            if sum(line) / 3 > 0.75:
                return struck, False  # white, or the strip of a marker pen; through white letters on a dark ground it is seen
            doubted = True
    return struck, not doubted or max(abs(before), abs(after)) <= size * _STRIKE_CLOSE


def _once(chars: list[dict]) -> list[dict]:
    """The letters from left to right, one drawn twice on its place (an imitated bold) only once."""
    kept: list[dict] = []
    for char in sorted(chars, key=lambda char: char["x0"]):
        if not any(char["text"] == other["text"] and char["x0"] - other["x0"] < 0.1 * char["size"] for other in kept[-2:]):
            kept.append(char)
    return kept


def _attach_strikes(page: object, lines: list[_Line]) -> list[_Entry]:
    """Set on each line of `lines` (read from `page`) the texts struck through and where they stand in it. Gives back each
    struck text as (text, `_STRUCK`, x0, x1, top, bottom), and with '' for `_STRUCK` each other place of the page where that
    text stands, so that of two equal values in a table the struck one is known (`strike_table_text`)."""
    strokes, boxes = _strokes(page), _boxes_of_annotations(page)
    if not strokes and not boxes:
        return []
    baselines, letters = _letters_by_baseline(page)
    found = _struck_by_lines(strokes, baselines, letters)
    found += _struck_by_annotations(boxes, baselines, letters, {id(char) for struck in found for char in struck})
    if not found:
        return []
    rows = _Rows(page, baselines, letters)
    entries: list[_Entry] = []
    struck_places: set[tuple[int, int]] = set()  # the first and the last letter of each struck text
    for struck in found:
        for piece in _cells_of(rows.with_scripts(struck)):
            written = [char for char in _as_written(page, piece, share=0.5) if char["text"].strip()]
            if written:
                struck_places.add((id(written[0]), id(written[-1])))
                entries.append((*_entry_of(written, _STRUCK), rows.spans_beside(piece)))
    restrike_lines(lines, entries)
    return entries + _same_text_elsewhere(page, {entry[0] for entry in entries}, baselines, letters, struck_places)


def _struck_by_lines(strokes: list[_Stroke], baselines: list[float], letters: list[dict]) -> list[list[dict]]:
    """The letters each line drawn on the page strikes; none on a page whose lines cross its text for another reason."""
    reach = max((char["size"] for char in letters), default=0.0) * _STRIKE_HIGH
    found: list[list[dict]] = []
    work = across = 0
    for stroke in strokes:
        near = range(bisect_left(baselines, stroke[0]), bisect_right(baselines, stroke[0] + reach))
        work += len(near)
        if work > _WORK_MAX:
            return []
        struck, strikes = _struck_letters(stroke, near, baselines, letters)
        across += bool(struck) and not strikes
        if strikes:
            found.append(struck)
    # More lines that only cross the text: a chart or a sheet of music, where one ends at its letters by chance
    if across > len(found) or not any(_WORDS.search("".join(char["text"] for char in struck)) for struck in found):
        return []
    return found


def _boxes_of_annotations(page: object) -> list[_Box]:
    """Where text is struck with a `/StrikeOut` annotation that is shown, in the coordinates of the page's characters: its `/QuadPoints`,
    four corners for each line, in whatever order the program wrote them. Without them its `/Rect`, which says it of one line only; an
    empty list strikes nothing: the tool was taken up and laid down again, and the `/Rect` of a real one was larger than its page."""
    try:
        references = resolve1(page.page_obj.annots)
    except Exception:  # noqa: BLE001 — the page is read without them
        return []
    if not isinstance(references, list):
        return []
    drawn = getattr(page, "as_drawn", page)  # a page with its text on its side stands turned (`_pdf_sideways`)
    found: list[_Box] = []
    looked_at = 0
    for reference in references[:_ANNOTATIONS_MAX]:
        try:
            annotation = resolve1(reference)
            if not isinstance(annotation, dict) or _name(annotation.get("Subtype")) != "StrikeOut" or _is_unseen(annotation):
                continue
            points = resolve1(annotation.get("QuadPoints"))
            step = 8
            if not isinstance(points, list):
                points, step = resolve1(annotation.get("Rect")), 4
            for start in range(0, len(points) - step + 1, step):
                looked_at += 1
                if looked_at > _BOXES_MAX:
                    return []
                values = [float(resolve1(value)) for value in points[start:start + step]]
                corners = _page_corners(drawn, (min(values[::2]), min(values[1::2]), max(values[::2]), max(values[1::2])))
                if corners and all(map(math.isfinite, corners)):
                    found.append((*(corners if drawn is page else page.turned(corners)), step == 4))
        except Exception:  # noqa: BLE001 — one annotation that cannot be read is left out, the others are still read
            continue
    return found


def _struck_by_annotations(boxes: list[_Box], baselines: list[float], letters: list[dict],
                           known: set[int]) -> list[list[dict]]:
    """The letters in the boxes of struck lines, those of each line of text by themselves with the ones raised and lowered in it; not
    those `known` to be struck by a line, nor raised or lowered ones struck alone, of which the text of a line does not say which they are."""
    found: list[list[dict]] = []
    work = 0
    known = set(known)
    reach = max((char["size"] for char in letters), default=0.0)
    for x0, top, x1, bottom, of_one_line in boxes:
        near = range(bisect_left(baselines, top), bisect_right(baselines, bottom + reach))
        work += len(near)
        if work > _WORK_MAX:
            return []
        inside = [(baselines[index], letters[index]) for index in near
                  if top <= baselines[index] - _MIDDLE * letters[index]["size"] <= bottom
                  and x0 <= (letters[index]["x0"] + letters[index]["x1"]) / 2 <= x1 and id(letters[index]) not in known]
        lines = _lines_with_scripts(inside)
        if of_one_line and (len(lines) != 1 or bottom - top > _LINE_HIGH * max(char["size"] for char in lines[0])):
            continue
        found += lines
        known.update(id(char) for struck in lines for char in struck)
    return [_once(struck) for struck in found if not _is_a_script(struck, baselines, letters)]


def _lines_with_scripts(letters: list[tuple[float, dict]]) -> list[list[dict]]:
    """Letters with their bases, from the top, as lines: those of one base, and with them the smaller ones raised or lowered beside them."""
    lines: list[tuple[float, float, list[dict]]] = []  # the base, the size, the letters
    for base, char in sorted(letters, key=lambda entry: (-entry[1]["size"], entry[0])):
        size = char["size"]
        own = next((line for line in lines if abs(line[0] - base) <= (_SCRIPT_REACH if size < _SCRIPT * line[1] else _SAME_BASE) * line[1]), None)
        if own is None:
            lines.append((base, size, own_letters := []))
            own_letters.append(char)
        else:
            own[2].append(char)
    return [line for _, _, line in sorted(lines, key=lambda line: line[0])]


def _is_a_script(struck: list[dict], baselines: list[float], letters: list[dict]) -> bool:
    """Whether the struck letters are all raised or lowered at a larger one right before or after them."""
    size, first, last = max(char["size"] for char in struck), struck[0], struck[-1]
    x0, x1 = min(char["x0"] for char in struck), max(char["x1"] for char in struck)
    base = first["bottom"] - (first["matrix"][5] - first["y0"])
    reach = _SCRIPT_REACH * size / 0.5
    for index in range(bisect_left(baselines, base - reach), bisect_right(baselines, base + reach)):
        char = letters[index]
        if (size < _SCRIPT * char["size"] and 0.1 * char["size"] < abs(baselines[index] - base) <= _SCRIPT_REACH * char["size"]
                and char is not last and min(abs(x0 - char["x1"]), abs(char["x0"] - x1)) < 0.3 * char["size"]):
            return True
    return False


class _Rows:
    """The letters of a page by their baseline, asked for those beside a struck text."""

    def __init__(self, page: object, baselines: list[float], letters: list[dict]) -> None:
        self._page = page
        self._baselines, self._letters = baselines, letters
        self._place = {id(char): index for index, char in enumerate(letters)}

    def _between(self, struck: list[dict], reach: float) -> list[dict]:
        base = self._baselines[self._place[id(struck[0])]]
        return self._letters[bisect_left(self._baselines, base - reach):bisect_right(self._baselines, base + reach)]

    def with_scripts(self, struck: list[dict]) -> list[dict]:
        """The struck letters with the smaller raised or lowered ones that stand between them ('m\u00b2' set as 'm' and '2')."""
        size = max(char["size"] for char in struck)
        inside = [char for char in self._between(struck, 0.6 * size)
                  if char["size"] < 0.85 * size and struck[0]["x1"] <= (char["x0"] + char["x1"]) / 2 <= struck[-1]["x0"]]
        known = set(map(id, struck))
        return _once([*struck, *(char for char in inside if id(char) not in known)])

    def spans_beside(self, struck: list[dict]) -> tuple[tuple[float, float], ...]:
        """Where the letters of the line of a struck text start and end."""
        size = max(char["size"] for char in struck)
        row = [char for char in self._between(struck, 0.6 * size)
               if abs(self._baselines[self._place[id(char)]] - self._baselines[self._place[id(struck[0])]]) <= max(0.5, _SAME_BASE * size)
               or char["size"] < 0.85 * size]
        return tuple((char["x0"], char["x1"]) for char in _as_written(self._page, _once(row))
                     for _ in (_NOT_DRAWN.sub("", char["text"]) if _is_a_formula(char["text"]) else char["text"].strip()))


def _cells_of(struck: list[dict]) -> list[list[dict]]:
    """The struck letters cut where a gap as wide as between two cells of a row stands."""
    cells = [[struck[0]]]
    for last, char in pairwise(struck):
        if char["x0"] - last["x1"] > _CELL_GAP * max(last["size"], char["size"]):
            cells.append([])
        cells[-1].append(char)
    return cells


def _entry_of(chars: list[dict], kind: str) -> tuple[str, str, float, float, float, float]:
    return (_text_from_chars(chars).strip(), kind, min(char["x0"] for char in chars), max(char["x1"] for char in chars),
            min(char["top"] for char in chars), max(char["bottom"] for char in chars))


def _same_text_elsewhere(page: object, texts: set[str], baselines: list[float], letters: list[dict],
                         struck: set[tuple[int, int]]) -> list[_Entry]:
    """Where else on the page the struck `texts` stand, not struck or as part of a longer struck text."""
    rows: list[list[dict]] = []
    last = None
    for baseline, char in zip(baselines, letters, strict=True):
        if last is None or baseline - last > 0.5:
            rows.append([])
        rows[-1].append(char)
        last = baseline
    found = []
    work = 0
    for row in rows:
        row.sort(key=lambda char: char["x0"])
        row = [char for char in _as_written(page, row) if char["text"].strip()]
        spelled = [(letter, place) for place, char in enumerate(row)
                   for letter in ("".join(char["text"].split()) if _is_a_formula(char["text"]) else char["text"][:1])]
        written = "".join(letter for letter, _ in spelled)
        work += len(written) * len(texts)
        if work > _WORK_MAX:
            break
        for text in texts:
            for match in re.finditer(re.escape("".join(text.split())), written):
                start, end = spelled[match.start()][1], spelled[match.end() - 1][1] + 1
                own = row[start:end]
                whole = (match.start() == 0 or spelled[match.start() - 1][1] < start) and (
                    match.end() == len(spelled) or spelled[match.end()][1] >= end)  # no part of a formula
                if whole and (id(own[0]), id(own[-1])) not in struck and _stands_alone(row, start, end):
                    found.append((*_entry_of(own, ""), ()))
    return found


def _stands_alone(row: list[dict], start: int, end: int) -> bool:
    """Whether the letters `start` to `end` of a row are no part of a longer word."""
    def touch(left: dict, right: dict) -> bool:
        return (right["x0"] - left["x1"] < 0.1 * left["size"]
                and bool(re.fullmatch(r"\w\w", left["text"][-1:] + right["text"][:1])))
    return not (start and touch(row[start - 1], row[start])) and not (end < len(row) and touch(row[end - 1], row[end]))


def restrike_lines(lines: list[_Line], entries: list[_Entry]) -> None:
    """Give the lines without strikes those of the page that lie on them (`_attach_strikes`): a line made later from the
    lines the page was read in was made without them, as with links (`_pdf_links.relink_lines`)."""
    entries = sorted((entry for entry in entries if entry[1]), key=lambda entry: (entry[4] + entry[5]) / 2)
    if not entries:
        return
    middles = [(entry[4] + entry[5]) / 2 for entry in entries]
    for line in lines:
        if line.strikes or not line.text:
            continue
        found = []
        for text, kind, x0, x1, _, _, beside in entries[bisect_left(middles, line.top - 1):bisect_right(middles, line.bottom + 1)]:
            if line.x0 - 1 <= x0 and x1 <= line.x1 + 1:
                start, written = _place_by_count(line, text, x0, x1, beside)
                if start >= 0:
                    found.append((written, kind, start))
        if found:
            line.strikes = tuple((text, start) for text, _, start in _without_overlaps(found))


# What stands in the text of a line and not on the page: spaces, and the marks of scripts (`_inline.format_script`)
_NOT_DRAWN = re.compile(r"[\s^_{}]")


def _place_by_count(line: _Line, text: str, x0: float, x1: float, beside: tuple[tuple[float, float], ...]) -> tuple[int, str]:
    """Where the struck `text` stands in the text of the line, and as what: at the place that has as many letters before it as
    the page shows before the stroke (after it, in a line read from the right). By its share of the width of the line
    (`_pdf_links._place_in`) '1,500' was marked for the '500' before it, the new price for the old one. -1 when no place, or
    more than one, is within `_COUNT_OFF` letters of the count."""
    places = [place for place, letter in enumerate(line.text) if not _NOT_DRAWN.match(letter)]
    squeezed = "".join(line.text[place] for place in places)
    own = _NOT_DRAWN.sub("", text)
    if not own:
        return -1, text
    if _RIGHT_TO_LEFT.search(line.text):
        before = sum(1 for start, end in beside if start >= x1 - 0.1 and end <= line.x1 + 1)
    else:
        before = sum(1 for start, end in beside if end <= x0 + 0.1 and start >= line.x0 - 1)
    found = sorted((abs(match.start() - before), match.start()) for match in re.finditer(f"(?={re.escape(own)})", squeezed))
    if not found or found[0][0] > _COUNT_OFF or len(found) > 1 and found[1][0] == found[0][0]:
        return -1, text
    at = found[0][1]
    start, end = places[at], places[at + len(own) - 1] + 1
    return start, line.text[start:end]


# What the paragraph written from the lines may hold where they do not: spaces, and the marks of links with their address
# (`_inline.link_close`)
_LEFT_OUT = re.compile("\x13[^\x14]*\x14|[\\s\x0e-\x14]")


def strike_text(text: str, lines: list[_Line]) -> str:
    """`text` (a paragraph written from `lines`) with their struck text written `~~text~~`. Each line is looked for after the
    one before it, spaces and the marks of links left out of both; a line that is not found keeps its text unmarked."""
    if not any(line.strikes for line in lines):
        return text
    left_out = {place for match in _LEFT_OUT.finditer(text) for place in range(*match.span())}
    places = [place for place in range(len(text)) if place not in left_out]
    squeezed = "".join(text[place] for place in places)
    spans = []
    position = 0
    for line in lines:
        own = _LEFT_OUT.sub("", line.text)
        at = squeezed.find(own, position)
        if at < 0 and own[-1:] in ("-", "\u2010"):  # the hyphen went with the line break
            own = own[:-1]
            at = squeezed.find(own, position)
        if at < 0:
            continue
        position = at + len(own)
        for struck, start in line.strikes:
            first = at + len(_LEFT_OUT.sub("", line.text[:start]))
            last = min(first + len(_LEFT_OUT.sub("", struck)), position)
            if first < last:
                spans.append((places[first], places[last - 1] + 1))
    return _with_strikes(text, spans)


# The marks of a link in a paragraph (`_inline.LINK_OPEN`, `link_close`): a strike is closed before one and opened again after it
_LINK_EDGE = re.compile("(\x12|\x13[^\x14]*\x14)")


def _with_strikes(text: str, spans: list[tuple[int, int]]) -> str:
    pieces, position = [], 0
    for start, end in sorted(spans):
        if start >= position:
            pieces.append(text[position:start])
            pieces += [part if index % 2 else mark_strike(part)
                       for index, part in enumerate(_LINK_EDGE.split(text[start:end])) if part]
            position = end
    return resolve_strikes("".join([*pieces, text[position:]])) if pieces else text


def strike_table_text(text: str, box: tuple[float, float, float, float], entries: list[_Entry], *,
                      from_the_right: bool = False, cells: tuple[tuple[int, float, float, float, float], ...] = ()) -> str:
    """The written text of a table with its struck text written `~~text~~`, placed as the links of a table are
    (`_pdf_links._places_in_table`): only when the table holds the text as often as the page shows it in the table, struck
    or not, and in a certain order. Which of two equal values is the struck one is never guessed."""
    return _with_strikes(text, [(start, start + len(struck)) for start, struck, kind in
                                _places_in_table(text, box, [entry[:6] for entry in entries], from_the_right, cells, inside_marks=True) if kind])
