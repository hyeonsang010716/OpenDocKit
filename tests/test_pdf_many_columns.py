"""Pages set in three columns of running text or more: read column by column, between what crosses the columns."""

import random
import re

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_many_columns import _text_columns
from opendockit.extractors._pdf_model import _Line
from tests import builder
from tests.test_pdf_reading_order import _drawn_page


_WORDS = ("the council voted on the new road past the river. The people of the town came to hear what was said about it "
          "before the winter set in. Then the mayor spoke of the cost and of the trees that would have to go. Later").split()
_LEFTS = (40, 220, 400)
_WIDTH = 165


def _prose(name: str, count: int, width: float = _WIDTH, size: float = 9) -> list[str]:
    """`count` lines of running text that nearly fill a column, each beginning with a word of its own (`name` and a number)."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    lines, word = [], len(name)
    for number in range(count):
        line = f"{name}{number}"
        while stringWidth(f"{line} {_WORDS[word % len(_WORDS)]}", "Helvetica", size) <= width:
            line += f" {_WORDS[word % len(_WORDS)]}"
            word += 1
        lines.append(line)
    return lines


def _draw(pdf, x: float, top: float, lines: list[str], size: float = 9, pitch: float = 14) -> None:
    pdf.setFont("Helvetica", size)
    for number, line in enumerate(lines):
        pdf.drawString(x, 792 - top - number * pitch, line)


def _read(draw) -> str:
    return convert(_drawn_page(draw), "a.pdf", ConvertOptions(page_markers=False)).text


def _in_order(text: str, *parts: str) -> bool:
    places = [text.index(part) for part in parts]
    return places == sorted(places)


class TestColumnsAreReadOneAfterTheOther:
    @pytest.mark.parametrize("on_its_head", [False, True])
    def test_three_columns_of_level_lines(self, on_its_head):
        """The lines of the three columns stand level, a little apart: they were the rows of a table without a grid."""
        def draw(pdf):
            if on_its_head:
                pdf.translate(*pdf._pagesize)
                pdf.rotate(180)
            for name, x in zip("abc", _LEFTS, strict=True):
                _draw(pdf, x, 100, _prose(name, 40))

        text = _read(draw)

        assert "|" not in text
        assert _in_order(text, *(f"{name}{number} " for name in "abc" for number in range(40)))

    def test_a_heading_across_the_page_parts_two_stories(self):
        def draw(pdf):
            for start, top in ((0, 100), (20, 430)):
                for name, x in zip("abc", _LEFTS, strict=True):
                    _draw(pdf, x, top, [line.replace(name, f"{name}{'x' if start else 'y'}", 1) for line in _prose(name, 20)])
            _draw(pdf, 40, 60, ["The first story of the day is about the road"], size=20)
            _draw(pdf, 40, 405, ["The second story of the day is about the river"], size=20)

        text = _read(draw)

        assert _in_order(text, "The first story", "ay0 ", "ay19 ", "by0 ", "by19 ", "cy0 ", "cy19 ",
                         "The second story", "ax0 ", "ax19 ", "bx0 ", "bx19 ", "cx0 ", "cx19 ")

    def test_a_heading_over_two_columns_leaves_the_third_whole(self):
        """What crosses the first two columns is read after what is above it there; the third column is read last, unbroken."""
        def draw(pdf):
            for name, x in zip("ab", _LEFTS[:2], strict=True):
                _draw(pdf, x, 100, _prose(name, 15))
                _draw(pdf, x, 366, _prose(f"{name}{name}", 15))
            _draw(pdf, 40, 335, ["A box over two of the columns"], size=18)
            _draw(pdf, 400, 100, _prose("c", 36))

        text = _read(draw)

        assert _in_order(text, "a0 ", "a14 ", "b0 ", "b14 ", "A box over", "aa0 ", "aa14 ", "bb0 ", "bb14 ", "c0 ", "c18 ", "c35 ")

    def test_a_caption_between_the_columns_does_not_cut_the_text_set_around_it(self):
        """The caption reaches a little over both columns beside it, whose own lines stand level with it."""
        def draw(pdf):
            for name, x in zip("ac", (40, 400), strict=True):
                _draw(pdf, x, 100, _prose(name, 40))
            _draw(pdf, 220, 100, _prose("b", 12))
            _draw(pdf, 220, 492, _prose("d", 12))
            _draw(pdf, 215, 463, ["The old bridge in the year of the flood"], size=9)

        text = _read(draw)

        assert _in_order(text, "a0 ", "a25 ", "a39 ", "b0 ", "b11 ", "The old bridge", "d0 ", "d11 ", "c0 ", "c25 ", "c39 ")

    def test_a_heading_of_the_whole_section_that_ends_before_its_last_column(self):
        """The columns stop at its height, the third as well: that one was read to its end after both sections."""
        def draw(pdf):
            for start, top in ((0, 100), (1, 420)):
                for name, x in zip("abc", _LEFTS, strict=True):
                    _draw(pdf, x, top, _prose(f"{name}{'xy'[start]}", 18))
                _draw(pdf, 40, top - 22, [f"Section {start} of the report on the towns"], size=16)

        text = _read(draw)

        assert _in_order(text, "Section 0", "ax0 ", "bx17 ", "cx0 ", "cx17 ", "Section 1", "ay0 ", "by0 ", "cy0 ", "cy17 ")

    def test_running_heads_over_the_columns_are_read_before_them(self):
        def draw(pdf):
            for name, x, head in zip("abc", _LEFTS, ("Annual report", "Number 12", "Page 7"), strict=True):
                _draw(pdf, x, 100, _prose(name, 30))
                _draw(pdf, x, 74, [head])

        assert _in_order(_read(draw), "Annual report", "Number 12", "Page 7", "a0 ", "a29 ", "b0 ", "c0 ")

    def test_notes_under_the_columns_are_read_after_the_text(self):
        def draw(pdf):
            for number, (name, x) in enumerate(zip("abc", _LEFTS, strict=True), 1):
                _draw(pdf, x, 100, _prose(name, 30))
                _draw(pdf, x, 530, [f"{number} See the minutes of the council"], size=7)

        assert _in_order(_read(draw), "a29 ", "b0 ", "b29 ", "c0 ", "c29 ", "1 See", "2 See", "3 See")

    def test_an_arabic_page_is_read_from_its_right_column(self):
        def line(name: str, number: int) -> str:
            return f"{number:02d}{name} " + "םלועה .לש םולשה תא"

        runs = [(x, 700 - 12 * number, 10, line(name, number), False)
                for name, x in zip("גבא", (40, 220, 400), strict=True) for number in range(20)]

        text = convert(builder.pdf_of_glyphs(runs), "a.pdf", ConvertOptions(page_markers=False)).text

        places = [min(text.find(f"{name}00"), text.find(f"00{name}")) if f"{name}00" in text and f"00{name}" in text
                  else max(text.find(f"{name}00"), text.find(f"00{name}")) for name in "אבג"]
        assert -1 not in places
        assert places == sorted(places)


class TestTheNoticesOfANewspaper:
    """Many short paragraphs under each other, in five columns: the page was one table of a hundred rows, each of them made of
    the lines of five notices."""

    def test_a_space_after_the_full_stop_of_a_chinese_text(self):
        """The lines are spread to the width of the column, and what is drawn after a full stop stands a space away."""
        from tests.test_pdf import _FONT, _korean_pdf

        text = "本公司董事會全體成員保證公告內容真實準確。 本次會議應到董事九名實到九名。 會議由董事長主持。 經審議形成以下決議"

        def draw(pdf, index):
            pdf.setFont(_FONT, 9)
            for name, x in zip("甲乙丙", _LEFTS, strict=True):
                for number in range(30):
                    start = number * 7 % 40
                    pdf.drawString(x, 700 - number * 13, f"{name}{number:02d}{(text + text)[start:start + 15]}")

        read = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert "|" not in read
        assert _in_order(read, *(f"{name}{number:02d}" for name in "甲乙丙" for number in range(30)))

    def test_paragraphs_that_end_each_at_its_own_height(self):
        """Where no column has a full line there is no gap between rows: with paragraphs of two lines and three it happens by chance."""
        def draw(pdf):
            for column, (name, x) in enumerate(zip("abc", _LEFTS, strict=True)):
                short = set(random.Random(81 + column).sample(range(1, 48), 22))
                _draw(pdf, x, 100, [f"{name}{number} it ends." if number in short else line for number, line in enumerate(_prose(name, 48))], pitch=12)

        read = _read(draw)

        assert "|" not in read
        assert _in_order(read, *(f"{name}{number} " for name in "abc" for number in range(48)))


class TestWhatIsNoColumn:
    def test_a_table_of_texts_whose_rows_end_together_stays_one(self):
        """Cells of three lines, a gap over the whole width under each row."""
        def draw(pdf):
            for row in range(8):
                for name, x in zip("abc", _LEFTS, strict=True):
                    _draw(pdf, x, 100 + row * 48, [f"{name}r{row}{line}" for line in _prose("n", 3, 140)], pitch=11)

        text = _read(draw)

        assert _in_order(text, "ar0n0", "br0n0", "cr0n0", "ar1n0", "br1n0", "cr1n0", "ar7n0", "br7n0", "cr7n0")

    @pytest.mark.parametrize("space", [3, 5])
    def test_the_rows_of_a_table_with_little_space_between_them(self, space):
        """The last lines of the cells are short, and all of them end together: rows set as close as the program sets them by itself."""
        cells = [("Frames may be delivered late. The", "firm was chosen last", "The work would stop for weeks and", "crews move",
                  "Order the frames from a second", "firm"),
                 ("Costs may rise. The price of steel", "went up again", "The budget would not be enough for", "the roof",
                  "Ask the bank for a credit line and", "wait")]

        def draw(pdf):
            for row in range(12):
                for column, (name, x) in enumerate(zip("abc", _LEFTS, strict=True)):
                    first, second = cells[row % 2][2 * column:2 * column + 2]
                    _draw(pdf, x, 100 + row * (22 + space), [f"{name}{row} {first}", second], pitch=11)

        assert _in_order(_read(draw), *(f"{name}{row} " for row in range(12) for name in "abc"))

    @pytest.mark.parametrize("level, columns", [(True, 0), (False, 3)])
    def test_a_chinese_table_with_a_space_after_its_full_stops(self, level, columns):
        """Sentences may end inside its cells as well; what tells it from a text is that the cells of a row end together."""
        lines = []
        for column, x in enumerate((40.0, 220.0, 400.0)):
            for row in range(7):
                for line in range(6):
                    top = 100.0 + row * 77 + line * 11 + (0 if level else column * 22)
                    lines.append(_Line(top=top, bottom=top + 9, x0=x, x1=x + 150, size=9, text="供應商交貨延遲。 工程因此停止施工"))

        assert len(_text_columns(sorted(lines, key=lambda line: line.top), 612.0, [])) == columns

    def test_columns_of_numbers_are_a_table(self):
        """Three numbers with spaces between them are not three words of a text ('3.5 3.3 3.6')."""
        def draw(pdf):
            for row in range(20):
                _draw(pdf, 40, 100 + row * 12, [f"Revenue of the year in part {row}"])
                for column in range(9):
                    _draw(pdf, 230 + column * 38, 100 + row * 12, [f"{row + column}.{column}1"])

        text = _read(draw)

        assert "| Revenue of the year in part 7 | 7.01 | 8.11 |" in text

    @pytest.mark.parametrize("ruled", [True, False])
    @pytest.mark.parametrize("cells", [
        ("東京都千代田區大手町一丁目", "東方文化株式會社東京本部", "圖書出版及廣告設計制作"),
        ("서울특별시 종로구 세종대로 일길", "한국 문화 예술 진흥 재단 본부", "도서 출판 유통 및 광고 제작"),
    ], ids=["chinese", "korean"])
    def test_a_list_in_a_script_without_small_letters_is_read_row_by_row(self, cells, ruled):
        """Every line of a column is as wide as the others and the next word never has room, as in a text."""
        from tests.test_pdf import _FONT, _korean_pdf

        def draw(pdf, index):
            pdf.setFont(_FONT, 10)
            for row in range(20):
                for x, cell in zip(_LEFTS, cells, strict=True):
                    pdf.drawString(x, 700 - row * 14, cell)
                if ruled:
                    pdf.line(40, 696 - row * 14, 570, 696 - row * 14)

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        places = [[found.start() for found in re.finditer(cell, text)] for cell in cells]
        assert [len(column) for column in places] == [20, 20, 20]
        assert all(a < b < c for a, b, c in zip(*places, strict=True))
        assert all(c < a for c, a in zip(places[2], places[0][1:], strict=False))

    def test_a_table_of_sentences_on_two_lines_keeps_its_middle_column(self):
        def draw(pdf):
            for row in range(16):
                top = 100 + row * 24
                pdf.line(40, 792 - top + 10, 570, 792 - top + 10)
                for x, cell in zip(_LEFTS, (("Frames may be delivered late by", "the firm that was chosen last"),
                                           ("The work would stop for weeks", "and the crews would be moved"),
                                           ("Order the frames from a second", "firm and keep them in reserve")), strict=True):
                    _draw(pdf, x, top, [f"{cell[0]}", cell[1]], pitch=11)

        text = _read(draw)

        assert text.count("The work would stop for weeks") == 16
        assert _in_order(text, "Frames may", "The work would", "Order the frames")
        assert text.index("Order the frames") < text.index("Frames may", text.index("Frames may") + 1)

    def test_a_line_that_ends_in_a_value_crosses_the_columns_all_the_same(self):
        """The value at the end of the row stands in the last column, and is no line of its text."""
        def draw(pdf):
            for name, x in zip("abc", _LEFTS, strict=True):
                _draw(pdf, x, 100, _prose(name, 15))
                _draw(pdf, x, 366, _prose(f"{name}{name}", 15))
            _draw(pdf, 40, 331, ["Total of the grants that were paid to all of the towns in the valley and all along the river in the year"])
            _draw(pdf, 540, 331, ["1,250"])

        text = _read(draw)

        assert _in_order(text, "a0 ", "a14 ", "b14 ", "c14 ", "Total of the grants", "aa0 ", "bb0 ", "cc0 ", "cc14 ")


class TestPartsWithColumnsOfTheirOwn:
    @pytest.mark.parametrize("first", [True, False], ids=["above", "below"])
    def test_a_story_in_two_columns_beside_one_in_three(self, first):
        two, three = (80, 380) if first else (500, 80)

        def draw(pdf):
            for name, x in zip("de", (40, 310), strict=True):
                _draw(pdf, x, two, _prose(name, 18, 255))
            for name, x in zip("abc", _LEFTS, strict=True):
                _draw(pdf, x, three, _prose(name, 26))

        text = _read(draw)

        stories = [("d0 ", "d17 ", "e0 ", "e17 "), ("a0 ", "a25 ", "b0 ", "b25 ", "c0 ", "c25 ")]
        assert _in_order(text, *(part for story in (stories if first else stories[::-1]) for part in story))

    def test_two_pages_on_a_sheet(self):
        """Two pages of two columns, each with a heading of its own at another height: the left page is read to its end."""
        from io import BytesIO

        from reportlab.pdfgen.canvas import Canvas

        buffer = BytesIO()
        pdf = Canvas(buffer, pagesize=(792, 612))
        for page, (left, turn) in enumerate(((36, 300), (432, 240))):
            pdf.setFont("Helvetica", 16)
            pdf.drawString(left, 612 - turn, f"Heading {page} over both columns of the page")
            for part, (top, count) in enumerate(((60, (turn - 90) // 14), (turn + 30, (530 - turn) // 14))):
                for name, x in zip("ab", (left, left + 170), strict=True):
                    _draw(pdf, x, top + 180, _prose(f"{name}{page}{part}x", count, 150))
        pdf.save()

        text = convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text

        assert _in_order(text, "a00x0 ", "b00x0 ", "Heading 0", "a01x0 ", "b01x0 ", "a10x0 ", "b10x0 ", "Heading 1", "a11x0 ", "b11x0 ")

    def test_a_line_on_the_border_of_two_sections_is_written_once(self):
        """The columns of two stories stand a little out of step, so that a line lies across the border between them."""
        def draw(pdf):
            for name, x, drop in zip("abc", _LEFTS, (0, 5, 3), strict=True):
                _draw(pdf, x, 100 + drop, _prose(f"{name}x", 19), pitch=11)
            for name, x, drop in zip("defg", (40, 175, 310, 445), (0, 3, 5, 0), strict=True):
                _draw(pdf, x, 309 + drop, _prose(f"{name}x", 20, 120), pitch=11)

        text = _read(draw)

        assert all(text.count(f"{name}x{number} ") == 1 for name in "abc" for number in range(19))
        assert all(text.count(f"{name}x{number} ") == 1 for name in "defg" for number in range(20))
