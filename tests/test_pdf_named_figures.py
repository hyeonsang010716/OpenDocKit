"""What stands in a drawing the document calls a figure is that figure, not a table (`_pdf_drawings._named_figures`)."""

from collections.abc import Callable
import io

import pdfplumber
import pytest
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from opendockit import convert
from opendockit.extractors import _pdf_pdfminer, pdf
from opendockit.extractors._pdf_drawings import _DRAWINGS_MAX, _is_table_of_values, _is_text_in_columns, _named_figures


_BODY = ("The measurements were taken every month at the same place and",
         "at the same hour, and are given below as they were noted down.")
_WIDTH, _HEIGHT = 300, 180  # of a drawing
_AT = (100, 420)  # where its lower left corner is put on the page
_CAPTION = "Figure 1: The rain and the sun of the year."

_LABELS = [["Alpha", "", "Beta"], ["", "peak", ""], ["low", "", "high"]]  # few of its cells written, as in the field of a chart
_WRITTEN = [["Month", "Rain", "Sun"], ["May", "61", "204"], ["June", "48", "231"]]
_PARTS = [[f"part {row}{column}" for column in range(4)] for row in range(4)]
_FONTS = {"그림": "HYSMyeongJo-Medium", "图": "STSong-Light", "図": "HeiseiMin-W3"}  # by the word for a figure in a caption
_VALUES = [["Month", "Rain", "Sun", "Wind"], ["May", "61", "204", "12"], ["June", "48", "231", "9"], ["July", "55", "240", "14"]]
_CARDS = [["Click on the icons", "Hold the button down", "Sum up the numbers"],
          ["in the order shown", "until it turns green", "on all the cards"],
          ["and then press submit", "and then let it go", "and type the total"],
          ["before the time ends", "within a few seconds", "into the empty field"]]


def _pdf(draw: Callable[[Canvas], object], *, body: tuple[str, ...] = _BODY) -> bytes:
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(595, 842), invariant=1)
    canvas.setFont("Helvetica", 11)
    for number, line in enumerate(body):
        canvas.drawString(72, 760 - 14 * number, line)
    draw(canvas)
    canvas.save()
    return buffer.getvalue()


def _convert(draw: Callable[[Canvas], object], *, body: tuple[str, ...] = _BODY) -> str:
    return convert(_pdf(draw, body=body), "a.pdf").text


def _grid(canvas: Canvas, cells: list[list[str]], *, size: float = 10, rules: bool = True) -> None:
    """A grid over the whole drawing (its lower left corner at the origin), each cell with its text; without its rules the
    rows stand as near as those of a table do."""
    rows, columns = len(cells), len(cells[0])
    width, height = _WIDTH / columns, _HEIGHT / rows if rules else 30
    canvas.setFont("Helvetica", size)
    canvas.setLineWidth(0.5)
    if rules:
        for row in range(rows + 1):
            canvas.line(0, height * row, _WIDTH, height * row)
        for column in range(columns + 1):
            canvas.line(width * column, 0, width * column, _HEIGHT)
    for row, texts in enumerate(cells):
        for column, text in enumerate(texts):
            canvas.drawString(width * column + 6, _HEIGHT - height * row - height / 2, text)


def _drawing(canvas: Canvas, draw: Callable[[Canvas], object], *, at: tuple[float, float] = _AT, name: str = "drawing",
             embedded: bool = True, scale: float = 1.0) -> None:
    """What `draw` draws, as a drawing of its own that the page includes (a Form XObject) or on the page itself."""
    if embedded:
        canvas.beginForm(name, 0, 0, _WIDTH, _HEIGHT)
        draw(canvas)
        canvas.endForm()
    canvas.saveState()
    canvas.translate(*at)
    canvas.scale(scale, scale)
    if embedded:
        canvas.doForm(name)
    else:
        draw(canvas)
    canvas.restoreState()


def _caption(canvas: Canvas, text: str = _CAPTION, *, under: float = 16, left: float = _AT[0], foot: float = _AT[1]) -> None:
    """A line whose top lies about `under` points below the foot of the drawing."""
    font = "Helvetica" if text.isascii() else next(name for sign, name in _FONTS.items() if sign in text)
    if font != "Helvetica":
        pdfmetrics.registerFont(UnicodeCIDFont(font))
    canvas.setFont(font, 10)
    canvas.drawString(left, foot - under - 8, text)


def _figure(cells: list[list[str]], caption: str | None = _CAPTION, *, embedded: bool = True, rules: bool = True,
            under: float = 16, size: float = 10) -> str:
    def draw(canvas: Canvas) -> None:
        _drawing(canvas, lambda inner: _grid(inner, cells, rules=rules, size=size), embedded=embedded)
        if caption is not None:
            _caption(canvas, caption, under=under)

    return _convert(draw)


def _is_table(text: str) -> bool:
    return "| --- |" in text or "<table" in text


class TestLabelsOfANamedFigure:
    def test_the_boxes_of_a_drawing_over_its_caption_are_no_table(self) -> None:
        text = _figure(_LABELS)
        assert not _is_table(text)
        for label in ("Alpha", "Beta", "peak", "low", "high"):
            assert label in text
        assert _CAPTION in text

    def test_they_are_one_without_the_caption(self) -> None:
        assert _is_table(_figure(_LABELS, None))

    def test_they_are_one_when_they_are_drawn_on_the_page_itself(self) -> None:
        assert _is_table(_figure(_LABELS, embedded=False))

    def test_its_labels_in_rows_are_no_table(self) -> None:
        text = _figure(_PARTS, rules=False)
        assert not _is_table(text)
        assert all(label in text for row in _PARTS for label in row)

    def test_they_are_one_without_the_caption_too(self) -> None:
        assert _is_table(_figure(_PARTS, None, rules=False))
        assert _is_table(_figure(_PARTS, rules=False, embedded=False))

    def test_a_grid_written_all_over_stays_a_table(self) -> None:
        text = _figure(_WRITTEN)
        assert "| Month | Rain | Sun |" in text
        assert "| June | 48 | 231 |" in text

    def test_a_table_of_values_without_rules_stays_a_table(self) -> None:
        text = _figure(_VALUES, rules=False)
        assert "| Month | Rain | Sun | Wind |" in text
        assert "| July | 55 | 240 | 14 |" in text

    @pytest.mark.parametrize("cells", [
        [["T4", "T17", "T4", "T17"], ["4.0", "8.0", "4.0", "8.0"], ["3.5", "7.5", "3.5", "7.5"], ["3.0", "7.0", "3.0", "7.0"]],  # the ticks of two panels
        [["10", "20", "30", "40"], ["61", "204", "12", "7"], ["48", "231", "9", "3"], ["55", "240", "14", "5"]],  # no names over them
        [["Month", "Rain", "Sun", "Wind"], ["May", "wet", "dull", "calm"], ["June", "dry", "bright", "still"],
         ["July", "damp", "clear", "fresh"]],  # words under the names
    ])
    def test_other_rows_without_rules_are_its_labels(self, cells: list[list[str]]) -> None:
        assert _is_table(_figure(cells, None, rules=False))
        text = _figure(cells, rules=False)
        assert not _is_table(text)
        assert all(label in text for row in cells for label in row)

    def test_a_large_label_in_it_is_no_heading(self) -> None:
        labels = [["Alpha", "", "Beta"], ["", "Rising", ""], ["low", "", "high"]]
        assert "Rising" in _figure(labels, size=18).splitlines()
        assert "# Rising" not in _figure(labels, size=18)

    def test_nor_is_one_that_stands_in_no_grid(self) -> None:
        def draw(canvas: Canvas, *, caption: bool) -> None:
            def words(inner: Canvas) -> None:
                inner.setFont("Helvetica", 18)
                inner.drawString(90, 150, "Rising")
                inner.setFont("Helvetica", 9)
                inner.drawString(20, 20, "the first year")
                inner.drawString(200, 20, "the last year")

            _drawing(canvas, words)
            if caption:
                _caption(canvas)

        assert "# Rising" in _convert(lambda canvas: draw(canvas, caption=False))
        named = _convert(lambda canvas: draw(canvas, caption=True))
        assert "Rising" in named.splitlines() and "# Rising" not in named


class TestTheCaption:
    @pytest.mark.parametrize("caption", ["Figure 1: The rain of the year.", "Fig. 2. The rain of the year.", "FIGURE IV. THE RAIN",
                                         "Figure A.1: The rain", "Fig 3 The rain of the year", "[그림 3] 비와 해",
                                         "그림 13.4. 비와 해", "<Figure 2> The rain", "Fig. 2a The rain", "Figure 2-1 Rain",
                                         "Figure 11. the rain of the year", "Figure S3: The rain", "Figure 3 (a) the rain",
                                         "图 3 降雨", "図 3 降雨"])
    def test_names_a_figure(self, caption: str) -> None:
        assert not _is_table(_figure(_LABELS, caption))

    @pytest.mark.parametrize("caption", ["Figures 3 and 4 show the rain of the year.", "Table 1: The rain of the year.",
                                         "The rain of the year, as in Figure 1.", "Figured out in May", "Source: the office",
                                         "Figure 3 shows the rain of the year.", "Fig. 15.1 illustrates how it rains.",
                                         "Figure V shows the rain", "Figure Index of the rain", "Figure 3a gives the rain"])
    def test_is_none_of_a_figure(self, caption: str) -> None:
        assert _is_table(_figure(_LABELS, caption))

    @pytest.mark.parametrize(("under", "named"), [(4, True), (36, True), (48, False), (120, False)])
    def test_stands_right_under_the_drawing(self, under: float, named: bool) -> None:
        assert _is_table(_figure(_LABELS, under=under)) is not named

    def test_over_the_drawing_names_nothing(self) -> None:
        def draw(canvas: Canvas) -> None:
            _drawing(canvas, lambda inner: _grid(inner, _LABELS))
            _caption(canvas, foot=_AT[1] + _HEIGHT + 40)

        assert _is_table(_convert(draw))

    def test_beside_the_drawing_names_nothing(self) -> None:
        def draw(canvas: Canvas) -> None:
            _drawing(canvas, lambda inner: _grid(inner, _LABELS), at=(72, 420))
            _caption(canvas, "Figure 1: Rain.", left=72 + _WIDTH + 20)

        assert _is_table(_convert(draw))


def _labels(canvas: Canvas) -> None:
    _grid(canvas, _LABELS)


def _tables(text: str) -> int:
    return sum(line.startswith("| --- |") for line in text.splitlines())


class TestPanels:
    """The drawings of one figure: the caption stands under one of them."""

    @staticmethod
    def _two(second: tuple[float, float], *, caption: bool = True) -> str:
        def draw(canvas: Canvas) -> None:
            _drawing(canvas, _labels, at=(72, 420), scale=0.45, name="first")
            _drawing(canvas, _labels, at=second, scale=0.45, name="second")
            if caption:
                _caption(canvas, "Figure 1: Rain.", left=72)  # no wider than the first drawing

        return _convert(draw)

    def test_the_drawing_beside_a_named_one_is_named(self) -> None:
        assert _tables(self._two((72 + 135 + 20, 420), caption=False)) == 2
        assert _tables(self._two((72 + 135 + 20, 420))) == 0

    def test_the_drawing_over_a_named_one_is_named(self) -> None:
        assert _tables(self._two((72, 420 + 81 + 20))) == 0

    def test_a_drawing_further_off_is_not(self) -> None:
        assert _tables(self._two((72 + 135 + 60, 420))) == 1
        assert _tables(self._two((72, 420 + 81 + 60))) == 1

    def test_a_drawing_beside_one_stands_level_with_it(self) -> None:
        assert _tables(self._two((72 + 135 + 20, 420 + 60))) == 1

    def test_the_panel_beside_a_panel_is_named(self) -> None:
        def draw(canvas: Canvas) -> None:
            for number in range(3):
                _drawing(canvas, _labels, at=(72 + 155 * number, 420), scale=0.45, name=f"panel{number}")
            _caption(canvas, "Figure 1: Rain.", left=72)

        assert _tables(_convert(draw)) == 0


class TestWhatIsNoFigure:
    def test_a_drawing_that_holds_most_of_the_text_of_its_page(self) -> None:
        def draw(canvas: Canvas) -> None:
            _drawing(canvas, _labels)
            _caption(canvas, "Fig. 1")

        assert _is_table(_convert(draw, body=()))
        assert not _is_table(_convert(draw))

    def test_a_caption_that_stands_in_a_drawing_itself(self) -> None:
        def draw(canvas: Canvas, *, embedded: bool = True) -> None:
            _drawing(canvas, _labels)
            _drawing(canvas, lambda inner: _caption(inner, left=0, foot=_HEIGHT), at=(_AT[0], _AT[1] - _HEIGHT), name="page",
                     embedded=embedded)

        assert _is_table(_convert(draw))
        assert not _is_table(_convert(lambda canvas: draw(canvas, embedded=False)))

    def test_a_table_beside_the_figure(self) -> None:
        def draw(canvas: Canvas) -> None:
            _drawing(canvas, _labels, at=(72, 420), scale=0.45)
            _drawing(canvas, _labels, at=(72 + 135 + 60, 420), scale=0.45, embedded=False)
            _caption(canvas, left=72)

        assert _tables(_convert(draw)) == 1

    def test_a_drawing_without_text(self) -> None:
        def draw(canvas: Canvas) -> None:
            _drawing(canvas, lambda inner: _grid(inner, [["", ""], ["", ""]]))
            canvas.setFont("Helvetica", 10)
            for row in range(3):  # the text over the grid is drawn on the page
                for column in range(2):
                    canvas.drawString(_AT[0] + 6 + 150 * column, _AT[1] + 150 - 60 * row, f"part {row}{column}")
            _caption(canvas)

        assert _is_table(_convert(draw))


class TestADrawingInADrawing:
    def test_the_outermost_one_is_the_figure(self) -> None:
        def draw(canvas: Canvas) -> None:
            canvas.beginForm("inner", 0, 0, _WIDTH, _HEIGHT)
            _labels(canvas)
            canvas.endForm()
            _drawing(canvas, lambda outer: outer.doForm("inner"), name="outer")
            _caption(canvas)

        text = _convert(draw)
        assert not _is_table(text)
        assert "peak" in text

    @pytest.mark.parametrize("high", [842, 800])
    def test_one_in_a_drawing_that_holds_the_text_of_the_page(self, high: int) -> None:
        """A page set as one drawing is the page (`_take_the_page_out_of_its_form`), and the drawings in it are asked as
        those of a page. Those in a drawing smaller than the page are not, whatever the page writes under them."""
        def draw(canvas: Canvas) -> None:
            canvas.beginForm("inner", 0, 0, _WIDTH, _HEIGHT)
            _labels(canvas)
            canvas.endForm()
            canvas.beginForm("sheet", 0, 0, 595, high)
            canvas.setFont("Helvetica", 11)
            for number, line in enumerate(_ACCOUNT):
                canvas.drawString(72, 760 - 14 * number, line)
            canvas.saveState()
            canvas.translate(*_AT)
            canvas.doForm("inner")
            canvas.restoreState()
            canvas.endForm()
            canvas.doForm("sheet")
            _caption(canvas)

        text = _convert(draw, body=())
        assert _is_table(text) == (high < 842)
        assert text.rstrip().endswith(_CAPTION)  # (right under the drawing in it)


class TestADrawingSmallerThanItsBox:
    """The box a drawing states is often not where it is: a part of a page of drawings is the whole page, clipped to the
    part, and a drawing saved as a page of its own has the box of that page."""

    @staticmethod
    def _sheet(canvas: Canvas, *, clipped: bool, at: tuple[float, float] = _AT) -> None:
        """A drawing with the box of the page that draws its labels in the box of `at`, the page clipped to them or not."""
        canvas.beginForm("sheet", 0, 0, 595, 842)
        canvas.saveState()
        canvas.translate(*at)
        _labels(canvas)
        canvas.restoreState()
        canvas.endForm()
        canvas.saveState()
        if clipped:
            path = canvas.beginPath()
            path.rect(at[0] - 2, at[1] - 2, _WIDTH + 4, _HEIGHT + 4)
            canvas.clipPath(path, stroke=0, fill=0)
        canvas.doForm("sheet")
        canvas.restoreState()

    @pytest.mark.parametrize("clipped", [True, False])
    def test_the_caption_under_what_it_draws_names_it(self, clipped: bool) -> None:
        def draw(canvas: Canvas) -> None:
            self._sheet(canvas, clipped=clipped)
            _caption(canvas)

        assert not _is_table(_convert(draw))

    @pytest.mark.parametrize("clipped", [True, False])
    def test_what_the_page_has_in_the_rest_of_its_box_is_read_as_before(self, clipped: bool) -> None:
        def draw(canvas: Canvas) -> None:
            self._sheet(canvas, clipped=clipped)
            _caption(canvas)
            _drawing(canvas, _labels, at=(72, 640), scale=0.45, embedded=False)  # a table of the page, over the figure
            canvas.setFont("Helvetica", 18)
            canvas.drawString(72, 250, "Results of the year")

        text = _convert(draw)
        assert _tables(text) == 1
        assert "# Results of the year" in text

    def test_a_caption_under_the_box_it_states_names_it_too(self) -> None:
        """The page is laid out around the box: white is left in it under the drawing, and the caption stands under that."""
        def draw(canvas: Canvas, *, under: float) -> None:
            _drawing(canvas, lambda inner: (inner.translate(0, 90), inner.scale(1, 0.5), _labels(inner)))  # in its upper half
            _caption(canvas, under=under)

        assert not _is_table(_convert(lambda canvas: draw(canvas, under=16)))
        assert _is_table(_convert(lambda canvas: draw(canvas, under=60)))

    def test_a_drawing_beside_a_figure_is_a_panel_by_what_it_draws(self) -> None:
        """A mark in the margin of every page, drawn with the box of the page, lies over a figure and is none of it."""
        def draw(canvas: Canvas) -> None:
            canvas.beginForm("mark", 0, 0, 595, 842)
            canvas.setFont("Helvetica", 8)
            canvas.drawString(560, 500, "No. 7")
            canvas.endForm()
            canvas.doForm("mark")
            _drawing(canvas, _labels, at=(72, 420), scale=0.45, name="figure")
            _caption(canvas, "Figure 1: Rain.", left=72)
            _drawing(canvas, _labels, at=(72, 640), scale=0.45, embedded=False)  # a table of the page

        assert _tables(_convert(draw)) == 1


_ACCOUNT = tuple(f"The measurements were taken every month at the same place, as line {number} of the account has it."
                 for number in range(10))
_OBSERVERS = [["Step", "Name of the organization", "Kind of observers"],
              ["first", "Union of Youth Federations of Cambodia (UYFC)", "national"],
              ["second", "Cambodian Women for Peace and Development", "regional"],
              ["third", "Our Friends Association", "local"],
              ["fourth", "Traditional and Modern Mental Health Organization", "national"]]
_STAGES = [["Stage", "Function", "Explanation", "Benefit"],
           ["Creation", "Project management", "Select a document type to run project creation automatically, with the recommended model",
            "From creation to deployment quickly"],
           ["Labelling", "Storage management", "Upload raw data, view it and manage it: search by image metadata, sort and filter",
            "Raw data is managed in one place"],
           ["Deployment", "Pipeline creation", "Choose a detector, a recogniser or a parser to make a pipeline, then connect pipelines",
            "A foundation to manage a model"],
           ["Monitoring", "Project monitoring", "Monitoring of deployed pipelines and endpoints, with notices of important issues",
            "Indicators at a glance"]]
_CATIONS = [(150, ["Added cation", "Settling rate"]), (128, ["potassium"]), (112, ["sodium"]), (96, ["calcium"])]


def _wrapped(canvas: Canvas, rows: list[list[str]], lefts: tuple[float, ...], widths: tuple[float, ...], *, size: float,
             leading: float, gap: float = 0.0) -> None:
    """Rows whose cells are wrapped to their widths, `gap` points of white between two rows."""
    canvas.setFont("Helvetica", size)
    top = 170.0
    for row in rows:
        cells = [simpleSplit(cell, "Helvetica", size, width) for cell, width in zip(row, widths, strict=True)]
        for left, lines in zip(lefts, cells, strict=True):
            for index, line in enumerate(lines):
                canvas.drawString(left, top - leading * index, line)
        top -= leading * max(len(lines) for lines in cells) + gap


def _between_rules(canvas: Canvas) -> None:
    """Three rules of one width with a header between the upper two, and a second column left empty under it."""
    canvas.setLineWidth(0.5)
    canvas.setFont("Helvetica", 9)
    for height in (164, 142, 86):
        canvas.line(2, height, 290, height)
    for height, row in _CATIONS:
        for left, text in zip((6, 150), row, strict=False):
            canvas.drawString(left, height, text)


# What each search for a table without a grid makes a table of, with a row that no other search reads so
_SEARCHES: dict[str, tuple[Callable[[Canvas], None], str]] = {
    "_extract_gutter_tables": (lambda canvas: _wrapped(canvas, _OBSERVERS, (4.0, 70.0, 190.0), (60.0, 100.0, 90.0), size=7, leading=8.5),
                               "| fourth | Traditional and Modern Mental Health Organization | national |"),
    "_extract_record_tables": (lambda canvas: _wrapped(canvas, _STAGES, (4.0, 60.0, 130.0, 230.0), (50.0, 62.0, 92.0, 62.0),
                                                       size=6, leading=7, gap=16), "| Stage | Function | Explanation | Benefit |"),
    "_extract_banded_tables": (_between_rules, "| Added cation | Settling rate |"),
}


class TestEverySearchForATable:
    """The labels of a named figure are no table to any of the searches: left by one, they were found by the next."""

    @staticmethod
    def _figure(search: str, caption: str | None) -> str:
        def draw(canvas: Canvas) -> None:
            _drawing(canvas, _SEARCHES[search][0])
            if caption is not None:
                _caption(canvas, caption)

        return _convert(draw, body=_ACCOUNT)

    @pytest.mark.parametrize("search", sorted(_SEARCHES))
    def test_leaves_the_labels_of_a_named_figure(self, search: str) -> None:
        text = self._figure(search, _CAPTION)
        assert not _is_table(text)
        assert all(word in text for word in _SEARCHES[search][1].replace("|", " ").split())
        assert _CAPTION in text

    @pytest.mark.parametrize("search", sorted(_SEARCHES))
    def test_reads_them_as_a_table_without_the_caption(self, search: str, monkeypatch: pytest.MonkeyPatch) -> None:
        assert _SEARCHES[search][1] in self._figure(search, None)
        monkeypatch.setattr(pdf, search, lambda page: None)
        assert _SEARCHES[search][1] not in self._figure(search, None)  # (the row was read by this search and no other)

    def test_the_numbers_of_its_panels_with_the_names_under_them_are_no_table(self) -> None:
        """The names of the panels are written by the page under each of them, in rows with the numbers along the axes."""
        text = self._panels(_CAPTION)
        assert not _is_table(text)
        assert "(a) The effect of the rate" in text and "(c) The effect of the rate" in text

    def test_they_are_one_without_the_caption(self) -> None:
        assert _is_table(self._panels(None))

    @staticmethod
    def _panels(caption: str | None) -> str:
        def axis(canvas: Canvas) -> None:
            canvas.setFont("Helvetica", 14)
            for number, tick in enumerate(("0", "0.05", "0.5", "5", "50")):
                canvas.drawString(20 + 58 * number, 30, tick)
            canvas.drawString(100, 4, "Weight")

        def draw(canvas: Canvas) -> None:
            for number, letter in enumerate("abc"):
                left = 60 + 160 * number
                _drawing(canvas, axis, at=(left, 420), name=f"panel-{letter}", scale=0.5)
                canvas.setFont("Helvetica", 7)
                canvas.drawString(left + 14, 408, f"({letter}) The effect of the rate")
            if caption is not None:
                _caption(canvas, caption, under=24, left=60)

        return _convert(draw, body=_ACCOUNT)

    def test_a_table_of_the_page_with_a_row_in_the_figure_stays_a_table(self) -> None:
        """Most of its lines stand outside the figure: it is the page's."""
        rows = [["Station", "Height", "Keeper"], ["Northfield", "low", "Adams"], ["Eastbrook", "high", "Baker"],
                ["Westmoor", "middle", "Clarke"], ["Southgate", "low", "Davies"], ["Midvale", "high", "Evans"],
                ["Highbury", "low", "Foster"]]

        def words(inner: Canvas) -> None:
            inner.setFont("Helvetica", 9)
            inner.drawString(150, 170, "the top")
            inner.drawString(20, 20, "the first year")
            inner.drawString(200, 20, "the last year")

        def draw(canvas: Canvas) -> None:
            _drawing(canvas, words, at=(100, 400))
            _caption(canvas, foot=400)
            canvas.setFont("Helvetica", 10)
            for number, row in enumerate(rows):  # the last of them beside 'the top', in the figure
                for column, text in enumerate(row):
                    canvas.drawString(110 + 100 * column, 668 - 16 * number, text)

        text = _convert(draw)
        assert "| Station | Height | Keeper |" in text
        assert "| Highbury | low | Foster |" in text

    def test_rows_of_values_in_the_boxes_of_a_figure_are_labels_too(self) -> None:
        """The boxes of a figure are read as the field of a chart is: the rows in them are the numbers along its axes."""
        def boxed(inner: Canvas) -> None:
            inner.setLineWidth(0.5)
            inner.rect(0, 0, _WIDTH, _HEIGHT)
            inner.line(262, 0, 262, _HEIGHT)
            _grid(inner, _VALUES, rules=False)  # in the left one of two boxes
            inner.drawString(268, 90, "key")

        def draw(canvas: Canvas) -> None:
            _drawing(canvas, boxed)
            _caption(canvas)

        text = _convert(draw)
        assert not _is_table(text)
        assert "Month" in text and "240" in text and "key" in text

    def test_a_frame_around_them_is_no_table_either(self) -> None:
        """A box in two parts around the grid of a drawing was left out for the table it held, and is so still."""
        def framed(canvas: Canvas) -> None:
            canvas.setLineWidth(0.5)
            canvas.rect(2, 2, 296, 176)
            canvas.line(200, 2, 200, 178)
            canvas.saveState()
            canvas.translate(20, 30)
            canvas.scale(0.55, 0.6)
            _grid(canvas, _LABELS)
            canvas.restoreState()
            canvas.setFont("Helvetica", 8)
            canvas.drawString(210, 90, "the legend")

        def draw(canvas: Canvas) -> None:
            _drawing(canvas, framed)
            _caption(canvas)

        text = _convert(draw, body=_ACCOUNT)
        assert not _is_table(text)
        assert "peak" in text and "the legend" in text


class TestWhereAFigureStands:
    @staticmethod
    def _named(draw: Callable[[Canvas], object], *, body: tuple[str, ...] = _BODY) -> tuple[
            list[tuple[float, float, float, float]], list[dict]]:
        """The named figures of the page, and the letters of its labels (set smaller than its other text)."""
        with pdfplumber.open(io.BytesIO(_pdf(draw, body=body)), laparams=_pdf_pdfminer._LAPARAMS) as document:
            page = document.pages[0]
            return _named_figures(page), [char for char in page.chars if char["size"] < 10.5 and char["text"].strip()]

    @pytest.mark.parametrize(("turn", "upright"), [(0, (1, 0, 0, 1, 0, 0)), (90, (0, 1, -1, 0, 595, 0)),
                                                   (180, (-1, 0, 0, -1, 595, 842)), (270, (0, -1, 1, 0, 0, 842))])
    def test_on_a_turned_page_it_stands_where_its_labels_do(self, turn: int, upright: tuple[float, ...]) -> None:
        def draw(canvas: Canvas) -> None:
            canvas.setPageRotation(turn)
            canvas.transform(*upright)  # the page is written so that it is read upright once it is turned
            _drawing(canvas, _labels, at=(100, 300))
            canvas.setFont("Helvetica", 12)
            canvas.drawString(100, 280, "Figure 1: Rain")
            canvas.drawString(100, 240, "The measurements were taken every month.")

        named, labels = self._named(draw, body=())
        assert len(named) == 1 and len(labels) == 20
        x0, top, x1, bottom = named[0]
        assert all(x0 <= (char["x0"] + char["x1"]) / 2 <= x1 and top <= (char["top"] + char["bottom"]) / 2 <= bottom for char in labels)
        assert (x1 - x0) * (bottom - top) == pytest.approx(_WIDTH * _HEIGHT)

    @pytest.mark.parametrize("clipped", [True, False])
    def test_one_with_the_box_of_the_page_stands_where_it_draws(self, clipped: bool) -> None:
        def draw(canvas: Canvas) -> None:
            TestADrawingSmallerThanItsBox._sheet(canvas, clipped=clipped)
            _caption(canvas)

        named, _ = self._named(draw)
        assert named == [pytest.approx((_AT[0], 842 - _AT[1] - _HEIGHT, _AT[0] + _WIDTH, 842 - _AT[1]), abs=0.5)]

    def test_what_a_clip_hides_is_not_where_it_stands(self) -> None:
        def draw(canvas: Canvas) -> None:
            canvas.beginForm("sheet", 0, 0, 595, 842)
            for at in (_AT, (_AT[0], 60)):  # the labels, and the same far below, outside the part that is shown
                canvas.saveState()
                canvas.translate(*at)
                _labels(canvas)
                canvas.restoreState()
            canvas.endForm()
            canvas.saveState()
            path = canvas.beginPath()
            path.rect(_AT[0] - 2, _AT[1] - 2, _WIDTH + 4, _HEIGHT + 4)
            canvas.clipPath(path, stroke=0, fill=0)
            canvas.doForm("sheet")
            canvas.restoreState()
            _caption(canvas)

        named, _ = self._named(draw)  # (down to the edge of the clip, and no further)
        assert named == [pytest.approx((_AT[0], 842 - _AT[1] - _HEIGHT, _AT[0] + _WIDTH, 842 - _AT[1] + 2), abs=0.5)]

    def test_a_page_without_a_caption_or_a_drawing_has_none(self) -> None:
        assert self._named(lambda canvas: _drawing(canvas, _labels))[0] == []
        assert self._named(_caption)[0] == []


class TestATableOfValues:
    """Rows without rules in a named figure: a table shown as a figure, or its labels."""

    def test_names_over_values(self) -> None:
        assert _is_table_of_values(_VALUES)
        assert _is_table_of_values([["", "RSUs", "PSUs"], ["Granted", "0.5", "(0.1)"], ["Vested", "90.10 $", "$ 91.19"]])

    @pytest.mark.parametrize("rows", [
        [["Rain", "Sun"], ["61", "204"], ["48", "231"]],  # under eight cells
        [["Month", "Rain", "Sun", "Wind"], ["", "61", "", ""], ["", "", "231", ""], ["", "", "", "14"]],  # hardly written
        [["Step", "Kind", "Size", "Place"], ["a1", "b2", "c3", "d4"], ["e5", "f6", "g7", "h8"]],  # names with a digit under them
        [["Month", "2019", "2020", "2021"], ["May", "61", "204", "12"], ["June", "48", "231", "9"]],  # a value in the first row
        [["", "", "", ""], ["May", "61", "204", "12"], ["June", "48", "231", "9"]],  # no name in it
        [["Month", "Rain", "Sun", "Wind"], ["May", "wet", "dull", "12"], ["June", "dry", "bright", "9"]],  # words under the names
        [["T4", "T17", "T4", "T17"], ["4.0", "8.0", "4.0", "8.0"], ["3.5", "7.5", "3.5", "7.5"]],  # the same in panel after panel
    ])
    def test_labels(self, rows: list[list[str]]) -> None:
        assert not _is_table_of_values(rows)



class TestTextInColumns:
    """The examples, questions or prompts of a figure, each in a box of its own: read as before, as a table, which keeps
    the boxes apart."""

    @staticmethod
    def _figure(rows: list[list[str]], *, size: float = 7) -> str:
        def cards(inner: Canvas) -> None:
            inner.setFont("Helvetica", size)
            for number, row in enumerate(rows):
                for column, text in enumerate(row):
                    inner.drawString(6 + 100 * column, 160 - 16 * number, text)

        def draw(canvas: Canvas) -> None:
            _drawing(canvas, cards)
            _caption(canvas)

        return _convert(draw, body=_ACCOUNT)

    def test_sentences_side_by_side_stay_a_table(self) -> None:
        text = self._figure(_CARDS)
        assert "| Click on the icons | Hold the button down | Sum up the numbers |" in text
        assert "| before the time ends | within a few seconds | into the empty field |" in text

    def test_words_side_by_side_are_labels(self) -> None:
        rows = [[" ".join(cell.split()[:2]) for cell in row] for row in _CARDS]
        text = self._figure(rows)
        assert not _is_table(text)
        assert "Click on" in text and "into the" in text

    def test_text_in_columns(self) -> None:
        assert _is_text_in_columns(_CARDS)
        assert _is_text_in_columns([["Submit", "Submit", "Submit"], *_CARDS[:2], ["", "", ""], ["1", "2", "3"], ["4", "5", "6"]])  # two in five
        assert _is_text_in_columns([["Input: \u4eca\u5929\u6211\u4eec\u53bb\u722c\u9ec4\u5c71\u5417", "Golden: \u53bb\u722c\u6cf0\u5c71\u5427\u9ec4\u5c71\u6ca1\u610f\u601d"]])

    @pytest.mark.parametrize("rows", [
        _PARTS, _VALUES, _LABELS,
        [["Submit", "Submit", "Submit"], *_CARDS[:1], ["", "", ""], ["1", "2", "3"]],  # one cell in three
        [["M=20, size = 1000", "M=30, size = 1500"], ["\u03b1 = 4 km^2", "\u03b1 = 6 km^2"]],  # signs and numbers are no words
        [["10 20 30 40 50 60", "0 0.05 0.5 5 50"], ["1 2 3 4 5", "6 7 8 9 10"]],
        [["\u8bad\u7ec3\u96c6", "\u6d4b\u8bd5\u96c6"], ["\u7cbe\u5ea6", "\u53ec\u56de\u7387"]],  # a few letters
        [["", ""], ["", ""]],
    ])
    def test_labels_in_columns(self, rows: list[list[str]]) -> None:
        assert not _is_text_in_columns(rows)


class TestShapesOfAFigure:
    """The squares and dots drawn in the grid of a named figure are parts of the drawing, as while the grid was a table."""

    @staticmethod
    def _keyed(caption: bool) -> str:
        def keyed(inner: Canvas) -> None:
            _labels(inner)
            inner.setLineWidth(0.5)
            inner.rect(194, 29, 8, 8)  # a square before 'high'
            inner.circle(102, 93, 1.5, stroke=0, fill=1)  # a dot before 'peak'

        def draw(canvas: Canvas) -> None:
            _drawing(canvas, keyed)
            if caption:
                _caption(canvas)

        return _convert(draw)

    def test_a_square_beside_a_label_is_no_check_box(self) -> None:
        text = self._keyed(caption=True)
        assert "high" in text.splitlines()
        assert "\u2610" not in text

    def test_a_dot_beside_a_label_is_no_bullet(self) -> None:
        text = self._keyed(caption=True)
        assert "peak" in text.splitlines()
        assert "\u2022" not in text

    def test_they_were_none_in_the_table_either(self) -> None:
        text = self._keyed(caption=False)
        assert _is_table(text)
        assert "\u2610" not in text and "\u2022" not in text


class TestManyDrawingsOnOnePage:
    """Every drawing is compared with every other for the panels of a figure, so a page of very many is not asked."""

    @staticmethod
    def _page(others: int) -> str:
        def draw(canvas: Canvas) -> None:
            _drawing(canvas, lambda inner: _grid(inner, _LABELS))
            _caption(canvas)
            canvas.beginForm("dot", 0, 0, 4, 4)
            canvas.setFont("Helvetica", 4)
            canvas.drawString(0, 0, "o")
            canvas.endForm()
            for number in range(others):
                canvas.saveState()
                canvas.translate(60 + 2.4 * number, 60)  # one line of letters, no table of its own
                canvas.doForm("dot")
                canvas.restoreState()

        return _convert(draw)

    def test_as_many_as_the_bound_are_asked(self) -> None:
        assert not _is_table(self._page(_DRAWINGS_MAX - 1))

    def test_more_are_not(self) -> None:
        assert _is_table(self._page(_DRAWINGS_MAX))

