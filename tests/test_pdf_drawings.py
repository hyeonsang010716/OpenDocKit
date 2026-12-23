"""The labels of charts and diagrams are text, and a table with something drawn over it stays a table (`_pdf_drawings.py`)."""

from collections.abc import Callable
import io
import math

import pytest
from reportlab.pdfgen.canvas import Canvas

from opendockit import convert
from opendockit.extractors import _pdf_drawings
from opendockit.extractors._pdf_drawings import _is_drawing, _open_strokes, _row_boxes, _stand_in, _stroke
from opendockit.extractors._pdf_model import _BoxIndex, _Line


_LEFT, _RIGHT, _FOOT, _HEAD = 100, 400, 500, 680
_BODY = ("The measurements were taken every month at the same place and",
         "at the same hour, and are given below as they were noted down.")


def _page(draw: Callable[[Canvas], object]) -> str:
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(595, 842), invariant=1)
    canvas.setFont("Helvetica", 11)
    for number, line in enumerate(_BODY):
        canvas.drawString(72, 760 - 14 * number, line)
    draw(canvas)
    canvas.save()
    return convert(buffer.getvalue(), "a.pdf").text


def _grid(canvas: Canvas, cells: list[list[str]], *, size: float = 10) -> None:
    """A grid over the field of the chart, each cell with its text."""
    rows, columns = len(cells), len(cells[0])
    width, height = (_RIGHT - _LEFT) / columns, (_HEAD - _FOOT) / rows
    canvas.setFont("Helvetica", size)
    canvas.setLineWidth(0.5)
    for row in range(rows + 1):
        canvas.line(_LEFT, _FOOT + height * row, _RIGHT, _FOOT + height * row)
    for column in range(columns + 1):
        canvas.line(_LEFT + width * column, _FOOT, _LEFT + width * column, _HEAD)
    for row, texts in enumerate(cells):
        for column, text in enumerate(texts):
            canvas.drawString(_LEFT + width * column + 6, _HEAD - height * row - height / 2, text)


_LABELS = [["Alpha", "", "Beta"], ["", "peak", ""], ["low", "", "high"]]
_VALUES = [["Month", "Rain", "Sun"], ["May", "", ""], ["", "48", ""]]  # few of its cells written, as in the field of a chart
_FORM = [["Month", "Rain", "Sun"], ["May", "61", "204"], ["June", "48", "231"], ["Signed", "", ""]]


def _curve(canvas: Canvas, lift: float = 0.0, *, fill: int = 0, stroke: int = 1) -> None:
    """The curve of a chart, from one side of the field to the other."""
    path = canvas.beginPath()
    path.moveTo(_LEFT + 5, _FOOT + 20 + lift)
    for step in range(1, 30):
        path.lineTo(_LEFT + 5 + step * 10, _FOOT + 70 + lift + 50 * math.sin(step / 4))
    canvas.drawPath(path, stroke=stroke, fill=fill)


def _bent(canvas: Canvas, first: tuple[float, float], *others: tuple[float, float]) -> None:
    path = canvas.beginPath()
    path.moveTo(*first)
    for point in others:
        path.lineTo(*point)
    canvas.drawPath(path)


def _line(top: float) -> _Line:
    return _Line(top=top, bottom=top + 10, x0=10, x1=60, text="Rain", size=10)


def _is_table(text: str) -> bool:
    return "| --- |" in text or "<table" in text


class TestCharts:
    def test_the_labels_of_a_line_chart_with_grid_lines_are_text(self) -> None:
        def draw(canvas: Canvas) -> None:
            _grid(canvas, _LABELS)
            _curve(canvas)
            _curve(canvas, 25)

        text = _page(draw)
        assert not _is_table(text)
        assert all(label in text.split() for label in ("Alpha", "Beta", "peak", "low", "high"))

    def test_the_same_grid_without_the_curves_is_a_table(self) -> None:
        assert _is_table(_page(lambda canvas: _grid(canvas, _LABELS)))

    def test_the_numbers_in_a_chart_are_no_table_of_their_own(self) -> None:
        def draw(canvas: Canvas, *, curves: bool = True) -> None:
            _grid(canvas, [["", "", ""]] * 4)
            canvas.setFont("Helvetica", 7)
            for row in range(3):
                for column in range(3):
                    canvas.drawString(_LEFT + 8 + 100 * column, _HEAD - 60 - 9 * row, f"{row}.{column}5")
            for lift in (0, 5) if curves else ():
                _bent(canvas, (_LEFT + 5, _FOOT + 8 + lift), (_LEFT + 150, _FOOT + 60), (_LEFT + 290, _FOOT + 20 + lift))

        assert not _is_table(_page(draw))

    def test_labels_in_rows_with_connectors_between_them_are_text(self) -> None:
        def draw(canvas: Canvas, *, connected: bool = True) -> None:
            canvas.setFont("Helvetica", 10)
            for row in range(4):
                for column in range(4):
                    canvas.drawString(100 + 90 * column, 660 - 30 * row, f"part {row}{column}")
            for start in (100, 190) if connected else ():
                _bent(canvas, (start + 10, 665), (start + 60, 610), (start + 170, 575))

        assert _is_table(_page(lambda canvas: draw(canvas, connected=False)))
        text = _page(draw)
        assert not _is_table(text)
        assert all(f"part {row}{column}" in text for row in range(4) for column in range(4))

    def test_labels_between_rules_of_one_width_with_curves_through_them_are_text(self) -> None:
        def draw(canvas: Canvas, *, curves: bool = True) -> None:
            canvas.setFont("Helvetica", 10)
            for y in (680, 655, 560):
                canvas.line(_LEFT, y, _RIGHT, y)
            for row, texts in enumerate((("Name", "Share of all"), ("first", "a longer note here"), ("second", "another one there"),
                                         ("third", "and the last one"))):
                canvas.drawString(110, 664 - 27 * row, texts[0])
                canvas.drawString(250, 664 - 27 * row, texts[1])
            for lift in (0, 12) if curves else ():
                _bent(canvas, (115, 570 + lift), (260, 610 + lift), (330, 668 - lift))

        assert _is_table(_page(lambda canvas: draw(canvas, curves=False)))
        assert not _is_table(_page(draw))


class TestLabels:
    def test_a_large_label_in_a_chart_is_no_heading(self) -> None:
        def draw(canvas: Canvas, *, curves: bool = True) -> None:
            _grid(canvas, [["", "", "x"], ["", "Rising", ""], ["", "", ""]], size=18)
            if curves:
                _curve(canvas)
                _curve(canvas, 25)
            canvas.setFont("Helvetica", 18)
            canvas.drawString(72, 450, "Results of the year")

        text = _page(draw)
        assert "# Results of the year" in text
        assert "Rising" in text.splitlines()


    def test_the_marks_under_the_curves_of_a_chart_are_no_headings(self) -> None:
        def draw(canvas: Canvas) -> None:
            _grid(canvas, [["", "", "x"], ["", "", ""], ["", "", ""], ["", "June", ""]], size=18)
            _curve(canvas, 45)
            _curve(canvas, 55)

        assert "June" in _page(draw).splitlines()

    @staticmethod
    def _titled_chart(canvas: Canvas) -> None:
        _grid(canvas, [["Rain and sun", "", ""], ["", "", ""], ["", "", ""], ["", "", ""]], size=18)
        _curve(canvas)
        _curve(canvas, 10)
        canvas.setFont("Helvetica", 9)
        for number, text in enumerate(("measured in May", "measured in June", "measured in July")):
            canvas.drawString(_LEFT + 210, _FOOT + 35 - 12 * number, text)

    def test_the_name_in_the_frame_of_a_chart_is_no_heading(self) -> None:
        assert "Rain and sun" in _page(self._titled_chart).splitlines()

    def test_the_title_in_the_frame_of_a_slide_beside_the_cells_is_a_heading(self) -> None:
        def draw(canvas: Canvas) -> None:
            self._titled_chart(canvas)
            canvas.setFont("Helvetica", 18)
            canvas.drawString(_LEFT, _HEAD + 14, "The weather of the year")

        lines = _page(draw).splitlines()
        assert "# The weather of the year" in lines
        assert "Rain and sun" in lines

    def test_only_what_stands_in_a_cell_is_a_label(self) -> None:
        cells = _BoxIndex([(0.0, 0.0, 100.0, 40.0), (0.0, 60.0, 100.0, 100.0)])  # a band between them is no cell
        title, label = _line(45.0), _line(20.0)
        assert _stand_in(cells, [label, _line(80.0)])
        assert not _stand_in(cells, [title])
        assert not _stand_in(cells, [label, title])


class TestTablesWithSomethingDrawnOverThem:
    @pytest.mark.parametrize("over", [
        pytest.param(lambda canvas: _curve(canvas), id="one curve, an ornament of the page"),
        pytest.param(lambda canvas: (_curve(canvas), _curve(canvas)), id="one curve drawn twice"),
        pytest.param(lambda canvas: [canvas.line(_LEFT, _FOOT + 60 * row, _RIGHT, _FOOT + 60 * row + 60) for row in range(3)],
                     id="rows struck out by straight lines"),
        pytest.param(lambda canvas: [canvas.ellipse(_LEFT + 60 * row, _FOOT + 20 * row, _LEFT + 60 * row + 120, _FOOT + 20 * row + 60)
                                     for row in range(3)], id="rings round values"),
        pytest.param(lambda canvas: [canvas.roundRect(_LEFT, _FOOT + 60 * row, 300, 60, 12) for row in range(3)],
                     id="rounded frames round rows"),
        pytest.param(lambda canvas: (canvas.setFillColorRGB(0.9, 0.9, 0.9), [_curve(canvas, lift, fill=1, stroke=0) for lift in (0, 25, 40)],
                                     canvas.setFillColorRGB(0, 0, 0)), id="filled shapes"),
        pytest.param(lambda canvas: (canvas.setStrokeColorRGB(1, 1, 1), _curve(canvas), _curve(canvas, 25), canvas.setStrokeColorRGB(0, 0, 0)),
                     id="white curves, which nobody sees"),
        pytest.param(lambda canvas: [_bent(canvas, (_LEFT + 93, _FOOT + 60 * row + 25), (_LEFT + 101, _FOOT + 60 * row + 35),
                                           (_LEFT + 109, _FOOT + 60 * row + 33)) for row in range(3)],
                     id="short strokes, as of outlined letters"),
        pytest.param(lambda canvas: [_bent(canvas, (_LEFT + 110, _FOOT + 60 * row + 10), (_LEFT + 150, _FOOT + 60 * row + 50),
                                           (_LEFT + 190, _FOOT + 60 * row + 20)) for row in range(3)],
                     id="a sketch inside each cell"),
    ])
    def test_it_stays_a_table(self, over: Callable[[Canvas], object]) -> None:
        def draw(canvas: Canvas) -> None:
            over(canvas)
            _grid(canvas, _VALUES)

        text = _page(draw)
        # not the first column: the sides of a rounded frame cut its words, as they did before there was this rule
        assert "| Rain | Sun |" in text
        assert "| 48 | |" in text

    @pytest.mark.parametrize("over", [
        pytest.param(lambda canvas: (_curve(canvas), _curve(canvas, 25)), id="lines across the whole form"),
        pytest.param(lambda canvas: [_bent(canvas, (_LEFT + 60, _FOOT + 10 + lift), (_LEFT + 110, _FOOT + 40 - lift), (_LEFT + 150, _FOOT + 15),
                                           (_LEFT + 215, _FOOT + 35 + lift)) for lift in (0, 8)], id="a signature wider than its cell"),
    ])
    def test_a_form_with_most_of_its_cells_written_stays_one(self, over: Callable[[Canvas], object]) -> None:
        text = _page(lambda canvas: (_grid(canvas, _FORM), over(canvas)))
        assert "| May | 61 | 204 |" in text
        assert "| June | 48 | 231 |" in text


class TestStrokes:
    @staticmethod
    def _page_of(*curves: dict) -> object:
        return type("Page", (), {"curves": [{"stroke": True, "x0": 0, "x1": 100, "top": 0, "bottom": 100, **curve} for curve in curves]})()

    def test_a_connector_with_square_corners_is_no_stroke(self) -> None:
        assert not _open_strokes(self._page_of({"pts": [(0, 0), (50, 0), (50, 80), (100, 80)]}))

    def test_only_long_and_bent_strokes_are_taken(self) -> None:
        # what reaches the borderless tables: outlined letters are taken off the page for the ruled ones only
        assert _open_strokes(self._page_of({"pts": [(0, 0), (12, 8), (24, 30)]}))
        assert not _open_strokes(self._page_of({"pts": [(0, 0), (8, 5), (15, 18)]}))
        assert not _open_strokes(self._page_of({"pts": [(0, 0), (60, 90)]}))
        assert not _open_strokes(self._page_of({"pts": [(0, 0), (40, 0), (100, 60)]}))  # straight after its level piece

    def test_a_closed_shape_with_level_sides_is_no_stroke(self) -> None:
        # a ribbon, as outlined letters, bubbles and mitred frames are: its notched ends alone are open
        ribbon = [(0, 0), (90, 0), (55, 25), (90, 50), (0, 50), (25, 25), (0, 0)]
        assert not _open_strokes(self._page_of({"pts": ribbon}))
        assert _open_strokes(self._page_of({"pts": ribbon[1:4]}))

    def test_a_ring_drawn_by_hand_does_not_meet_its_start(self) -> None:
        assert not _open_strokes(self._page_of({"pts": [(0, 0), (50, 40), (90, 0), (50, -40), (6, -8)]}))

    def test_a_shape_drawn_to_infinity_is_no_stroke(self) -> None:
        assert not _open_strokes(self._page_of({"pts": [(0, 0), (40, 50), (math.inf, 90)]}))
        assert not _open_strokes(self._page_of({"pts": [(-9e307, 0), (40, 50), (9e307, 90)]}))  # their distance is infinite

    def test_a_stroke_counts_for_the_part_of_it_inside_the_table(self) -> None:
        cells = _row_boxes([(0, 100), (100, 200)], 0, 60, 2)
        across = [_stroke([(0, 10 + lift), (90, 20), (180, 50 - lift)]) for lift in (0, 5)]
        into_a_corner = [_stroke([(-80, -80 + lift), (5, 27), (14, 36 + lift)]) for lift in (0, 1)]
        along_a_border = [_stroke([(98, 1), (99.8, 28), (100.4, 29.5), (98, 29.8 + lift)]) for lift in (0, 0.1)]
        assert _is_drawing(cells, across)
        assert not _is_drawing(cells, into_a_corner)
        assert not _is_drawing(cells, along_a_border)

    def test_the_work_for_one_table_is_bounded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        looked = 0
        places = _pdf_drawings._places

        def counted(stroke: tuple, area: tuple) -> object:
            nonlocal looked
            for place in places(stroke, area):
                looked += 1
                yield place

        monkeypatch.setattr(_pdf_drawings, "_places", counted)
        far = [_stroke([(0.0, float(index)), (5e8, 5e8), (1e9, float(index))]) for index in range(100)]
        assert not _is_drawing(_row_boxes([(0, 1), (1e9 - 1, 1e9)], 0, 2e9, 2), far)
        assert looked <= 50_000

    def test_a_page_of_many_curves_keeps_a_bounded_number(self) -> None:
        many = [{"pts": [(0, index / 10), (40, 50), (90, 70 + index / 10)]} for index in range(_pdf_drawings._STROKES_MAX + 500)]
        assert len(_open_strokes(self._page_of(*many))) <= _pdf_drawings._STROKES_MAX
