"""Struck-through text of a PDF: a thin line drawn through letters is written `~~text~~`, an underline and a rule are not."""

from io import BytesIO
from types import SimpleNamespace

import pytest
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_model import _Line
from opendockit.extractors._pdf_strikes import _letters_by_baseline, _place_by_count


def _text(draw, **options) -> str:
    buffer = BytesIO()
    pdf = Canvas(buffer, pagesize=(595, 842))
    pdf.setFont("Helvetica", 11)
    draw(pdf)
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(**options)).text.removeprefix("<!-- Page 1 -->").strip()


def _strike(pdf, x, y, text, *, height=0.25, size=11, start=0.0, end=0.0, thick=0.5, as_line=False):
    """A line through `text` (set at x, y), `height` of its size over the baseline."""
    x0, x1 = x + start, x + stringWidth(text, "Helvetica", size) + end
    if as_line:
        pdf.setLineWidth(thick)
        pdf.line(x0, y + height * size, x1, y + height * size)
    else:
        pdf.rect(x0, y + height * size - thick / 2, x1 - x0, thick, stroke=0, fill=1)


def _sentence(pdf, struck, **how):
    """'The fee is 4,000 won 3,500 won per page.' with a line at `struck`."""
    before = "The fee is "
    pdf.drawString(60, 700, f"{before}{struck} 3,500 won per page.")
    _strike(pdf, 60 + stringWidth(before, "Helvetica", 11), 700, struck, **how)


class TestStruckTextOfALine:
    @pytest.mark.parametrize("as_line", [True, False])
    @pytest.mark.parametrize("height", [0.2, 0.3, 0.36])
    def test_a_line_through_the_letters_strikes_them(self, height, as_line):
        assert _text(lambda pdf: _sentence(pdf, "4,000 won", height=height, as_line=as_line)
                     ) == "The fee is ~~4,000 won~~ 3,500 won per page."

    @pytest.mark.parametrize("height", [-0.15, -0.09, 0.05, 0.55, 0.8])
    def test_an_underline_and_a_line_over_the_letters_do_not(self, height):
        assert "~" not in _text(lambda pdf: _sentence(pdf, "4,000 won", height=height))

    @pytest.mark.parametrize("how", [{"start": -9}, {"end": 9}, {"thick": 2.5}])
    def test_a_line_that_goes_on_past_the_letters_or_is_a_bar_does_not(self, how):
        def draw(pdf):
            pdf.drawString(60, 700, "4,000 won")
            _strike(pdf, 60, 700, "4,000 won", **how)

        assert "~" not in _text(draw)

    @pytest.mark.parametrize("colour, end, struck", [((1, 1, 1), 0, False), ((1, 0, 0), 0, True), ((1, 0, 0), 3, False)])
    def test_a_white_line_is_not_seen_and_one_of_another_colour_is_as_wide_as_the_text(self, colour, end, struck):
        def draw(pdf):
            pdf.drawString(60, 700, "4,000 won")
            pdf.setFillColorRGB(*colour)
            _strike(pdf, 60, 700, "4,000 won", end=end)

        assert ("~~4,000 won~~" in _text(draw)) == struck

    def test_the_space_after_the_word_may_be_struck_too(self):
        assert "~~4,000 won~~ 3,500" in _text(lambda pdf: _sentence(pdf, "4,000 won", end=3))

    @pytest.mark.parametrize("line", ["setFillGray", "setFillColorCMYK", "setFillColorRGB"])
    @pytest.mark.parametrize("letters", ["setFillGray", "setFillColorCMYK", "setFillColorRGB"])
    def test_colours_of_two_kinds_are_compared(self, letters, line):
        """A grey line (one number) through letters in red, green and blue (three) ended the conversion."""
        black = {"setFillGray": (0,), "setFillColorCMYK": (0, 0, 0, 1), "setFillColorRGB": (0, 0, 0)}

        def draw(pdf):
            getattr(pdf, letters)(*black[letters])
            pdf.drawString(60, 700, "4,000 won")
            getattr(pdf, line)(*black[line])
            _strike(pdf, 60, 700, "4,000 won", end=3)

        assert _text(draw) == "~~4,000 won~~"

    @pytest.mark.parametrize("grey", [False, True])
    def test_a_white_line_through_white_letters_on_a_dark_ground_strikes_them(self, grey):
        def draw(pdf):
            pdf.rect(50, 690, 200, 24, stroke=0, fill=1)
            pdf.setFillGray(1) if grey else pdf.setFillColorRGB(1, 1, 1)
            pdf.drawString(60, 700, "4,000 won")
            pdf.setFillColorRGB(1, 1, 1)
            _strike(pdf, 60, 700, "4,000 won")

        assert "~~4,000 won~~" in _text(draw)

    def test_a_line_for_each_word_and_space_is_one(self):
        def draw(pdf):
            pdf.drawString(60, 700, "Keep all the old words of it.")
            x = 60 + stringWidth("Keep ", "Helvetica", 11)
            for piece in ("all", " ", "the", " ", "old"):
                _strike(pdf, x, 700, piece)
                x += stringWidth(piece, "Helvetica", 11)

        assert _text(draw) == "Keep ~~all the old~~ words of it."

    def test_a_struck_sentence_over_two_lines_is_marked_on_each(self):
        def draw(pdf):
            for y, words in ((700, "This part of the agreement was agreed upon by the two parties and"),
                             (686, "is no longer in force since the first of May of the year after it"), (672, "was signed by both of them.")):
                pdf.drawString(60, y, words)
            _strike(pdf, 60, 700, "This part of the agreement was agreed upon by the two parties and")
            _strike(pdf, 60, 686, "is no longer in force")

        text = " ".join(_text(draw).split())
        assert text.replace("~~ ~~", " ") == ("~~This part of the agreement was agreed upon by the two parties and is no longer in force~~"
                                              " since the first of May of the year after it was signed by both of them.")

    def test_the_second_of_two_equal_words_is_the_one_struck(self):
        def draw(pdf):
            pdf.drawString(60, 700, "June and June and July")
            _strike(pdf, 60 + stringWidth("June and ", "Helvetica", 11), 700, "June")

        assert _text(draw) == "June and ~~June~~ and July"

    def test_a_struck_link_keeps_its_address(self):
        def draw(pdf):
            pdf.drawString(60, 700, "See the old rules for more.")
            x = 60 + stringWidth("See the ", "Helvetica", 11)
            pdf.linkURL("https://example.org/a", (x, 697, x + stringWidth("old rules", "Helvetica", 11), 709))
            _strike(pdf, x, 700, "old rules")

        text = _text(draw, keep_links=True)
        assert text == "See the [~~old rules~~](https://example.org/a) for more."

    def test_one_letter_is_struck_only_beside_other_struck_text(self):
        def alone(pdf):
            pdf.drawString(60, 700, "The number D of days")
            _strike(pdf, 60 + stringWidth("The number ", "Helvetica", 11), 700, "D")

        def beside(pdf):
            alone(pdf)
            pdf.drawString(60, 660, "Old rules")
            _strike(pdf, 60, 660, "Old rules")

        assert "~" not in _text(alone)
        assert "number ~~D~~ of" in _text(beside) and "~~Old rules~~" in _text(beside)

    def test_the_lines_of_a_chart_strike_nothing(self):
        """One line ends at the letters by chance; the others only cross the numbers."""
        def draw(pdf):
            for step in range(6):
                pdf.drawString(200, 500 + 40 * step, f"{step}7.5")
                pdf.line(100, 503 + 40 * step, 400, 503 + 40 * step)
            pdf.drawString(60, 760, "Label")
            _strike(pdf, 60, 760, "Label")

        assert "~" not in _text(draw)


def _pieces(pdf, x, y, *pieces, size=11):
    """Draws `pieces` one after another from x; a number is a gap (pt), a text in a tuple is struck."""
    for piece in pieces:
        if isinstance(piece, (int, float)):
            x += piece
            continue
        text = piece[0] if isinstance(piece, tuple) else piece
        pdf.setFont("Helvetica", size)
        pdf.drawString(x, y, text)
        if isinstance(piece, tuple):
            _strike(pdf, x, y, text, size=size)
        x += stringWidth(text, "Helvetica", size)


class TestWhichOfTwoEqualTexts:
    """The place is that with as many letters before it as the page shows before the line, not a share of the width: the new
    price was marked for the old one (an independent review)."""

    @pytest.mark.parametrize("pieces, written", [
        (["Entry fee per person and day", 130, ("500",), " 1,500"], "~~500~~ 1,500"),
        (["Fee", 200, ("300",), " 300"], "~~300~~ 300"),
        (["Fee", 200, "300 ", ("300",)], "300 ~~300~~"),
        (["TOTAL AMOUNT DUE ", ("500",), " 1,500 (incl. all tariffs, fill in if it is still due)"], "DUE ~~500~~ 1,500 (incl."),
        (["NOTWITHSTANDING ANY PROVISION, ", ("10",), " or 100 dollars is still due"], "PROVISION, ~~10~~ or 100 dollars"),
        (["THE COMPANY SHALL AMEND ", ("in",), " writing till it is filled, i.e. little if it fits"], "AMEND ~~in~~ writing till"),
    ])
    def test_the_struck_one_is_marked(self, pieces, written):
        text = _text(lambda pdf: _pieces(pdf, 60, 700, *pieces))
        assert written in text and text.count("~~") == 2


    @staticmethod
    def _place(text, struck, before, after):
        """The place of `struck` in a line of letters 6pt wide, `before` of them left of it and `after` right of it."""
        line = _Line(top=0, bottom=11, x0=0, x1=600, text=text, size=11, bold=False)
        x0, x1 = 6 * before, 6 * (before + len(struck))
        beside = [(6 * place, 6 * place + 6) for place in range(before + len(struck) + after)]
        return _place_by_count(line, struck, x0, x1, tuple(beside))[0]

    def test_a_place_that_is_not_certain_is_none(self):
        assert self._place("aa bb aa", "aa", 4, 0) == 6
        assert self._place("aa bb aa", "aa", 2, 0) == -1  # as far from the one as from the other
        assert self._place("the words of another line in", "in", 2, 0) == -1

    def test_a_line_from_the_right_is_counted_from_the_right(self):
        words = "\u05d0\u05d1 \u05d2\u05d3 \u05d0\u05d1"
        assert self._place(words, "\u05d0\u05d1", 4, 0) == 0
        assert self._place(words, "\u05d0\u05d1", 0, 4) == 6


class TestWhatIsStruck:
    def test_a_letter_without_unicode_is_no_text(self):
        char = {"text": "(cid:3)", "upright": True, "matrix": (1, 0, 0, 1, 0, 0), "size": 9, "bottom": 9, "y0": 0, "x0": 0, "x1": 5}
        assert _letters_by_baseline(SimpleNamespace(chars=[char])) == ([], [])

    @pytest.mark.parametrize("twice", [False, True])
    @pytest.mark.parametrize("end, struck", [(0, True), (4, False)])
    def test_one_letter_wants_a_line_as_wide_as_it(self, end, struck, twice):
        def draw(pdf):
            for _ in range(1 + twice):
                pdf.drawString(60, 700, "Q")
            _strike(pdf, 60, 700, "Q", end=end)
            _pieces(pdf, 60, 660, ("Old rules",), " and ", ("words",))

        assert ("~~Q~~" in _text(draw)) == struck

    def test_a_line_drawn_in_pieces_that_end_inside_letters(self):
        def draw(pdf):
            pdf.drawString(60, 700, "Commonwealth rules")
            width = stringWidth("Commonwealth", "Helvetica", 11)
            for piece in range(30):  # shorter than a line that strikes a word may be
                pdf.rect(60 + piece * width / 30, 702.7, width / 30, 0.5, stroke=0, fill=1)

        assert _text(draw) == "~~Commonwealth~~ rules"

    def test_a_word_divided_at_the_end_of_a_struck_line(self):
        def draw(pdf):
            for y, words in ((700, "This part of the agreement of the parties was agreed upon by the commit-"),
                             (686, "tee and by all of the members of the board who were there on the day of it"), (672, "and signed by the committee.")):
                pdf.drawString(60, y, words)
            _strike(pdf, 60, 700, "This part of the agreement of the parties was agreed upon by the commit-")

        text = _text(draw)
        assert text.startswith("~~This part of the agreement") and "committee" in text.replace("~", "") and text.count("~~") == 2

    def test_values_with_a_point_alone(self):
        text = _text(lambda pdf: _pieces(pdf, 60, 700, "The interest is ", ("4.5%",), " 5.0% per year, a fee of ", ("1.5%",), " 2.0% is due"))
        assert text == "The interest is ~~4.5%~~ 5.0% per year, a fee of ~~1.5%~~ 2.0% is due"

    def test_a_raised_two_inside_struck_words(self):
        def draw(pdf):
            pdf.drawString(60, 700, "The area 25 m")
            x = 60 + stringWidth("The area 25 m", "Helvetica", 11)
            pdf.setFont("Helvetica", 7)
            pdf.drawString(x, 704, "2")
            pdf.setFont("Helvetica", 11)
            pdf.drawString(x + 4, 700, " of land is let")
            start = 60 + stringWidth("The ", "Helvetica", 11)
            pdf.rect(start, 702.7, x + 4 + stringWidth(" of land", "Helvetica", 11) - start, 0.5, stroke=0, fill=1)

        assert _text(draw) == "The ~~area 25 m^2 of land~~ is let"

    @pytest.mark.parametrize("off", [0, 0.3])
    def test_words_drawn_twice(self, off):
        def draw(pdf):
            _pieces(pdf, 60, 700, "Keep ", ("old words",), " here")
            _pieces(pdf, 60 + off, 700, "Keep old words here")

        assert _text(draw) == "Keep ~~old words~~ here"

    def test_a_line_through_a_row_strikes_each_cell(self):
        def draw(pdf):
            for row, cells in enumerate((("Name", "Old", "New"), ("Alpha", "110", "140"), ("Beta", "120", "150"), ("Gamma", "130", "160"))):
                for column, text in enumerate(cells):
                    pdf.drawString(60 + 120 * column, 700 - 18 * row, text)
            pdf.rect(60, 700 - 36 + 2.7, 240 + stringWidth("150", "Helvetica", 11), 0.5, stroke=0, fill=1)

        assert "| ~~Beta~~ | ~~120~~ | ~~150~~ |" in _text(draw)

    def test_a_strike_over_the_edge_of_a_link_is_closed_there(self):
        def draw(pdf):
            _pieces(pdf, 60, 700, ("Section 1. the",), " rule of it")
            x = 60 + stringWidth("Section 1. ", "Helvetica", 11)
            pdf.linkURL("https://example.org/a", (x, 697, x + stringWidth("the rule", "Helvetica", 11), 709))

        assert _text(draw, keep_links=True) == "~~Section 1.~~ [~~the~~ rule](https://example.org/a) of it"

    def test_the_strip_of_a_marker_pen_and_the_underline_of_a_raised_number_are_no_strikes(self):
        def draw(pdf):
            pdf.setFillColorRGB(1, 1, 0.5)
            pdf.rect(60, 702, stringWidth("marked words", "Helvetica", 11), 1.5, stroke=0, fill=1)
            pdf.setFillColorRGB(0, 0, 0)
            pdf.drawString(60, 700, "marked words")
            pdf.drawString(60, 660, "The first note")
            text = pdf.beginText(60 + stringWidth("The first note", "Helvetica", 11), 660)
            text.setFont("Helvetica", 7)
            text.setRise(3.3)
            text.textOut("[12]")
            pdf.drawText(text)
            pdf.rect(60 + stringWidth("The first note", "Helvetica", 11), 662.2, stringWidth("[12]", "Helvetica", 7), 0.4, stroke=0, fill=1)

        assert "~" not in _text(draw)


class TestStruckTextOfATable:
    @staticmethod
    def _rates(pdf, cells, struck):
        for row in range(len(cells) + 1):
            pdf.line(60, 700 - 24 * row, 360, 700 - 24 * row)
        for x in (60, 160, 260, 360):
            pdf.line(x, 700, x, 700 - 24 * len(cells))
        for row, texts in enumerate(cells):
            for column, text in enumerate(texts):
                x, y = 70 + 100 * column, 683 - 24 * row
                pdf.drawString(x, y, text)
                if (row, column) in struck:
                    _strike(pdf, x, y, text)

    CELLS = [["Class", "Old", "New"], ["A", "1.25", "1.30"], ["B", "1.30", "1.25"], ["C", "1.25%", "1.10%"]]

    def test_the_struck_one_of_two_equal_values_is_marked(self):
        text = _text(lambda pdf: self._rates(pdf, self.CELLS, {(1, 1), (2, 1)}))
        assert "| A | ~~1.25~~ | 1.30 |" in text and "| B | ~~1.30~~ | 1.25 |" in text and text.count("~~") == 4

    def test_a_value_inside_a_longer_number_is_not_counted(self):
        cells = [["Class", "Old", "New"], ["A", "1.25", "11.25"], ["B", "1.30", "1.25"]]
        text = _text(lambda pdf: self._rates(pdf, cells, {(1, 1)}))
        assert "| A | ~~1.25~~ | 11.25 |" in text and text.count("~~") == 2

    def test_a_value_struck_but_for_its_sign_is_marked(self):
        def draw(pdf):
            self._rates(pdf, self.CELLS, {(1, 1)})
            _strike(pdf, 170 + stringWidth("1.25", "Helvetica", 11), 683 - 72, "%")

        text = _text(draw)
        assert "1.25~~%~~" in text and "1.10%" in text and "~~1.25~~" in text

    def test_the_rules_of_a_table_strike_nothing(self):
        assert "~" not in _text(lambda pdf: self._rates(pdf, self.CELLS, set()))
