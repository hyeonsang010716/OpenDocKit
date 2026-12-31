"""A page whose text lies on its side is read turned upright, between the lines that stand upright over and under it."""

from collections.abc import Callable
from io import BytesIO
from types import SimpleNamespace

import pdfplumber
from PIL import Image
import pytest
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

from opendockit import ConvertOptions, convert
from opendockit.extractors import pdf
from opendockit.extractors._pdf_sideways import (
    _SIDEWAYS_LEAST,
    _count_of_lines,
    _PageOnItsHead,
    _side_of_the_text,
    _SidewaysPage,
    _stands_on_its_head,
    _with_its_text_upright,
)
from tests.builder import pdf_of_glyphs


_ROWS = [("Name of the study", "Country", "Year", "Patients"), ("Delcher et al.", "Norway", "2023", "1,204"),
         ("Sibbesen et al.", "Denmark", "2021", "117"), ("Karissa et al.", "Finland", "2022", "96"),
         ("Korn et al.", "Iceland", "2020", "81")]
_PLACES = (0, 180, 300, 400)
_TABLE = "| Name of the study | Country | Year | Patients |\n| --- | --- | --- | --- |\n" + "\n".join(
    f"| {' | '.join(row)} |" for row in _ROWS[1:])


def _draw_table(page: canvas.Canvas, *, struck: bool = False) -> None:
    """The table with its caption, from (0, 0) down and to the right."""
    page.setFont("Times-Roman", 10)
    page.drawString(0, 0, "Table 1: Studies of the review")
    for y in (-8, -24, -24 - 16 * (len(_ROWS) - 1)):
        page.line(0, y, 480, y)
    for number, row in enumerate(_ROWS):
        for x, text in zip(_PLACES, row, strict=True):
            page.drawString(x, -19 - 16 * number, text)
    if struck:
        page.line(400, -19 - 16 + 3, 422, -19 - 16 + 3)


def _sideways(page: canvas.Canvas, up: bool = True, **options: bool) -> None:
    """The table on its side in the middle of a page of 595 by 842: read from the foot up, or from the head down."""
    page.saveState()
    if up:
        page.translate(200, 160)
        page.rotate(90)
    else:
        page.translate(400, 660)
        page.rotate(-90)
    _draw_table(page, **options)
    page.restoreState()


def _draw_many_lines(page: canvas.Canvas) -> None:
    """Thirty lines on their side, 480pt across the page and 200pt long: more room than they had when they are turned."""
    page.saveState()
    page.translate(60, 500)
    page.rotate(90)
    page.setFont("Times-Roman", 10)
    for line in range(30):
        page.drawString(0, -16 * line, f"Line {line} of the sideways text of this long page")
    page.restoreState()


def _pdf(*pages: object) -> bytes:
    buffer = BytesIO()
    page = canvas.Canvas(buffer, pagesize=(595, 842))
    for draw in pages:
        page.setFont("Times-Roman", 10)
        draw(page)
        page.showPage()
    page.save()
    return buffer.getvalue()


class TestSidewaysPages:
    @pytest.mark.parametrize("up", [True, False])
    def test_a_table_on_its_side_is_a_table(self, up):
        text = convert(_pdf(lambda page: _sideways(page, up)), "a.pdf").text

        assert text == f"<!-- Page 1 -->\n\nTable 1: Studies of the review\n\n{_TABLE}"

    @pytest.mark.parametrize("up", [True, False])
    def test_what_stands_upright_over_and_under_it_keeps_its_place(self, up):
        def draw(page):
            page.drawString(60, 790, "Reports of the clinic 12, 2024")
            _sideways(page, up)
            page.drawString(60, 60, "Received on the third of May")

        text = convert(_pdf(draw), "a.pdf").text

        assert text.split("\n\n")[1:] == ["Reports of the clinic 12, 2024", "Table 1: Studies of the review", _TABLE,
                                          "Received on the third of May"]

    def test_a_running_title_is_left_out_as_on_the_other_pages(self):
        def body(number):
            def draw(page):
                page.drawString(60, 800, "Reports of the clinic 12, 2024")
                page.drawString(500, 800, f"{40 + number}")
                if number == 2:
                    _sideways(page)
                else:
                    for line in range(20):
                        page.drawString(60, 700 - 14 * line, f"Sentence {number}-{line} of the text that goes on for a while here")
            return draw

        text = convert(_pdf(*(body(number) for number in range(5))), "a.pdf").text

        assert text.count("Reports of the clinic") <= 1
        assert "42" not in text.replace("422", "")
        assert _TABLE in text

    def test_text_that_takes_more_room_turned_moves_what_is_under_it_down(self):
        def draw(page):
            _draw_many_lines(page)
            page.drawString(60, 470, "Under it")

        text = convert(_pdf(draw), "a.pdf").text

        assert text.index("Line 0 of") < text.index("Line 29 of") < text.index("Under it")

    @pytest.mark.parametrize("turn", [90, 180, 270])
    def test_on_a_page_that_is_turned_itself(self, turn):
        def draw(page):
            page.setPageRotation(turn)
            if turn == 180:
                _sideways(page)
            else:
                page.translate(60, 600)
                _draw_table(page)

        assert _TABLE in convert(_pdf(draw), "a.pdf").text

    def test_the_sides_of_its_grid_are_turned_with_it(self):
        def draw(page):
            page.translate(200, 200)
            page.rotate(90)
            page.setFont("Times-Roman", 10)
            page.grid([-10, 170, 290, 400], [0, -30, -60, -90])
            for row, texts in enumerate((("Study of the clinic", "Country", "Year"), ("", "Norway", "2023"), ("Korn", "", "2020"))):
                for x, text in zip((0, 180, 300), texts, strict=True):
                    page.drawString(x, -19 - 30 * row, text)

        text = convert(_pdf(draw), "a.pdf").text

        assert "| Study of the clinic | Country | Year |" in text
        assert "| | Norway | 2023 |" in text and "| Korn | | 2020 |" in text

    def test_the_words_of_a_widely_justified_line_stay_together(self):
        """Read by the same repair as on an upright page: pdfminer makes each such word a line of its own."""
        words = ("The internationalization of responsibilities is extraordinarily demanding for a small team, and the administrators "
                 "acknowledged the responsibilities that internationalization brings to every department while the documentation "
                 "of characteristics remains incomplete.")

        def draw(page):
            page.translate(200, 160)
            page.rotate(90)
            style = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=12, alignment=TA_JUSTIFY)
            paragraph = Paragraph(words, style)
            paragraph.wrap(150, 400)
            paragraph.drawOn(page, 0, 0)

        text = convert(_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text.split() == words.split()

    def test_columns_named_on_end_belong_to_the_table(self):
        def draw(page):
            _sideways(page)
            page.drawString(150, 400, "On end")

        assert "Table 1: Studies" in convert(_pdf(draw), "a.pdf").text.split("\n\n")[1]

    @pytest.mark.parametrize("place", [(200, 160, 90), (400, 660, -90), (560, 700, 180)])
    def test_cells_near_each_other_stay_apart(self, place, monkeypatch):
        """The cells of a row end 6pt before the next, less than two letters are wide, and are drawn column by column."""
        rows = [("Admission", "No smoking and no alcohol"), ("Nutrition", "Powder or solution before"), ("Fasting", "For ten hours before it and not less")]

        def draw(page):
            page.translate(*place[:2])
            page.rotate(place[2])
            page.setFont("Times-Roman", 10)
            for column in (1, 0):
                for number, row in enumerate(rows):
                    page.drawString(120 if column else 114 - page.stringWidth(row[0], "Times-Roman", 10), -16 * number, row[column])

        read = []
        monkeypatch.setattr(pdf, "_with_its_text_upright", lambda page: read.append(_with_its_text_upright(page)) or read[-1])
        convert(_pdf(draw), "a.pdf")

        assert isinstance(read[0], _SidewaysPage)
        assert {line["text"].strip() for line in read[0].objects["textlinehorizontal"]} == {cell for row in rows for cell in row}
        assert "".join(char["text"] for char in read[0].chars) == "".join(row[column] for column in (1, 0) for row in rows)

    def test_a_raised_number_stays_in_its_word(self):
        def draw(page):
            page.translate(200, 160)
            page.rotate(90)
            page.setFont("Times-Roman", 10)
            for line in range(5):
                page.drawString(0, -12 * line, "An area of some square metres of the land beside the river")
            page.drawString(0, -60, "An area of 30 m")
            page.setFont("Times-Roman", 6)
            page.drawString(page.stringWidth("An area of 30 m", "Times-Roman", 10), -56, "2")

        assert "An area of 30 m^2" in convert(_pdf(draw), "a.pdf").text


class TestLeftAsTheyWere:
    def test_upright_text_beside_it(self):
        def draw(page):
            _sideways(page)
            for line in range(8):
                page.drawString(420, 640 - 20 * line, f"Upright {line}")

        text = convert(_pdf(draw), "a.pdf").text

        assert "\n".join(f"Upright {line}" for line in range(8)) in text
        assert text.index("Upright 7") < text.index("Studies of the review")

    def test_a_label_up_the_side_of_a_figure(self):
        def draw(page):
            for line in range(8):
                page.drawString(60, 780 - 14 * line, f"Sentence {line} over the figure, which has a label up its side")
            page.drawString(60, 200, "Figure 1: Patients by year")
            page.translate(60, 300)
            page.rotate(90)
            page.drawString(0, 0, "Share of the patients who reported an adverse event in a year (%)")

        assert convert(_pdf(draw), "a.pdf").text.endswith("Figure 1: Patients by year\n\nShare of the patients who reported an adverse event in a year (%)")

    def test_an_identifier_up_the_margin_of_a_page_without_text(self):
        def draw(page):
            page.translate(30, 200)
            page.rotate(90)
            page.drawString(0, 0, "arXiv:2411.01234v1 [cs.CL]")

        assert convert(_pdf(draw), "a.pdf").text == "<!-- Page 1 -->\n\narXiv:2411.01234v1 [cs.CL]"


    def test_an_upright_table_whose_columns_are_named_on_end(self):
        """The names are more letters than the rest of the table."""
        def draw(page):
            for number in range(6):
                page.line(60, 500 - 20 * number, 540, 500 - 20 * number)
            page.line(60, 640, 540, 640)
            for column in range(14):
                x = 60 if not column else 90 + 34.6 * (column - 1)
                page.line(x, 400, x, 640)
            for column in range(13):
                page.saveState()
                page.translate(80 + 34.6 * column if not column else 110 + 34.6 * (column - 1), 505)
                page.rotate(90)
                page.drawString(0, 0, f"Region number {column} of it")
                page.restoreState()
            for row in range(5):
                for column in range(13):
                    page.drawString(65 if not column else 95 + 34.6 * (column - 1), 486 - 20 * row, str(row * column))

        text = convert(_pdf(draw), "a.pdf").text

        assert "| 0 | 4 | 8 | 12 | 16 |" in text
        assert "| Region number 0 of it | Region number 1 of it |" in text

    @pytest.mark.parametrize(("lines", "is_turned"), [(1, False), (2, False), (3, True)])
    def test_a_stamp_up_the_margin_is_a_line_or_two(self, lines, is_turned):
        chars = [_char("x", 10 + 12 * line, 100 + 5 * letter) for line in range(lines) for letter in range(100)]

        assert (_count_of_lines(chars) >= 3) is is_turned

    def test_a_raised_number_is_no_line_of_its_own(self):
        chars = [_char("x", 10 + 3 * (letter % 10 == 9), 100 + 5 * letter) for letter in range(100)]

        assert _count_of_lines(chars) == 1

    def test_a_page_with_more_upright_text(self):
        upright = [{**_char("x", 10, 10), "matrix": (10.0, 0, 0, 10.0, 10, 10), "upright": True}] * 110

        assert _side_of_the_text([_char("x", 10, 10 + number) for number in range(100)]) == 1
        assert _side_of_the_text([*upright, *(_char("x", 10, 10 + number) for number in range(100))]) == 0

    def test_a_scan_with_a_stamp_keeps_the_stamp(self):
        def draw(page):
            page.saveState()
            page.translate(580, 200)
            page.rotate(90)
            page.drawString(0, 0, "Downloaded from the journals of the press by the University of Oslo on 12 May")
            page.restoreState()

        assert "Downloaded from the journals" in convert(_pdf(draw, draw, draw), "a.pdf").text


class TestBesideTheText:
    def test_a_panel_behind_the_page_mixes_no_lines(self):
        """The panel reaches past the upright lines over the text, which the turned text began beside."""
        def draw(page):
            page.setFillGray(0.93)
            page.rect(40, 60, 515, 720, stroke=0, fill=1)
            page.setFillGray(0)
            for line in range(4):
                page.drawString(60, 760 - 14 * line, f"Caption line {line} that stands upright over the text")
            page.translate(55, 150)
            page.rotate(90)
            for line in range(14):
                page.drawString(0, -14 * line, f"Sideways line {line} of the text, which goes on until it is as long as the panel is high")

        text = convert(_pdf(draw), "a.pdf").text

        places = [text.index(f"Caption line {line}") for line in range(4)] + [text.index(f"Sideways line {line} ") for line in range(14)]
        assert places == sorted(places)

    def test_a_stamp_on_the_other_side_is_read_its_own_way(self):
        def draw(page):
            page.saveState()
            page.translate(40, 500)
            page.rotate(-90)
            page.drawString(0, 0, "Author Manuscript")
            page.restoreState()
            _sideways(page)
            page.translate(330, 160)
            page.rotate(90)
            for line in range(4):
                page.drawString(0, -14 * line, "A note under the table: the patients of the clinic were asked for it")

        text = convert(_pdf(draw), "a.pdf").text

        assert _TABLE in text
        assert text.rstrip().endswith("\n\nAuthor Manuscript")

    def test_the_page_is_as_wide_as_it_was_high(self):
        """Text read from the foot up ends at the head of the page: past the width the page had."""
        def draw(page):
            page.translate(200, 350)
            page.rotate(90)
            _draw_table(page)

        with pdfplumber.open(BytesIO(_pdf(draw)), laparams={}) as opened:
            turned = _with_its_text_upright(opened.pages[0])
            assert max(char["x1"] for char in turned.chars) > 595
            assert turned.width == 842

    def test_the_value_of_a_field_is_written_once(self):
        def draw(page):
            _sideways(page)
            page.drawString(60, 60, "Name:")
            page.acroForm.textfield(name="who", value="Hildegard", x=100, y=50, width=150, height=20)

        assert convert(_pdf(draw), "a.pdf").text.count("Hildegard") == 1


class TestPlacesOfThePageAsItWas:
    """What stands at a place of the page as it is drawn says nothing about the line that is there once the page is turned."""

    def test_a_note_gets_no_label_from_a_turned_line(self):
        def draw(page):
            _sideways(page)
            page.freeTextAnnotation("Seen by the clerk", "/Helv 10 Tf 0 g", (320, 628, 420, 642))

        text = convert(_pdf(draw), "a.pdf").text

        assert "Seen by the clerk" in text
        assert "review: Seen" not in text


class TestWhatStandsOnThePage:
    def test_links(self):
        def draw(page):
            page.drawString(60, 790, "Reports of the clinic")
            page.linkURL("https://example.org/clinic", (60, 786, 160, 802))
            _sideways(page)
            # "Norway": 180 to 212 along the text, its line 35 under the caption
            page.linkURL("https://example.org/norway", (200 + 32, 160 + 179, 200 + 44, 160 + 214))

        text = convert(_pdf(draw), "a.pdf", ConvertOptions(keep_links=True)).text

        assert "[Norway](https://example.org/norway)" in text
        assert "[Reports of the clinic](https://example.org/clinic)" in text

    @pytest.mark.parametrize("y", [760, 470])
    def test_struck_text_over_and_under_it(self, y):
        def draw(page):
            _draw_many_lines(page)
            page.drawString(60, y, "The fee is 4,000 won")
            page.line(60 + page.stringWidth("The fee is ", "Times-Roman", 10), y + 3,
                      60 + page.stringWidth("The fee is 4,000 won", "Times-Roman", 10), y + 3)

        assert "The fee is ~~4,000 won~~" in convert(_pdf(draw), "a.pdf").text

    def test_struck_text(self):
        assert "| ~~1,204~~ |" in convert(_pdf(lambda page: _sideways(page, struck=True)), "a.pdf").text

    @pytest.mark.parametrize("up", [True, False])
    def test_words(self, up):
        found = convert(_pdf(lambda page: _sideways(page, up)), "a.pdf", ConvertOptions(page_pictures=True)).page_pictures[0].words
        where = {word[0]: word[1:3] for word in found}

        assert where["Norway"][0] < where["2023"][0] < where["1,204"][0]
        assert where["Norway"][1] < where["Denmark"][1] < where["Finland"][1]


def _char(text: str, x: float, y: float, size: float = 10.0, side: int = 1) -> dict:
    return {"text": text, "x0": x, "x1": x + 5, "top": 100 - y, "bottom": 100 - y + size, "size": size,
            "matrix": (0.0, side * size, -side * size, 0.0, x, y)}


def test_the_side_of_the_text():
    text = [_char("a", 0, 0)] * _SIDEWAYS_LEAST

    assert _side_of_the_text(text) == 1
    assert _side_of_the_text([_char("a", 0, 0, side=-1)] * _SIDEWAYS_LEAST) == -1
    assert _side_of_the_text(text[1:]) == 0


def test_what_is_drawn_is_turned_with_the_text():
    def draw(page):
        _draw_many_lines(page)
        for y in (490, 710):  # the sides of its frame, 10pt from the ends of its lines
            page.line(50, y, 550, y)
        page.line(300, 490, 300, 710)  # a rule along the lines, from side to side
        page.drawString(60, 780, "Over it")
        page.rect(20, 20, 555, 802)  # the frame of the page
        for y in (600, 100):
            path = page.beginPath()
            path.moveTo(450, y)
            path.curveTo(460, y + 30, 480, y + 30, 500, y + 7)
            page.drawPath(path)
        page.drawString(60, 60, "Under it")

    with pdfplumber.open(BytesIO(_pdf(draw)), laparams={}) as opened:
        turned = _with_its_text_upright(opened.pages[0])
        assert isinstance(turned, _SidewaysPage)
        left, right = sorted((line for line in turned.lines if line["height"]), key=lambda line: line["x0"])
        # the text begins on the page where its frame began
        assert (left["top"], left["width"], left["height"]) == (right["top"], right["width"], right["height"]) == pytest.approx(
            (842 - 710, 0, 500))
        first = next(char for char in turned.chars if char["text"] == "L")
        assert (first["x0"] - left["x0"], right["x0"] - left["x0"]) == pytest.approx((10, 220), abs=1)
        assert len(turned.curves) == 2
        for curve in turned.curves:
            xs, ys = [x for x, _ in curve["pts"]], [y for _, y in curve["pts"]]
            assert (min(xs), min(ys), max(xs), max(ys)) == pytest.approx(
                (curve["x0"], curve["top"], curve["x1"], curve["bottom"]), abs=1)


@pytest.mark.parametrize("up", [True, False])
def test_the_turned_page_is_the_page_drawn_upright(up):
    """Every place on it is as far from the first letter as on a page the same table was drawn upright on."""
    def upright(page):
        page.translate(60, 600)
        _draw_table(page)

    def lying(page):
        _sideways(page, up)
        page.drawString(60, 60, "Under it")

    def places(page, text):
        first = next(char for char in page.chars if char["text"] == text[0])
        x, top, base = first["x0"], first["top"], first["matrix"][5]
        chars = [(char["text"], char["x0"] - x, char["top"] - top, char["x1"] - x, char["bottom"] - top, char["size"], char["upright"],
                  *char["matrix"][:4], char["matrix"][4] - x, char["matrix"][5] - base, char["y0"] - base, char["y1"] - base)
                 for char in page.chars if char["bottom"] < page.height - 100]
        rules = [(line["x0"] - x, line["top"] - top, line["x1"] - x, line["bottom"] - top, line["y0"] - base, line["y1"] - base,
                  *sorted(number for a, b in line["pts"] for number in (a - x, b - top))) for line in page.lines]
        return sorted(chars), sorted(rules)

    with pdfplumber.open(BytesIO(_pdf(upright, lying)), laparams={}) as opened:
        drawn, page = opened.pages
        turned = _with_its_text_upright(page)
        assert isinstance(turned, _SidewaysPage)
        for one, other in zip(places(turned, "Table"), places(drawn, "Table"), strict=True):
            assert len(one) == len(other) > 2
            for a, b in zip(one, other, strict=True):
                assert a == pytest.approx(b, abs=0.01)
        under, before = (next(char for char in chars if char["text"] == "U") for chars in (turned.chars, page.chars))
        assert under["matrix"][5] - under["y0"] == pytest.approx(before["matrix"][5] - before["y0"])
        assert (under["x0"], turned.height - under["bottom"]) == pytest.approx((before["x0"], under["y0"]))


def _on_its_head(draw: Callable[[canvas.Canvas], None]) -> Callable[[canvas.Canvas], None]:
    def turned(page: canvas.Canvas) -> None:
        page.saveState()
        page.translate(595, 842)
        page.rotate(180)
        draw(page)
        page.restoreState()
    return turned


def _page_of_text(page: canvas.Canvas) -> None:
    page.setFont("Times-Bold", 18)
    page.drawString(72, 770, "Rules of the house")
    page.setFont("Times-Roman", 10)
    for number, line in enumerate(("Nobody may enter the garden after dark, and the gate is", "closed by the last one who leaves it.")):
        page.drawString(72, 730 - 12 * number, line)
    page.translate(60, 600)
    _draw_table(page, struck=True)


class TestPageOnItsHead:
    def test_it_is_read_as_the_page_on_its_feet(self):
        expected = convert(_pdf(_page_of_text), "a.pdf").text

        assert convert(_pdf(_on_its_head(_page_of_text)), "a.pdf").text == expected
        assert expected.startswith("<!-- Page 1 -->\n\n# Rules of the house\n\nNobody may enter the garden")
        assert "| Norway | 2023 | ~~1,204~~ |" in expected
        assert "| Karissa et al. | Finland | 2022 | 96 |" in expected

    def test_every_place_is_that_of_the_page_on_its_feet(self):
        def places(page):
            chars = [(char["text"], char["x0"], char["top"], char["x1"], char["bottom"], char["size"], char["upright"], *char["matrix"],
                      char["y0"], char["y1"]) for char in page.chars]
            return sorted(chars), sorted((line["x0"], line["top"], line["x1"], line["bottom"], *sorted(line["pts"])[0]) for line in page.lines)

        with pdfplumber.open(BytesIO(_pdf(_page_of_text, _on_its_head(_page_of_text))), laparams={}) as opened:
            drawn, page = opened.pages
            turned = _with_its_text_upright(page)
            assert isinstance(turned, _PageOnItsHead)
            assert turned.turned((0.0, 0.0, 100.0, 50.0)) == (495.0, 792.0, 595.0, 842.0)
            for one, other in zip(places(turned), places(drawn), strict=True):
                assert len(one) == len(other) > 2
                for a, b in zip(one, other, strict=True):
                    assert a == pytest.approx(b, abs=0.02)

    def test_text_on_its_side_does_not_keep_it(self):
        def draw(page):
            _on_its_head(_page_of_text)(page)
            page.translate(20, 100)
            page.rotate(90)
            for x in range(0, 700, 230):
                page.drawString(x, 0, "Downloaded from the library of the town on 3 May")

        assert "| Karissa et al. | Finland | 2022 | 96 |" in convert(_pdf(draw), "a.pdf").text

    def test_a_page_of_pictures_with_a_few_words_on_their_head_is_left(self):
        def draw(page):
            for y, colour in ((500, "red"), (200, "blue")):
                page.drawInlineImage(Image.new("RGB", (40, 40), colour), 100, y, 200, 200)
            _on_its_head(lambda over: over.drawString(72, 800, "Printed in Korea"))(page)

        text = convert(_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text.startswith("[Image]") and text.endswith("Printed in Korea")

    def test_a_leaf_to_be_folded_is_left(self):
        def draw(page):
            page.drawString(72, 300, "The half that stands on its feet is read as it is.")
            _on_its_head(lambda over: over.drawString(72, 300, "The other half stands on its head."))(page)

        # (a line drawn at once is read on its head too)
        assert convert(_pdf(draw), "a.pdf").text == (
            "<!-- Page 1 -->\n\nThe other half stands on its head.\n\nThe half that stands on its feet is read as it is.")

    def test_a_number_put_on_the_page_later_does_not_keep_it(self):
        def draw(page):
            _on_its_head(_page_of_text)(page)
            page.drawString(290, 20, "17")

        assert "| Karissa et al. | Finland | 2022 | 96 |" in convert(_pdf(draw), "a.pdf").text

    def test_letters_of_a_negative_size_stand_on_their_feet(self):
        def draw(page):
            page.setFont("Times-Roman", -10)
            page.saveState()
            page.transform(-1, 0, 0, -1, 0, 0)
            page.drawString(-72, -700, "Drawn at a negative size through a matrix that turns it over.")
            page.restoreState()

        with pdfplumber.open(BytesIO(_pdf(draw)), laparams={}) as opened:
            assert opened.pages[0].chars[0]["matrix"][0] < 0
            assert _with_its_text_upright(opened.pages[0]) is opened.pages[0]

    def test_mirrored_text_stands_on_its_feet(self):
        chars = [{"text": "a", "matrix": (-10.0, 0.0, 0.0, down, 300.0, 400.0), "adv": 5.0} for down in (-10.0, 10.0)]

        def stands(chars, images=()):
            return _stands_on_its_head(SimpleNamespace(chars=chars, images=images))

        assert stands(chars[:1] * 10) and stands(chars[:1] * 40, ["a picture"])
        assert not stands(chars[:1] * 9) and not stands(chars[:1] * 39, ["a picture"])
        assert not stands(chars[1:] * 10)

    def test_the_direction_of_its_lines_is_that_of_the_page_as_it_is_read(self):
        lines = ("PDF ץבוק", ".ץבוק םולש ץבוק", ".םולש ץבוק")
        runs = [(72, 760 - 16 * number, 10, line, False) for number, line in enumerate(lines)]
        expected = convert(pdf_of_glyphs(runs), "a.pdf").text

        assert "קובץ PDF" in expected
        assert convert(pdf_of_glyphs(runs, rotate=180), "a.pdf").text == expected
