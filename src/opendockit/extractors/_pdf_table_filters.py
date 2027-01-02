"""Characters and shapes that would be taken for the rules or the text of a table: glyph outlines, spaces that do not
advance, highlights drawn behind text, and rows of cells that are a tiled background.
"""

from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable
from itertools import accumulate, islice, pairwise
import math

from opendockit._compat import sum


# Highlighter rectangle (`_without_highlights`): its height is at most this multiple of the size of the covered characters, its
# left edge is within this distance of the first covered character (ratio of the character size, capped in pt), and its right edge
# reaches at most `_HIGHLIGHT_TAIL_RATIO` × the character size past the last character (the width of a painted trailing space).
# Cell shading is wider than the text by the cell's left padding (LibreOffice 2.8pt, Word 5.4pt), so it is not caught
_HIGHLIGHT_MAX_HEIGHT = 2.0
_HIGHLIGHT_EDGE_RATIO, _HIGHLIGHT_EDGE_MAX = 0.15, 1.5
_HIGHLIGHT_TAIL_RATIO = 0.4
# Filled table row (`_without_cell_rows`): it is a cell if it lines up, within this distance (pt), with a column of words within
# this many lines (multiple of the character size) above or below
_CELL_ROW_REACH, _CELL_ALIGN = 6.0, 1.0
# Filled rectangle inside a filled rectangle of the same colour (`_without_nested_fills`): how far (pt) it may reach past the
# outer one's edges
_NESTED_FILL_SLACK = 0.5
# ... and how many rectangles one page may look at for it (besides four per rectangle): about a second
_NESTED_FILL_WORK = 2_000_000
# ... and how far (rectangles) it first walks the drawing order from each rectangle before it looks at those overlapping it
_NESTED_FILL_WALK = 8
# Bars of a bar chart (`_without_chart_bars`): at least this many, and how far (pt) their widths and stacked edges may differ
_CHART_BARS_MIN, _BAR_SLACK = 3, 0.5
# ... and how much wider the widest bar of a group may be than the narrowest (two series drawn 2.3pt and 3.1pt wide)
_BAR_WIDTH_RATIO = 1.5
# ... and how thick (pt) a bar is at least: Word draws the rules of a table as filled rectangles 0.5–1pt thick, in pieces per row
_BAR_MIN_THICKNESS = 2.0
# ... and how far apart (in character heights) two characters of the value a bar holds stand at most: further is another cell
_BAR_VALUE_GAP = 1.5
# ... and by how many character heights one of them at least is longer than the value it holds: a fill cut to its number is no bar
_BAR_ROOM = 2
# ... and how far the length of one may lie off the line through their values and lengths, as a share of the range of the lengths
_BAR_OFF_SCALE = 0.1


# Glyph outline curve (_without_glyph_outlines): a curve smaller than this size (pt) both horizontally and vertically, and thicker
# than this on both sides (not a straight line)
_GLYPH_OUTLINE_MAX, _STRAIGHT_MAX = 20.0, 0.1


def _without_unbounded_shapes(page: object) -> object:
    """Page without the lines, rectangles and curves that have a coordinate that is not a finite number (for finding tables).
    `page` itself when there are none.

    A rule drawn to `1e400` (an infinite end) reached the table finders, which round and compare rule ends: `round(inf)` raised
    an OverflowError and the whole PDF was rejected (Pinned by:
    test_pdf_resource_limits.py::TestShapesWithoutAFinitePosition). Such a shape has no place on the page and is no rule of a
    table. Dropping it here, where the shapes enter table finding, keeps every finder below from seeing it.
    """
    def unbounded(shape: dict) -> bool:
        return not (all(math.isfinite(shape[side]) for side in ("x0", "x1", "top", "bottom"))
                    and all(math.isfinite(value) for point in shape.get("pts") or () for value in point))

    dropped = {id(shape) for shapes in (page.lines, page.rects, page.curves) for shape in shapes if unbounded(shape)}
    if not dropped:
        return page
    return page.filter(lambda obj: id(obj) not in dropped)


# A line that runs off level or upright by more than this (pt) and by more than this share of its length is no rule of a table. A page
# scanned askew by a degree is under it
_SLANT, _SLANT_SHARE = 3.0, 0.02


def _without_slanted_lines(page: object) -> object:
    """Page without the lines that run neither level nor upright (for finding tables). `page` itself when there are none.

    pdfplumber takes every line that is not level for an upright rule at its left end, as tall as the line: two creases of a folded sheet
    drawn from the top of an audit paper to its foot joined the tables of its two columns into one, with the prose between them
    (Pinned by: test_pdf_slanted_lines.py). One that ends where an upright rule or a rectangle does is drawn on the table: between column
    heads written at an angle, or through an empty corner."""
    def is_slanted(line: dict) -> bool:
        short, long = sorted((line["x1"] - line["x0"], line["bottom"] - line["top"]))
        return short > _SLANT and short > _SLANT_SHARE * long

    askew = [line for line in page.lines if is_slanted(line)]
    if not askew:
        return page
    corners = {(round(shape[side]), round(shape[end])) for shape in (*page.rects, *page.lines) if not is_slanted(shape)
               and shape["bottom"] - shape["top"] > _SLANT for side in ("x0", "x1") for end in ("top", "bottom")}

    def meets_a_rule(line: dict) -> bool:
        return any((round(x) + right, round(y) + down) in corners for x, y in line.get("pts") or () for right in (-1, 0, 1) for down in (-1, 0, 1))

    slanted = {id(line) for line in askew if not meets_a_rule(line)}
    if not slanted:
        return page
    return page.filter(lambda obj: id(obj) not in slanted)


# A heading on a ground of its own between two tables (`_without_standing_bands`): how high (pt) the ground is, how wide at least, how far
# the rules over and under it stay away (nearer is the ground of a row; further, the finder does not join them), and the share of its
# width a rule covers
_BAND_HEIGHT, _BAND_MIN_WIDTH = (8.0, 32.0), 100.0
_BAND_CLEAR = (0.9, 3.3)
_BAND_RULED = 0.8
_BAND_RULE_THICKNESS = 1.6
# ... and how far apart, in sizes, two characters of the title on it stand at most: further apart are the cells of a striped row
_BAND_TITLE_GAP = 2.0
_BAND_MAX_SHAPES, _BANDS_MAX = 20_000, 60
# ... and how many rules one page may look at for it
_BAND_WORK = 300_000
# ... and how far (pt) over it the table before ends at most, and how far the same column of two tables may lie apart
_BAND_AFTER_A_TABLE, _BAND_SAME_COLUMN = 6.0, 1.5


def _without_standing_bands(page: object) -> object:
    """Page without the grounds of headings that stand clear of the table under them (for finding tables). `page` itself when there are none.

    The ground of a heading row of a table ends at the rules of the table. A ground that leaves 2pt free to the next rule is that of a
    title over the table, but the finder takes edges 3pt apart for one: an accident report with six tables, each under its title on a
    ground, came out as one table of ten columns (Pinned by: test_pdf_standing_bands.py). It parts two tables only when their columns are
    unlike: a group row on a ground, or the names of the columns on one, belong to the table. The other grounds of its look go with it."""
    fills = [rect for rect in page.rects
             if rect.get("fill") and not rect.get("stroke") and rect["x1"] - rect["x0"] >= _BAND_MIN_WIDTH
             and _BAND_HEIGHT[0] <= rect["bottom"] - rect["top"] <= _BAND_HEIGHT[1]]
    if not fills or len(page.rects) + len(page.lines) > _BAND_MAX_SHAPES:
        return page
    rules: list[tuple[float, float, float]] = []  # (height, left, right) of each level rule, a thin fill by both its edges
    for shape in (*page.rects, *page.lines):
        if shape["x1"] - shape["x0"] > 1 and (shape.get("stroke") or shape["bottom"] - shape["top"] <= _BAND_RULE_THICKNESS):
            rules += [(height, shape["x0"], shape["x1"]) for height in {shape["top"], shape["bottom"]}]
    rules.sort()
    heights = [rule[0] for rule in rules]

    looked_at = 0

    def ruled(band: dict, low: float, high: float) -> bool:
        """Whether rules between the two heights cover the width of the band."""
        nonlocal looked_at
        covered, reached = 0.0, band["x0"]
        first, last = bisect_left(heights, low), bisect_right(heights, high)
        looked_at += last - first
        if looked_at > _BAND_WORK:
            return False
        for left, right in sorted(rule[1:] for rule in rules[first:last]):
            covered += max(0.0, min(right, band["x1"]) - max(left, reached))
            reached = max(reached, right)
        return covered >= _BAND_RULED * (band["x1"] - band["x0"])

    near, far = _BAND_CLEAR
    # Grounds side by side are the cells of a row
    ends = Counter((round(rect["top"]), round(rect[side]), side) for rect in page.rects
                   if rect.get("fill") and rect["bottom"] - rect["top"] >= _BAND_HEIGHT[0] for side in ("x0", "x1"))
    standing = {id(band) for band in fills
                if ruled(band, band["bottom"] + near, band["bottom"] + far)
                and not ruled(band, band["bottom"] - near, band["bottom"] + near) and not ruled(band, band["top"] - near, band["top"] + near)}
    if not 0 < len(standing) <= _BANDS_MAX or looked_at > _BAND_WORK:
        return page
    written = sorted((char for char in page.chars if char["text"].strip()), key=lambda char: char["top"])
    tops = [char["top"] for char in written]

    def has_a_neighbour(band: dict) -> bool:
        return any(ends[round(band["top"]), round(band[side]) + off, other] for side, other in (("x0", "x1"), ("x1", "x0")) for off in (-1, 0, 1))

    def holds_a_title(band: dict) -> bool:
        """Whether what is written on the band is one piece of text."""
        on_it = written[bisect_left(tops, band["top"] - 2):bisect_right(tops, band["bottom"])]
        title = sorted((char for char in on_it if char["bottom"] <= band["bottom"] + 2 and band["x0"] <= char["x0"] <= band["x1"]),
                       key=lambda char: char["x0"])
        return bool(title) and all(right["x0"] - left["x1"] <= _BAND_TITLE_GAP * right["size"] for left, right in pairwise(title))

    uprights = [(shape["top"], shape["bottom"], side) for shape in (*page.rects, *page.lines)
                if shape["bottom"] - shape["top"] > _BAND_RULE_THICKNESS
                and (shape.get("stroke") or shape["x1"] - shape["x0"] <= _BAND_RULE_THICKNESS)
                for side in {shape["x0"], shape["x1"]}]

    def parts_unlike_columns(band: dict) -> bool:
        """Whether a table ends right over the band and one begins right under it, each with a column edge the other has not."""
        over, under = ([side for top, bottom, side in uprights if band["x0"] + 3 < side < band["x1"] - 3 and top < high and bottom > low]
                       for low, high in ((band["top"] - _BAND_AFTER_A_TABLE, band["top"]), (band["bottom"], band["bottom"] + far + 2)))
        return all(any(all(abs(side - other) > _BAND_SAME_COLUMN for other in others) for side in sides) for sides, others in (
            (over, under), (under, over)))

    def look(band: dict) -> tuple:
        return round(band["x0"]), round(band["x1"]), round(band["bottom"] - band["top"]), str(band.get("non_stroking_color"))

    bands = [band for band in fills if id(band) in standing and not has_a_neighbour(band) and holds_a_title(band)]
    parting = {look(band) for band in bands if parts_unlike_columns(band)}
    bands = [band for band in bands if look(band) in parting]
    if not bands:
        return page
    standing = {id(band) for band in bands}
    # what is drawn on the band goes with it: the bar at its left end
    return page.filter(lambda obj: id(obj) not in standing and not (obj.get("object_type") == "rect" and any(
        band["top"] - 0.1 <= obj["top"] and obj["bottom"] <= band["bottom"] + 0.1 and band["x0"] - 0.1 <= obj["x0"] and obj["x1"] <= band["x1"] + 0.1
        for band in bands)))


def _without_glyph_outlines(page: object) -> object:
    """Page without the small curves that draw characters as outlines (for finding ruled tables). `page` itself when there are none.

    A document made with a design tool draws the same text once more as filled
    polygons over the text layer. The vertical edges of the strokes line up across the whole table width a little over 1pt apart, so
    when pdfplumber chains nearby vertical lines and snaps them to one position, all cell borders were pulled to one place in the
    middle of the page and the table became a single cell ('표1. 기준점(Baseline) 유형' scattered over every row, Pinned by:
    test_pdf.py::TestRuledTables::test_ruled_table_overdrawn_with_glyph_outlines_keeps_its_columns). Only curves that are below
    `_GLYPH_OUTLINE_MAX` in both width and height and are not straight lines (both sides thicker than `_STRAIGHT_MAX`) are removed —
    cell borders drawn as curves broken per row (width 0, height 9pt) are straight lines and remain. Checkbox detection still looks
    at the curves of the original page.
    """
    outlines = {id(curve) for curve in page.curves
                if max(curve["width"], curve["height"]) < _GLYPH_OUTLINE_MAX
                and min(curve["width"], curve["height"]) > _STRAIGHT_MAX}
    if not outlines:
        return page
    return page.filter(lambda obj: id(obj) not in outlines)


# How far (pt) the two ends of a rule may lie apart across its direction and the rule still be straight: far under what
# any viewer draws apart (a device pixel at 1,400 dpi), far over the rounding of a transformed coordinate (0.0001)
_RULE_OFF_AXIS = 0.05
# A rule is at least this many times longer than it is off its axis: a slope of a thousandth, ten times the error seen on a
# rule of a point. A short stroke of a curve drawn in pieces rises by more
_RULE_LENGTH_FOR_OFF_AXIS = 1000
# How far a character may be turned and still be upright, as the share of its size its baseline rises over its width: a
# thousand times the error seen (0.0000001), and a hundredth of a degree
_CHAR_OFF_AXIS = 0.0001
# How many lines of one direction and one length are off their axis where one is set straight: the rules of a table are
# drawn by one matrix and are off together (3 to 14 of one length on the slides seen); a single one is a line of a drawing
_RULES_OFF_AXIS_MIN = 2


def _straighten_rules(page: object) -> None:
    """Sets the two ends of a line that is horizontal or vertical but for a rounding error on one axis, in place.

    A slide program writes its coordinates in units of its own and a matrix that scales them to points; a horizontal rule
    then ends 0.00008pt higher than it starts. pdfplumber calls a line horizontal only when its two ends are at exactly
    the same height and vertical otherwise, so every horizontal rule of such a page was a vertical one at the place of
    its left end: no table was found from its rules, and a table of three ruled rows came out as three tables of its
    aligned lines with the first column and the wrapped lines between them
    (Pinned by: test_pdf_rules_off_axis.py::TestRulesOffTheirAxisByARoundingError). A line off its axis by more than
    `_RULE_OFF_AXIS`, or not `_RULE_LENGTH_FOR_OFF_AXIS` times as long, is left as it is, and so is one with no other
    of its direction and length off its axis on the page (`_RULES_OFF_AXIS_MIN`): the one dashed line across a chart of
    falling and rising bars was off by 0.0001pt, and set straight it closed the bars and their labels into a table of
    one cell written three times (Pinned by: ::test_a_single_line_off_its_axis_is_left).

    The characters of such a page are turned by the same error (a matrix of `1.3256 -0.00000012 -0.00000004 1.3257`).
    pdfminer calls a character upright when the product of those two middle numbers is not above 0, which holds for a
    true turn and for none, and fails for two errors of one sign: the text of a cell was then laid out as text set down
    the page, a space after every letter (`R e d w i n e`, `8 8 %`). A character that is not upright for that reason
    alone, the two numbers under `_CHAR_OFF_AXIS` of its size, is upright
    (Pinned by: ::test_the_text_of_a_cell_is_not_spelled_out). Nothing else is touched: text mirrored or scaled by a
    negative number stays as pdfminer has it.

    The lines are set before anything asks for the page's edges, which pdfplumber makes from them once and keeps; the
    kept ones are dropped all the same, for a caller that asked first."""
    for char in page.objects.get("char", ()):
        if not char.get("upright"):
            matrix = char.get("matrix") or ()
            if (len(matrix) >= 4 and matrix[0] > 0 and matrix[3] > 0 and matrix[1] * matrix[2] > 0
                    and abs(matrix[1]) <= matrix[0] * _CHAR_OFF_AXIS and abs(matrix[2]) <= matrix[3] * _CHAR_OFF_AXIS):
                char["upright"] = True
    page.__dict__.pop("_edges", None)
    # The lines off their axis by their direction and the two ends of their length, rounded to the point: a rule of a table
    # has another of its length beside it
    off_axis: list[tuple[dict, tuple[str, int, int]]] = []
    for line in page.objects.get("line", ()):
        # (a line that runs to infinity under a huge matrix has no place to round: it failed the whole document; Pinned
        # by: ::test_a_line_that_runs_to_infinity_is_left)
        if not all(math.isfinite(line[side]) for side in ("x0", "x1", "top", "bottom")):
            continue
        width, height = line["x1"] - line["x0"], line["bottom"] - line["top"]
        if 0 < height <= _RULE_OFF_AXIS and width >= height * _RULE_LENGTH_FOR_OFF_AXIS:
            off_axis.append((line, ("x0", round(line["x0"]), round(line["x1"]))))
        elif 0 < width <= _RULE_OFF_AXIS and height >= width * _RULE_LENGTH_FOR_OFF_AXIS:
            off_axis.append((line, ("top", round(line["top"]), round(line["bottom"]))))
    spans = Counter(span for _, span in off_axis)
    for line, (start, first, second) in off_axis:
        if sum(spans[start, first + a, second + b] for a in (-1, 0, 1) for b in (-1, 0, 1)) < _RULES_OFF_AXIS_MIN:
            continue
        if start == "x0":
            line["bottom"] = line["top"]
            line["y0"] = line["y1"]
            line["height"] = 0
        else:
            line["x1"] = line["x0"]
            line["width"] = 0




# How far (pt) from the start of a letter a space starts that was drawn at the place of that letter
_SPACE_AT_A_LETTER = 0.05
# ... and how many letters that start between the last space and this one a space looks at: a letter or two do
_SPACE_LETTERS_SEEN = 32


def _without_unadvanced_spaces(page: object) -> object:
    """Page without the space characters lying under the next character (for ruled-table cell text). `page` itself when there are
    none.

    A document with tightened character spacing draws a space character and then draws the next character before the space's start
    point — the space does not advance, so there is no visible gap. pdfplumber lays out cell characters in x order, so that space
    ended up after the first character of the next word, giving '•새 로운' and '측 정원리' (25 places in the tables of one
    manual, Pinned by: test_quality.py::
    test_pdf_table_cell_space_drawn_under_the_next_letter_does_not_split_the_word). It is removed only when the very next character
    in drawing order (character list order) starts on the same line before the space's start point and covers that start point.
    Measuring by overlapping width removed the normal spaces of a Latin font whose character boxes are wider than the advance (every
    character overlapping by 6pt), turning 'CI / CD' into 'CI /CD', and in right-to-left text, where the next character sits
    separately to the left of the space, the start point is not covered and the space remains. The spacing at a removed position is
    decided again by the cell character gaps (`_CELL_TEXT`).

    A space that starts where a letter of its line starts, whichever was drawn first, lies under that letter all the same: a slide
    program draws the number of a cell and then the spaces that pad it, the last one at the place of the first digit, and
    `13.123` read `1 3.123` (Pinned by: test_quality.py::test_pdf_table_cell_space_drawn_at_the_place_of_a_letter_makes_no_gap).
    A space before a word starts a space before it, and one after a letter at the end of that letter's advance: neither starts
    within `_SPACE_AT_A_LETTER` of the start of a letter. Where the pad is not a whole number of spaces the last one starts inside
    the digit (`470.00` read `4 70.00` in every cell of a table of rates): the space that follows, in the characters of its
    line, a space ending where it starts, and starts inside a letter that starts right of that space, is under it too
    (Pinned by: ::test_pdf_table_cell_run_of_spaces_that_runs_into_a_number_makes_no_gap). A single space inside the box of a
    letter is left, as above, and so is any space the next letter of the line stands right after: it is at work between two
    words, also where a mark without an advance was set at its place (`word` with a raised `1`, then ` next`). The order of
    `page.chars` is that of the layout's lines, each line in the order it was drawn.

    Body lines are read in drawing order and do not have this problem, so
    this is used only for finding tables.
    """
    chars = page.chars
    # (the spaces are found in one pass and each looked at once: a second pass over every character of a page of 540,000
    # took as long again as the first)
    spaces = [place for place, char in enumerate(chars) if char["text"].isspace()]
    hidden: set[int] = set()
    # The letters of each line (by its top, to the point) sorted by their start, made when the first space is looked up
    lines: dict[int, list[tuple[float, float, float]]] = {}

    def letter_at(space: dict, after: float) -> bool:
        """Whether a letter of the space's line covers its start and starts after `after`."""
        if not lines:
            for other in chars:
                if other["text"].strip() and math.isfinite(other["x0"]) and math.isfinite(other["top"]):
                    lines.setdefault(math.floor(other["top"]), []).append((other["x0"], other["x1"], other["top"]))
            for letters in lines.values():
                letters.sort()
        start, top = space["x0"], space["top"]
        for near in (math.floor(top) - 1, math.floor(top), math.floor(top) + 1):
            letters = lines.get(near, ())
            first = bisect_right(letters, (after, math.inf))
            # (a space looks at `_SPACE_LETTERS_SEEN` letters at most: thousands of letters set on one spot under a run of
            # thousands of spaces were the square of their number)
            for index in range(first, min(len(letters), first + _SPACE_LETTERS_SEEN)):
                x0, x1, letter_top = letters[index]
                if x0 > start + _SPACE_AT_A_LETTER:
                    break
                if x1 > start + _SPACE_AT_A_LETTER and abs(letter_top - top) <= 1:
                    return True
        return False

    def on_line(other: dict | None, top: float) -> bool:
        return other is not None and abs(other["top"] - top) <= 1

    last = len(chars) - 1
    for place in spaces:
        char = chars[place]
        before, after = chars[place - 1] if place else None, chars[place + 1] if place < last else None
        # The space of running text stands after a letter that starts left of it and is followed by one that starts right
        # of its start, and is passed over here: the letters of a page of 540,000 characters were sorted for nothing
        # (Pinned by: test_pdf_cell_spaces.py::TestSpacesOfRunningText)
        if (before is not None and before["x0"] < char["x0"] - _SPACE_AT_A_LETTER and abs(before["top"] - char["top"]) <= 1
                and before["text"].strip() and (after is None or after["x0"] > char["x0"] + _SPACE_AT_A_LETTER
                                                or abs(after["top"] - char["top"]) > 1 or not after["text"].strip())):
            continue
        if after is not None and after["text"].strip() and abs(after["top"] - char["top"]) <= 1 and after["x0"] < char["x0"] < after["x1"]:
            hidden.add(id(char))  # under the next character
        elif math.isfinite(char["x0"]) and math.isfinite(char["top"]):
            start, top = char["x0"], char["top"]
            # A space the next letter of the line stands right after is a space at work, whatever lies under it: a mark
            # set over the end of a word without an advance, and then the space and the next word
            # (Pinned by: test_pdf_cell_spaces.py::TestSpacesAtWork)
            # (one that has a width: a space without an advance at the start of the next letter separates nothing that
            # can be seen, and Thai text is drawn with one before the vowel of a syllable)
            at_work = (on_line(after, top) and bool(after["text"].strip()) and char["x1"] > start
                       and abs(after["x0"] - char["x1"]) <= _SPACE_AT_A_LETTER)
            # The next of a run of spaces: the one before it in the line's characters is a space that ends within its own
            # width of where this one starts (the last space of a pad was set 0.1 to 0.6pt after the one before it)
            run = (on_line(before, top) and before["text"].isspace()
                   and before["x0"] < start <= before["x1"] + (before["x1"] - before["x0"]))
            if not at_work:
                if letter_at(char, before["x0"] if run else start - _SPACE_AT_A_LETTER):
                    hidden.add(id(char))
                elif not lines:
                    break
    if not hidden:
        return page
    return page.filter(lambda obj: obj.get("object_type") != "char" or id(obj) not in hidden)


def _without_nested_fills(page: object) -> object:
    """Page without the filled rectangles drawn inside a filled rectangle of the same colour (for finding tables). `page` itself
    when there are none.

    Word shades a paragraph inside a shaded table cell once more, one borderless rectangle per line, in the cell's own colour.
    They are invisible — the same colour over the same colour — but pdfplumber took their edges for rules: a header cell of four
    lines split its row into four, every other header cell was repeated four times as a vertical merge, and the inset right edge
    of the line shading made an empty column (Pinned by: test_pdf_highlights.py::TestShadingInsideShadedCells). A rectangle is
    dropped only when it is filled without a border, lies within `_NESTED_FILL_SLACK` of a larger borderless filled rectangle of
    the same fill colour, and no rectangle of another colour drawn between the two overlaps it (that one would make its edges
    show).

    Only the outer rectangle nearest in drawing order on each side can do (one further away has every rectangle between the
    nearer one and this one between them as well), so each rectangle walks the drawing order outwards from itself to the first
    rectangle that decides (an outer one, or one of another colour over it), or looks at the rectangles that overlap it on the
    axis with fewer of them (`_AxisOverlaps`), whichever is shorter. Looking at the fills of its height bands and, for each
    outer one, at every rectangle of those bands took a histogram of 8,000 tall bars 63 seconds and 500 nested rectangles of two
    colours 24 (Pinned by: TestShadingInsideShadedCells::test_crowded_pages_take_linear_time). Past `_NESTED_FILL_WORK` steps
    on one page (rectangles overlapping each other by the thousand) the remaining ones are kept: their edges may cut a table
    into more cells, but no text is lost.
    """
    rects = page.rects
    fills = [order for order, rect in enumerate(rects) if rect.get("fill") and not rect.get("stroke")]
    if len(fills) < 2:
        return page
    boxes = [(rect["x0"], rect["top"], rect["x1"], rect["bottom"]) for rect in rects]
    colours = [_colour(rect) for rect in rects]
    borderless = [False] * len(rects)
    for order in fills:
        borderless[order] = True
    by_x = _AxisOverlaps([box[0] for box in boxes], [box[2] for box in boxes])
    by_y = _AxisOverlaps([box[1] for box in boxes], [box[3] for box in boxes])
    slack = _NESTED_FILL_SLACK
    work = _NESTED_FILL_WORK + len(rects) * 4

    def decides(order: int, other: int, box: tuple[float, float, float, float], area: float) -> int:
        """1: `other` is an outer rectangle of `order`, -1: it shows `order`'s edges, 0: neither."""
        x0, top, x1, bottom = boxes[other]
        if colours[other] != colours[order]:
            return -1 if x0 < box[2] and box[0] < x1 and top < box[3] and box[1] < bottom else 0
        return int(borderless[other] and (x1 - x0) * (bottom - top) > area
                   and x0 - slack <= box[0] and box[2] <= x1 + slack and top - slack <= box[1] and box[3] <= bottom + slack)

    hidden: set[int] = set()
    for order in fills:
        if work <= 0:
            break
        rect, box = rects[order], boxes[order]
        area = rect["width"] * rect["height"]
        # every rectangle that can decide overlaps the box on both axes, or, on an axis where the box is not wider than the
        # slack, the box widened by twice the slack (an outer one may then end beside it)
        widen_x = 0.0 if box[2] - box[0] > slack else 2 * slack
        widen_y = 0.0 if box[3] - box[1] > slack else 2 * slack
        low_x, high_x, low_y, high_y = box[0] - widen_x, box[2] + widen_x, box[1] - widen_y, box[3] + widen_y
        across, along = by_x.count(low_x, high_x), by_y.count(low_y, high_y)
        limit = min(across, along)
        sides = [_walked(order, step, min(limit, _NESTED_FILL_WALK), len(rects), lambda other: decides(order, other, box, area))
                 for step in (-1, 1)]
        work -= sum(steps for _, steps in sides)
        verdicts = {verdict for verdict, _ in sides}
        found = 1 in verdicts
        if not found and None in verdicts:
            # the walk was longer than the overlapping rectangles: the nearest deciding one on each side among those
            index, low, high = (by_x, low_x, high_x) if across <= along else (by_y, low_y, high_y)
            work -= limit
            nearest = {-1: (-1, 0), 1: (len(rects), 0)}
            for other in index.each(low, high):
                if other == order:
                    continue
                verdict = decides(order, other, box, area)
                side = -1 if other < order else 1
                if verdict and (other > nearest[side][0] if side < 0 else other < nearest[side][0]):
                    nearest[side] = (other, verdict)
            found = nearest[-1][1] == 1 or nearest[1][1] == 1
        if found:
            hidden.add(id(rect))
    if not hidden:
        return page
    return page.filter(lambda obj: id(obj) not in hidden)


def _walked(order: int, step: int, limit: int, count: int, decides: Callable[[int], int]) -> tuple[int | None, int]:
    """The verdict of the first rectangle that decides (`decides` not 0) walking the drawing order from `order` by `step`, -1
    when the walk leaves the page's rectangles first, None when none decides within `limit` steps; and the steps taken
    (`_without_nested_fills`)."""
    other = order + step
    for steps in range(limit):
        if not 0 <= other < count:
            return -1, steps
        if verdict := decides(other):
            return verdict, steps + 1
        other += step
    return (-1 if not 0 <= other < count else None), limit


class _AxisOverlaps:
    """The rectangles whose extent on one axis (`starts[k]` to `ends[k]`) overlaps an interval: how many (`count`) and which
    (`each`), without looking at the others. The rectangles are sorted by their start, and a tree over that order keeps the
    greatest end of each run of them, so that runs ending before the interval are skipped whole."""

    def __init__(self, starts: list[float], ends: list[float]) -> None:
        self._order = sorted(range(len(starts)), key=starts.__getitem__)
        self._starts = [starts[k] for k in self._order]
        self._ends = sorted(ends)
        self._size = 1
        while self._size < len(starts):
            self._size *= 2
        tree = [-math.inf] * (2 * self._size)
        for position, k in enumerate(self._order):
            tree[self._size + position] = ends[k]
        for node in range(self._size - 1, 0, -1):
            tree[node] = max(tree[2 * node], tree[2 * node + 1])
        self._tree = tree

    def count(self, low: float, high: float) -> int:
        """How many rectangles start before `high` and end after `low` (those ending at `low` or before start before it)."""
        return max(bisect_left(self._starts, high) - bisect_right(self._ends, low), 0)

    def each(self, low: float, high: float) -> list[int]:
        """The rectangles that start before `high` and end after `low`, by their index."""
        limit, tree, size, found = bisect_left(self._starts, high), self._tree, self._size, []
        stack = [(1, 0, size)]
        while stack:
            node, first, last = stack.pop()
            if first >= limit or tree[node] <= low:
                continue
            if node >= size:
                found.append(self._order[first])
                continue
            middle = (first + last) // 2
            stack.append((2 * node + 1, middle, last))
            stack.append((2 * node, first, middle))
        return found


def _without_chart_bars(page: object) -> object:  # noqa: C901
    """Page without the bars of a bar chart (for finding tables). `page` itself when there are none.

    A bar chart drawn as vector shapes is a row of borderless filled rectangles standing on (or hanging from) one baseline. pdfplumber took the
    bar edges and the axis for rules, and the chart became a table of its value labels ('| 2 | 1 | 4 | 1 |', '| -3.1% |
    -4.4% |'; 11 of 200 pages of a pdf corpus held such a table, Pinned by: test_pdf_highlights.py::TestBarCharts). Bars
    are `_CHART_BARS_MIN` or more rectangles of one fill colour that share one edge (bottom or top; left or right for bars drawn
    sideways), at least `_BAR_MIN_THICKNESS` thick, about as wide (tall) as each other (`_BAR_WIDTH_RATIO`), more than
    `_BAR_SLACK` apart, not all of one length, and holding no words (one may) — the cells of a shaded table row share both
    edges and are all as tall, the cells of a column touch, shaded cells hold their text, and the rules Word draws as thin
    filled rectangles are thinner, so none of them are bars. The
    segments stacked on a bar (same left and right edges, touching or overlapping it; for a bar drawn sideways, the same top
    and bottom) go with it.

    A number in a bar is its value and does not make it a cell: a chart with a value label inside every bar (`61`, `63`,
    `66` in boxes on the bars of a report's remittance chart) was not taken for bars, and read as a table of eight rows
    with each label written on every row its box crossed (Pinned by: TestBarCharts::test_bars_holding_their_values).
    Such bars must each be alone on their band: no other fill of their colour has the same left and right edges (the
    same top and bottom for bars drawn sideways). The shaded cells of every other row of a statement hold numbers too,
    share their left edge, stand apart by the rows between them and differ in width where a cell is drawn in pieces, and
    the first form of this took them for bars lying down: the table of a company's comprehensive loss came out as lines
    (a real filing). The cells of a shaded row lie side by side on one band, the label's beside the numbers'
    (Pinned by: TestBarCharts::test_shaded_number_cells_of_every_other_row_are_no_bars). And the text each holds is one
    piece on one line: the rows of a table of correlations, each shaded as far as its numbers go, share their left edge,
    differ in width and are alone on their bands, and hold a number for every column
    (Pinned by: TestBarCharts::test_shaded_rows_of_a_triangle_of_numbers_are_no_bars). And they are bars by their
    lengths (`uneven`): the white fills behind the numbers of a statement, each cut to its cell or to its number, were
    two lengths by a rounding (Pinned by: TestBarCharts::test_fills_behind_the_numbers_of_a_table_are_no_bars), and
    their lengths follow their values (`as_long_as_its_value`,
    Pinned by: TestBarCharts::test_shaded_heads_of_columns_of_years_are_no_bars).
    Known accepted gap: bars each labelled with a word inside still read as a table of their labels.
    """
    fills = [rect for rect in page.rects if rect.get("fill") and not rect.get("stroke")
             and min(rect["width"], rect["height"]) >= _BAR_MIN_THICKNESS]
    if len(fills) < _CHART_BARS_MIN:
        return page
    # The centres of the page's characters sorted across and down: a bar looks only at those of its own width or of its own
    # height, whichever are fewer. Looking at the characters of the height bands it covers, a tall bar went through all the
    # characters of the page: 4,000 bars over 40,000 characters took 4.7 seconds (Pinned by:
    # test_pdf_highlights.py::TestBarCharts::test_tall_bars_over_many_characters_take_linear_time)
    def holder(letters_only: bool) -> tuple[Callable[[dict], bool], Callable[[dict], list[tuple[float, float, float, str]]]]:
        """Two lookups over the characters of the page (over its letters, with `letters_only`): whether a rectangle holds
        the centre of one, answered once for each rectangle, and the centres it holds as (x, y, height, text). The characters
        are sorted when the first rectangle asks: most pages have no group that asks for the letters."""
        index: list = []
        held: dict[int, bool] = {}

        def within(rect: dict) -> tuple[list, list, float, float, float, float] | None:
            if not index:
                centres = [((char["x0"] + char["x1"]) / 2, (char["top"] + char["bottom"]) / 2, char["bottom"] - char["top"],
                            char["text"]) for char in page.chars
                           if (any(letter.isalpha() for letter in char["text"]) if letters_only else char["text"].strip())]
                # (named apart from the `across` of the loop below: holding the same name, the closure read that loop's
                # 'width' or 'height' instead, and a chart with a label above a bar near the left margin failed the whole
                # PDF; Pinned by: test_pdf_highlights.py::TestBarCharts::test_a_chart_labelled_above_its_bars_at_the_left_margin_is_read)
                by_x = sorted(centre for centre in centres if math.isfinite(centre[0]) and math.isfinite(centre[1]))
                by_y = sorted(by_x, key=lambda centre: centre[1])
                index.extend((by_x, by_y, [centre[0] for centre in by_x], [centre[1] for centre in by_y]))
            by_x, by_y, xs, ys = index
            x0, top, x1, bottom = rect["x0"], rect["top"], rect["x1"], rect["bottom"]
            if not all(math.isfinite(value) for value in (x0, top, x1, bottom)):
                return None
            left, right, low, high = bisect_left(xs, x0), bisect_right(xs, x1), bisect_left(ys, top), bisect_right(ys, bottom)
            return ((by_x[left:right], [], x0, top, x1, bottom) if right - left <= high - low
                    else ([], by_y[low:high], x0, top, x1, bottom))

        def holds(rect: dict) -> bool:
            if id(rect) not in held:
                found = within(rect)
                held[id(rect)] = found is not None and (any(found[3] <= centre[1] <= found[5] for centre in found[0])
                                                        or any(found[2] <= centre[0] <= found[4] for centre in found[1]))
            return held[id(rect)]

        def centres_in(rect: dict) -> list[tuple[float, float, float, str]]:
            found = within(rect)
            if found is None:
                return []
            return ([centre for centre in found[0] if found[3] <= centre[1] <= found[5]]
                    + [centre for centre in found[1] if found[2] <= centre[0] <= found[4]])

        return holds, centres_in

    (holds_text, text_in), (holds_letters, _) = holder(False), holder(True)

    def at_most_one(group: list[dict], holds: Callable[[dict], bool]) -> bool:
        return sum(1 for _ in islice((rect for rect in group if holds(rect)), 2)) <= 1

    # The fills of each colour by the two edges across a bar standing up, and across one lying down: a bar holding its
    # value is alone on its band (`alone`)
    bands: dict[tuple[object, str, int, int], int] = Counter()

    def alone(group: list[dict], start: str, end: str) -> bool:
        if not bands:  # counted when the first group asks: most pages have none that does
            for rect in fills:
                if all(math.isfinite(rect[side]) for side in ("x0", "x1", "top", "bottom")):
                    bands[_colour(rect), "x0", round(rect["x0"]), round(rect["x1"])] += 1
                    bands[_colour(rect), "top", round(rect["top"]), round(rect["bottom"])] += 1
        return all(math.isfinite(rect[start]) and math.isfinite(rect[end])
                   and bands[_colour(rect), start, round(rect[start]), round(rect[end])] == 1 for rect in group)

    def uneven(group: list[dict], across: str) -> bool:
        """Whether the rectangles are bars by their lengths: they differ by more than a character of the text they hold, and
        one of them is longer than its value by `_BAR_ROOM` characters. The fills behind the numbers of a column, each cut
        to the same cell, were 38.40 and 38.52 points long and counted as two lengths, and those behind the totals of a
        row were 9.12 and 9.84 points tall: both are as long as their text asks, and bars are as long as their value says."""
        lengths = [rect["height" if across == "width" else "width"] for rect in group]
        axis = 1 if across == "width" else 0
        size, roomy = 0.0, False
        for rect, length in zip(group, lengths, strict=True):
            centres = text_in(rect)
            if centres:
                height = max(centre[2] for centre in centres)
                along = [centre[axis] for centre in centres]
                size = max(size, height)
                roomy = roomy or length - (max(along) - min(along) + height) > height * _BAR_ROOM
        return roomy and max(lengths) - min(lengths) > size

    def as_long_as_its_value(group: list[dict], across: str) -> bool:
        """Whether the lengths of the rectangles follow the numbers they hold, as the bars of a chart do: on one straight
        line (the scale of the chart, which need not start at 0) within `_BAR_OFF_SCALE` of the range of the lengths.
        The shaded heads of the columns of a table, `2021` to `2024` with two of them two rows tall, differ in length
        too and are no longer for a later year."""
        points = []
        for rect in group:
            number = _number_written("".join(centre[3] for centre in sorted(text_in(rect))))
            if number is not None:
                points.append((number, rect["height" if across == "width" else "width"]))
        if len(points) < _CHART_BARS_MIN:
            return False
        mean_value, mean_length = sum(value for value, _ in points) / len(points), sum(length for _, length in points) / len(points)
        spread = sum((value - mean_value) ** 2 for value, _ in points)
        if not spread:
            return False
        slope = sum((value - mean_value) * (length - mean_length) for value, length in points) / spread
        lengths = [length for _, length in points]
        off_scale = max(_BAR_SLACK * 2, (max(lengths) - min(lengths)) * _BAR_OFF_SCALE)
        return slope > 0 and all(abs(length - mean_length - slope * (value - mean_value)) <= off_scale for value, length in points)

    def one_value_each(group: list[dict]) -> bool:
        """Whether the text each rectangle holds is one piece on one line: the value of a bar, not the cells of a row."""
        for rect in group:
            centres = sorted(text_in(rect))
            if any(after[0] - before[0] > before[2] * _BAR_VALUE_GAP or abs(after[1] - before[1]) > before[2] / 2
                   for before, after in pairwise(centres)):
                return False
        return True

    bars: set[int] = set()
    for along, across, start, end in (("bottom", "width", "x0", "x1"), ("top", "width", "x0", "x1"),
                                      ("x0", "height", "top", "bottom"), ("x1", "height", "top", "bottom")):
        groups: dict[tuple[object, float], list[dict]] = {}
        for rect in fills:
            groups.setdefault((_colour(rect), round(rect[along])), []).append(rect)
        for group in groups.values():
            if len(group) < _CHART_BARS_MIN:
                continue
            thickness = sorted(rect[across] for rect in group)
            lengths = {round(rect["height" if across == "width" else "width"]) for rect in group}
            ordered = sorted(group, key=lambda rect: rect[start])
            apart = all(after[start] > before[end] + _BAR_SLACK for before, after in pairwise(ordered))
            if (thickness[-1] <= max(thickness[0] * _BAR_WIDTH_RATIO, thickness[0] + _BAR_SLACK) and len(lengths) > 1 and apart
                    and (at_most_one(group, holds_text)
                         or at_most_one(group, holds_letters) and alone(group, start, end) and uneven(group, across)
                         and one_value_each(group) and as_long_as_its_value(group, across))):
                bars.update(id(rect) for rect in group)
    if not bars:
        return page
    # The bars by their left and right edges (by their top and bottom edges for sideways ones), rounded to the point: a
    # segment stacked on a bar is looked up among the bars of its own edges, not compared with every bar of the page
    upright: dict[tuple[int, int], list[dict]] = {}
    sideways: dict[tuple[int, int], list[dict]] = {}
    for rect in fills:
        if id(rect) in bars:
            upright.setdefault((round(rect["x0"]), round(rect["x1"])), []).append(rect)
            if rect["width"] > rect["height"]:
                sideways.setdefault((round(rect["top"]), round(rect["bottom"])), []).append(rect)

    def near(index: dict[tuple[int, int], list[dict]], first: float, second: float) -> list[dict]:
        return [bar for a in (-1, 0, 1) for b in (-1, 0, 1) for bar in index.get((round(first) + a, round(second) + b), ())]

    stacked = {id(rect) for rect in fills if id(rect) not in bars and (any(
        abs(rect["x0"] - bar["x0"]) <= _BAR_SLACK and abs(rect["x1"] - bar["x1"]) <= _BAR_SLACK
        and rect["top"] <= bar["bottom"] + _BAR_SLACK and bar["top"] <= rect["bottom"] + _BAR_SLACK
        for bar in near(upright, rect["x0"], rect["x1"])) or any(
        abs(rect["top"] - bar["top"]) <= _BAR_SLACK and abs(rect["bottom"] - bar["bottom"]) <= _BAR_SLACK
        and rect["x0"] <= bar["x1"] + _BAR_SLACK and bar["x0"] <= rect["x1"] + _BAR_SLACK
        for bar in near(sideways, rect["top"], rect["bottom"])))}
    dropped = bars | stacked
    return page.filter(lambda obj: id(obj) not in dropped)


def _number_written(text: str) -> float | None:
    """The size of the number a text writes (`61`, `-87%`, `1,714`, `3,8 %`, `(11.551)`), without its sign; None when it
    writes none. A mark with three digits after it and digits before it groups thousands; any other last mark is the
    decimal one."""
    digits = "".join(letter for letter in text if letter.isdigit() or letter in ".,")
    if not any(letter.isdigit() for letter in digits):
        return None
    place = max(digits.rfind("."), digits.rfind(","))
    whole, rest = (digits[:place], digits[place + 1:]) if place >= 0 else (digits, "")
    whole = whole.replace(".", "").replace(",", "")
    try:
        return float(whole + rest) if len(rest) == 3 and whole else float((whole or "0") + "." + (rest or "0"))
    except ValueError:
        return None


def _colour(rect: dict) -> object:
    """The fill of a rectangle as a key: its colour components with its colour space and pattern. A fill whose colour is not
    known is a key of its own, equal to no other (two unknown colours may differ)."""
    colour = rect.get("non_stroking_color")
    if colour is None:
        return object()
    components = tuple(round(value, 3) if isinstance(value, int | float) else value for value in colour) \
        if isinstance(colour, list | tuple) else colour
    return (components, rect.get("ncs"), rect.get("non_stroking_pattern"))


def _without_highlights(page: object) -> object:
    """Page without highlight rectangles (for finding tables). `page` itself when there are none.

    LibreOffice draws a highlight as borderless filled rectangles per run / font span, and Hangul spans and digit/Latin spans differ
    in height. pdfplumber used their edges as rules and a highlighted paragraph became a table split into a cell per word, like
    '| 재생용기는 일반 | HDPE 80% + | … | 1 | k | g | 당 |' (Pinned by: test_pdf_highlights.py::TestHighlightedParagraphs). A highlight
    is a rectangle that is filled without a border, covers the characters of one line, is at most `_HIGHLIGHT_MAX_HEIGHT` times that
    character size tall, and whose left edge matches the first covered character and whose right edge is right after the last
    character (up to a filled trailing space). A rectangle covering only the space between filled spans (or no characters) is removed
    together with them when it is on the same line as a same-coloured highlight touching it on the left or right and keeps the height
    condition. Cell shading and striped rows are wider than the characters by the cell's left padding and remain, and a rectangle
    for which another row has a rectangle with the same left and right edges but different covered text (cell shading aligned to a
    column — the widest cell can fit its text exactly) and the cells of a filled table row (`_without_cell_rows`) are kept as well.
    Known accepted gap: the full lines of a justified paragraph highlighted as one run per line remain, but they form a one-column
    box and do not become a table.
    """
    chars = sorted((char for char in page.chars if char["text"]), key=lambda char: char["top"] + char["bottom"])
    if not chars:
        return page
    middles = [(char["top"] + char["bottom"]) / 2 for char in chars]
    tallest = max(char["size"] for char in chars) * _HIGHLIGHT_MAX_HEIGHT
    # A rectangle takes its characters from those of its line or from those between its left and right edges, whichever are
    # fewer (in the order of the line either way). Going through the whole line for every rectangle took 8 seconds on a line
    # of 4,000 characters with a filled rectangle under each (a 15 KB file) (Pinned by:
    # test_audit_pdf_mid.py::TestManyFilledRectanglesOnOneLine::test_each_rectangle_looks_only_at_the_characters_it_covers)
    centres = sorted((centre, position) for position, char in enumerate(chars)
                     if (centre := (char["x0"] + char["x1"]) / 2) == centre)
    covered = []
    for rect in page.rects:
        if not rect.get("fill") or rect.get("stroke") or not 0 < rect["bottom"] - rect["top"] <= tallest:
            continue
        low, high = bisect_left(middles, rect["top"]), bisect_right(middles, rect["bottom"])
        left, right = bisect_left(centres, (rect["x0"],)), bisect_right(centres, (rect["x1"], len(chars)))
        if right - left < high - low:
            inside = [chars[position] for position in sorted(position for centre, position in centres[left:right]
                                                             if low <= position < high and rect["x0"] <= centre <= rect["x1"])]
        else:
            inside = [char for char in chars[low:high] if rect["x0"] <= (char["x0"] + char["x1"]) / 2 <= rect["x1"]]
        covered.append((rect, inside, "".join(char["text"] for char in inside).strip()))

    # The only evidence for column shading is a cell that fills its row without gaps (touching the neighbouring cell's shading, with
    # no unfilled text on the same line). Hangul characters all have the same width, so short highlights at the start of paragraph
    # lines ('고 ', '다 ') or highlights filled per ruled-table cell ('장비', '홍보') had the same left and right edges on two lines and
    # remained as column shading, producing a fake table '| 고 | 31 |' or shifting columns because the highlight edges became
    # vertical rules
    shaded = {id(char) for _, inside, _ in covered for char in inside}
    by_right = sorted((rect for rect, _, _ in covered), key=lambda rect: rect["x1"])
    by_left = sorted((rect for rect, _, _ in covered), key=lambda rect: rect["x0"])
    rights, lefts = [rect["x1"] for rect in by_right], [rect["x0"] for rect in by_left]
    columns: dict[tuple[int, int], set[str]] = {}
    # unfilled[n]: how many of the first n characters are visible and under no fill (counted once, not once per rectangle)
    unfilled = list(accumulate((bool(char["text"].strip()) and id(char) not in shaded for char in chars), initial=0))
    for rect, _, text in covered:
        touching = (*by_right[bisect_left(rights, rect["x0"] - _HIGHLIGHT_EDGE_MAX):bisect_right(rights, rect["x0"] + _HIGHLIGHT_EDGE_MAX)],
                    *by_left[bisect_left(lefts, rect["x1"] - _HIGHLIGHT_EDGE_MAX):bisect_right(lefts, rect["x1"] + _HIGHLIGHT_EDGE_MAX)])
        if (text and unfilled[bisect_right(middles, rect["bottom"])] <= unfilled[bisect_left(middles, rect["top"])]
                and any(other is not rect and abs(other["top"] - rect["top"]) <= _CELL_ALIGN
                        and abs(other["bottom"] - rect["bottom"]) <= _CELL_ALIGN for other in touching)):
            columns.setdefault((round(rect["x0"]), round(rect["x1"])), set()).add(text)
    marks, empty = [], []
    for rect, inside, text in covered:
        if not text:
            empty.append(rect)
            continue
        size = max(char["size"] for char in inside)
        edge = min(size * _HIGHLIGHT_EDGE_RATIO, _HIGHLIGHT_EDGE_MAX)
        tail = rect["x1"] - max(char["x1"] for char in inside)
        if (len(columns.get((round(rect["x0"]), round(rect["x1"])), ())) <= 1
                and rect["bottom"] - rect["top"] <= size * _HIGHLIGHT_MAX_HEIGHT
                and max(char["top"] for char in inside) - min(char["top"] for char in inside) <= size / 2
                and abs(min(char["x0"] for char in inside) - rect["x0"]) <= edge
                and -edge <= tail <= size * _HIGHLIGHT_TAIL_RATIO):
            marks.append((rect, inside))
    marks = _without_cell_rows(page, marks)
    if not marks:
        return page

    # A rectangle without characters (other than spaces) is a highlight only when it overlaps vertically with a same-coloured
    # highlight touching it on the left or right. Without the colour check, the neighbouring vertical rule that Chrome draws as a
    # filled rectangle (cell padding is 1px, so within 1.5pt of the highlight) was removed as well
    by_right = sorted((rect for rect, _ in marks), key=lambda mark: mark["x1"])
    by_left = sorted((rect for rect, _ in marks), key=lambda mark: mark["x0"])
    rights, lefts = [mark["x1"] for mark in by_right], [mark["x0"] for mark in by_left]
    dropped = {id(rect) for rect, _ in marks}
    for rect in empty:
        touching = (*by_right[bisect_left(rights, rect["x0"] - _HIGHLIGHT_EDGE_MAX):bisect_right(rights, rect["x0"] + _HIGHLIGHT_EDGE_MAX)],
                    *by_left[bisect_left(lefts, rect["x1"] - _HIGHLIGHT_EDGE_MAX):bisect_right(lefts, rect["x1"] + _HIGHLIGHT_EDGE_MAX)])
        if any(rect["top"] < mark["bottom"] and mark["top"] < rect["bottom"]
               and rect["bottom"] - rect["top"] <= (mark["bottom"] - mark["top"]) * 1.5
               and rect.get("non_stroking_color") == mark.get("non_stroking_color") for mark in touching):
            dropped.add(id(rect))
    return page.filter(lambda obj: id(obj) not in dropped)


def _without_cell_rows(page: object, marks: list[tuple[dict, list[dict]]]) -> list[tuple[dict, list[dict]]]:
    """Remove the cells of a filled table row from `marks` (highlight candidate rectangle, covered characters)
    (`_without_highlights`).

    In a Chrome table whose column widths fit the text, filling only the header row gives cell rectangles that fit the text exactly
    and look the same as highlights (Pinned by: test_pdf_highlights.py::TestChromeTables). They are cells when a line has two or more
    candidates, the line has no unfilled word, and the text of every candidate aligns in a column — left, right or centre — with an
    unfilled word within `_CELL_ROW_REACH` lines above or below. Consecutive lines filling the same text are not compared with each
    other (a highlighted paragraph repeating the same line looked like cell rows and became a table). A line mixed with unfilled
    words is a paragraph — judging by column alignment alone, the first candidate of a line coincided with the left margin and the
    second with one of dozens of surrounding words within 1pt, and a highlighted paragraph became a fake table. A line whose top and
    bottom edges differ or whose candidates are apart from each other (LibreOffice's Hangul and digit spans, highlights that fill
    only the text width in each ruled-table cell) is not a cell row either — the highlight edges became vertical rules and shifted
    the columns (Pinned by: test_pdf_highlights.py::TestScatteredHighlightsInAParagraph). Known accepted gap: a filled row whose
    columns do not align with the text of other rows (a one-row table, empty cells below the columns) is still removed as highlights.
    """
    # Lines are grouped by the middle height of the rectangles. Grouping by the top of the characters put Hangul and digit spans on
    # different lines and bypassed the height comparison
    lines: dict[float, list[tuple[dict, list[dict]]]] = {}
    first_middle = 0.0
    for mark in sorted(marks, key=lambda mark: mark[0]["top"] + mark[0]["bottom"]):
        middle = (mark[0]["top"] + mark[0]["bottom"]) / 2
        if not lines or middle - first_middle > max(char["size"] for char in mark[1]) / 2:
            first_middle, top = middle, min(char["top"] for char in mark[1])
            lines[top] = []
        lines[top].append(mark)
    if all(len(line) < 2 for line in lines.values()):
        return marks

    painted = {(round(char["x0"], 1), round(char["top"], 1)) for _, inside in marks for char in inside}
    words = [word for word in page.extract_words(return_chars=True)
             if (round(word["chars"][0]["x0"], 1), round(word["chars"][0]["top"], 1)) not in painted]
    # Each line looks only at the words within its reach, sorted by top once — scanning every word of the page for every
    # line took time with the square of the lines (2,000 highlighted lines: 2.7 seconds) (Pinned by:
    # test_pdf_highlights.py::TestManyHighlightedLines)
    ordered = sorted((word for word in words if math.isfinite(word["top"])), key=lambda word: word["top"])
    tops = [word["top"] for word in ordered]
    cells = set()
    for top, line in lines.items():
        if len(line) < 2 or not _tiled_row(line):
            continue
        size = max(char["size"] for _, inside in line for char in inside)
        reach = size * _CELL_ROW_REACH
        if math.isfinite(top) and math.isfinite(reach):
            window = abs(reach) + abs(size) + 1
            nearby = ordered[bisect_left(tops, top - window):bisect_right(tops, top + window)]
        else:
            nearby = words
        near = [word for word in nearby if size / 2 < abs(word["top"] - top) <= reach]
        if (not any(abs(word["top"] - top) <= size / 2 for word in nearby)
                and all(_aligned_with_any(inside, near) for _, inside in line)):
            cells.update(id(rect) for rect, _ in line)
    return [mark for mark in marks if id(mark[0]) not in cells]


def _tiled_row(line: list[tuple[dict, list[dict]]]) -> bool:
    """The cell shadings of one row have the same top and bottom edges and touch the neighbouring cell. LibreOffice highlights differ
    in height between Hangul spans and digit/Latin spans, and highlights filled per ruled-table cell cover only the text width, so
    there are gaps between the cells."""
    first = line[0][0]
    rects = sorted((rect for rect, _ in line), key=lambda rect: rect["x0"])
    return (all(abs(rect["top"] - first["top"]) <= _CELL_ALIGN and abs(rect["bottom"] - first["bottom"]) <= _CELL_ALIGN
                for rect in rects)
            and all(right["x0"] - left["x1"] <= _HIGHLIGHT_EDGE_MAX for left, right in pairwise(rects)))


def _aligned_with_any(inside: list[dict], words: list[dict]) -> bool:
    left, right = min(char["x0"] for char in inside), max(char["x1"] for char in inside)
    return any(abs(word["x0"] - left) <= _CELL_ALIGN or abs(word["x1"] - right) <= _CELL_ALIGN
               or abs(word["x0"] + word["x1"] - left - right) <= _CELL_ALIGN * 2 for word in words)


def _dropping_page_indexes(read: Callable[[object], list]) -> Callable[[object], list]:
    """Decorator of `_real_tables`: the lists built once per page for its tables (`_page_index`) are dropped when the tables
    have been read, also when reading them fails.

    They are kept on the page object, and pdfplumber keeps the page objects of the whole document after it has released
    their characters (`page.close()`), so without this every page read would stay in memory until the end of the document
    (Pinned by: test_audit_pdf_mid.py::TestManyTablesOnOnePage::test_lists_built_for_the_tables_are_dropped_with_them).
    """
    def reading(page: object, *more: object) -> list:
        try:
            return read(page, *more)
        finally:
            page.__dict__.pop("_page_indexes", None)

    return reading
