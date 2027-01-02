"""What stands between the rules under 'Table 3: ...' is that table, and what stands between three rules or more with names of
columns between the first two (`_pdf_named_tables`)."""

from collections.abc import Callable
import io
from types import SimpleNamespace

import pytest
from reportlab.pdfgen.canvas import Canvas

from opendockit import convert
from opendockit.extractors import pdf
from opendockit.extractors._pdf_banded_tables import _RULES_MAX
from opendockit.extractors._pdf_model import _Line, _Table
from opendockit.extractors._pdf_named_tables import (
    _TABLE_NAME,
    _are_the_frame_of_the_page,
    _columns_of,
    _found_beside,
    _gaps_of,
    _goes_on_past_the_rules,
    _had_no_room_above,
    _has_names_and_rows,
    _heights_of_named_tables,
    _is_a_list,
    _joins_numbers,
    _may_be_of_a_named_table,
    _named_regions,
    _named_tables,
    _pieces_of,
    _rules_beside,
    _was_found_right,
    _without_lone_cells,
)


_BODY = ("The measurements were taken every month at the same place and",
         "at the same hour, and are given below as they were noted down.")
_CAPTION = "Table 1: The settings of the two runs."
_LEFT, _RIGHT = 72, 420  # the ends of the rules
_XS = (78, 200)  # where the two columns begin

# A table of text in two columns, with the titles of its two groups of rows: no search for a table without a grid finds it
_SETTINGS = [["Component", "Setting"],
             ["Optimization and the setup of the training"],
             ["Implementation", "the codebase of the earlier work, extended"],
             ["Sampling rate", "16 kHz"],
             ["Model size", "Base; 12 layers of hidden size 768"],
             ["Optimizer", "Adam with a weight decay of 0.01"],
             ["Evaluation and the data it was made on"],
             ["Test set", "the clean half of the recordings"],
             ["Metric", "word error rate"]]
_SETTINGS_TABLE = ("| Component | Setting |\n| --- | --- |\n| Optimization and the setup of the training | |\n"
                   "| Implementation | the codebase of the earlier work, extended |\n| Sampling rate | 16 kHz |\n"
                   "| Model size | Base; 12 layers of hidden size 768 |\n| Optimizer | Adam with a weight decay of 0.01 |\n"
                   "| Evaluation and the data it was made on | |\n| Test set | the clean half of the recordings |\n"
                   "| Metric | word error rate |")
_AS_LINES = "Implementation the codebase of the earlier work, extended"  # a row of it, where it was read as lines of text

# A table of numbers: the search for columns of aligned text finds it
_MONTHS = [["Month", "Rain", "Sun", "Wind"], ["May", "61", "204", "12"], ["June", "48", "231", "9"], ["July", "55", "240", "14"],
           ["August", "50", "250", "11"]]
_MONTHS_XS = (78, 160, 240, 320)
_MONTHS_TABLE = ("| Month | Rain | Sun | Wind |\n| --- | --- | --- | --- |\n| May | 61 | 204 | 12 |\n| June | 48 | 231 | 9 |\n"
                 "| July | 55 | 240 | 14 |\n| August | 50 | 250 | 11 |")
_PARTS = [["Part", "Weight"], ["Frame of the first kind", "12 kg of steel"], ["Wheel of the second kind", "3 kg of rubber"],
          ["Seat of the third kind", "1 kg of leather"]]
_PARTS_TABLE = ("| Part | Weight |\n| --- | --- |\n| Frame of the first kind | 12 kg of steel |\n"
                "| Wheel of the second kind | 3 kg of rubber |\n| Seat of the third kind | 1 kg of leather |")


def _pdf(draw: Callable[[Canvas], object]) -> bytes:
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(595, 842), invariant=1)
    canvas.setFont("Helvetica", 11)
    for number, line in enumerate(_BODY):
        canvas.drawString(72, 760 - 14 * number, line)
    draw(canvas)
    canvas.save()
    return buffer.getvalue()


def _convert(draw: Callable[[Canvas], object]) -> str:
    return convert(_pdf(draw), "a.pdf").text


def _table(canvas: Canvas, rows: list[list], *, xs: tuple[float, ...] = _XS, top: float = 640, left: float = _LEFT,
           right: float = _RIGHT, rules: tuple[int, ...] = (0, 1, -1), caption: str = _CAPTION, above: bool = True,
           pitch: float = 13, size: float = 9, short: tuple[tuple[int, float, float], ...] = (), font: str = "Helvetica") -> float:
    """A table set as a paper sets one: its rows between rules of one width, its caption over or under it. A row is its
    cells, one for each of `xs`, or (x, text) for one set elsewhere; `rules` are the rows with a rule over them (-1: one
    under the last), `short` the (row, from, to) of a rule under a part of a row. The height of the last rule."""
    canvas.setFont("Helvetica", 10)
    if caption and above:
        canvas.drawString(left, top + 8, caption)
    canvas.setLineWidth(0.4)
    y = top
    for number, row in enumerate(rows):
        if number in rules:
            canvas.line(left, y, right, y)
        y -= pitch
        canvas.setFont(font, size)
        for column, cell in enumerate(row):
            if cell is not None:
                x, text = cell if isinstance(cell, tuple) else (xs[column], cell)
                canvas.drawString(x, y + 3.5, text)
        for at, start, end in short:
            if at == number:
                canvas.line(start, y + 0.5, end, y + 0.5)
    if -1 in rules:
        canvas.line(left, y, right, y)
    canvas.setFont("Helvetica", 10)
    if caption and not above:
        canvas.drawString(left, y - 14, caption)
    return y


def _read_again(monkeypatch: pytest.MonkeyPatch, draw: Callable[[Canvas], object]) -> tuple[str, list[int]]:
    """The text of the page, and how many tables were read from the regions it names at each look at it."""
    counts: list[int] = []

    def spy(page, named):
        read = _named_tables(page, named)
        counts.append(len(read))
        return read

    monkeypatch.setattr(pdf, "_named_tables", spy)
    return _convert(draw), counts


def _tables(text: str) -> list[str]:
    """The tables of a text, each as its lines."""
    found: list[list[str]] = []
    inside = False
    for line in text.splitlines():
        if line.startswith("|"):
            if not inside:
                found.append([])
            found[-1].append(line)
        inside = line.startswith("|")
    return ["\n".join(table) for table in found]


class TestATableNamedByItsCaption:
    """Rules of one width under 'Table 1: ...' are that table: what stands between them is read as its rows and columns,
    though no search for a table without a grid made one of it."""

    def test_text_in_two_columns_is_the_table(self):
        text = _convert(lambda canvas: _table(canvas, _SETTINGS))
        assert _tables(text) == [_SETTINGS_TABLE]
        assert text.index(_CAPTION) < text.index("| Component")
        assert _AS_LINES not in text

    def test_caption_under_the_table(self):
        text = _convert(lambda canvas: _table(canvas, _SETTINGS, above=False))
        assert _tables(text) == [_SETTINGS_TABLE]
        assert text.index("| Metric") < text.index(_CAPTION)

    def test_between_two_rules_without_a_caption_it_stays_as_it_was(self):
        assert _tables(_convert(lambda canvas: _table(canvas, _SETTINGS, rules=(0, -1)))) == [_SETTINGS_TABLE]
        text = _convert(lambda canvas: _table(canvas, _SETTINGS, rules=(0, -1), caption=""))
        assert _tables(text) == []
        assert _AS_LINES in text

    @pytest.mark.parametrize("caption", ["Table 1 shows the settings of the two runs.", "Tables 1 and 2 give the settings.",
                                         "The settings of the two runs are these.", "Figure 1: The settings of the two runs."])
    def test_a_sentence_about_a_table_names_none(self, caption):
        text = _convert(lambda canvas: _table(canvas, _SETTINGS, rules=(0, -1), caption=caption))
        assert _tables(text) == []

    @pytest.mark.parametrize("caption", ["Table 1 The settings of the runs .......... 4", "Table 1 The settings . . . . . 4",
                                         "Table 1: The settings \u2026\u2026\u2026 4"])
    def test_a_line_of_a_list_of_tables_names_none(self, caption):
        """The name of a table with a leader to its page is a line of the list of tables: the rules it stands beside are
        those of the headings of the contents."""
        text = _convert(lambda canvas: _table(canvas, _SETTINGS, rules=(0, -1), caption=caption))
        assert _tables(text) == []
        assert _tables(_convert(lambda canvas: _table(canvas, _SETTINGS, rules=(0, -1), caption=caption.replace(" 4", "").rstrip(". \u2026")))) != []

    @pytest.mark.parametrize("caption", ["Table 1: The settings.", "TABLE II", "Table A.1. The settings", "Tab. 3: The settings",
                                         "Table 2 The settings of the runs", "Tabelle 4: Die Werte", "Tableau 2 : Les valeurs",
                                         "\ud45c 3.1 \uc2e4\ud5d8 \uc124\uc815", "\u8868 2 \u5b9e\u9a8c\u8bbe\u7f6e", "Table 12-3: The settings", "Table 3a: The settings"])
    def test_names_of_tables(self, caption):
        assert _TABLE_NAME.match(caption)

    @pytest.mark.parametrize("line", ["Table 1 shows the settings.", "Tables 1 and 2", "Table of contents", "Tablets 3 a day",
                                      "Table IVb", "The Table 1"])
    def test_lines_that_name_no_table(self, line):
        assert not _TABLE_NAME.match(line)

    def test_caption_too_far_over_the_rules(self):
        def draw(canvas):
            _table(canvas, _SETTINGS, rules=(0, -1), caption="")
            canvas.setFont("Helvetica", 10)
            canvas.drawString(_LEFT, 640 + 90, _CAPTION)

        assert _tables(_convert(draw)) == []

    def test_the_caption_of_a_figure_names_no_table(self):
        def draw(canvas):
            bottom = _table(canvas, _SETTINGS)
            _table(canvas, _PARTS, top=bottom - 40, rules=(0, -1), caption="Figure 2: The parts of the frame.")

        assert _tables(_convert(draw)) == [_SETTINGS_TABLE]

    def test_a_caption_beside_the_rules_names_nothing(self, monkeypatch):
        def draw(canvas):
            _table(canvas, _SETTINGS, rules=(0, -1), caption="")
            canvas.setFont("Helvetica", 10)
            canvas.drawString(_RIGHT + 20, 648, "Table 1: Another one.")

        text, read = _read_again(monkeypatch, draw)
        assert _tables(text) == [] and read == []

    @pytest.mark.parametrize(("right", "regions"), [(125, 0), (140, 1)])
    def test_rules_too_short_frame_no_table(self, monkeypatch, right, regions):
        rows = [["a", "b"], ["c", "d"], ["e", "f"], ["g", "h"]]
        named: list[int] = []
        monkeypatch.setattr(pdf, "_named_tables", lambda page, found: named.append(len(found.regions)) or [])
        _convert(lambda canvas: _table(canvas, rows, xs=(76, 100), right=right))
        assert sum(named) == regions


class TestWhereTheTableEnds:
    """The table stands at its caption and ends with its rules: what follows between further rules of its width is not of
    it."""

    def test_a_note_between_the_last_rules_is_no_row(self):
        note = "The settings of the second run are those of the first, but for the rate."

        def draw(canvas):
            bottom = _table(canvas, _SETTINGS)
            canvas.setFont("Helvetica", 8)
            canvas.drawString(_LEFT, bottom - 10, note)
            canvas.line(_LEFT, bottom - 14, _RIGHT, bottom - 14)

        text = _convert(draw)
        assert _tables(text) == [_SETTINGS_TABLE]
        assert text.endswith(note)

    def test_a_paragraph_between_two_rules_ends_it(self):
        def draw(canvas):
            bottom = _table(canvas, _SETTINGS)
            canvas.setFont("Helvetica", 9)
            for number, line in enumerate(["The settings of the second run are those of the first, but for the rate, which was",
                                           "halved after the first week, and for the size of the model, which was doubled then;",
                                           "both changes were made at once."]):
                canvas.drawString(_LEFT, bottom - 12 - 11 * number, line)
            canvas.line(_LEFT, bottom - 40, _RIGHT, bottom - 40)
            for number, (name, value) in enumerate([("Left", "one"), ("Right", "two"), ("Middle", "three")]):
                canvas.drawString(_XS[0], bottom - 52 - 12 * number, name)
                canvas.drawString(_XS[1], bottom - 52 - 12 * number, value)
            canvas.line(_LEFT, bottom - 80, _RIGHT, bottom - 80)

        text = _convert(draw)
        assert _tables(text) == [_SETTINGS_TABLE]
        assert "both changes were made at once.\n\nLeft one" in text

    def test_the_lines_of_a_long_cell_are_no_paragraph(self):
        """They begin at their column, a paragraph at the left end of the rules."""
        rows = [["Kind", "What it asks for"], [(78, "The kinds of questions that were asked of it")],
                ["Tables", "This involves statistics found in tables or infoboxes, which the"],
                [None, "reader must find and compare before any of it can be answered at"],
                [None, "all, which makes it the hardest of the three kinds by far, as the"], [None, "scores of every reader show."],
                ["Time", "This involves dates and the order of the events of the question."],
                ["Sums", "This involves adding up what was found."]]
        text = _convert(lambda canvas: _table(canvas, rows, xs=(78, 120)))
        assert _tables(text) == [
            "| Kind | What it asks for |\n| --- | --- |\n| The kinds of questions that were asked of it | |\n"
            "| Tables | This involves statistics found in tables or infoboxes, which the<br>reader must find and compare before any of it "
            "can be answered at<br>all, which makes it the hardest of the three kinds by far, as the<br>scores of every reader show. |\n| Time | This involves dates and the order of the events of the question. |\n"
            "| Sums | This involves adding up what was found. |"]

    def test_the_caption_of_the_next_table_ends_it(self):
        """Two tables whose rules follow each other at one width are two tables."""
        def draw(canvas):
            bottom = _table(canvas, _SETTINGS)
            _table(canvas, _PARTS, top=bottom - 22, caption="Table 2: The parts of the frame.")

        text = _convert(draw)
        assert _tables(text) == [_SETTINGS_TABLE, _PARTS_TABLE]
        assert text.index("| Metric") < text.index("Table 2: The parts") < text.index("| Part")

    def test_the_name_of_a_part_between_two_tables_with_rules_of_their_own(self):
        """'(b) ...' between the last rule of one part and the first of the next: two tables, each with its header."""
        def draw(canvas):
            bottom = _table(canvas, _SETTINGS)
            canvas.setFont("Helvetica", 9)
            canvas.drawString(_LEFT + 100, bottom - 13, "(b) The parts of the frame")
            _table(canvas, _PARTS, top=bottom - 20, caption="")

        text = _convert(draw)
        assert _tables(text) == [_SETTINGS_TABLE, _PARTS_TABLE]
        assert "| Metric | word error rate |\n\n(b) The parts of the frame\n\n| Part | Weight |" in text

    def test_the_title_of_a_group_of_rows_set_between_two_rules(self):
        """'(a) ...' between two rules right under the header names no part: the table is one."""
        rows = [["Component", "Setting"], [(_XS[0], "(a) The first run of the two")], ["Implementation", "the codebase of the earlier work"],
                ["Sampling rate", "16 kHz"], ["Model size", "Base; 12 layers"], [(_XS[0], "(b) The second run of the two")],
                ["Implementation", "the codebase of the later work"], ["Sampling rate", "8 kHz"], ["Model size", "Large; 24 layers"]]
        table, = _tables(_convert(lambda canvas: _table(canvas, rows, rules=(0, 1, 2, 5, 6, -1))))
        assert table.startswith("| Component | Setting |\n| --- | --- |\n| (a) The first run of the two | |\n")
        assert "| (b) The second run of the two | |" in table and "the codebase of the later work" in table

    @pytest.mark.parametrize(("bands", "regions"), [
        (("names", "(a) The first run", "rows", "(b) The second run", "rows"), 1),  # the titles of two groups of rows
        (("names", "rows", "(b) The second part", "names", "rows"), 2),  # two parts, each with its header and its rows
        (("names", "rows", "(b) The second run", "rows"), 1),
        (("names", "rows", "rows", "(b) The second part", "names", "rows", "(c) The third part", "names", "rows"), 3),
    ])
    def test_a_part_has_a_header_and_rows_between_rules_of_its_own(self, bands, regions):
        lines, rules, top = [_CAPTION_LINE], [], 102.0
        for band in bands:
            rows = {"names": [["Component", "Setting"]], "rows": [["Sampling rate", "16 kHz"], ["Model size", "Base"]]}.get(band, [[band]])
            rules.append((top, 72.0, 420.0))
            lines += _lines(rows, top=top + 4)
            top += 12 * len(rows) + 6
        found = _named_regions(_page(lines, [*rules, (top, 72.0, 420.0)])).regions
        assert len(found) == regions

    @pytest.mark.parametrize(("title", "caption_top", "regions"), [
        ("Algorithm 1 Bubble sort", 226.0, 0),  # the caption of another table right under the box of an algorithm
        ("Algorithm 1 Bubble sort", 88.0, 0),
        ("The steps of the bubble sort", 226.0, 1),
        ("The steps of the bubble sort", 88.0, 1),
    ])
    def test_the_rules_of_an_algorithm_are_its_own(self, title, caption_top, regions):
        """An algorithm is named between its first two rules, and its steps stand under its name: no table, whichever side
        the caption of a table stands on."""
        steps = [["1:", "compare the two"], ["2:", "swap the two"], ["3:", "go on to the next"], ["4:", "stop at the end"]]
        caption = _Line(top=caption_top, bottom=caption_top + 10, x0=72, x1=300, text=_CAPTION, size=10)
        page = _page([caption, *_lines([[title]], top=105), *_lines(steps, xs=(80, 100), top=124)], _RULES)
        assert len(_named_regions(page).regions) == regions

    def test_the_caption_of_the_table_above_takes_none_of_the_rules(self):
        """Two tables with their captions under them, between rules of one width: the lower one ends at the caption of the
        upper one, with all its rules."""
        rows = [["Sampling rate", "16 kHz"], ["Model size", "Base"], ["Optimizer", "Adam"]]
        other = _Line(top=90, bottom=100, x0=72, x1=300, text="Table 1: The settings of the first run.", size=10)
        caption = _Line(top=226, bottom=236, x0=72, x1=300, text="Table 2: The settings of the second run.", size=10)
        lines = [other, *_lines([["Component", "Setting"]], top=105), *_lines(rows, top=124), caption]
        page = _page(lines, [(60.0, 72.0, 420.0), (84.0, 72.0, 420.0), *_RULES])
        regions = [region[2] for region, *_ in _named_regions(page).regions]
        assert [102.0, 118.0, 220.0] in regions and [118.0, 220.0] not in regions

    def test_an_algorithm_under_a_table_takes_none_of_its_rules(self):
        """Read from the caption down, the rules as far as the name of the algorithm are the table's."""
        rows = [["Sampling rate", "16 kHz"], ["Model size", "Base"], ["Optimizer", "Adam"]]
        lines = [_CAPTION_LINE, *_lines([["Component", "Setting"]], top=105), *_lines(rows, top=124),
                 *_lines([["Algorithm 1 Bubble sort"]], top=233), *_lines([["1:", "compare the two"], ["2:", "swap the two"]], xs=(80, 100), top=250)]
        page = _page(lines, [*_RULES, (230.0, 72.0, 420.0), (246.0, 72.0, 420.0), (290.0, 72.0, 420.0)])
        (region, *_), = _named_regions(page).regions
        assert region[2] == [102.0, 118.0, 220.0, 230.0]

    def test_a_title_over_a_table_with_its_caption_under_it(self):
        title = "The settings of the training"
        text = _convert(lambda canvas: _table(canvas, [[(_XS[0], title)], *_SETTINGS], rules=(0, 1, 2, -1), above=False))
        assert _tables(text) == [_SETTINGS_TABLE]
        assert text.index(title) < text.index("| Component")

    @pytest.mark.parametrize(("caption", "size"), [
        (_CAPTION, 9),  # the caption stands over the left one: the right one is found by the searches at their second look
        (_CAPTION, 10),
        (_CAPTION.replace(".", ", each month of the year with the rain, the sun and the wind that were measured."), 9),
        (_CAPTION.replace(".", ", each month of the year with the rain, the sun and the wind that were measured."), 10),
        (_CAPTION.replace(".", ", each month of the year with the rain, the sun and the wind that were measured."), 8),
    ])
    def test_parts_set_side_by_side_under_one_caption(self, caption, size):
        """Each run of rules that begins at the height of the nearest is a table of its own: no row runs from one into the
        other. They are written from the left, also where the right one begins a hair higher (its letters are taller)."""
        autumn = [["Month", "Rain", "Sun", "Wind"], ["September", "41", "180", "15"], ["October", "68", "140", "19"],
                  ["November", "75", "90", "21"], ["December", "80", "60", "22"]]

        def draw(canvas):
            _table(canvas, _MONTHS, xs=(78, 130, 170, 210), right=250, caption=caption)
            _table(canvas, autumn, xs=(308, 370, 410, 450), left=302, right=490, caption="", size=size)

        tables = _tables(_convert(draw))
        assert tables == [_MONTHS_TABLE, "| Month | Rain | Sun | Wind |\n| --- | --- | --- | --- |\n| September | 41 | 180 | 15 |\n"
                          "| October | 68 | 140 | 19 |\n| November | 75 | 90 | 21 |\n| December | 80 | 60 | 22 |"]


class TestTheRestOfThePage:
    """Once a named table is read from its region, the searches are taken back and look at the page again without its
    lines: nothing they had made with those lines stays, and what they find elsewhere is found as before."""

    def test_no_line_of_the_table_is_written_twice(self):
        text = _convert(lambda canvas: _table(canvas, _SETTINGS))
        assert all(text.count(cell) == 1 for row in _SETTINGS for cell in row)

    def test_another_table_of_the_page_is_found_as_before(self):
        def draw(canvas):
            bottom = _table(canvas, _SETTINGS)
            canvas.setFont("Helvetica", 9)
            for number, row in enumerate(_MONTHS):
                for x, cell in zip(_MONTHS_XS, row, strict=True):
                    canvas.drawString(x, bottom - 60 - 13 * number, cell)

        assert _tables(_convert(draw)) == [_SETTINGS_TABLE, _MONTHS_TABLE]

    def test_the_searches_look_again_without_the_lines_of_the_table(self, monkeypatch):
        looks: list[tuple[list[str], int]] = []
        find = pdf._find_tables

        def spy(page):
            looks.append(([line.text for line in page.lines], len(page.tables)))
            find(page)

        monkeypatch.setattr(pdf, "_find_tables", spy)
        _convert(lambda canvas: _table(canvas, _SETTINGS))
        (first, tables_before), (second, tables_again) = looks
        cells = {cell for row in _SETTINGS for cell in row}
        assert cells <= set(first) and not cells & set(second)
        assert [line for line in first if line not in cells] == second
        assert tables_before == tables_again == 0

    def test_what_the_first_look_wrote_on_a_line_is_taken_back(self, monkeypatch):
        """A search may write on a line in place: the second look begins from the lines as they were."""
        find = pdf._find_tables
        looks: list[int] = []

        def spy(page):
            find(page)
            looks.append(len(looks))
            if len(looks) == 1:
                next(line for line in page.lines if line.text == _BODY[0]).text = "written by a search"

        monkeypatch.setattr(pdf, "_find_tables", spy)
        text = _convert(lambda canvas: _table(canvas, _SETTINGS))
        assert looks == [0, 1] and _BODY[0] in text and "written by a search" not in text

    def test_a_page_whose_table_was_found_is_looked_at_once(self, monkeypatch):
        looks: list[int] = []
        find = pdf._find_tables
        monkeypatch.setattr(pdf, "_find_tables", lambda page: (looks.append(len(page.lines)), find(page))[1])
        text = _convert(lambda canvas: _table(canvas, _MONTHS, xs=_MONTHS_XS))
        assert _tables(text) == [_MONTHS_TABLE]
        assert len(looks) == 1


def _page(lines: list[_Line], rules: list[tuple[float, float, float]], **more: object) -> SimpleNamespace:
    """What the reader looks at on a page: its lines, its rules (top, left, right) and what `more` names."""
    return SimpleNamespace(**{"simple": False, "lines": lines, "rules": rules, "tables": [], "uprights": [], "named_figures": [],
                              "height": 842.0, **more})


def _lines(rows: list[list[str]], *, xs: tuple[float, ...] = (80, 240), top: float = 108, pitch: float = 12) -> list[_Line]:
    """Rows of cells as the lines of a page, each cell a line of words 6pt wide a letter."""
    lines = []
    for number, row in enumerate(rows):
        for x, cell in zip(xs, row, strict=False):
            if cell:
                words, at = [], x
                for word in cell.split():
                    words.append((at, at + 5 * len(word), word))
                    at += 5 * len(word) + 2.5
                lines.append(_Line(top=top + pitch * number, bottom=top + pitch * number + 9, x0=x, x1=words[-1][1], text=cell, size=9,
                                   words=tuple(words)))
    return lines


_CAPTION_LINE = _Line(top=88, bottom=98, x0=72, x1=300, text=_CAPTION, size=10)
_RULES = [(102.0, 72.0, 420.0), (118.0, 72.0, 420.0), (220.0, 72.0, 420.0)]


class TestTheLinesThatKeepTheirWords:
    """Where the words of a line stand is kept for the lines a named table can be read from, not for every line of its
    page: in a long document those are several MB."""

    _RULES = [(102.0, 72.0, 420.0), (118.0, 72.0, 420.0), (220.0, 72.0, 420.0)]

    @pytest.mark.parametrize(("rules", "texts", "heights"), [
        (_RULES, ["Table 1: The settings.", "Rain 12"], [(102.0, 220.0)]),
        (_RULES, ["The settings.", "Rain 12"], [(102.0, 220.0)]),  # no line names a table: three rules may be one
        (_RULES[::2], ["The settings.", "Rain 12"], []),  # two are none
        (_RULES[:1], ["Table 1: The settings."], []),
        ([*_RULES, (300.0, 100.0, 200.0), (340.0, 100.0, 200.0)], ["Table 1: The settings."], [(102.0, 220.0), (300.0, 340.0)]),
        ([*_RULES, (300.0, 100.0, 150.0), (340.0, 100.0, 150.0)], ["Table 1: The settings."], [(102.0, 220.0)]),  # too short
        ([(60.0, 72.0, 540.0), (780.0, 72.0, 540.0)], ["Table 1: The settings."], []),  # the frame of the page
        ([(60.0, 72.0, 540.0), (400.0, 72.0, 540.0), (780.0, 72.0, 540.0)], ["Table 1: The settings."], [(60.0, 780.0)]),
        ([(60.0 + 5 * number, 72.0, 540.0) for number in range(_RULES_MAX + 1)], ["Table 1: The settings."], []),
    ])
    def test_where_a_named_table_can_stand(self, rules, texts, heights):
        assert _heights_of_named_tables(rules, texts, 842.0) == heights

    @pytest.mark.parametrize(("top", "kept"), [(150.0, True), (102.0, True), (76.0, True), (74.0, False), (238.0, True), (239.0, False)])
    def test_a_line_there_or_right_past_the_rules(self, top, kept):
        """Three heights of the line past the first or the last rule: the row that says the table goes on stands there."""
        assert _may_be_of_a_named_table([(102.0, 220.0)], top, top + 9.0) is kept
        assert _may_be_of_a_named_table([], top, top + 9.0) is False

    def test_the_lines_of_the_page(self, monkeypatch):
        seen: dict[str, bool] = {}

        def spy(page):
            seen.update({line.text: bool(line.words) for line in page.lines})
            return _named_regions(page)

        def draw(canvas: Canvas) -> None:
            _table(canvas, _SETTINGS)
            canvas.setFont("Helvetica", 10)
            canvas.drawString(72, 300, "A paragraph far under the table says what the settings were for.")

        monkeypatch.setattr(pdf, "_named_regions", spy)
        assert len(_tables(_convert(draw))) == 1
        assert seen["A paragraph far under the table says what the settings were for."] is False
        assert [seen[cell] for row in _SETTINGS for cell in row] == [True] * sum(map(len, _SETTINGS))


class TestItsColumns:
    """A column ends where next to no row has text: the same rows over the whole gap, which is wider than a space."""

    def test_columns_set_close_together(self):
        """Four columns of values 4pt apart at 9pt are four columns, and their names, set as close, the names of each."""
        rows = [["Device", "MAE", "RMSE", "Rho", "MAE2"], [(78, "Worn on the body, one device at a time")],
                ["Earring", "1.84\u00b10.71", "3.19\u00b11.61", "0.94\u00b10.08", "1.81\u00b10.65"],
                ["Ring", "4.55\u00b12.04", "7.85\u00b13.02", "0.73\u00b10.14", "4.46\u00b12.01"],
                ["Watch", "7.03\u00b12.43", "9.59\u00b13.25", "0.49\u00b10.18", "6.84\u00b12.31"],
                [(78, "All four devices together, as one")],
                ["Necklace", "7.73\u00b12.72", "9.17\u00b13.33", "0.48\u00b10.12", "7.77\u00b12.70"],
                ["Band", "6.13\u00b11.72", "8.17\u00b12.33", "0.51\u00b10.10", "6.07\u00b11.70"]]
        text = _convert(lambda canvas: _table(canvas, rows, xs=(78, 150, 194, 238, 282), right=330))
        assert _tables(text) == [
            "| Device | MAE | RMSE | Rho | MAE2 |\n| --- | --- | --- | --- | --- |\n| Worn on the body, one device at a time | | | | |\n"
            "| Earring | 1.84\u00b10.71 | 3.19\u00b11.61 | 0.94\u00b10.08 | 1.81\u00b10.65 |\n| Ring | 4.55\u00b12.04 | 7.85\u00b13.02 | 0.73\u00b10.14 | 4.46\u00b12.01 |\n"
            "| Watch | 7.03\u00b12.43 | 9.59\u00b13.25 | 0.49\u00b10.18 | 6.84\u00b12.31 |\n| All four devices together, as one | | | | |\n"
            "| Necklace | 7.73\u00b12.72 | 9.17\u00b13.33 | 0.48\u00b10.12 | 7.77\u00b12.70 |\n| Band | 6.13\u00b11.72 | 8.17\u00b12.33 | 0.51\u00b10.10 | 6.07\u00b11.70 |"]

    def test_a_gap_is_free_in_the_same_rows_over_its_whole_width(self):
        """One row reaches into the left half of a stretch and another into the right half: with one row allowed in a gap
        these are two gaps, not one that two rows cross."""
        rows = [[(0.0, 10.0, "a"), (30.0, 40.0, "b")], [(0.0, 10.0, "a"), (30.0, 40.0, "b")], [(0.0, 18.0, "a"), (30.0, 40.0, "b")],
                [(0.0, 10.0, "a"), (22.0, 40.0, "b")]]
        assert _gaps_of(rows, 0) == [(18.0, 22.0)]
        assert _gaps_of(rows, 1) == [(10.0, 22.0), (22.0, 30.0)]
        assert _gaps_of(rows, 2) == [(10.0, 30.0)]

    @pytest.mark.parametrize(("rows", "apart", "columns"), [(5, 4.0, 2), (5, 3.0, 1), (3, 4.0, 1), (3, 8.5, 2), (4, 4.0, 2)])
    def test_a_gap_is_wider_than_a_space(self, rows, apart, columns):
        """At 9pt a gap of 4pt is one (0.35 of the size is the room of a space), one of 3pt is not; in a table of three rows
        only one of 0.9 of the size is."""
        pieces = [[(80.0, 100.0, "a"), (100.0 + apart, 130.0, "b")]] * rows
        assert len(_columns_of(_page([], []), 72, 200, [0, 100], pieces, 9.0)) == columns

    @pytest.mark.parametrize(("rows", "columns"), [(17, 2), (16, 1)])
    def test_a_long_cell_of_one_row_in_seventeen_does_not_join_two_columns(self, rows, columns):
        pieces = [[(80.0, 100.0, "a"), (120.0, 150.0, "b")]] * (rows - 1) + [[(80.0, 150.0, "a long cell")]]
        assert len(_columns_of(_page([], []), 72, 200, [0, 100], pieces, 9.0)) == columns

    @pytest.mark.parametrize(("plain", "strays", "more", "columns"), [
        (4, 1, {}, 2),  # the word that stands out is of the cell beside it
        (4, 2, {}, 3),  # two rows show a column
        (1, 1, {}, 3),  # a table of two rows shows none by two cells: each cell is all there is
        (2, 1, {}, 2),
        (4, 1, {"names": [(108.0, 124.0, "Name")]}, 3),  # a name of the header stands over it
        (4, 1, {"uprights": [(106.0, 0.0, 100.0)]}, 3),  # a rule is drawn before it
    ])
    def test_a_cell_alone_in_its_column_is_no_column(self, plain, strays, more, columns):
        rows = [[(80.0, 100.0, "a"), (140.0, 170.0, "b")]] * plain + [[(80.0, 100.0, "a"), (112.0, 120.0, "stray"), (140.0, 170.0, "b")]] * strays
        page = _page([], [], uprights=more.get("uprights", []))
        assert len(_columns_of(page, 72, 200, [0, 100], rows, 9.0, more.get("names", ()))) == columns

    def test_a_cell_alone_in_its_column_goes_with_the_nearer_side(self):
        rows = [[(80.0, 100.0, "a"), (140.0, 170.0, "b")]] * 4
        near_the_first = _columns_of(_page([], []), 72, 200, [0, 100], [*rows, [(80.0, 100.0, "a"), (108.0, 118.0, "stray"), (140.0, 170.0, "b")]], 9.0)
        near_the_second = _columns_of(_page([], []), 72, 200, [0, 100], [*rows, [(80.0, 100.0, "a"), (122.0, 132.0, "stray"), (140.0, 170.0, "b")]], 9.0)
        assert [high for _, high in near_the_first][0] == 129.0 and [high for _, high in near_the_second][0] == 111.0

    @pytest.mark.parametrize(("names", "edges"), [
        ((), [74.0, 135.0, 176.0]),  # both go with the first cell, the nearer text of their row
        ([(119.0, 127.0, "Name")], [74.0, 104.0, 135.0, 176.0]),  # the first goes with the second, which has a name over it
    ])
    def test_two_cells_alone_beside_each_other_are_read_as_one(self, names, edges):
        rows = [[(80.0, 100.0, "a"), (140.0, 170.0, "b")]] * 4 + [[(80.0, 100.0, "a"), (108.0, 114.0, "one"), (118.0, 128.0, "two"), (140.0, 170.0, "b")]]
        assert _without_lone_cells([74.0, 104.0, 116.0, 135.0, 176.0], set(), rows, names, 9.0) == edges

    def test_a_cell_alone_in_its_row_and_its_column_is_a_column(self):
        rows = [[(80.0, 100.0, "a"), (140.0, 170.0, "b")]] * 4 + [[(108.0, 118.0, "alone")]]
        assert len(_columns_of(_page([], []), 72, 200, [0, 100], rows, 9.0)) == 3

    @pytest.mark.parametrize(("upright", "columns"), [(None, 1), ((119.0, 0.0, 100.0), 2), ((119.0, 150.0, 300.0), 1),
                                                      ((74.0, 0.0, 100.0), 1), ((119.0, 98.0, 300.0), 1),
                                                      ((119.0, 40.0, 48.0), 1), ((119.0, 40.0, 50.0), 2)])
    def test_a_vertical_rule_inside_the_table_ends_a_column(self, upright, columns):
        """Not one outside its rules, at its side or under it, nor one lower than a line of the text (a tick, the side of
        a small box drawn in a cell)."""
        pieces = [[(80.0, 118.0, "a b c"), (120.0, 180.0, "d e f")]] * 5
        page = _page([], [], uprights=[upright] if upright else [])
        assert len(_columns_of(page, 72, 200, [0, 100], pieces, 9.0)) == columns

    def test_words_of_a_fixed_pitch_are_a_space_apart(self):
        """In a font of fixed pitch a space is a whole pitch wide (more than 0.5 of the size): no column."""
        line = _Line(top=0, bottom=10, x0=0, x1=72, text="git push origin", size=8,
                     words=((0.0, 14.4, "git"), (19.2, 38.4, "push"), (43.2, 72.0, "origin")))
        assert len(_pieces_of(line)) == 3
        line.typed = (4.8, 0.0, "git push origin", "")
        assert _pieces_of(line) == [(0.0, 72.0, "git push origin")]


class TestItsHeader:
    """The rows over the first rule inside the table are its header (`_pdf_header_bands._header_cells`)."""

    def test_the_name_of_a_group_of_columns(self):
        """A name over a short rule stands over the columns that rule runs over, and is written over them."""
        rows = [[None, (150, "North"), None, (250, "South")], ["Month", "Rain", "Sun", "Rain", "Sun"],
                [(78, "The first half of the year, as it was measured")], ["May", "61", "204", "51", "184"],
                ["June", "48", "231", "38", "201"], [(78, "The second half of the year, as it was measured")],
                ["July", "55", "240", "45", "210"], ["August", "50", "250", "40", "220"]]
        text = _convert(lambda canvas: _table(canvas, rows, xs=(78, 130, 180, 230, 280), right=320, rules=(0, 2, -1),
                                              short=((0, 126, 200), (0, 226, 300))))
        assert ('<tr><th rowspan="2">Month</th><th colspan="2">North</th><th colspan="2">South</th></tr>\n'
                "<tr><td>Rain</td><td>Sun</td><td>Rain</td><td>Sun</td></tr>\n"
                "<tr><td>The first half of the year, as it was measured</td><td></td><td></td><td></td><td></td></tr>\n"
                "<tr><td>May</td><td>61</td><td>204</td><td>51</td><td>184</td></tr>\n") in text
        assert text.count("<table>") == 1 and "<td>August</td><td>50</td>" in text

    @pytest.mark.parametrize("over", [[["2019", "12", "31"], ["2020", "3", "45"]], [["Year", "Rain", "Sun"]]])
    def test_rows_over_the_first_rule(self, over):
        """Names are the header; values are rows before the others."""
        body = [["Total", "15", "76"], ["Mean", "7.5", "38"], ["Share", "0.2", "0.8"]]
        lines = [_CAPTION_LINE, *_lines(over, xs=(80, 240, 300)), *_lines(body, xs=(80, 240, 300), top=136)]
        page = _page(lines, [(102.0, 72.0, 420.0), (130.0, 72.0, 420.0), (220.0, 72.0, 420.0)])
        (table, own), = _named_tables(page, _named_regions(page))
        assert table.rows == [*over, *body] and len(own) == len(lines) - 1
        assert [[line.text for line in row] for row in table.lines] == table.rows
        assert table.top == 108 and table.bottom == 136 + 2 * 12 + 9

    @pytest.mark.parametrize(("over", "first"), [
        ([["Alpha", "red", "blue"], ["Beta", "green", "white"], ["Gamma", "black", "pink"]],
         [["Alpha", "red", "blue"], ["Beta", "green", "white"], ["Gamma", "black", "pink"]]),  # three rows with a first cell each
        ([["Reader", "Words of", "Lines of"], ["", "the page", "the page"], ["", "(mean)", "(sum)"]],
         [["Reader", "Words of the page (mean)", "Lines of the page (sum)"]]),  # the three lines of a header
        ([["Alpha", "red", "blue"], ["Beta", "green", "white"]], [["Alpha Beta", "red green", "blue white"]]),  # known gap
    ])
    def test_rows_over_the_first_rule_with_a_first_cell_each(self, over, first):
        body = [["Delta", "grey", "brown"], ["Epsilon", "olive", "teal"], ["Zeta", "navy", "gold"]]
        lines = [_CAPTION_LINE, *_lines(over, xs=(80, 200, 300), top=106, pitch=10), *_lines(body, xs=(80, 200, 300), top=146)]
        page = _page(lines, [(102.0, 72.0, 420.0), (140.0, 72.0, 420.0), (220.0, 72.0, 420.0)])
        (table, _), = _named_tables(page, _named_regions(page))
        assert table.rows == [*first, *body]

    def test_a_cell_over_the_first_rule_is_not_cut_at_the_columns(self):
        """What stands a space apart is one cell, though it begins nearer to the column before."""
        body = [["Total", "15", "76"], ["Mean", "7.5", "38"], ["Share", "0.2", "0.8"]]
        over = [*_lines([["2019", "10 000 000 000", "31"]], xs=(80, 150, 300)), *_lines([["2020", "3", "45"]], xs=(80, 240, 300), top=118)]
        page = _page([_CAPTION_LINE, *over, *_lines(body, xs=(80, 240, 300), top=136)],
                     [(102.0, 72.0, 420.0), (130.0, 72.0, 420.0), (220.0, 72.0, 420.0)])
        (table, _), = _named_tables(page, _named_regions(page))
        assert table.rows[:2] == [["2019", "10 000 000 000", "31"], ["2020", "3", "45"]]

    def test_a_title_between_the_first_rules_stays_a_line(self):
        """One piece of text alone over the first rule inside is no row and no header."""
        title = _lines([["The rain and the sun of the year"]], xs=(150,))
        rows = [["Month", "Rain", "Sun"], ["May", "61", "204"], ["June", "48", "231"], ["July", "55", "240"]]
        page = _page([_CAPTION_LINE, *title, *_lines(rows, xs=(80, 200, 300), top=122)],
                     [(102.0, 72.0, 420.0), (118.0, 72.0, 420.0), (220.0, 72.0, 420.0)])
        (table, own), = _named_tables(page, _named_regions(page))
        assert table.rows == rows and title[0] not in own

    def test_the_names_of_a_table_with_its_caption_under_it_set_as_close_as_words(self):
        """The row over the first rule inside is one piece of text, as a line over the table is: it is its header."""
        names, at = [], 80.0
        for name in ("Reader", "Words", "Lines", "Pages"):
            names.append((at, at + 5 * len(name), name))
            at += 5 * len(name) + 4
        header = _Line(top=108, bottom=117, x0=80, x1=names[-1][1], text="Reader Words Lines Pages", size=9, words=tuple(names))
        values = _lines([["a", "1", "2", "3"], ["b", "4", "5", "6"], ["c", "7", "8", "9"]], xs=tuple(start for start, _, _ in names), top=122)
        caption = _Line(top=226, bottom=236, x0=72, x1=300, text=_CAPTION, size=10)
        page = _page([header, *values, caption], _RULES)
        (table, _), = _named_tables(page, _named_regions(page))
        assert table.rows == [["Reader", "Words", "Lines", "Pages"], ["a", "1", "2", "3"], ["b", "4", "5", "6"], ["c", "7", "8", "9"]]

    def test_a_name_on_two_lines(self):
        rows = [["Component", "Setting of"], [None, "the run"], *_SETTINGS[1:]]
        text = _convert(lambda canvas: _table(canvas, rows, rules=(0, 2, -1)))
        assert _tables(text) == [_SETTINGS_TABLE.replace("| Component | Setting |", "| Component | Setting of the run |")]


class TestItsRows:
    def test_a_row_that_goes_on_under_its_cells(self):
        """A row without a first cell right under another is the rest of that row's cells."""
        rows = [["Component", "Setting"], ["Implementation", "the codebase of the earlier work, extended"],
                [None, "by the changes of the later one"], ["Sampling rate", "16 kHz"],
                ["Model size", "Base; 12 layers of hidden size 768"], [(_XS[0], "Evaluation and the data it was made on")],
                ["Test set", "the clean half of the recordings"]]
        text = _convert(lambda canvas: _table(canvas, rows))
        assert _tables(text) == [
            "| Component | Setting |\n| --- | --- |\n"
            "| Implementation | the codebase of the earlier work, extended<br>by the changes of the later one |\n| Sampling rate | 16 kHz |\n"
            "| Model size | Base; 12 layers of hidden size 768 |\n| Evaluation and the data it was made on | |\n"
            "| Test set | the clean half of the recordings |"]

    @pytest.mark.parametrize(("under", "rows"), [
        (6, [["Chemistry", "First", "1"], ["", "Second", "2"], ["Physics", "First", "3"], ["", "Second", "4"]]),
        (12, [["", "First", "1"], ["Chemistry", "", ""], ["", "Second", "2"], ["Physics", "First", "3"], ["", "Second", "4"]]),
    ])
    def test_a_name_set_between_the_two_rows_it_names(self, under, rows):
        """A first cell alone half a row under another is read with that row; a whole row under it, it is a row."""
        lines = [_CAPTION_LINE, *_lines([["", "First", "1"]], xs=(80, 200, 300)), *_lines([["Chemistry"]], top=108 + under),
                 *_lines([["", "Second", "2"], ["Physics", "First", "3"], ["", "Second", "4"]], xs=(80, 200, 300), top=108 + 2 * under, pitch=16)]
        page = _page(lines, [_RULES[0], _RULES[-1]])
        assert [table.rows for table, _ in _named_tables(page, _named_regions(page))] == [rows]

    def test_rows_shaded_at_its_end_are_rows_of_it(self, monkeypatch):
        """Each cell of the shaded rows is filled, as LaTeX's colortbl does: a table with rules of its own, which the
        searches join to the rows they find over it (`_join_parts_between_rules`). It joins the table read in their place."""
        rows = [*_SETTINGS, ["Ours", "the best of both"]]
        find = pdf._find_tables
        looks: list[int] = []

        def spy(page):
            find(page)
            looks.append(len(looks))
            if len(looks) == 1:  # as where the first look joined it to rows it found, a part of the table
                page.tables = [table for table in page.tables if not table.cells]

        def draw(canvas):
            canvas.setFillGray(0.9)
            for row in range(len(rows) - 3, len(rows)):
                for x0, x1 in ((72, 196), (196, 420)):
                    canvas.rect(x0, 640 - 13 * (row + 1), x1 - x0, 13, stroke=0, fill=1)
            canvas.setFillGray(0)
            _table(canvas, rows)

        monkeypatch.setattr(pdf, "_find_tables", spy)
        assert _tables(_convert(draw)) == [f"{_SETTINGS_TABLE}\n| Ours | the best of both |"]
        assert looks == [0, 1]

    def test_a_row_without_a_first_cell_under_a_rule_is_a_row(self):
        rows = [["Name", "Value"], ["Alpha", "one"], ["", "two"], ["Gamma", "three"], ["Delta", "four"]]
        lines = [_CAPTION_LINE, *_lines(rows[:1]), *_lines(rows[1:2], top=122), *_lines(rows[2:], top=136)]
        page = _page(lines, [(102.0, 72.0, 420.0), (118.0, 72.0, 420.0), (132.0, 72.0, 420.0), (220.0, 72.0, 420.0)])
        assert [table.rows for table, _ in _named_tables(page, _named_regions(page))] == [rows]
        page = _page(lines, [(102.0, 72.0, 420.0), (118.0, 72.0, 420.0), (220.0, 72.0, 420.0)])
        assert [table.rows for table, _ in _named_tables(page, _named_regions(page))] == [
            [["Name", "Value"], ["Alpha", "one<br>two"], ["Gamma", "three"], ["Delta", "four"]]]

    def test_a_rule_over_the_last_row_alone(self):
        """It sets that row apart (a mean, a sum): the rows over it are no header, and the columns are those of them all."""
        rows = [["May", "61", "204"], ["June", "48", "231"], ["July", "55", "240"], ["August", "50", "250"]]
        lines = [_CAPTION_LINE, *_lines(rows, xs=(80, 200, 300)), *_lines([["Mean", "", "231"]], xs=(80, 200, 300), top=164)]
        page = _page(lines, [(102.0, 72.0, 420.0), (158.0, 72.0, 420.0), (220.0, 72.0, 420.0)])
        assert [table.rows for table, _ in _named_tables(page, _named_regions(page))] == [[*rows, ["Mean", "", "231"]]]

    def test_a_table_that_goes_on_over_the_page_keeps_its_columns(self):
        """The table read from its region says where its columns stand (`_Table.lines`, `_Table.spans`): its rows on the
        next page are fitted to them and take its header (`_pdf_continued_tables`)."""
        first = [["Month", "Rain", "Sun", "Wind"], [(78, "The first half of the year, as it was measured")], *_MONTHS[1:4]]
        more = [["August", "50", "250", "11"], ["September", "41", "180", "15"], ["October", "68", "140", "19"],
                ["November", "75", "90", "21"]]

        def draw(canvas):
            _table(canvas, first, xs=_MONTHS_XS, top=130)
            canvas.showPage()
            _table(canvas, more, xs=_MONTHS_XS, top=760, rules=(0, -1), caption="")

        tables = _tables(_convert(draw))
        assert tables == [
            "| Month | Rain | Sun | Wind |\n| --- | --- | --- | --- |\n| The first half of the year, as it was measured | | | |\n"
            "| May | 61 | 204 | 12 |\n| June | 48 | 231 | 9 |\n| July | 55 | 240 | 14 |",
            "| Month | Rain | Sun | Wind |\n| --- | --- | --- | --- |\n| August | 50 | 250 | 11 |\n| September | 41 | 180 | 15 |\n"
            "| October | 68 | 140 | 19 |\n| November | 75 | 90 | 21 |"]


    def test_the_title_of_a_group_of_rows_set_over_two_columns(self):
        """One piece of text alone in its row, over a gap of the other rows and over their text beside it, is no text of a
        column: the columns stay apart however many such titles there are, and the title is whole in the first cell."""
        body = [["Total", "15", "76"], ["Mean", "7.5", "38"], ["Share", "0.2", "0.8"], ["Count", "3", "9"]]
        # the first from over the names of the rows to right before the second column, the second from right after the
        # names to over the second column
        first, second = "set by hand in the old way again", "set by rule in the new way again so"
        lines = [_CAPTION_LINE, *_lines(body[:2], xs=(80, 240, 300)), *_lines([[first]], xs=(95,), top=132),
                 *_lines(body[2:], xs=(80, 240, 300), top=144), *_lines([[second]], xs=(107,), top=168)]
        page = _page(lines, [_RULES[0], _RULES[-1]])
        (table, _), = _named_tables(page, _named_regions(page))
        assert table.rows == [*body[:2], [first, "", ""], *body[2:], [second, "", ""]]

    def test_cells_written_between_the_rows_in_a_gap_of_theirs(self):
        """One piece of text alone in its row that stands in a gap of the other rows, clear of their text, is a column of
        its own: the cells of a column written a line over their rows and a line under them."""
        rows = [["1", "DA001", "20"], ["2", "DA002", "30"], ["3", "DA003", "40"]]
        lines = [_CAPTION_LINE]
        for number, row in enumerate(rows):
            top = 108 + 36 * number
            lines += [*_lines([["the tower"]], xs=(180,), top=top), *_lines([row], xs=(80, 110, 300), top=top + 12),
                      *_lines([["of the works"]], xs=(180,), top=top + 24)]
        page = _page(lines, [_RULES[0], _RULES[-1]])
        (table, _), = _named_tables(page, _named_regions(page))
        columns = list(zip(*table.rows, strict=True))
        assert [[cell for cell in column if cell] for column in (columns[0], columns[1], columns[3])] == [
            ["1", "2", "3"], ["DA001", "DA002", "DA003"], ["20", "30", "40"]]
        assert "<br>".join(filter(None, columns[2])).split("<br>") == ["the tower", "of the works"] * 3

    @pytest.mark.parametrize(("start", "end", "text", "rows"), [
        # over the middles of two columns: a row, whole in the first cell
        (80.0, 330.0, "Share of the whole 0.2 0.8", [["Mean", "7.5", "38"], ["Share of the whole 0.2 0.8", "", ""]]),
        (80.0, 262.0, "Share of the whole 0.2", [["Mean", "7.5", "38"], ["Share of the whole 0.2", "", ""]]),
        # over the middle of one: the rest of the cell above
        (236.0, 262.0, "about", [["Mean", "7.5<br>about", "38"]]),
        (236.0, 300.0, "about a half", [["Mean", "7.5<br>about a half", "38"]]),
    ])
    def test_a_line_whose_words_have_no_places(self, start, end, text, rows):
        """A line of glyphs without a code is one piece from end to end: over two columns or more it is a row, written
        whole in the first cell, and not the rest of the row above in the column where its middle is."""
        body = [["Total", "15", "76"], ["Mean", "7.5", "38"], ["Count", "3", "9"], ["Sum", "4", "7"]]
        whole = _Line(top=132.0, bottom=141.0, x0=start, x1=end, text=text, size=9)
        lines = [_CAPTION_LINE, *_lines(body[:2], xs=(80, 240, 300)), whole, *_lines(body[2:], xs=(80, 240, 300), top=144)]
        page = _page(lines, [_RULES[0], _RULES[-1]])
        (table, _), = _named_tables(page, _named_regions(page))
        assert table.rows == [body[0], *rows, *body[2:]]

    def test_the_items_of_a_list_between_two_rules(self):
        """A column of bullets and nothing else beside one of items: a list in a box, no table. Ticks beside columns of
        values are a column of a table."""
        items = [["\u2022", "the grade of the course"], ["\u2022", "the test of the first year"], ["\u2022", "the test of the second year"]]
        page = _page([_CAPTION_LINE, *_lines(items, xs=(80, 100))], [_RULES[0], _RULES[-1]])
        assert _named_tables(page, _named_regions(page)) == []
        marked = _page([_CAPTION_LINE, *_lines([["a", *items[0][1:]], *items[1:]], xs=(80, 100))], [_RULES[0], _RULES[-1]])
        assert len(_named_tables(marked, _named_regions(marked))) == 1
        titled = _page([_CAPTION_LINE, *_lines([["What the study links the test of the year with"]], xs=(80,)), *_lines(items, xs=(80, 100), top=120)],
                       [_RULES[0], _RULES[-1]])
        assert _named_tables(titled, _named_regions(titled)) == []
        assert _is_a_list([["Rain", "12"], ["Sun", "3"]]) is False and _is_a_list([["", "12"], ["", "3"]]) is False
        ticks = [["\u2713", "the grade", "12"], ["\u2713", "the first test", "40"], ["\u2713", "the second test", "48"]]
        ticked = _page([_CAPTION_LINE, *_lines(ticks, xs=(80, 100, 240))], [_RULES[0], _RULES[-1]])
        assert [table.rows for table, _ in _named_tables(ticked, _named_regions(ticked))] == [ticks]


class TestWhatIsLeftAsItWas:
    """A table the searches found whole is theirs; so is what the page does not show to be a table."""

    def test_a_table_the_searches_found_whole(self, monkeypatch):
        text, read = _read_again(monkeypatch, lambda canvas: _table(canvas, _MONTHS, xs=_MONTHS_XS))
        assert _tables(text) == [_MONTHS_TABLE]
        assert read == [0]

    @pytest.mark.parametrize(("found", "kept"), [
        ({}, True),
        ({"x1": 520.0}, False),  # it reaches past the end of the rules: it holds what stands beside the table too
        ({"rows": [["n", "x y"], ["a", "1 2"], ["b", "3 4"], ["c", "5 6"]]}, False),  # two columns in one
        ({"rows": [["n", "x y"], ["a<br>b<br>c", "1 2<br>3 4<br>5 6"]]}, False),  # three rows in one: a name and numbers for each
        ({"rows": [["n", "x y"], ["a<br>b<br>c", "one<br>two<br>three"]]}, True),  # fewer columns and fewer rows: another reading
        ({"rows": [["a", "1", "2"], ["b", "3", "4"], ["c", "5", "6"]]}, False),  # the table without its header
    ])
    def test_a_table_found_whole_is_kept_unless_it_shows_what_it_missed(self, found, kept):
        def table(*, rows=(("n", "x", "y"), ("a", "1", "2"), ("b", "3", "4"), ("c", "5", "6")), x1=300.0, top=100.0,
                  bottom=200.0) -> _Table:
            return _Table(top=top, text="", bottom=bottom, x0=80.0, x1=x1, rows=[list(row) for row in rows],
                          lines=[[_Line(top=top, bottom=top + 10, x0=80.0, x1=x1, text="n", size=9)]])

        assert _was_found_right(table(**found), table(), 72.0, 310.0) is kept

    def test_several_rows_in_one_that_the_reading_has_too(self):
        """Neither shows more than the other: the one found is kept."""
        def table() -> _Table:
            return _Table(top=100.0, text="", bottom=200.0, x0=80.0, x1=300.0, rows=[["n", "x"], ["a<br>b", "1<br>2"], ["c", "3"]])

        assert _was_found_right(table(), table(), 72.0, 310.0)

    @pytest.mark.parametrize(("name", "values", "kept"), [
        ("", ["", "", "", "", "", "5"], True),  # one value, of the last row
        ("z", ["", "", "", "", "", "5"], True),
        ("", ["", "7", "", "", "", "5"], True),  # two without a name: what stands in brackets after two names
        ("z", ["", "7", "", "", "", "5"], False),  # two under a name: a column of a table with few values in each
        ("", ["", "7", "8", "", "", "5"], True),
        ("", ["9", "7", "8", "", "", "5"], False),  # more than half of the rows
    ])
    def test_a_column_that_few_rows_fill_is_none_the_searches_missed(self, name, values, kept):
        """The table read has a column more than the one found, with as many rows: the one found is kept unless the
        column has a name and two values, or values in more than half of its rows."""
        def table(rows: list[list[str]]) -> _Table:
            return _Table(top=100.0, text="", bottom=200.0, x0=80.0, x1=300.0, rows=rows)

        found = [["n", "x", "y"], *([letter, "1", "2"] for letter in "abcdef")]
        read = [[row[0], row[1], cell, row[2]] for row, cell in zip(found, [name, *values], strict=True)]
        assert _was_found_right(table(found), table(read), 72.0, 310.0) is kept

    def test_a_column_of_a_table_of_two_rows(self):
        """Under one row every value is more than half."""
        def table(rows: list[list[str]]) -> _Table:
            return _Table(top=100.0, text="", bottom=200.0, x0=80.0, x1=300.0, rows=rows)

        found = table([["n", "x", "y"], ["a", "1", "2"]])
        assert not _was_found_right(found, table([["n", "x", "", "y"], ["a", "1", "7", "2"]]), 72.0, 310.0)
        assert _was_found_right(found, table([["n", "x", "z", "y"], ["a", "1", "", "2"]]), 72.0, 310.0)

    @pytest.mark.parametrize(("found", "joins"), [
        ([["a", "1.5", "0.72", "9"], ["b", "2.5", "0.81", "8"], ["c", "3.5", "0.64", "7"], ["d", "4.5", "0.90", "6"]], True),
        # half of its rows show the two apart: no more than a row of values and a row of their bounds under it do
        ([["a", "1.5", "0.72", "9"], ["", "\u00b1", "", ""], ["b", "2.5", "0.81", "8"], ["", "\u00b1", "", ""]], False),
        ([["a", "1.5", "0.72"], ["b", "2.5", "0.81"], ["c", "3.5", "0.64"], ["d", "4.5", "0.90"]], False),  # no column more
        ([["a", "1.5", "0.7", "2"], ["b", "2.5", "0.8", "1"], ["c", "3.5", "0.6", "4"], ["d", "4.5", "0.9", "0"]], False),  # other cells
        # letters set apart are no values: a table found as a column for each letter
        ([["a", "x", "y", "9"], ["b", "x", "y", "8"], ["c", "x", "y", "7"], ["d", "x", "y", "6"]], False),
    ])
    def test_the_table_found_is_kept_where_the_reading_joins_its_numbers(self, found, joins):
        """Names set over the gap between two columns, in rows no rule parts from the others, close the gap: the table read
        again has '1.5 0.72' in one cell. Where most rows of the one table found show the two in two cells, it is kept."""
        def table(rows: list[list[str]]) -> _Table:
            return _Table(top=120.0, text="", bottom=170.0, x0=80.0, x1=300.0, rows=rows)

        read = [["n", "x y", "z"], ["a", "1.5 0.72", "9"], ["b", "2.5 0.81", "8"], ["c", "3.5 0.64", "7"], ["d", "4.5 0.90", "6"]]
        assert _joins_numbers(table(read if "x" not in found[0] else [[row[0], "x y", row[2]] for row in read]), table(found)) is joins

    def test_names_over_the_gap_between_two_columns_of_a_table_that_was_found(self):
        """The names of two levels stand in the rows of the table, the upper ones over the gaps of the lower: read from
        its two rules the table has the values of two columns in one cell, and the one found before, of its rows of
        values alone, is kept."""
        values = [["first", "1.5", "0.72", "21.5", "0.33"], ["second", "2.5", "0.81", "22.5", "0.44"], ["third", "3.5", "0.64", "23.5", "0.55"]]
        xs = (80, 150, 190, 250, 290)
        names = [*_lines([["Layer", "Lower one", "Upper one"]], xs=(80, 152, 252), top=108), *_lines([["Metric", "L2", "Cosine", "L2", "Cosine"]], xs=xs, top=120)]
        body = _lines(values, xs=xs, top=132)
        found = _Table(top=132.0, text="", bottom=165.0, x0=80.0, x1=310.0, rows=values, lines=[[line] for line in body])
        page = _page([_CAPTION_LINE, *names, *body], [_RULES[0], _RULES[-1]])
        regions = _named_regions(page)
        page.tables.append(found)  # the searches come after the regions are noted
        assert _named_tables(page, regions) == []
        found.rows = [row[:1] + [" ".join(row[1:3]), " ".join(row[3:])] for row in values]  # it joined them too: the reading is as good
        (table, _), = _named_tables(page, regions)
        assert table.rows[-1] == ["third", "3.5 0.64", "23.5 0.55"]

    def test_a_table_that_goes_on_under_the_last_rule(self, monkeypatch):
        """Rules around the header alone, as on a page the table leaves for the next: the rows between them are no table."""
        rows = [["Month", "Rain", "Sun", "Wind"], ["of 2024", "(mm)", "(hours)", "(m/s)"], [], *_MONTHS[1:]]  # some space under the rule
        text, read = _read_again(monkeypatch, lambda canvas: _table(canvas, rows, xs=_MONTHS_XS, rules=(0, 2)))
        assert _tables(text) == [_MONTHS_TABLE.replace("| Month | Rain | Sun | Wind |", "| Month of 2024 | Rain (mm) | Sun (hours) | Wind (m/s) |")]
        assert read == [0]

    @pytest.mark.parametrize(("rows", "under", "read"), [
        (3, 2.0, 0),  # a row in two pieces right under the last rule: the three rows are a part of a larger table
        (4, 2.0, 0),
        (5, 2.0, 1),
        (3, 10.0, 1),  # further under it than the size of the text
        (3, None, 1),
    ])
    def test_a_few_rows_between_the_rules_of_a_table_that_goes_on(self, rows, under, read):
        body = [["Sampling rate", "16 kHz"], ["Model size", "Base"], ["Optimizer", "Adam"], ["Metric", "error rate"], ["Test set", "clean"]][:rows]
        last = 108.0 + 12 * rows
        lines = [_CAPTION_LINE, *_lines(body)]
        if under is not None:
            lines += _lines([["Seed", "42"]], top=last + under)
        page = _page(lines, [_RULES[0], (last, 72.0, 420.0)])
        assert len(_named_tables(page, _named_regions(page))) == read

    @pytest.mark.parametrize(("row", "top", "past"), [
        ([["Component", "Setting"]], 91.0, True),  # the names of the columns right over the first rule
        ([["Component", "Setting"]], 82.0, False),  # a line higher
        ([["Component and its setting"]], 91.0, False),  # one piece
        ([["Table 2: Component", "Setting"]], 91.0, False),  # a caption
        ([["", "", "Setting", "Kind"]], 91.0, False),  # beside the rules, not over them
        ([["Component", "Setting"]], 100.0, False),  # between the rules: a row of the region
    ])
    def test_a_row_in_pieces_right_over_the_first_rule(self, row, top, past):
        """Its lower edge is nearer to the rule than the size of the text, and its middle is over the rule."""
        inside = _lines([["Sampling rate", "16 kHz"], ["Model size", "Base"], ["Optimizer", "Adam"]])
        lines = [*_lines(row, xs=(80, 240, 500, 560), top=top), *inside]
        (_, _, _, has_rows), = _named_regions(_page([_Line(top=60, bottom=70, x0=72, x1=300, text=_CAPTION, size=10), *lines],
                                                    [_RULES[0], (146.0, 72.0, 420.0)])).regions
        assert has_rows is past

    def test_a_line_that_is_gone_is_no_row_past_the_rules(self):
        gone = _lines([["Component", "Setting"]], top=91.0)
        for line in gone:
            line.gone = True
        lines = [_Line(top=60, bottom=70, x0=72, x1=300, text=_CAPTION, size=10), *gone,
                 *_lines([["Sampling rate", "16 kHz"], ["Model size", "Base"], ["Optimizer", "Adam"]])]
        assert _named_regions(_page(lines, [_RULES[0], (146.0, 72.0, 420.0)])).regions[0][3] is False

    @pytest.mark.parametrize(("found", "goes_on"), [
        ({"bottom": 215.0}, True),  # more than the size of the text past the last rule
        ({"top": 85.0, "bottom": 190.0}, True),
        ({"bottom": 213.0}, False),
        ({"top": 87.0, "bottom": 190.0}, False),
        ({"bottom": 215.0, "x0": 200.0}, False),  # a table beside the lines of the region
        ({"bottom": 215.0, "rows": [["a", "b"]]}, False),
    ])
    def test_a_table_goes_on_when_it_holds_the_region_and_reaches_past_its_rules(self, found, goes_on):
        lines = tuple(_Line(top=100.0 + 12 * row, bottom=109.0 + 12 * row, x0=80.0, x1=180.0, text="some text", size=9) for row in range(8))
        table = _Table(**{"top": 98.0, "text": "", "bottom": 200.0, "x0": 78.0, "x1": 300.0, "rows": [["a", "b"], ["c", "d"]], **found})
        assert _goes_on_past_the_rules([table], lines, [96.0, 205.0]) is goes_on
        assert _goes_on_past_the_rules([], lines, [96.0, 205.0]) is False

    def test_a_table_that_holds_a_tenth_less_than_the_region_does_not_go_on(self):
        lines = tuple(_Line(top=100.0 + 12 * row, bottom=109.0 + 12 * row, x0=80.0, x1=180.0, text="some text!", size=9) for row in range(10))
        table = _Table(top=110.0, text="", bottom=300.0, x0=78.0, x1=300.0, rows=[["a", "b"], ["c", "d"]])  # nine lines of ten
        assert _goes_on_past_the_rules([table], lines, [96.0, 225.0]) is True
        table.top = 122.0  # eight
        assert _goes_on_past_the_rules([table], lines, [96.0, 225.0]) is False

    def test_a_table_with_rules(self, monkeypatch):
        def draw(canvas):
            bottom = _table(canvas, _MONTHS, xs=_MONTHS_XS)
            for x in (72, 155, 235, 315, 420):
                canvas.line(x, 640, x, bottom)
            for number in range(2, 5):
                canvas.line(72, 640 - 13 * number, 420, 640 - 13 * number)

        text, read = _read_again(monkeypatch, draw)
        assert _tables(text) == [_MONTHS_TABLE]
        assert read == [0]

    def test_a_table_ruled_in_part(self, monkeypatch):
        """The cells of a table with rules are not among the lines: the rows under it alone are not the named table."""
        rows = [["Alpha", "Beta"], ["Gamma", "Delta"], ["Left", "one"], ["Right", "two"], ["Middle", "three"], ["Upper", "four"]]

        def draw(canvas):
            _table(canvas, rows, rules=(0, 1, 2, -1))
            for x in (_LEFT, 196, _RIGHT):
                canvas.line(x, 640, x, 640 - 26)

        text, read = _read_again(monkeypatch, draw)
        assert _tables(text) == ["| Alpha | Beta |\n| --- | --- |\n| Gamma | Delta |"] and read == [0]

    def test_text_in_a_frame(self, monkeypatch):
        rows = [[(78, "The settings of the second run are those of the first, but for the rate, which was")],
                [(78, "halved after the first week, and for the size of the model, which was doubled then;")],
                [(78, "both changes were made at once and are told apart by the third run of the series.")],
                [(78, "No other change was made between the two.")]]
        text, read = _read_again(monkeypatch, lambda canvas: _table(canvas, rows, rules=(0, -1)))
        assert _tables(text) == [] and read == [0]

    def test_rows_and_a_paragraph_between_the_same_two_rules(self):
        """The rules frame more than the table: it is left to the searches."""
        grid = [["Alpha", "one"], ["Beta", "two"], ["Gamma", "three"], ["Delta", "four"]]
        paragraph = [["these words are the lines of the paragraph that follows the rows of it all"],
                     ["and they go on over the whole width of the rules as lines of text do here"]]
        rules = [_RULES[0], _RULES[-1]]
        page = _page([_CAPTION_LINE, *_lines(grid)], rules)
        assert [table.rows for table, _ in _named_tables(page, _named_regions(page))] == [grid]
        page = _page([_CAPTION_LINE, *_lines(grid), *_lines(paragraph, top=160)], rules)
        assert _named_tables(page, _named_regions(page)) == []

    def test_a_line_that_reaches_past_the_rules(self, monkeypatch):
        rows = [list(row) for row in _SETTINGS]
        rows[2] = ["Implementation", "the codebase of the earlier work, extended by the changes of the later one and more"]
        text, read = _read_again(monkeypatch, lambda canvas: _table(canvas, rows))
        assert _tables(text) == [] and read == [0]

    def test_a_listing_between_rules(self):
        """Code with its remarks in a column is a listing (`_pdf_code`), whatever its caption calls it."""
        code = ["x = 1          # the first", "y = 2          # the second", "z = x + y      # their sum", "print(z)       # what is shown",
                "exit(0)        # the end"]

        def draw(canvas):
            canvas.setFont("Helvetica", 10)
            canvas.drawString(72, 648, "Table 1: The words of the machine.")
            canvas.line(72, 640, 420, 640)
            canvas.setFont("Courier", 9)
            for number, line in enumerate(code):
                canvas.drawString(78, 628 - 11 * number, line)
            canvas.line(72, 628 - 11 * len(code) + 6, 420, 628 - 11 * len(code) + 6)

        text = _convert(draw)
        assert "```\n" + "\n".join(code) + "\n```" in text
        assert _tables(text) == []

    @pytest.mark.parametrize(("others", "tables"), [(29, 1), (30, 0)])
    def test_a_page_of_names_of_tables(self, others, tables):
        """A page with more than thirty names of tables and figures is a list of them, and takes long to look through."""
        def draw(canvas):
            _table(canvas, _SETTINGS)
            canvas.setFont("Helvetica", 9)
            for number in range(others):
                canvas.drawString(72, 480 - 11 * number, f"Table {number + 2}: The settings of another run")

        assert len(_tables(_convert(draw))) == tables

    def test_a_line_that_is_not_written_with_its_page(self):
        """A marked line that repeats on every page (`_Line.gone`) is no row of a table."""
        lines = [_CAPTION_LINE, *_lines([["Component", "Setting"], ["Sampling rate", "16 kHz"], ["Model size", "Base"], ["Metric", "rate"]])]
        (_, _, inside, _), = _named_regions(_page(lines, _RULES)).regions
        assert len(inside) == 8
        lines[3].gone = True
        (_, _, inside, _), = _named_regions(_page(lines, _RULES)).regions
        assert len(inside) == 7 and lines[3] not in inside

    def test_the_labels_of_a_figure(self):
        """Words in rows and columns inside a drawing the document calls a figure are its labels (`_pdf_drawings`)."""
        lines = [_CAPTION_LINE, *_lines([["Input", "Encoder"], ["Reader", "Decoder"], ["Writer", "Output"], ["Start", "End"]])]
        page = _page(lines, _RULES)
        (table, own), = _named_tables(page, _named_regions(page))
        assert table.rows == [["Input", "Encoder"], ["Reader", "Decoder"], ["Writer", "Output"], ["Start", "End"]] and len(own) == 8
        page = _page(lines, _RULES, named_figures=[(72.0, 100.0, 420.0, 222.0)])
        assert _named_tables(page, _named_regions(page)) == []

    @pytest.mark.parametrize(("pairs", "tables"), [(3, 1), (2, 0)])
    def test_rows_of_one_cell_each(self, pairs, tables):
        """Where fewer than half of the rows hold two cells the rules frame text, not a table."""
        rows = [["Sampling rate", "16 kHz"]] * pairs + [["Model size of the run"]] * (6 - pairs)
        page = _page([_CAPTION_LINE, *_lines(rows)], [_RULES[0], _RULES[-1]])
        assert len(_named_tables(page, _named_regions(page))) == tables

    @pytest.mark.parametrize(("filled", "tables"), [(2, 1), (1, 0)])
    def test_a_grid_that_is_mostly_empty(self, filled, tables):
        """Six columns of which each row fills two, never the same: a third of the cells, no table; with two more it is."""
        rows = [[f"a{row}" if row % 3 == column // 2 or (filled == 2 and row % 3 == (column // 2 + 1) % 3) else "" for column in range(6)]
                for row in range(6)]
        page = _page([_CAPTION_LINE, *_lines(rows, xs=(80, 130, 180, 230, 280, 330), pitch=16)], [_RULES[0], _RULES[-1]])
        assert len(_named_tables(page, _named_regions(page))) == tables

    @pytest.mark.parametrize(("rules", "regions"), [
        ([(102.0, 72.0, 420.0), (775.0, 72.0, 420.0)], 1),
        ([(102.0, 72.0, 420.0), (777.0, 72.0, 420.0)], 0),  # more than 0.8 of the page apart: its frame
        ([(102.0, 72.0, 420.0), (118.0, 72.0, 420.0), (777.0, 72.0, 420.0)], 1),  # a table as long as the page has a rule inside
    ])
    def test_two_rules_as_far_apart_as_the_page_is_high(self, rules, regions):
        """The rule under the running header and the one over the footer (`_pdf_banded_tables`)."""
        lines = [_CAPTION_LINE, *_lines([["Component", "Setting"]]), *_lines([["Sampling rate", "16 kHz"], ["Model size", "Base"]], top=122)]
        assert len(_named_regions(_page(lines, rules)).regions) == regions

    def test_a_page_read_as_plain_text_or_with_rules_beyond_count(self):
        lines = [_CAPTION_LINE, *_lines([["Component", "Setting"], ["Sampling rate", "16 kHz"], ["Model size", "Base"], ["Metric", "rate"]])]
        assert len(_named_regions(_page(lines, _RULES)).regions) == 1
        assert _named_regions(_page(lines, _RULES, simple=True)).regions == ()
        assert _named_regions(_page(lines, _RULES[:1])).regions == ()
        many = [(300.0 + number, 72.0, 420.0) for number in range(_RULES_MAX - len(_RULES))]
        assert len(_named_regions(_page(lines, [*_RULES, *many])).regions) == 1
        assert _named_regions(_page(lines, [*_RULES, *many, (800.0, 72.0, 420.0)])).regions == ()


class TestNameInTheMargin:
    """A journal sets a narrow table beside its name: the name in the margin, its first line at the height of the first rule."""

    _ROWS = [("Response", "29 of 35"), ("Severe complications in the first year", "1 of 29"), ("Time of the first one", ""),
             ("before 1990", "9 of 27"), ("between 1991 and 2009", "13 of 27"), ("Overall experience", ""), ("up to 20", "6 of 29"),
             ("Missing data", "none of it")]

    def _text(self, name_at: float, step: float = 16, page_rule: bool = True) -> str:
        def draw(canvas: Canvas) -> None:
            canvas.setFont("Helvetica", 10)
            canvas.drawString(72, name_at, "Table 1: Results")
            canvas.drawString(72, name_at - 12, "of the survey")
            if page_rule:
                canvas.line(72, 790, 530, 790)
            canvas.line(200, 720, 530, 720)
            for number, (name, value) in enumerate(self._ROWS):
                canvas.drawString(200, 706 - step * number, name)
                canvas.drawString(470, 706 - step * number, value)
            canvas.line(200, 700 - step * (len(self._ROWS) - 1), 530, 700 - step * (len(self._ROWS) - 1))

        return convert(_pdf(draw), "a.pdf").text

    def _is_whole(self, text: str) -> bool:
        return "| Response | 29 of 35 |" in text and all(
            f"\n| {name} | {value} |".replace("|  |", "| |") in text for name, value in self._ROWS)

    def test_the_table_beside_it_is_whole(self):
        assert self._is_whole(self._text(712))

    @pytest.mark.parametrize("name_at", [745, 670])
    def test_a_name_higher_or_lower_names_nothing(self, name_at):
        assert not self._is_whole(self._text(name_at))

    def test_the_next_name_in_the_margin_ends_the_table(self):
        """Two tables of one width, one under the other."""
        def draw(canvas: Canvas) -> None:
            canvas.setFont("Helvetica", 10)
            canvas.line(72, 790, 530, 790)
            for top, title, rows in ((705, "Table 1: Results", ("Name Mean Error", "Alpha 10.1 1.2", "Beta 12.5 1.4", "Gamma 9.4 1.1", "Delta 11.1 1.9")),
                                     (585, "Table 2: Times", ("Run First Last", "one 1.5 2.5", "two 1.7 2.9", "three 1.8 3.3"))):
                canvas.drawString(72, top - 5, title)
                for y in (top, top - 18, top - 9 - 14 * len(rows)):
                    canvas.line(200, y, 530, y)
                for number, row in enumerate(rows):
                    for x, text in zip((200, 330, 450), row.split(), strict=True):
                        canvas.drawString(x, top - 13 - 14 * number - 3 * (number > 0), text)

        text = convert(_pdf(draw), "a.pdf").text

        assert (text.index("Table 1: Results") < text.index("| Name | Mean | Error |") < text.index("| Delta | 11.1 | 1.9 |")
                < text.index("Table 2: Times") < text.index("| Run | First | Last |") < text.index("| three | 1.8 | 3.3 |"))

    def test_a_table_as_long_as_the_page(self):
        assert self._is_whole(self._text(712, 97))

    @pytest.mark.parametrize(("x0", "found"), [(60.0, True), (480.0, False)])
    def test_a_name_right_of_the_rules_is_of_another_column(self, x0, found):
        caption = _Line(top=100.0, bottom=110.0, x0=x0, x1=x0 + 80, text="Table 1: Results", size=10.0)

        assert bool(_rules_beside(caption, [(200.0, 450.0, [102.0, 300.0])])) is found

    @pytest.mark.parametrize(("tops", "found"), [
        ([102.0, 300.0], True), ([91.0, 300.0], True), ([109.0, 300.0], True), ([88.0, 300.0], False), ([112.0, 300.0], False),
        ([102.0], False), ([40.0, 102.0, 300.0], False)])  # one rule alone; a table that began over the name
    def test_the_first_rule_stands_at_the_first_line_of_the_name(self, tops, found):
        caption = _Line(top=100.0, bottom=110.0, x0=60.0, x1=140.0, text="Table 1: Results", size=10.0)

        assert bool(_rules_beside(caption, [(200.0, 450.0, tops)])) is found

    @pytest.mark.parametrize("own", [[114.0, 128.0, 200.0], [20.0, 34.0, 94.0]])  # under the name, over it
    def test_a_name_with_rules_of_its_own_does_not_take_those_of_the_other_column(self, own):
        caption = _Line(top=100.0, bottom=110.0, x0=60.0, x1=200.0, text="Table 1: Results", size=10.0)

        regions = _rules_beside(caption, [(60.0, 290.0, own), (315.0, 545.0, [102.0, 300.0])])

        assert [(left, right) for left, right, _ in regions] == [(60.0, 290.0)]

    @pytest.mark.parametrize(("rules", "frame"), [
        ([(50, 60, 540), (800, 60, 540)], True), ([(50, 60, 540), (700, 60, 540)], False),
        ([(50, 60, 540), (800, 60, 540), (40, 30, 540)], True), ([(50, 200, 540), (800, 200, 540), (40, 60, 540)], False)])
    def test_the_frame_of_the_page(self, rules, frame):
        assert _are_the_frame_of_the_page(rules, rules[0][1], [rules[0][0], rules[1][0]], 842.0) is frame


_NUMBERS = [["Method", "Score", "Time"], ["first", "0.81", "12.5"], ["second", "0.77", "30.1"], ["third", "0.93", "8.4"]]
_NUMBERS_XS = (80, 240, 340)


def _at(rows: list[list[str]], top: float) -> list[_Line]:
    return _lines(rows, xs=_NUMBERS_XS, top=top)


class TestBetweenRulesWithoutACaption:
    """A table between three rules or more, with names of columns between the first two: no caption says where it begins
    and ends, so what stands between two of the rules must be a part of a table."""

    def test_it_is_read_from_its_region(self):
        text = _convert(lambda canvas: _table(canvas, _SETTINGS, caption=""))
        assert _tables(text) == [_SETTINGS_TABLE] and _AS_LINES not in text

    def _regions(self, between: list[_Line], *rules: float, more: tuple[tuple[float, float, float], ...] = (), rows_at: float = 122.0) -> list[list[float]]:
        """The heights of the rules of each region of a page: a table between rules at 102, 118 and 160, `between` under it
        and a second table from 400 on."""
        lines = [*_at(_NUMBERS[:1], 106), *_at(_NUMBERS[1:], rows_at), *between, *_at(_NUMBERS[:1], 404), *_at(_NUMBERS[1:], 420)]
        page = _page(lines, [*((top, 72.0, 420.0) for top in (102, 118, 160, *rules, 400, 416, 460)), *more])
        return [tops for (_, _, tops), below, _, _ in _named_regions(page).regions if below is None]

    _TWO = [[102, 118, 160], [400, 416, 460]]

    @pytest.mark.parametrize("between", [
        [],  # free space
        _lines([["Words of a line that stands alone between two tables of a page"]], top=170, xs=(80,)),  # and more free space
        _lines([["One line of text under it"], ["and one more of them"]] * 9, top=164, xs=(80,)),  # rows of one piece each
        _lines([["The caption of a figure stands here", "a b"], *[["some cell", "another"]] * 18], top=164),
    ])
    def test_two_tables_on_rules_of_one_width(self, between):
        if len(between) > 20:
            between[0].text = "Figure 2: The parts."
        assert self._regions(between) == self._TWO

    @pytest.mark.parametrize(("height", "whole"), [(185.0, True), (189.0, False)])
    def test_the_free_space_a_table_may_have(self, height, whole):
        """Three sizes of its text (9pt), from the last row to the rule under it."""
        lines = [*_at(_NUMBERS[:1], 106), *_at(_NUMBERS[1:], 126)]
        page = _page(lines, [(top, 72.0, 420.0) for top in (102, 118, height)])
        assert len(_named_regions(page).regions) == whole

    def test_a_justified_paragraph_is_no_row(self):
        """Its words stand as far apart as cells, all of them alike; those of a row do not."""
        words = ["Words", "of", "a", "line", "set", "to", "the", "width"]

        def line(top: float, gaps: list[float], words: list[str] = words) -> _Line:
            at, placed = 74.0, []
            for word, gap in zip(words, [*gaps, 0.0], strict=True):
                placed.append((at, at + 5.0 * len(word), word))
                at += 5.0 * len(word) + gap
            return _Line(top=top, bottom=top + 9, x0=74, x1=placed[-1][1], text=" ".join(words), size=9, words=tuple(placed))

        def regions(gaps: list[float], words: list[str] = words) -> int:
            return len(self._regions([line(164 + 12 * row, gaps, words) for row in range(19)]))

        assert regions([28.0] * 7) == 2
        assert regions([28.0, 28.0, 28.0, 20.0, 36.0, 28.0, 28.0]) == 1
        # the space after a mark is wider in some of them
        assert regions([28.0, 28.0, 28.0, 36.0, 28.0, 28.0, 28.0], [*words[:3], "line,", *words[4:]]) == 2

    @pytest.mark.parametrize(("rules", "found"), [
        ([(250.0, 100.0, 300.0), (300.0, 100.0, 300.0)], 2),  # a table of its own stands between the two
        ([(250.0, 100.0, 300.0)], 1),  # a rule under a name
        ([(250.0, 40.0, 300.0), (300.0, 40.0, 300.0)], 1),  # of a table beside them
    ])
    def test_the_rules_of_a_table_between_them(self, rules, found):
        between = _at(_NUMBERS[1:] * 6 + _NUMBERS[1:2], 164)
        assert len(self._regions(between, more=tuple(rules))) == found

    def test_a_rule_drawn_twice(self):
        """Under the names it is one rule of the table; under the rows it is the last of one table and the first of the next."""
        rows = _at(_NUMBERS[1:] * 6 + _NUMBERS[1:2], 168)
        assert self._regions(rows, 164) == [[102, 118, 160], [164, 400, 416, 460]]
        names = [*_at(_NUMBERS[:1], 106), *_at(_NUMBERS[1:], 126)]
        assert [region[0][2] for region in _named_regions(_page(names, [(top, 72.0, 420.0) for top in (102, 118, 122, 164)])).regions] == [[102, 118, 164]]

    def test_a_region_with_a_caption_is_not_read_twice(self):
        lines = [_CAPTION_LINE, *_lines(_SETTINGS)]
        assert [below for _, below, _, _ in _named_regions(_page(lines, _RULES)).regions] == [False]

    def test_rows_past_the_rules(self):
        """The rules around the names and the first rows of a table that goes on are not the whole of its frame."""
        lines = [*_at(_NUMBERS[:1], 106), *_at(_NUMBERS[1:] * 3, 122)]
        rules = [(102.0, 72.0, 420.0), (118.0, 72.0, 420.0)]
        for last, read in ((194.0, 0), (230.0, 1)):
            page = _page(lines, [*rules, (last, 72.0, 420.0)], strokes=[], bands=[])
            assert len(_named_tables(page, _named_regions(page))) == read, last

    def test_the_bars_of_a_chart_cross_the_lines_of_its_grid(self):
        lines = [*_at(_NUMBERS[:1], 106), *_at(_NUMBERS[1:], 122)]
        rules = [(top, 72.0, 420.0) for top in (102.0, 118.0, 160.0)]
        for bands, read in (([], 1), ([(110.0, 158.0, 90.0, 120.0)], 0), ([(120.0, 158.0, 90.0, 120.0)], 1)):
            page = _page(lines, rules, strokes=[], bands=bands)
            assert len(_named_tables(page, _named_regions(page))) == read

    def test_two_tables_with_a_rule_of_both_between_them(self):
        """Each was found with its own names."""
        lines = [*_at(_NUMBERS[:1], 106), *_at(_NUMBERS[1:], 122), *_at([["Group", "Low", "High"]], 164), *_at(_NUMBERS[1:], 180)]
        rules = [(top, 72.0, 420.0) for top in (102.0, 118.0, 160.0, 218.0)]

        def found(names: list[str], top: float) -> _Table:
            return _Table(top=top, text="", bottom=top + 50, x0=80, x1=360, rows=[names, *_NUMBERS[1:]])

        for second, read in ((["Group", "Low", "High"], 0), (["fourth", "0.6", "7.5"], 1)):
            page = _page(lines, rules, strokes=[], bands=[])
            regions = _named_regions(page)
            page.tables = [found(_NUMBERS[0], 106), found(second, 164)]
            assert len(_named_tables(page, regions)) == read

    @pytest.mark.parametrize(("upright", "read"), [
        ((72.0, 102.0, 160.0), 0),  # the side of a box
        ((420.0, 130.0, 160.0), 0),
        ((230.0, 102.0, 160.0), 1),  # a line between two columns
        ((72.0, 40.0, 103.0), 1),  # over the rules
        ((72.0, 159.0, 300.0), 1),  # under them
    ])
    def test_a_vertical_line_at_an_end_of_the_rules(self, upright, read):
        lines = [*_at(_NUMBERS[:1], 106), *_at(_NUMBERS[1:], 122)]
        page = _page(lines, [(top, 72.0, 420.0) for top in (102.0, 118.0, 160.0)], strokes=[], bands=[], uprights=[upright])
        assert len(_named_tables(page, _named_regions(page))) == read

    @pytest.mark.parametrize(("others", "reach", "read"), [
        ((102.0, 118.0, 160.0), 560.0, 0),  # the other half of a form
        ((102.0, 118.0, 160.0), 420.0, 1),  # nothing that was found goes on there
        ((102.0, 160.0), 560.0, 1),
        ((110.0, 130.0, 170.0), 560.0, 1),  # at other heights: a table of its own
    ])
    def test_rules_beside_these_at_the_same_heights(self, others, reach, read):
        lines = [*_at(_NUMBERS[:1], 106), *_at(_NUMBERS[1:], 122)]
        for start, end in ((432.0, 580.0), (10.0, 60.0)):
            page = _page(lines, [*((top, 72.0, 420.0) for top in (102.0, 118.0, 160.0)), *((top, start, end) for top in others)], strokes=[], bands=[])
            regions = _named_regions(page)
            left, right = (80.0, reach) if start > 420 else (80.0 - (reach - 420.0) / 2, 420.0)
            page.tables = [_Table(top=106, text="", bottom=155, x0=left, x1=right, rows=[["a", "b"], ["c<br>d", "1<br>2"]])]
            assert len(_named_tables(page, regions)) == read, start

    def test_columns_of_text_between_rules_are_written_once(self):
        """A newsletter: three titles between two rules, a column of text under each and a rule at the foot."""
        from reportlab.lib.utils import simpleSplit

        texts = {"River": "The council met in the spring to look at the plans for the river and the old bridge. Members asked how long it would take. ",
                 "Market": "Visitors came from every part of the region and stayed for a week or more. The streets were full until late at night. ",
                 "Harvest": "Farmers expect a good harvest after the mild winter. Prices of wheat fell a little in March but have held since then. "}

        def draw(canvas):
            for y in (702, 682, 682 - 12 * 15 - 10):
                canvas.line(72, y, 520, y)
            for x, (title, text) in zip((74, 228, 382), texts.items(), strict=True):
                canvas.setFont("Helvetica-Bold", 11)
                canvas.drawString(x, 688, title)
                canvas.setFont("Helvetica", 9)
                for number, line in enumerate(simpleSplit(f"{title} begins. {text * 9}", "Helvetica", 9, 138)[:15]):
                    canvas.drawString(x, 668 - 12 * number, line)

        text = _convert(draw)
        assert [text.count(f"{title} begins.") for title in texts] == [1, 1, 1] and "| ---" not in text

    @pytest.mark.parametrize(("title", "under", "cut"), [
        (["The machines"], [["Device", "Place", "Name"]], True),  # the names of another table follow
        (["The machines"], [["fourth", "0.52", "7.1"]], False),  # a row: the title of a group
        (["The machines"], [["Device", "Place", "Name"], ["fourth", "0.52", "7.1"]], False),
        (["The machines"], [["One more line"]], False),
        (["The", "machines"], [["Device", "Place", "Name"]], False),
    ])
    def test_a_title_alone_between_two_tables(self, title, under, cut):
        rows = _at(_NUMBERS[1:], 122)
        last = 180 + 12 * len(under)
        lines = [*_at(_NUMBERS[:1], 106), *rows, *_at([title], 166), *_at(under, 182), *_at(_NUMBERS[1:], last + 4)]
        page = _page(lines, [(top, 72.0, 420.0) for top in (102, 118, 160, 178, last, last + 44)])
        assert [region[0][2] for region in _named_regions(page).regions] == (
            [[102, 118, 160], [178, last, last + 44]] if cut else [[102, 118, 160, 178, last, last + 44]])

    def test_a_title_in_a_form_with_a_rule_under_every_row(self):
        rows = [["Method", "Score", "Time"], ["first", "0.81", "12.5"], ["second", "0.77", "30.1"], ["The inspection"], ["Inside", "Physical", "None"],
                ["Outside", "Physical", "None"], ["Value", "None", "None"]]
        lines = [line for number, row in enumerate(rows) for line in _at([row], 106 + 16 * number)]
        tops = [102.0 + 16 * number for number in range(len(rows) + 1)]
        assert [region[0][2] for region in _named_regions(_page(lines, [(top, 72.0, 420.0) for top in tops])).regions] == [tops]

    def test_the_columns_of_the_page_are_still_looked_for(self, monkeypatch):
        """A page is read in columns when no caption names a table on it, whatever its rules are."""
        looked: list[int] = []
        monkeypatch.setattr(pdf, "_set_columns_apart", lambda page: looked.append(1) or [])
        _convert(lambda canvas: _table(canvas, _SETTINGS, caption=""))
        assert looked == [1]
        _convert(lambda canvas: _table(canvas, _SETTINGS))
        assert looked == [1]


class TestTheLooksOfATable:
    """`_has_names_and_rows`: what stands between three rules is a table when it has names of columns and rows of cells."""

    def _has(self, rows: list[list[str]], *, names: int = 1, named: bool = True, lines: int = 0, under: int = 0) -> bool:
        """`names`: how many rows stand over the second rule; `lines`: how many lines its names have, when they are one row
        of the table; `under`: how many rows stand between the second rule and the third (all of them by default)."""
        xs = tuple(80 + 60 * column for column in range(len(rows[0])))
        top = [["Name"] * len(xs)] * lines or rows[:names]
        own = [*_lines(top, xs=xs), *_lines(rows[names:], xs=xs, top=108 + 12 * len(top))]
        second = 106.5 + 12 * len(top)
        last = 120.0 + 12 * len(own)
        return _has_names_and_rows(_Table(top=100, text="", bottom=last, x0=80, x1=400, rows=rows), tuple(own),
                                   [100.0, second, second + 12 * under if under else last, last][:4 if under else 3], named)

    _ROWS = [["a", "1", "2"], ["b", "3", "4"], ["c", "5", "6"], ["d", "7", "8"]]

    def test_names_over_rows(self):
        assert self._has([["Method", "Score", "Time"], *self._ROWS])
        assert not self._has([["Method", "Score", "Time"], self._ROWS[0]])  # one row
        assert not self._has([["10", "20", "30"], *self._ROWS])  # no names
        assert not self._has([["Method", "", ""], *self._ROWS])  # one
        rows = [["Method", "Score"], ["a", "1"], ["b", "2"]]
        table = _Table(top=100, text="", bottom=150, x0=80, x1=400, rows=rows)
        assert not _has_names_and_rows(table, tuple(_lines(rows)), [100.0, 160.0], True)  # all of it between two rules

    def test_names_on_several_lines(self):
        rows = [["Method", "Score", "Time"], *self._ROWS]
        assert self._has(rows, lines=6) and not self._has(rows, lines=7)
        assert self._has([["Kind", "Low", "High"]] * 3 + self._ROWS, names=3)
        assert not self._has([["Kind", "Low", "High"]] * 4 + self._ROWS, names=4)  # rows with a rule under the fourth

    def test_names_that_are_not_the_header(self):
        """Rows over the second rule that were not read as the header name the columns when one of them has a cell in each."""
        rows = [["", "Group", "", "Range"], ["Method", "", "", ""], ["", "20", "50", "90"], *[[*row, "9"] for row in self._ROWS]]
        assert self._has(rows, names=3, named=False)
        rows[2] = ["", "20", "", "90"]
        assert not self._has(rows, names=3, named=False)

    def test_the_last_row_of_the_table_above(self):
        names = ["Method", "Score", "Time"]
        assert not self._has([["Total", "all of them", ""], names, *self._ROWS], under=1)
        assert self._has([["Total", "all of them", ""], names, *self._ROWS], under=2)
        assert self._has([["", "all of them", ""], names, *self._ROWS], under=1, named=True) is False  # one name of three
        assert self._has([["", "Low", "High"], names, *self._ROWS], under=1)  # the names of groups

    def test_the_labels_of_a_chart(self):
        rows = [["one", "two", "three"], ["96", "99", "98 96"], ["88", "89", "94"], ["70", "71", "72"]]
        assert self._has(rows)
        rows[2][2] = "94 92"
        assert not self._has(rows)

    def test_a_list_of_contents(self):
        rows = [["Contents", "4"], ["Framework", "6"], ["Administration", "11"]]
        assert not self._has(rows)
        assert self._has([["Contents", "Page"], *rows[1:]]) and self._has([["Contents", "9"], *rows[1:]])

    def test_a_first_column_without_a_name(self):
        rows = [["", "Number"], ["Sentences", "9634"], ["Tokens", "8050"]]
        assert self._has(rows)
        assert not self._has([["Number", ""], *rows[1:]])
        assert not self._has([["", "Number"], ["Sentences", "many"], ["Tokens", "more"]])
        assert not self._has([["", "Number"], ["Words", ""], *rows[1:], ["Lines", "70"]])  # a row without a value

    def test_rows_that_are_mostly_empty(self):
        rows = [["Method", "Score", "Time"], ["a", "", ""], ["b", "1", "2"], ["c", "", ""], ["d", "3", "4"], ["e", "5", "6"]]
        assert self._has(rows)
        rows[2] = ["b", "", ""]
        assert not self._has(rows)

    def test_names_that_stand_for_several_rows(self):
        """`\\multirow`: each name once, in the middle of its rows; the second column names every row, and the others hold values."""
        def rows(first: int, text: str = "1", second: str = "kind") -> list[list[str]]:
            return [["Set", "Kind", "Score"], *[["name" if row < first else "", second if row else "kind", text] for row in range(8)]]

        assert self._has(rows(2))
        assert not self._has(rows(1))  # one name for eight rows
        assert not self._has(rows(2, text="word"))
        assert not self._has(rows(2, second=""))
        wide = [[*row, *row[2:], *row[2:]] for row in rows(2)]
        assert self._has(wide)
        wide[3][1] = ""  # a row of values without a name in the second column
        assert not self._has(wide)
        assert not self._has([["Set", "", "Score"], *rows(2)[1:]])


class TestTablesFoundBesideIt:
    """What the searches found elsewhere is kept when the page is looked at again: with lines gone they may not find it."""

    def test_which_tables_are_kept(self):
        def table(**more: object) -> _Table:
            return _Table(**{"top": 300.0, "text": "", "bottom": 350.0, "x0": 80.0, "x1": 300.0, "rows": [["a", "b"]], **more})

        lines = _lines([["a", "b"], ["c", "d"]], top=310)
        before, beside, drawn = table(), table(), table(cells=((80.0, 300.0, 300.0, 350.0),))
        over = table(top=120.0, bottom=150.0)
        page = _page([lines[0]], [], tables=[before, beside, drawn, over])
        kept, own = _found_beside(page, [before], lines, [tuple(_lines(_SETTINGS))])
        assert [found is beside for found in kept] == [True]
        assert own == {id(line) for line in lines[1:]}  # the first is still on the page: no cell of the table

    def test_the_lines_of_a_cell_that_reach_past_the_box_of_the_table(self):
        """The box of a last row with a cell of two lines may be that of its middle."""
        lines = _lines([["a", "b"], ["c", "d"], ["of two", ""]], top=310)
        last = _Line(top=322.0, bottom=331.0, x0=80.0, x1=120.0, text="c of two", size=9, joined=(lines[2], lines[4]))
        found = _Table(top=310.0, text="", bottom=331.0, x0=80.0, x1=300.0, rows=[["a", "b"], ["c of two", "d"]], lines=[lines[:2], [last, lines[3]]])
        _, own = _found_beside(_page([], [], tables=[found]), [], lines, [tuple(_lines(_SETTINGS))])
        assert own == {id(line) for line in lines}

    def test_a_table_the_second_look_does_not_find(self, monkeypatch):
        find, looks = pdf._find_tables, []

        def once(page):
            looks.append(1)
            if len(looks) == 1:
                find(page)

        def draw(canvas):
            bottom = _table(canvas, _SETTINGS)
            canvas.setFont("Helvetica", 9)
            for number, row in enumerate(_MONTHS):
                for x, cell in zip(_MONTHS_XS, row, strict=True):
                    canvas.drawString(x, bottom - 60 - 13 * number, cell)

        monkeypatch.setattr(pdf, "_find_tables", once)
        text = _convert(draw)
        assert len(looks) == 2 and _tables(text) == [_SETTINGS_TABLE, _MONTHS_TABLE]
        assert all(text.count(month) == 1 for month in ("June", "August"))


class TestCellsThatGoOnUnderTheirText:
    """The lines of a row with two long cells or more have no first cell, or the rest of it: no space tells them from rows."""

    _COLUMNS = [(74.0, 150.0), (150.0, 260.0), (260.0, 420.0)]
    _ENDS = [140.0, 250.0, 410.0]

    def _goes_on(self, upper: list[str], lower: list[str], ends: list[float] | None = None) -> bool:
        xs = (80, 160, 270)
        return _had_no_room_above(_lines([upper], xs=xs), _lines([lower], xs=xs), self._COLUMNS, ends or self._ENDS, 9.0)

    @pytest.mark.parametrize(("lower", "goes_on"), [
        (["", "structure", "in that row by one"], True),
        (["", "structure", "Only the first"], True),  # a sentence begins on the line
        (["", "Structure", "Only the first"], False),
        (["goes", "structure", ""], True),
        (["Goes", "structure", ""], False),
        (["goes", "Structure", ""], False),
        (["goes", "structure", "in that row by one"], False),  # a row of its own: it fills every column
    ])
    def test_they_begin_with_small_letters(self, lower, goes_on):
        assert self._goes_on(["the label", "Row and the column", "In one row a long label is cut"], lower, [110.0, 245.0, 405.0]) is goes_on

    def test_the_name_over_it_is_more_than_a_word(self):
        """A dictionary of data: a name of one word, in small letters, and what it means, in each row."""
        upper, lower = ["weight", "Row and the column", "In one row a long label is cut"], ["height", "structure", ""]
        assert not self._goes_on(upper, lower, [110.0, 245.0, 405.0])
        assert self._goes_on(["the weight", *upper[1:]], lower, [125.0, 245.0, 405.0])

    def test_the_rest_of_a_name_alone(self):
        upper = ["How is it to", "Row and the column", "In one row a long label is cut"]
        assert self._goes_on(upper, ["the set go on", "", ""], [145.0, 245.0, 405.0])
        assert not self._goes_on(upper, ["the set go on", "", ""], [155.0, 245.0, 405.0])  # there was room for it

    def test_names_in_small_letters_and_what_they_mean(self):
        rows = [["feature", "meaning"], ["about the building itself and what belongs to it", ""], ["number of rooms", "total number of rooms in the house"],
                ["number of floors", "total number of floors in the house"], ["about the plot and the street that it stands on", ""],
                ["area of the garden", "surface of the garden behind the house"], ["width of the street", "distance between the two sides of it"]]
        for caption in ("", _CAPTION):
            text = _convert(lambda canvas, caption=caption: _table(canvas, rows, xs=(78, 200), pitch=12, caption=caption))
            assert all(f"| {name} | {meaning} |".replace("|  |", "| |") in text for name, meaning in rows), caption

    def test_there_was_no_room_for_their_first_word(self):
        upper, lower = ["the label", "Row and the column", "In one row a long label is cut"], ["", "structure", "in that row by one"]
        assert self._goes_on(upper, lower, [140.0, 250.0, 410.0])
        assert not self._goes_on(upper, lower, [140.0, 320.0, 410.0])
        assert not self._goes_on(["the label", "", upper[2]], lower, [140.0, 250.0, 410.0])  # under no text

    def test_one_of_the_cells_is_long(self):
        assert not self._goes_on(["the label", "Row", "In one row"], ["", "structure", "in that row by one"], [140.0, 175.0, 320.0])

    def test_in_a_table(self):
        rows = [["Kind", "Group", "What it is"], ["One cell cut in two", "Row and column", "In one row a long label is cut in two cells, pushing each"],
                ["", "structure", "value of that row one column to the right of its own"], ["Values left out", "Values", "A few cells are empty"]]
        text = _convert(lambda canvas: _table(canvas, rows, xs=(78, 180, 275), right=530, pitch=10))
        assert ("| One cell cut in two | Row and column structure | In one row a long label is cut in two cells, pushing each "
                "value of that row one column to the right of its own |") in text


class TestTheEndOfALongCell:
    """The last words of the longest cells stand in a stretch where next to no other row has text: no column of their own."""

    def _edges(self, plain: int, strays: list[tuple[float, float, str]], names: tuple = ()) -> list[float]:
        rows = [[(80.0, 100.0, "a"), (160.0, 190.0, "b")]] * plain + [[(80.0, 110.0, "a longer"), stray, (160.0, 190.0, "b")] for stray in strays]
        return _without_lone_cells([74.0, 111.0, 135.0, 196.0], set(), rows, names, 9.0)

    def test_a_few_rows_of_many(self):
        near = (113.0, 125.0, "end")
        assert self._edges(40, [near, near]) == [74.0, 135.0, 196.0]  # 2 of 42
        assert self._edges(20, [near, near]) == [74.0, 111.0, 135.0, 196.0]  # of 22: more than 6 %
        assert self._edges(40, [near, (119.0, 131.0, "far")]) == [74.0, 111.0, 135.0, 196.0]  # further off than a space

    def test_a_name_over_a_group_of_columns_is_not_its_name(self):
        stray = (114.0, 128.0, "end")
        assert self._edges(4, [stray], ((112.0, 134.0, "Name"),)) == [74.0, 111.0, 135.0, 196.0]
        assert self._edges(4, [stray], ((90.0, 156.0, "A group"),)) == [74.0, 135.0, 196.0]
        # a name wider than its column, over one value in the middle of it
        assert self._edges(4, [(121.0, 125.0, "*")], ((105.0, 141.0, "Significance"),)) == [74.0, 111.0, 135.0, 196.0]
        assert self._edges(4, [(121.0, 125.0, "*")]) == [74.0, 135.0, 196.0]  # without a name it is the end of a cell
