"""Tables of web pages printed to PDF: the cells of every other row are filled, the rows between them have nothing drawn around their cells, a
frame stands around the table, and the whole table is drawn on every page it stands on, clipped to the space of the text."""

import io
import re
from types import SimpleNamespace

import pdfplumber
import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert
from opendockit.extractors import _pdf_ruled_tables, _pdf_striped_tables


_WIDTH, _HEIGHT = 595, 842
_ROW = 18
_COLUMNS = (74, 250, 380, 522)
_NAMES = ["Investigation", "Value", "Reference"]
_ROWS = [["Haemoglobin", "8.9 g/dL", "13 to 17"], ["Platelets", "1.8 lakhs", "1.5 to 4.5"], ["Sodium", "130 meq/L", "137 to 145"],
         ["Potassium", "4.3 meq/L", "3.5 to 5"], ["Chloride", "90 meq/L", "96 to 106"], ["Urea", "31 mg/dL", "17 to 43"], ["Albumin", "3.7 g/dL", "3.5 to 5"]]
_WIDE = ["A sentence that is as long as two of the columns are wide", None, "137 to 145"]
_TEETH = [["Tooth", "Side", "Sound", "Carious", "Total"], *[[f"Molar {n}", f"side {n}", f"1{n}.5", f"2{n}.5", f"3{n}.5"] for n in range(1, 12)]]
_FIVE = (74, 160, 250, 340, 430, 522)


def _text(pdf, x, top, text):
    pdf.setFillGray(0)
    pdf.drawString(x, _HEIGHT - top - 12, text)


def _box(pdf, x0, top, x1, bottom, *, gray=0.976, space=1.0):
    pdf.setFillGray(gray)
    pdf.rect(x0 + space / 2, _HEIGHT - bottom + space / 2, x1 - x0 - space, bottom - top - space, stroke=0, fill=1)


def _draw(pdf, rows, top, *, columns=_COLUMNS, over=None, space=1.0, frames=(8, 1.2), note="", part=None, middle=True, bold=True, filled=lambda row, column: row % 2 == 0):
    """`rows` with the cells `filled` says, the first and every second row, from `top` on; `over` gives (row, column) -> (rows, columns) of a merged cell,
    None as the text of a place that another cell covers, with its text at its middle or in its first row; the first row is bold. `part` is the first row on this page and the first one after it: the frames go
    around all rows, wherever they are."""
    over = over or {}
    bottom = top + _ROW * len(rows)
    for away in frames:
        x0, x1, y0, y1 = columns[0] - away, columns[-1] + away, top - away, bottom + away + (20 if note and away > 2 else 0)
        for side in ((x0, y0, x1, y0 + 0.6), (x0, y1 - 0.6, x1, y1), (x0, y0, x0 + 0.6, y1), (x1 - 0.6, y0, x1, y1)):
            _box(pdf, *side, gray=0.87, space=0)
    for number, row in list(enumerate(rows))[slice(*part or (None,))]:
        for column, text in enumerate(row):
            if text is None:
                continue
            down, across = over.get((number, column), (1, 1))
            y = top + _ROW * number
            if filled(number, column):
                _box(pdf, columns[column], y, columns[column + across], y + _ROW * down, space=space)
            if number == 0 and bold:
                pdf.setFont("Helvetica-Bold", 9)
            _text(pdf, columns[column] + 5, y + _ROW * (down - 1) / 2 * middle, text)
            pdf.setFont("Helvetica", 9)
    if note:
        _text(pdf, columns[0] + 5, bottom + 4, note)


def _pdf(*pages):
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(_WIDTH, _HEIGHT))
    for draw in pages:
        pdf.setFont("Helvetica", 9)
        draw(pdf)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _read(*pages):
    return convert(_pdf(*pages), "a.pdf", ConvertOptions(page_markers=False)).text


def _row(cells):
    return "| " + " | ".join(cells) + " |"


class TestRowsBetweenFilledOnes:
    def test_every_row_has_its_cells_and_the_frame_none(self):
        text = _read(lambda pdf: _draw(pdf, [_NAMES, *_ROWS], 100))
        assert "\n".join([_row(_NAMES), _row(["---"] * 3), *map(_row, _ROWS)]) in text

    def test_a_table_with_one_frame(self):
        text = _read(lambda pdf: _draw(pdf, [_NAMES, *_ROWS], 100, frames=(1.2,)))
        assert all(_row(row) in text for row in _ROWS[1::2])

    def test_a_note_in_the_frame_is_no_row(self):
        text = _read(lambda pdf: _draw(pdf, [_NAMES, *_ROWS], 100, note="Values of the first day in the ward, measured before the treatment began"))
        assert all(_row(row) in text for row in _ROWS)
        assert "\nValues of the first day in the ward, measured before the treatment began" in text

    def test_a_filled_cell_over_several_rows(self):
        rows = [_NAMES, *_ROWS]
        rows[2], rows[3], rows[4] = ["Salts", "1.8 lakhs", "1.5 to 4.5"], [None, *_ROWS[2][1:]], [None, *_ROWS[3][1:]]
        text = _read(lambda pdf: _draw(pdf, rows, 100, over={(2, 0): (3, 1)}))
        assert "| Salts | 130 meq/L | 137 to 145 |" in text and "| Salts | 4.3 meq/L | 3.5 to 5 |" in text

    @pytest.mark.parametrize("cells", [[(1, 0, 4), (5, 0, 4)], [(1, 0, 3), (1, 1, 3)], [(3, 0, 2), (3, 4, 2)]])
    def test_cells_over_several_rows_that_begin_in_one_that_is_not_filled(self, cells):
        """(row, column, rows). Nothing is drawn around such a cell, and the filled cells beside it are a table of their own."""
        rows, filled_down = [list(row) for row in _TEETH], [list(row) for row in _TEETH]
        for first, column, count in cells:
            for row in range(first + 1, first + count):
                rows[row][column], filled_down[row][column] = None, _TEETH[first][column]
        text = _read(lambda pdf: _draw(pdf, rows, 100, columns=_FIVE, over={(row, column): (count, 1) for row, column, count in cells}))
        assert "\n".join(map(_row, filled_down[1:])) in text

    def test_text_over_two_columns_of_a_row_that_is_not_filled_is_one_cell(self):
        rows = [_NAMES, *_ROWS]
        rows[3] = _WIDE
        text = _read(lambda pdf: _draw(pdf, rows, 100))
        assert '<td colspan="2">A sentence that is as long as two of the columns are wide</td><td>137 to 145</td>' in text


class TestOverPages:
    @staticmethod
    def _pages(rows, *, cut=7, running=False, second=None, clip=36, **kept):
        """The table on two pages: the first `cut` rows at the foot of the first one, and the others from the head of the next one on."""
        def page(number, top, part):
            def draw(pdf):
                pdf.saveState()
                if clip:
                    path = pdf.beginPath()
                    path.rect(28, clip, _WIDTH - 56, _HEIGHT - 2 * clip)
                    pdf.clipPath(path, stroke=0, fill=0)
                _draw(pdf, second or rows if number == 2 else rows, top, part=part, **kept)
                pdf.restoreState()
                if running:
                    _text(pdf, 30, 810, f"2024 Keeper et al. A journal of hives and of honey, volume 16, page {number}, and the number of the whole article")
            return draw
        return page(1, 805 - _ROW * cut, (0, cut)), page(2, 60 - _ROW * cut, (cut, None))

    _HIVES = [_NAMES, *[[f"Hive {number}", f"{number} kg", f"{number} m"] for number in range(1, 21)]]

    @pytest.mark.parametrize("clip", [36, None])
    def test_the_names_of_the_columns_are_carried(self, clip):
        text = _read(*self._pages(self._HIVES, clip=clip))
        assert text.count(_row(_NAMES)) == 2
        assert "\n".join([_row(_NAMES), _row(["---"] * 3), _row(self._HIVES[7])]) in text
        assert all(text.count(_row(row)) == 1 for row in self._HIVES[1:])

    def test_names_of_columns_that_come_again_as_values_are_carried(self):
        """What is written in the cells need not tell that the tables belong together: the frame does."""
        rows = [["Hive", "Moved"], *[[f"Hive {number}", "Moved" if number % 3 else "Hive"] for number in range(1, 21)]]
        assert _read(*self._pages(rows, columns=(74, 300, 522))).count("| Hive | Moved |") == 2

    @pytest.mark.parametrize("rows", [
        [["Name", "Ada Keeper"], ["Town", "Hiveham"], *[[f"Field {letter}", f"what {letter} is"] for letter in "abcdefghijklm"]],
        [["Ada", "Hiveham", "Wax"], *[[f"Person {letter}", town, "Honey"] for letter, town in zip("abcdefghijklm", ["Combton", "Hiveham"] * 7, strict=False)]]])
    def test_the_first_row_of_a_form_or_a_table_without_names_is_no_header(self, rows):
        text = _read(*self._pages(rows, columns=(74, 300, 522) if len(rows[0]) == 2 else _COLUMNS, bold=False))
        assert text.count(_row(rows[0])) == 1

    @pytest.mark.parametrize(("cells", "expected"), [
        ([("B", 6), ("B", 7), ("B", 4)], True),
        ([("B", 6), ("B", 7), ("BBBBR", 1)], True),  # a mark behind a name
        ([("B", 19), ("R", 2), ("B", 4)], False),  # 'Registration number | 12'
        ([("R", 6), ("R", 7), ("R", 4)], False)])
    def test_names_are_told_by_the_font_of_every_cell(self, cells, expected):
        def text(fonts, column, top):
            return [{"text": "x", "fontname": font, "x0": 100 * column + 4 * at, "x1": 100 * column + 4 * at + 4, "top": top, "bottom": top + 8}
                    for at, font in enumerate(fonts)]
        page = SimpleNamespace(objects={}, chars=[
            *(char for column, (fonts, times) in enumerate(cells) for char in text(fonts * times, column, 105)), *text("R" * 40, 0, 125)])
        boxes = [(100 * column, top, 100 * column + 100, top + 20) for top in (100, 120) for column in range(3)]
        table = SimpleNamespace(cells=boxes, x0=0, top=100, x1=300, bottom=140)
        assert _pdf_striped_tables._has_names_in_their_font(page, table) is expected

    def test_names_that_come_again_are_not_written_twice(self):
        rows = [_NAMES, *self._HIVES[1:7], ["Investigation (cont.)", *_NAMES[1:]], *self._HIVES[8:]]
        assert _row(_NAMES) not in _read(*self._pages(rows)).partition("cont.")[0].splitlines()[1:]

    def test_a_page_beside_one_cell_over_all_its_rows(self):
        """No cell of the first or the last column is filled there: the frame tells that there is one."""
        grid = [160, 250, 340], [100, 120, 140], [[1, 2], [0, 0]]
        sides = _pdf_striped_tables._with_the_side_columns
        assert sides((66, 92, 348, 150), *grid) == ([74, *grid[0]], grid[1], [[0, 1, 2], [0, 0, 0]])
        assert sides((152, 92, 440, 150), *grid) == ([*grid[0], 432], grid[1], [[1, 2, 0], [0, 0, 0]])
        assert sides((152, 92, 348, 150), *grid) == grid
        assert sides((40, 92, 440, 150), *grid) == grid

    @pytest.mark.parametrize(("clip", "columns"), [(36, 5), (None, 5), (0, 4)])
    def test_the_column_is_looked_for_where_the_table_comes_from_the_page_before(self, clip, columns):
        """`clip` 0: the same rows in a frame that begins on the page."""
        rows = [list(row) for row in _TEETH]
        for row in range(4, 12):
            rows[row][0] = None
        if clip == 0:
            data = _pdf(lambda pdf: _draw(pdf, [[None, *row[1:]] for row in _TEETH[:4]], 100, columns=_FIVE))
        else:
            data = _pdf(*self._pages(rows, cut=8, columns=_FIVE, over={(3, 0): (9, 1)}, clip=clip))
        with pdfplumber.open(io.BytesIO(data)) as document:
            page = document.pages[-1]
            frame = SimpleNamespace(bbox=(66, 92, 530, 180) if clip == 0 else (66, 40, 530, 140), cells=[])
            found = _pdf_striped_tables._with_the_rows_between_filled_ones(page, frame)
            assert len(found.columns) == columns

    @pytest.mark.parametrize("frames", [(8, 1.2), (8,), (1.2,)])
    def test_a_box_wider_than_its_table_makes_no_column(self, frames):
        def draw(pdf):
            for side in ((66, 90, 530, 90.6), (66, 330, 530, 330.6), (66, 90, 66.6, 330.6), (529.4, 90, 530, 330.6)):
                _box(pdf, *side, gray=0.5, space=0)
            _draw(pdf, _TEETH, 100, columns=(74, 130, 180, 230, 280, 340), frames=frames)
        assert "\n".join(map(_row, _TEETH[1:])) in _read(draw)

    @pytest.mark.parametrize("columns", [_COLUMNS[:3], (74, 522), (74, 160, 340, 430, 522), (74, 160, 200, 250, 300, 430, 522)])
    def test_a_next_page_with_other_columns_is_read_as_it_is(self, columns):
        """Fewer or more of them than on the page before: the names are not those of its columns."""
        rows = [[f"r{row}c{column}" for column in range(len(columns) - 1)] for row in range(20)]
        first, _ = self._pages(self._HIVES)
        _, second = self._pages(rows, columns=columns)
        text = _read(first, second)
        assert text.count("Investigation") == 1
        assert all(f"r{row}c0" in text for row in range(7, 20))

    def test_values_are_no_names(self):
        rows = [["Hive 0", "12", "14"], *self._HIVES[1:]]
        assert _read(*self._pages(rows)).count("| Hive 0 | 12 | 14 |") == 1

    def test_a_table_that_ends_on_its_page_gives_no_names(self):
        rows = [["Hive", "Moved"], *[[f"Hive {number}", "Moved" if number % 3 else "Hive"] for number in range(1, 21)]]
        text = _read(lambda pdf: _draw(pdf, rows[:7], 805 - _ROW * 7, columns=(74, 300, 522)),
                     lambda pdf: _draw(pdf, rows[7:], 60, columns=(74, 300, 522)))
        assert text.count("| Hive | Moved |") == 1

    @pytest.mark.parametrize("cut", [6, 7, 8, 9])
    def test_the_first_and_the_last_row_of_a_page_need_not_be_filled(self, cut):
        """Nothing is drawn around such a row but the frame, which goes on: how far its text goes tells where it ends."""
        rows, wide = [list(row) for row in self._HIVES], cut if cut % 2 else cut - 1
        rows[wide] = _WIDE
        text = _read(*self._pages(rows, cut=cut)).replace("<td>", "| ").replace("</td>", " ").replace("</tr>", "|")
        for row in rows[1:wide] + rows[wide + 1:]:
            assert text.count(_row(row)) == 1, row
        assert re.search(r"(\| |<td colspan=\"2\">)A sentence that is as long as two of the columns are wide ?(\| )?\| 137 to 145 \|", text)

    @pytest.mark.parametrize("under", [True, False])
    def test_a_box_around_the_whole_text_does_not_make_two_tables_one(self, under):
        """The box goes on past the page, and the table in it ends: a line stands under it, or over the one of the next page."""
        towns = [["Town", "Mayor", "River"], ["Abbeyton", "A. Keeper", "Avon"], ["Bridgeton", "B. Keeper", "Brent"], ["Carlton", "C. Keeper", "Cam"]]

        def page(rows, top, line):
            def draw(pdf):
                pdf.saveState()
                path = pdf.beginPath()
                path.rect(28, 36, _WIDTH - 56, _HEIGHT - 72)
                pdf.clipPath(path, stroke=0, fill=0)
                for x in (66, 529.4):
                    _box(pdf, x, -500, x + 0.6, 1400, gray=0.5, space=0)
                _draw(pdf, rows, top, frames=(1.2,))
                pdf.restoreState()
                if line:
                    _text(pdf, 80, line, "A line of text that belongs to neither")
            return draw
        text = _read(page(self._HIVES[:8], 500, 700 if under else 0), page(towns, 200, 0 if under else 150))
        assert text.count(_row(_NAMES)) == 1
        assert _row(towns[0]) + "\n" + _row(["---"] * 3) in text

    def test_the_running_line_under_a_filled_row_that_goes_on_is_no_part_of_it(self):
        """The cells of the last row are drawn under it, on the page but past the clip."""
        rows = self._HIVES[:7] + [[None] * 3] * 2 + self._HIVES[9:]

        def draw(pdf):
            pdf.saveState()
            path = pdf.beginPath()
            path.rect(28, 70, _WIDTH - 56, _HEIGHT - 140)
            pdf.clipPath(path, stroke=0, fill=0)
            _draw(pdf, rows, 750 - 6 * _ROW, part=(0, 9), middle=False, over={(6, column): (3, 1) for column in range(3)})
            pdf.restoreState()
            _text(pdf, 200, 785, "12 of 14")
        text = _read(draw)
        assert _row(self._HIVES[6]) in text
        assert not [line for line in text.splitlines() if "12 of 14" in line and "|" in line]

    def test_the_running_line_under_the_last_row_is_no_part_of_it(self):
        text = _read(*self._pages(self._HIVES, running=True))
        assert all(text.count(_row(row)) == 1 for row in self._HIVES[1:])
        assert not any("Keeper" in line and line.startswith("|") for line in text.split("\n"))


class TestOtherFilledBoxes:
    """What is drawn another way is read as without this step."""

    _ROWS = [_NAMES, *_ROWS[:2], _WIDE, *_ROWS[3:]]

    @staticmethod
    def _is_left(monkeypatch, draw):
        text = _read(draw)
        with monkeypatch.context() as patch:
            patch.setattr(_pdf_ruled_tables, "_striped_tables", lambda page, tables, left_out: tables)
            return text == _read(draw)

    def test_the_step_changes_the_table_of_these_tests(self, monkeypatch):
        assert not self._is_left(monkeypatch, lambda pdf: _draw(pdf, self._ROWS, 100))

    @pytest.mark.parametrize("words", ["in each of the towns of the year", "of all of the hives that were looked at in the year"])
    def test_a_title_over_all_columns_is_not_cut_between_two_words(self, words):
        for shift in range(1, 9):
            title = "Values " + "x" * shift + " that were measured " + words
            text = _read(lambda pdf, title=title: _draw(pdf, [*_TEETH[:3], [title, *[None] * 4], *_TEETH[4:]], 100, columns=_FIVE))
            assert title in text

    def test_filled_cells_that_touch_each_other(self, monkeypatch):
        assert self._is_left(monkeypatch, lambda pdf: _draw(pdf, self._ROWS, 100, space=0.0))

    def test_filled_fields_beside_their_names(self, monkeypatch):
        names = ("Name of the firm", "Where it stands", "Its last owner", "Street and town", "Telephone", "Day of birth")
        assert self._is_left(monkeypatch, lambda pdf: _draw(pdf, [[name, "", ""] for name in names], 100, filled=lambda row, column: row % 2 == 0 and column))

    def test_text_beside_the_filled_cells_is_not_lost(self, monkeypatch):
        def draw(pdf):
            _draw(pdf, [_NAMES, *_ROWS], 100, frames=(60, 1.2))
            for number in range(8):
                _text(pdf, 20, 100 + _ROW * number, f"Day {number}")
        text = _read(draw)
        assert all(f"Day {number}" in text for number in range(8))

    def test_rows_filled_in_part_each_in_other_columns(self, monkeypatch):
        """No row is filled from one side to the other: the boxes are no stripes."""
        assert self._is_left(monkeypatch, lambda pdf: _draw(pdf, _TEETH, 100, columns=_FIVE, filled=lambda row, column: row % 2 == 0 and (
            column < 3 if row % 4 else column >= 2)))

    @pytest.mark.parametrize("under", [False, True])
    def test_a_line_in_the_box_of_the_table_that_is_no_row(self, monkeypatch, under):
        """A box around the rows and a line over or under them: the line is not lost, and under them it is not put in the cells of a row."""
        def draw(pdf):
            top = 100 if under else 120
            _draw(pdf, _TEETH, top, columns=_FIVE, frames=())
            upper, lower = (99, 345) if under else (100, 337)
            for side in ((73, upper, 523, upper + 0.6), (73, lower, 523, lower + 0.6), (73, upper, 73.6, lower), (522.4, upper, 523, lower)):
                _box(pdf, *side, gray=0.5, space=0)
            _text(pdf, 80, 324 if under else 102, "Teeth of the first year in all of the towns")
        text = _read(draw)
        assert "Teeth of the first year in all of the towns" in text
        assert self._is_left(monkeypatch, draw)


def _page(rects=(), edges=(), cut_off=()):
    """What the step asks of a page: its filled boxes (left, top, right, bottom), its upright lines (x, top, bottom), and the boxes that were
    cut to its clip, as they were drawn and as they are seen, in the coordinates of pdfminer."""
    return SimpleNamespace(
        objects={}, bbox=(0, 0, _WIDTH, _HEIGHT), height=_HEIGHT, mediabox=(0, 0, _WIDTH, _HEIGHT), layout=SimpleNamespace(_opendockit_cut_off=cut_off),
        rects=[{"x0": x0, "top": top, "x1": x1, "bottom": bottom, "fill": True, "stroke": False, "non_stroking_color": (0.9,)}
               for x0, top, x1, bottom in rects],
        vertical_edges=[{"x0": x, "top": top, "bottom": bottom} for x, top, bottom in edges])


class TestTheGrid:
    @staticmethod
    def _grid(filled):
        rects = [(100 * column + 0.5, 20 * row + 100.5, 100 * column + 99.5, 20 * row + 119.5) for row in filled for column in (1, 2, 3)]
        return _pdf_striped_tables._filled_grid(_page(rects), (90, 90, 410, 300))

    def test_a_row_between_filled_ones_is_asked_for(self):
        assert self._grid((0, 2, 4)) is not None
        assert self._grid((0, 1, 2, 3)) is None
        assert self._grid((0, 1)) is None
        assert self._grid((0,)) is None

    def test_white_boxes_are_no_filled_cells(self):
        page = _page([(100.5, 20 * row + 100.5, 199.5, 20 * row + 119.5) for row in range(3)])
        for rect in page.rects:
            rect["non_stroking_color"] = (1.0,)
        assert _pdf_striped_tables._fills(page) == []
        for rect in page.rects:
            rect["non_stroking_color"] = (0.976,)
        assert len(_pdf_striped_tables._fills(page)) == 3

    def test_cells_over_several_rows_do_not_make_a_row_a_filled_one(self):
        assert _pdf_striped_tables._filled_rows([[1, 2, 3, 4], [5, 6, 7, 8], [5, 6, 0, 0], [5, 6, 9, 10]]) == [True, True, False, True]


class TestATableThatGoesOn:
    _BOX = (74, 100, 522, 800)

    def test_both_sides_of_the_frame_are_drawn_past_the_page(self):
        goes_on = _pdf_striped_tables._goes_on
        assert goes_on(_page(edges=[(70, 90, 900), (526, 90, 900)]), self._BOX) == (False, True)
        assert goes_on(_page(edges=[(70, -90, 800), (526, -90, 800)]), self._BOX) == (True, False)
        assert goes_on(_page(edges=[(70, 90, 900)]), self._BOX) == (False, False)
        assert goes_on(_page(edges=[(70, 90, 830), (526, 90, 830)]), self._BOX) == (False, False)
        assert goes_on(_page(edges=[(300, 90, 900), (526, 90, 900)]), self._BOX) == (False, False)
        assert goes_on(_page(edges=[(50, 90, 900), (546, 90, 900)]), self._BOX) == (False, False)

    def test_lines_that_were_cut_to_the_clip_count_as_they_were_drawn(self):
        cut_off = [((x, -58, x + 0.6, 752), (x, 70, x + 0.6, 752)) for x in (70, 526)]
        assert _pdf_striped_tables._goes_on(_page(cut_off=cut_off), self._BOX) == (False, True)
        turned = _page(cut_off=cut_off)
        turned.rotation = 90
        assert _pdf_striped_tables._goes_on(turned, self._BOX) == (False, False)

    def test_it_ends_where_its_frame_is_cut(self):
        """The filled cells of the last row end on the page and are not cut: they lie under the running line, past the end of the frame."""
        ends = _pdf_striped_tables._frame_ends
        cut_off = [((x, -58, x + 0.6, 900), (x, 70, x + 0.6, 780)) for x in (70, 526)]
        assert ends(_page(cut_off=cut_off), self._BOX) == (_HEIGHT - 780, _HEIGHT - 70)
        assert ends(_page(edges=[(70, 90, 900), (526, 90, 900)]), self._BOX) == (None, _HEIGHT)
        assert ends(_page(edges=[(70, 90, 772), (526, 90, 772)]), self._BOX) == (None, None)
        assert ends(_page(edges=[(70, -90, 772), (526, 90, 772)]), self._BOX) == (None, None)


class TestCellsOverSeveralRows:
    """Rows of 20 points, of which the first and every second one is not filled, in a column that no filled cell covers."""

    @staticmethod
    def _within(rows, *texts, covered=None):
        """The borders within cells for texts (middle, height)."""
        chars = [{"top": middle - high / 2, "bottom": middle + high / 2} for middle, high in texts]
        filled = [bool(number % 2) for number in range(rows)]
        return _pdf_striped_tables._within_cells([20.0 * number for number in range(rows + 1)], filled, covered or [0] * rows, chars)

    def test_the_text_stands_at_the_middle_of_its_cell(self):
        assert self._within(4, (40, 8)) == {1, 2, 3}
        assert self._within(5, (51, 28)) == {1, 2, 3, 4}

    def test_one_cell_under_another_ends_where_its_text_tells(self):
        assert self._within(6, (20, 8), (80, 8)) == {1, 3, 4, 5}
        assert self._within(6, (40, 8), (100, 8)) == {1, 2, 3, 5}

    def test_a_cell_of_one_row_after_another_over_several(self):
        assert self._within(3, (20, 8), (50, 8)) == {1}

    def test_a_text_that_is_at_no_middle_tells_nothing(self):
        """Only that a filled row goes on with the place over it is left: a name is no name of rows it may not stand for."""
        assert self._within(6, (33, 8), (87, 8)) == {1, 3, 5}
        assert self._within(4, (12, 8), (72, 8)) == {1, 3}
        assert self._within(4, (12, 8), (52, 8)) == {1, 3}

    def test_one_that_is_not_found_leaves_the_others(self):
        """The page ends after two of the four rows of the third cell, whose text stands on the next page; or the second one is empty."""
        assert self._within(10, (40, 8), (120, 8)) == {1, 2, 3, 5, 6, 7, 9}
        assert self._within(12, (40, 8), (200, 8)) == {1, 2, 3, 5, 7, 9, 10, 11}
        assert self._within(11, (40, 8), (190, 8)) == {1, 2, 3, 5, 7, 9, 10}

    def test_a_border_through_a_text_is_none(self):
        assert self._within(8, (10, 8), (80, 8)) == {1, 3, 4, 5, 7}

    def test_cells_are_looked_for_from_below_too(self):
        assert self._within(10, (6, 8), (80, 8), (160, 8)) == {1, 3, 4, 5, 7, 8, 9}

    @pytest.mark.parametrize("low", [-2.5, 2.5])
    def test_a_font_that_stands_higher_or_lower_in_its_line(self, low):
        assert self._within(6, (40 + low, 8), (100 + low, 8)) == {1, 2, 3, 5}
        assert self._within(3, (30 + low, 8)) == {1, 2}

    def test_an_empty_cell_under_one_over_two_rows(self):
        assert self._within(3, (20, 8)) == {1}
        assert self._within(5, (20, 8), (60, 8)) == {1, 3}

    def test_the_lines_of_one_text(self):
        assert self._within(5, (40, 8), (60, 8)) == {1, 2, 3, 4}

    def test_two_texts_are_not_those_of_one_cell(self):
        """Their middle is that of the five rows: they are two cells with their texts in the first row."""
        assert self._within(5, (10, 8), (90, 8)) == {1, 3}

    def test_a_filled_cell_ends_it(self):
        assert self._within(4, (20, 8), covered=[0, 0, 7, 7]) == {1}
        assert self._within(3, (10, 8), (30, 8), (50, 8), covered=[0, 7, 0]) == set()


class TestOneTableFoundTwice:
    def _kept(self, monkeypatch, boxes, becomes):
        """The names of the tables kept of `boxes` (name -> box), of which those in `becomes` are found again with another box."""
        tables = [SimpleNamespace(name=name, bbox=box) for name, box in boxes.items()]
        monkeypatch.setattr(_pdf_striped_tables, "_with_the_rows_between_filled_ones", lambda page, table: SimpleNamespace(
            name=table.name + " again", bbox=becomes[table.name]) if table.name in becomes else table)
        return [table.name for table in _pdf_striped_tables._striped_tables(None, tables, lambda table: False)]

    def test_a_frame_and_the_table_in_it(self, monkeypatch):
        boxes = {"frame": (66, 90, 530, 400), "table": (74, 100, 522, 390)}
        assert self._kept(monkeypatch, boxes, {"frame": (74, 100, 522, 390), "table": (74.3, 100, 522, 390.2)}) == ["frame again"]
        # Of two that are not the same the one that reads more of the text is chosen later (`_one_table_for_each_text`)
        assert self._kept(monkeypatch, boxes, {"frame": (74, 116, 522, 390), "table": (74, 100, 522, 390)}) == ["frame again", "table again"]

    def test_the_stripes_beside_a_cell_over_several_rows(self, monkeypatch):
        boxes = {"table": (74, 100, 522, 390), "stripes": (160, 200, 523, 300), "next": (74, 420, 522, 500)}
        assert self._kept(monkeypatch, boxes, {"table": (74, 100, 522, 390)}) == ["table again", "next"]
        assert self._kept(monkeypatch, boxes, {}) == ["table", "stripes", "next"]
