"""Rules that are horizontal or vertical but for a rounding error (`_straighten_rules`): a slide program writes its
coordinates in units of its own under a matrix that scales them to points, and a rule then ends a ten-thousandth of a
point off the height it starts at."""

from io import BytesIO

import pdfplumber
from reportlab.pdfgen import canvas

from opendockit import convert
from opendockit.extractors._pdf_table_filters import _straighten_rules


UNIT = 12700   # the units of a slide program in a point

ROWS = [["Pack", "Reads text", "Recommends", "Searches"], ["Use", "Receipts", "Products", "Documents"],
        ["Note", "First place", "Gold medal", "First system"]]


def _slide(off_axis: int, *, tilted: float = 0.0, title: str = "", footer: str = "") -> bytes:
    """A table of three rows drawn by its rules alone, open at the sides, in the units of a slide program: each rule ends
    `off_axis` units (1/12700 pt each) off the line it starts on, or `tilted` points when given."""
    columns, top, height = [60, 180, 320, 460, 600], 400, 40
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(720, 540))
    if title:
        pdf.setFont("Helvetica", 24)
        pdf.drawString(60, 470, title)
    pdf.setFont("Helvetica", 11)
    for row, cells in enumerate(ROWS):
        for column, cell in enumerate(cells):
            pdf.drawString(columns[column] + 6, top - row * height - 24, cell)
    if footer:
        pdf.setFont("Helvetica", 24 if title else 14)
        pdf.drawString(columns[0], 60, footer)
        pdf.setFont("Helvetica", 11)
    pdf.saveState()
    pdf.scale(1 / UNIT, 1 / UNIT)
    pdf.setLineWidth(UNIT * 0.75)
    slip = tilted * UNIT if tilted else off_axis
    for line in range(len(ROWS) + 1):
        y = (top - line * height) * UNIT
        pdf.line(columns[0] * UNIT, y, columns[-1] * UNIT, y + slip)
    for x in columns[1:-1]:
        pdf.line(x * UNIT, top * UNIT, x * UNIT + slip, (top - len(ROWS) * height) * UNIT)
    pdf.restoreState()
    pdf.save()
    return buffer.getvalue()


TABLE = ("| Pack | Reads text | Recommends | Searches |\n| --- | --- | --- | --- |\n"
         "| Use | Receipts | Products | Documents |\n| Note | First place | Gold medal | First system |")


class TestRulesOffTheirAxisByARoundingError:
    def test_the_page_is_built_as_meant(self):
        """The rules of the built page are off their axis, each by under a thousandth of a point, and pdfplumber calls
        the horizontal ones vertical."""
        with pdfplumber.open(BytesIO(_slide(1))) as pdf:
            lines = pdf.pages[0].lines
            assert len(lines) == 7 and all(0 < min(line["width"], line["height"]) < 0.001 for line in lines)
            assert not pdf.pages[0].horizontal_edges

    def test_a_table_drawn_by_such_rules_is_found(self):
        assert convert(_slide(1), "a.pdf").sections[0].text == TABLE

    def test_the_text_of_a_cell_is_not_spelled_out(self):
        """The characters of such a page are turned by the same error; taken for text set down the page, the text of
        a cell came with a space after every letter (`R e d w i n e`)."""
        from tests.test_audit_pdf_head import _one_page, _stream

        content = b""
        for row, cells in enumerate([("Wine", "2016", "2021"), ("Red wine", "88%", "84%"), ("White wine", "83%", "78%")]):
            for column, cell in enumerate(cells):   # a text matrix off by a rounding error, as the slide program writes it
                content += (f"BT /F1 11 Tf 1 -0.00000012 -0.00000004 1 {50 + column * 100} {220 - row * 30} Tm "
                            f"({cell}) Tj ET\n").encode()
        for line in range(4):
            content += f"44 {240 - line * 30} m 344 {240 - line * 30} l S\n".encode()
        for x in (44, 144, 244, 344):
            content += f"{x} 240 m {x} 150 l S\n".encode()
        data = _one_page(_stream(content), mediabox=b"[0 0 400 300]")

        with pdfplumber.open(BytesIO(data)) as opened:
            assert not any(char["upright"] for char in opened.pages[0].chars)   # the page is built as meant

        assert convert(data, "a.pdf").sections[0].text == (
            "| Wine | 2016 | 2021 |\n| --- | --- | --- |\n| Red wine | 88% | 84% |\n| White wine | 83% | 78% |")

    def test_text_that_is_turned_stays_turned(self):
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(400, 300))
        pdf.setFont("Helvetica", 11)
        pdf.saveState()
        pdf.transform(1, 0.01, 0.01, 1, 50, 220)   # half a degree: a slant, not an error
        pdf.drawString(0, 0, "Slanted")
        pdf.restoreState()
        pdf.save()
        with pdfplumber.open(BytesIO(buffer.getvalue())) as opened:
            page = opened.pages[0]
            _straighten_rules(page)
            assert not any(char["upright"] for char in page.chars)

    def test_rules_exactly_on_their_axis_read_the_same(self):
        assert convert(_slide(0), "a.pdf").sections[0].text == TABLE

    def test_each_rule_is_set_on_one_axis_and_keeps_its_length(self):
        with pdfplumber.open(BytesIO(_slide(1))) as pdf:
            page = pdf.pages[0]
            before = [(line["x0"], line["top"], max(line["width"], line["height"])) for line in page.lines]
            _straighten_rules(page)
            assert len(page.horizontal_edges) == 4 and len(page.vertical_edges) == 3
            assert [(line["x0"], line["top"], max(line["width"], line["height"])) for line in page.lines] == before
            assert all(min(line["width"], line["height"]) == 0 for line in page.lines)

    def test_a_line_that_is_slanted_is_left_as_it_is(self):
        """A tenth of a point off over its length is a slant a drawing may mean: not straightened."""
        with pdfplumber.open(BytesIO(_slide(0, tilted=0.1))) as pdf:
            page = pdf.pages[0]
            before = [dict(line) for line in page.lines]
            _straighten_rules(page)
            assert [dict(line) for line in page.lines] == before

    def test_short_strokes_that_rise_are_left_as_they_are(self):
        """The strokes of a curve drawn in pieces are a point long and rise by hundredths of one: a slope, not an error."""
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(200, 200))
        pdf.line(50, 50, 60, 50.03)
        pdf.line(50, 80, 60, 80.03)
        pdf.drawString(20, 100, "Two strokes")
        pdf.save()
        with pdfplumber.open(BytesIO(buffer.getvalue())) as opened:
            page = opened.pages[0]
            before = [dict(line) for line in page.lines]
            assert len(before) == 2
            _straighten_rules(page)
            assert [dict(line) for line in page.lines] == before

    def test_a_line_that_runs_to_infinity_is_left(self):
        """A line whose end overflows under a huge matrix has no place to round to: the whole document failed."""
        from tests.test_audit_pdf_head import _one_page, _stream

        big = b"1" + b"0" * 200
        data = _one_page(_stream(b"BT /F1 11 Tf 1 0 0 1 20 150 Tm (A page with a line that runs off) Tj ET\n"
                                 b"q " + big + b" 0 0 1 0 0 cm 0 100 m " + big + b" 100.00001 l S 0 120 m " + big
                                 + b" 120.00001 l S Q\n"), mediabox=b"[0 0 300 200]")

        assert "A page with a line that runs off" in convert(data, "a.pdf").text

    @staticmethod
    def _lines(*spans: tuple[float, float, float]) -> bytes:
        """A page of lines across it (left, right, height), each ending 1/12700 pt off the height it starts at."""
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(720, 540))
        pdf.drawString(60, 500, "Operating profit, by cause")
        pdf.scale(1 / UNIT, 1 / UNIT)
        pdf.setLineWidth(UNIT * 0.75)
        for left, right, height in spans:
            pdf.line(round(left * UNIT), height * UNIT, round(right * UNIT), height * UNIT + 1)
        pdf.save()
        return buffer.getvalue()

    def test_a_single_line_off_its_axis_is_left(self):
        """The rules of a table are off their axis together. The one dashed line across a chart of bars was off alone,
        and set straight it closed the bars into a table: a line with no other of its length is left."""
        with pdfplumber.open(BytesIO(self._lines((180, 600, 100), (60, 300, 200), (320, 400, 300)))) as pdf:
            page = pdf.pages[0]
            before = [dict(line) for line in page.lines]
            assert len(before) == 3 and all(0 < line["height"] < 0.001 for line in before)
            _straighten_rules(page)
            assert [dict(line) for line in page.lines] == before

    def test_two_lines_of_one_length_within_a_point_are_set_straight(self):
        """The ends of two rules of one table differ by the rounding of their own coordinates."""
        with pdfplumber.open(BytesIO(self._lines((180, 600, 100), (180.6, 599.4, 200), (320, 400, 300)))) as pdf:
            page = pdf.pages[0]
            _straighten_rules(page)
            assert [line["height"] == 0 for line in sorted(page.lines, key=lambda line: -line["top"])] == [True, True, False]

    def test_edges_asked_for_before_are_made_again(self):
        """pdfplumber keeps the edges it made from the lines: a caller that asked first sees the straightened ones too."""
        with pdfplumber.open(BytesIO(_slide(1))) as pdf:
            page = pdf.pages[0]
            assert not page.horizontal_edges
            _straighten_rules(page)
            assert len(page.horizontal_edges) == 4

    def test_text_scaled_by_a_negative_number_is_left_as_pdfminer_has_it(self):
        from tests.test_audit_pdf_head import _one_page, _stream

        data = _one_page(_stream(b"BT /F1 11 Tf -100 Tz 1 0 0 1 120 100 Tm (Wine) Tj ET\n"), mediabox=b"[0 0 200 200]")
        with pdfplumber.open(BytesIO(data)) as opened:
            page = opened.pages[0]
            before = [char["upright"] for char in page.chars]
            _straighten_rules(page)
            assert before and [char["upright"] for char in page.chars] == before

    def test_dots_are_left_as_they_are(self):
        """A stroke as short as it is off its axis has no direction to be set on."""
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(200, 200))
        pdf.line(50, 50, 50.03, 50.02)
        pdf.line(50, 80, 50.03, 80.02)
        pdf.drawString(20, 100, "Two dots")
        pdf.save()
        with pdfplumber.open(BytesIO(buffer.getvalue())) as opened:
            page = opened.pages[0]
            before = [dict(line) for line in page.lines]
            _straighten_rules(page)
            assert [dict(line) for line in page.lines] == before


class TestBodySizeOfAPageThatIsATable:
    """`_body_font_size`: where the lines outside ruled tables are the title alone, the body is the size of the cells."""

    def test_the_title_over_a_ruled_table_is_a_heading(self):
        text = convert(_slide(0, title="Three packs that read, recommend and search"), "a.pdf").sections[0].text

        assert text.startswith("# Three packs that read, recommend and search\n\n| Pack |")

    def test_a_line_under_the_table_is_no_title(self):
        """A page number or a source note that is the only line of a page of table is not its title."""
        text = convert(_slide(0, footer="Source: the annual survey of trade"), "a.pdf").sections[0].text

        assert "#" not in text and text.endswith("Source: the annual survey of trade")

    @staticmethod
    def _pages(lines: list[tuple[float, int, float]], cells: dict[float, int], table_top: float = 200.0):
        """Pages of lines (size, characters, bottom) and of the characters of ruled cells by size, with one table."""
        from types import SimpleNamespace

        return [SimpleNamespace(number=1, lines=[SimpleNamespace(size=size, text="x" * count, top=bottom - size, bottom=bottom, height=size, bold=False) for size, count, bottom in lines],
                                cell_sizes=cells, tables=[SimpleNamespace(top=table_top)])]

    def test_the_cells_count_only_under_a_title_that_is_all_the_lines_have(self):
        from opendockit.extractors._pdf_margins import _body_font_size

        # a slide: the title, on two lines over the table, is the most frequent and the largest size of the lines
        assert _body_font_size(self._pages([(24.0, 40, 80.0), (24.0, 40, 110.0), (11.0, 30, 150.0)], {11.0: 900})) == 11.0
        # a report: paragraphs at 10pt under titles at 14pt; its tables hold more characters, at 8pt
        assert _body_font_size(self._pages([(10.0, 500, 80.0), (14.0, 40, 50.0)], {8.0: 5000})) == 10.0
        # a letter or a report with bold headings at the size of its text: many lines of one size, tables in smaller print
        assert _body_font_size(self._pages([(10.0, 60, 40.0 + 14 * line) for line in range(8)], {8.0: 5000})) == 10.0
        # the only line stands under the table: a page number, a source note
        assert _body_font_size(self._pages([(12.0, 40, 700.0)], {8.0: 900})) == 12.0
        # the cells hold fewer characters than the title, or larger ones, or there are no lines at all
        assert _body_font_size(self._pages([(24.0, 80, 80.0)], {11.0: 60})) == 24.0
        assert _body_font_size(self._pages([(10.0, 80, 80.0)], {12.0: 900})) == 10.0
        assert _body_font_size(self._pages([], {12.0: 900})) == 0.0
