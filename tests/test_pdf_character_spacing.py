"""PDF lines with widened character spacing (Tc): pdfminer put a space after every character, splitting numbers and words."""


import pytest

from opendockit import ConvertOptions, convert
from tests.test_pdf import _FONT, _korean_pdf, _raw_pdf


def _spaced_lines(spacing: float, lines: list[tuple[float, float, str]], size: float = 10) -> str:
    """Text of a page on which each (x, y, text) line is written with a character spacing of `spacing` pt."""
    def draw(pdf, index):
        for x, y, text in lines:
            spaced = pdf.beginText(x, y)
            spaced.setFont(_FONT, size)
            spaced.setCharSpace(spacing)
            spaced.textOut(text)
            pdf.drawText(spaced)

    return convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text


class TestWideCharacterSpacing:
    """When the character spacing exceeded 10% of the font size it tripped pdfminer's word-gap threshold (word_margin 0.1)
    and the text became '1 , 2 3 4'."""

    def test_line_with_uniform_wide_spacing_keeps_its_words(self):
        text = _spaced_lines(1.5, [(50, 780, "총 사업비는 1,234,567천원이며 기간은 2025.01.01~2025.12.31이다.")])

        assert "총 사업비는 1,234,567천원이며 기간은 2025.01.01~2025.12.31이다." in text

    def test_borderless_table_cells_with_wide_spacing_keep_their_numbers(self):
        rows = [("인건비", "45,600", "3%"), ("운영비", "12,300", "10%"), ("합계", "57,900", "17%")]
        lines = [(x, 700 - index * 16, cell) for index, row in enumerate(rows) for x, cell in zip((50, 250, 400), row, strict=True)]

        text = _spaced_lines(1.5, lines)

        assert "| 인건비 | 45,600 | 3% |" in text and "| 합계 | 57,900 | 17% |" in text

    @pytest.mark.parametrize(("size", "spacing"), [(9, 0.9), (10, 1.0), (11, 1.1), (12, 1.2), (18, 1.8)])
    def test_a_spacing_of_exactly_the_word_margin(self, size, spacing):
        """Gaps of exactly a tenth of the size come out of the rounding on both sides of pdfminer's threshold: 'ASEAN Mig rat
        io n Out lo o k'."""
        def draw(pdf, index):
            run = pdf.beginText(72, 700)
            run.setFont("Helvetica", size)
            run.setCharSpace(spacing)
            run.textOut("ASEAN Migration Outlook and the review")
            pdf.drawText(run)

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text.lstrip("# ") == "ASEAN Migration Outlook and the review"

    def test_line_with_ordinary_spacing_is_unchanged(self):
        assert "총 사업비는 1,234,567천원이다." in _spaced_lines(0.3, [(50, 780, "총 사업비는 1,234,567천원이다.")])

    def test_a_word_in_synthetic_italic_does_not_keep_its_line_spaced_out(self):
        """A word in synthetic italic (an oblique text matrix, how LibreOffice and Word slant a Korean font) has its character
        boxes widened by the slant, so its gaps were negative, and the whole letter-spaced line stayed spaced out
        ('매 출 을 보 고 서 현 황 크게 것이다 향 후 현 황')."""
        def draw(pdf, index):
            x = 72
            for words, slanted in [("매출을 보고서 현황 ", False), ("크게 것이다 ", True), ("향후 현황", False)]:
                run = pdf.beginText(x, 700)
                if slanted:
                    run.setTextTransform(1, 0, 0.35, 1, x, 700)
                run.setFont(_FONT, 9)
                run.setCharSpace(2)
                run.textOut(words)
                pdf.drawText(run)
                x += pdf.stringWidth(words, _FONT, 9) + 2 * len(words)

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text == "매출을 보고서 현황 크게 것이다 향후 현황"


def _grid_text(rows: list[tuple[float, float, str]], *, pitch: float = 5.42, size: float = 9.0, font: str = "Helvetica",
               typed: tuple[tuple[float, float, str], ...] = ()) -> str:
    """The text of a page on which each (x, y, text) row is drawn one character to a cell of `pitch`, the middle of the
    character in the middle of its cell, as a report made for a printer of fixed pitch is drawn in a proportional font.
    The rows of `typed` are written as usual, each character behind the one before."""
    from io import BytesIO

    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    if font == _FONT:
        pdfmetrics.registerFont(UnicodeCIDFont(_FONT))
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(612, 792))
    pdf.setFont(font, size)
    for x, y, text in rows:
        for index, letter in enumerate(text):
            if letter != " ":
                pdf.drawCentredString(x + index * pitch, y, letter)
    for x, y, text in typed:
        pdf.drawString(x, y, text)
    pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


class TestTextSetOnAGrid:
    """The statement of a bank, made for a printer of fixed pitch and drawn in Helvetica: the middle of every letter stands
    on a grid of 5.42pt at 9pt. The letters are narrower than their cells, and a space was read after every one of them:
    'A c c o u n t No T y p e o f A c c o u n t', '8 , 9 2 3 . 0 7'."""

    _ROWS = [(40, 700, "Account No      Type of Account     Current Balance"),
             (40, 688, "735720          COMMERCIAL CHECKING        8,923.07    20"), (40, 664, "Previous Balance        11,180.08")]

    def test_words_end_where_a_cell_is_empty_and_nowhere_else(self):
        text = _grid_text(self._ROWS)

        for piece in ("Account No", "Type of Account", "Current Balance", "735720", "COMMERCIAL CHECKING", "8,923.07",
                      "Previous Balance", "11,180.08"):
            assert piece in text.split("\n"), piece

    def test_short_piece_of_the_page_is_read_on_the_grid_of_its_lines(self):
        """'20' alone shows no grid; its two digits stand a cell apart on the grid of the page."""
        assert "20" in _grid_text(self._ROWS).split("\n")
        assert "2 0" not in _grid_text(self._ROWS)

    def test_text_of_a_fixed_pitch_font_is_as_before(self):
        """Courier fills its cells: no space is read between its letters, and nothing is done."""
        text = _grid_text([(40, 700, "Account No      Type of Account")], pitch=5.4, font="Courier")

        assert "Account No" in text and "Type of Account" in text

    def test_letters_a_cell_wider_than_their_size_apart_stay_apart(self):
        """Wider apart than the size of the letters, a row of letters is the cells of a row, not a word."""
        text = _grid_text([(40, 700, "ABCDEFGHIJ")], pitch=14.0)

        assert "ABCDEFGHIJ" not in text

    def test_ordinary_text_stands_on_no_grid(self):
        from io import BytesIO

        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(612, 792))
        pdf.setFont("Helvetica", 9)
        pdf.drawString(40, 700, "An ordinary line of a report, set in a proportional font as usual.")
        pdf.showPage()
        pdf.save()

        assert "An ordinary line of a report, set in a proportional font as usual." in convert(buffer.getvalue(), "a.pdf").text

    def test_line_with_a_letter_off_the_grid_is_left_as_it_was_read(self):
        """One letter half a cell out of step: the line is no line of the grid."""
        on = _grid_text([(40, 700, "Account Numbers")])
        off = _grid_text([(40, 700, "Account"), (40 + 8 * 5.42 + 2.7, 700, "Numbers")])

        assert "Account Numbers" in on.split("\n")
        assert "Account Numbers" not in off and "Account" not in off.split() and "Numbers" not in off.split()

    def test_digits_written_with_spaces_on_a_page_with_a_grid_keep_their_spaces(self):
        """The spaces of such a line are characters of the line: it reads as it is written, also beside lines on a grid."""
        text = _grid_text(self._ROWS, typed=((40, 600, "1 2 3 4 5 6 7 8 9"), (40, 580, "A list of rooms: 1 2 3 4 5 6 7 8 9")))

        assert "1 2 3 4 5 6 7 8 9" in text.split("\n") and "A list of rooms: 1 2 3 4 5 6 7 8 9" in text.split("\n")
        assert "Account No" in text.split("\n")

    def test_text_set_solid_a_size_apart_is_as_before(self):
        """East Asian text set solid stands a character size apart, and a word processor leaves a quarter of a size on
        either side of a digit: a single digit between two syllables lands on that grid by chance, a number of two
        digits does not. Read on a grid, an annual report lost the space beside 7 of its 295 single digits and kept the
        rest. Such text names no grid."""
        rows = [(40, 700, "공고제1호비경상손익항목의구분"), (40, 680, "가치가4만원보다낮은임대자산")]

        assert _grid_text(rows, pitch=9.0, font=_FONT) == _grid_text(rows, pitch=9.0, font=_FONT, typed=((40, 600, "끝."),))[:-4]
        assert "제 1 호" in _grid_text(rows, pitch=9.0, font=_FONT)  # as the criterion for a word gap reads it

    def test_syllables_two_cells_wide_among_letters_on_a_grid_are_as_before(self):
        """A report of fixed pitch in Korean: a syllable takes two cells, so the middles of two syllables side by side are
        two cells apart with no cell empty. Read on the grid of the Latin lines of the page, every syllable was set apart
        ('계 좌 번 호'). A line with such a character is not asked."""
        from io import BytesIO

        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.pdfgen import canvas

        pdfmetrics.registerFont(UnicodeCIDFont(_FONT))
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(612, 792))
        pdf.setFont("Helvetica", 9)
        for index, letter in enumerate("Account No"):
            if letter != " ":
                pdf.drawCentredString(40 + index * 5.42, 700, letter)
        pdf.setFont(_FONT, 9)
        for index, syllable in enumerate("계좌번호"):
            pdf.drawCentredString(40 + 5.42 / 2 + index * 10.84, 680, syllable)
        pdf.showPage()
        pdf.save()

        lines = convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text.split("\n")

        assert "Account No" in lines and "계좌번호" in lines

    def test_row_of_letters_a_size_apart_is_as_before(self):
        """From eight tenths of the character size on, letters one to a cell are the cells of a row."""
        assert "ABCDEFGHIJ" not in _grid_text([(40, 700, "ABCDEFGHIJ")], pitch=9.0)
        assert "ABCDEFGHIJ" in _grid_text([(40, 700, "ABCDEFGHIJ")], pitch=7.0)

    def test_page_without_a_long_line_on_a_grid_is_as_before(self):
        """Seven letters show no grid: fewer than the eight a line has to have."""
        assert "Account" not in _grid_text([(40, 700, "Account")]).split("\n")
        assert "Accounts" in _grid_text([(40, 700, "Accounts")]).split("\n")


class TestGridOfALine:
    """`_fixed_pitches`, `_fixed_pitch_text` and `_cells_apart` on characters given by their places."""

    @staticmethod
    def _chars(text: str, *, pitch: float = 5.42, size: float = 9.0, width: float = 4.0, start: float = 40.0,
               own_spaces: bool = True, laid_over: float | None = None, lower: float = 0.6):
        """One character to a cell, `width` wide and centred, the space characters of the line (2.2 wide) in cells of their
        own unless `own_spaces` is off; with `laid_over`, a row of space characters over the line whose grid stands that
        far to the right of the letters' and which is written `lower` higher than they are."""
        chars = [{"text": letter, "x0": start + index * pitch - (width if letter != " " else 2.2) / 2,
                  "x1": start + index * pitch + (width if letter != " " else 2.2) / 2, "size": size,
                  "width": width if letter != " " else 2.2, "height": size, "top": 314.0, "bottom": 323.0,
                  "matrix": (size, 0.0, 0.0, size, start + index * pitch, 470.0)}
                 for index, letter in enumerate(text) if letter != " " or own_spaces]
        if laid_over is not None:
            chars += [{"text": " ", "x0": start + laid_over + index * pitch - 1.1, "x1": start + laid_over + index * pitch + 1.1,
                       "size": size, "width": 2.2, "height": size, "top": 314.0 - lower, "bottom": 323.0 - lower,
                       "matrix": (size, 0.0, 0.0, size, start + laid_over + index * pitch, 470.0 + lower)}
                      for index in range(len(text))]
        return chars

    @staticmethod
    def _typed(text: str, *, size: float = 9.0, digit: float = 5.0, space: float = 2.5, other_font: float = 0.0):
        """Text written as usual, each character behind the one before: digits of one width, a space character between -
        of another font with `other_font`, the bottom of its box that far under that of the digits."""
        chars, x = [], 40.0
        for letter in text:
            width = space if letter == " " else digit
            # the bottom of a box lies under the baseline by the descent of its font: a space set in another font
            chars.append({"text": letter, "x0": x, "x1": x + width, "size": size, "width": width, "height": size, "top": 314.0,
                          "bottom": 323.0 if letter != " " else 323.0 + other_font, "matrix": (size, 0.0, 0.0, size, x, 470.0)})
            x += width
        return chars

    def test_cells_apart_is_a_whole_number_of_pitches_or_nothing(self):
        from opendockit.extractors._pdf_chars import _cells_apart

        assert [_cells_apart(step, 5.42) for step in (5.42, 5.9, 4.9, 10.84, 16.3, 5.97, 4.87, 8.1, 0.0, -5.42)] == [1, 1, 1, 2, 3, 0, 0, 0, 0, 0]
        assert _cells_apart(float("nan"), 5.42) == 0 and _cells_apart(5.42, 0.0) == 0 and _cells_apart(float("inf"), 5.42) == 0

    def test_grid_of_a_page_is_the_pitch_of_a_long_line_of_narrow_letters(self):
        from opendockit.extractors._pdf_chars import _fixed_pitches

        assert _fixed_pitches([self._chars("Account No  Type")]) == [(pytest.approx(5.42), 9.0)]
        assert _fixed_pitches([self._chars("Account No  Type", pitch=7.1)]) == [(pytest.approx(7.1), 9.0)]  # under eight tenths
        assert _fixed_pitches([self._chars("Account No  Type", pitch=3.6, width=2.0)]) == [(pytest.approx(3.6), 9.0)]
        assert _fixed_pitches([self._chars("Account No  Type"), self._chars("Previous Balance")]) == [(pytest.approx(5.42), 9.0)]

    @pytest.mark.parametrize(("chars", "why"), [
        ({"text": "Account"}, "seven letters"),
        ({"text": "Acc oun t"}, "seven letters and two space characters"),
        ({"text": "Account No  Type", "width": 5.2, "own_spaces": False}, "letters that fill their cells, with empty cells between words"),
        ({"text": "Account No  Type", "width": 5.2}, "letters that fill their cells: no space is read between them"),
        ({"text": "Account No  Type", "pitch": 9.5}, "a pitch wider than the size"),
        ({"text": "Account No  Type", "pitch": 7.4}, "a pitch over eight tenths of the size"),
        ({"text": "Account No  Type", "width": 4.82}, "gaps of 0.6pt: under a tenth of the height of the letters"),
        ({"text": "Account No  Type", "pitch": 2.5, "width": 1.0}, "a pitch under three tenths of the size"),
        ({"text": "A c c o u n t N o T"}, "no two letters in neighbouring cells"),
        ({"text": "Ac c o u n t N o T y", "own_spaces": False}, "one step of a single cell, not four"),
    ], ids=lambda value: value if isinstance(value, str) else None)
    def test_line_that_shows_no_grid(self, chars, why):
        from opendockit.extractors._pdf_chars import _fixed_pitches

        assert _fixed_pitches([self._chars(**chars)]) == [], why

    def test_letters_drawn_over_each_other_or_at_no_place_show_no_grid_and_raise_nothing(self):
        """A word in fake bold is drawn four times at one place; a place that is no number came from a broken matrix."""
        from opendockit.extractors._pdf_chars import _fixed_pitch_text, _fixed_pitches

        over = self._chars("Account No  Type") * 2
        broken = self._chars("Account No  Type")
        broken[3]["x0"] = float("nan")
        behind = self._chars("Account No  Type")  # a wide letter whose middle lies right of the middle of the next one
        behind[-2]["x1"] += 12
        late = self._chars("Account No") + self._chars("Type of Acc", start=40 + 12 * 5.42 + 2.7)  # half a cell out of step
        for chars in (over, broken, behind, late, [], self._chars("    ")):
            assert _fixed_pitches([chars]) == []
            assert _fixed_pitch_text(chars, [(5.42, 9.0)]) is None

        no_bottom = self._chars("Account No  Type")
        no_bottom[1]["bottom"] = float("nan")
        _fixed_pitches([no_bottom])
        _fixed_pitch_text(no_bottom, [(5.42, 9.0)])

    def test_space_characters_of_a_row_laid_over_the_line_are_no_word_gaps(self):
        """The statement lays a row of space characters over each line, on a grid 1.2pt beside that of the letters and
        written 0.6pt higher: one falls between every two letters."""
        from opendockit.extractors._pdf_chars import _fixed_pitch_text, _fixed_pitches

        chars = self._chars("Account No  Type of Account", laid_over=1.2)

        assert _fixed_pitches([chars]) == [(pytest.approx(5.42), 9.0)]
        assert _fixed_pitch_text(chars, [(5.42, 9.0)]) == "Account No Type of Account"

    def test_space_characters_written_at_the_height_of_the_letters_are_the_line_s_own(self):
        """The same blanks written at the height of the letters, between them and off their grid, are characters of the
        line: with them it stands on no grid, and nothing is done."""
        from opendockit.extractors._pdf_chars import _fixed_pitch_text, _fixed_pitches

        chars = self._chars("Account No  Type of Account", laid_over=1.2, lower=0.0)
        near = self._chars("Account No  Type of Account", laid_over=1.2, lower=0.05)
        apart = self._chars("Account No  Type of Account", laid_over=1.2, lower=0.2)

        assert _fixed_pitches([chars]) == [] and _fixed_pitch_text(chars, [(5.42, 9.0)]) is None
        assert _fixed_pitches([near]) == [] and _fixed_pitch_text(near, [(5.42, 9.0)]) is None
        assert _fixed_pitch_text(apart, [(5.42, 9.0)]) == "Account No Type of Account"  # a fifth of a point higher: another row

    def test_spaces_of_another_font_are_the_line_s_own(self):
        """The box of a space set in another font ends up to 0.7pt lower than those of the digits beside it, on one
        baseline: judged by their boxes, the spaces were taken for a row laid over the line and the digits ran together
        ('123456789')."""
        from opendockit.extractors._pdf_chars import _fixed_pitch_text, _fixed_pitches

        for other_font in (0.09, 0.2, 0.69):
            chars = self._typed("1 2 3 4 5 6 7 8 9", other_font=other_font)

            assert _fixed_pitches([chars]) == []
            assert _fixed_pitch_text(chars, [(7.5, 9.0)]) is None and _fixed_pitch_text(chars, [(3.75, 9.0)]) == "1 2 3 4 5 6 7 8 9"

    def test_characters_without_a_height_are_all_the_line_s_own(self):
        """A character the reader put back has no text matrix: nothing says it is of another row."""
        from opendockit.extractors._pdf_chars import _fixed_pitch_text

        chars = self._chars("Account No  Type of Account", laid_over=1.2)
        for char in chars:
            if not char["text"].strip():
                del char["matrix"]

        assert _fixed_pitch_text(chars, [(5.42, 9.0)]) is None

    def test_line_whose_first_letter_is_written_higher_keeps_its_spaces(self):
        """The height of the line is that of most of its letters, not of the first."""
        from opendockit.extractors._pdf_chars import _fixed_pitch_text

        chars = self._typed("1 2 3 4 5 6 7 8 9")
        chars[0]["matrix"] = (9.0, 0.0, 0.0, 9.0, 40.0, 473.0)

        assert _fixed_pitch_text(chars, [(3.75, 9.0)]) == "1 2 3 4 5 6 7 8 9"
        assert _fixed_pitch_text(chars, [(7.5, 9.0)]) is None  # without their spaces the digits would stand on this one

    def test_line_with_a_character_two_cells_wide_is_not_asked(self):
        from opendockit.extractors._pdf_chars import _fixed_pitch_text, _fixed_pitches

        syllables = self._chars("계좌번호예금종류현재잔액", pitch=10.84, width=9.0)
        mixed = self._chars("Account No  Type of 합계")

        assert _fixed_pitches([syllables]) == [] and _fixed_pitches([mixed]) == []
        assert _fixed_pitch_text(syllables, [(5.42, 9.0)]) is None and _fixed_pitch_text(mixed, [(5.42, 9.0)]) is None
        assert _fixed_pitch_text(self._chars("\uff21\uff22\uff23"), [(5.42, 9.0)]) is None  # full-width Latin letters

    @pytest.mark.parametrize("text", ["\u2460\u2461\u2462\u2463\u2464\u2465\u2466\u2467", "\u03b1\u03b2\u03b3\u03b4\u03b5\u03b6\u03b7\u03b8",
                                      "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500", "\u0410\u0411\u0412\u0413\u0414\u0415\u0416\u0417",
                                      "\u203b\u203b \u2460\u2461", "\u00d7\u00d7\u00d7\u00a7\u00a7\u00b1\u00b1\u00b0\u00b0\u00b7\u00b7"],
                             ids=["circled-numbers", "greek", "pieces-of-a-ruled-line", "cyrillic", "reference-marks",
                                  "signs-of-latin-1"])
    def test_characters_a_korean_font_draws_two_cells_wide_are_not_set_apart(self, text):
        """What the standard calls the width of these does not say that a Korean font draws them as wide as a syllable. On
        a page with a grid of half a cell, a line of circled numbers read with a space between each two. Only a line of
        Latin letters, digits and marks is asked."""
        from opendockit.extractors._pdf_chars import _fixed_pitch_text, _fixed_pitches

        chars = self._chars(text, pitch=10.84, width=9.0)

        assert _fixed_pitch_text(chars, [(5.42, 9.0)]) is None and _fixed_pitches([chars]) == []
        assert _fixed_pitch_text(self._chars("\u00c9t\u00e9 d\u00e9j\u00e0 \u017e\u00e1k"), [(5.42, 9.0)]) == "\u00c9t\u00e9 d\u00e9j\u00e0 \u017e\u00e1k"

    def test_text_turned_upside_down_is_not_read_backwards(self):
        """Turned by half a circle, the places of the characters run against their reading: read by place, a line came
        out 'ecnalaB tnerruC'. Its text matrix says it, and the line is not asked."""
        from opendockit.extractors._pdf_chars import _fixed_pitch_text, _fixed_pitches

        chars = self._chars("Current Balance  8,923.07")[::-1]
        for index, char in enumerate(chars):  # the first character of the reading stands furthest right
            char["x0"], char["x1"] = 600.0 - char["x1"], 600.0 - char["x0"]
            char["matrix"] = (-9.0, 0.0, 0.0, -9.0, char["x1"], 470.0)

        assert _fixed_pitches([chars]) == [] and _fixed_pitch_text(chars, [(5.42, 9.0)]) is None

    def test_glyph_without_a_character_is_none_of_one_cell(self):
        """The reader writes a glyph its font gives no character for as '(cid:21)': not a character of a cell."""
        from opendockit.extractors._pdf_chars import _fixed_pitch_text

        chars = self._chars("Account No  Type")
        chars[2]["text"] = "(cid:21)"

        assert _fixed_pitch_text(chars, [(5.42, 9.0)]) is None

    def test_line_that_is_turned_or_slanted_is_not_asked(self):
        """The text layer over a scan stands a degree or two off, and the height of its text matrix rises from one
        character to the next: the spaces of the line fell more than a tenth of a point from its letters, were taken for
        another row, and digits written with spaces ran together."""
        from opendockit.extractors._pdf_chars import _fixed_pitch_text, _fixed_pitches

        typed = self._typed("1 2 3 4 5 6 7 8 9")
        grid = self._chars("Account No  Type of Account")
        for chars in (typed, grid):
            for index, char in enumerate(chars):
                char["matrix"] = (8.99, 0.31, -0.31, 8.99, char["x0"], 470.0 + index * 0.17)

        assert _fixed_pitch_text(typed, [(7.5, 9.0)]) is None and _fixed_pitch_text(typed, [(3.75, 9.0)]) is None
        assert _fixed_pitch_text(grid, [(5.42, 9.0)]) is None and _fixed_pitches([grid]) == []
        # one letter in a slanted face; one turned; one upside down; one mirrored
        for matrix in ((9.0, 0.0, 0.2, 9.0), (9.0, 0.2, 0.0, 9.0), (-9.0, 0.0, 0.0, 9.0), (9.0, 0.0, 0.0, -9.0)):
            line = self._chars("Account No  Type of Account")
            assert _fixed_pitch_text(line, [(5.42, 9.0)]) == "Account No Type of Account"
            line[3]["matrix"] = (*matrix, line[3]["x0"], 470.0)
            assert _fixed_pitch_text(line, [(5.42, 9.0)]) is None

    def test_page_names_a_grid_for_each_pitch_and_size_and_eight_at_most(self):
        from opendockit.extractors._pdf_chars import _fixed_pitch_text, _fixed_pitches

        small, large = self._chars("Account No  Type"), self._chars("Account No  Type", size=12.0)
        wider = self._chars("Account No  Type", pitch=6.6)

        assert _fixed_pitches([small, large, small, wider]) == [(pytest.approx(5.42), 9.0), (pytest.approx(5.42), 12.0),
                                                                  (pytest.approx(6.6), 9.0)]
        assert _fixed_pitch_text(self._chars("20", pitch=6.6), [(5.42, 9.0), (5.42, 12.0), (6.6, 9.0)]) == "20"
        many = [self._chars("Account No  Type", size=9.0 + index / 4) for index in range(12)]
        assert len(_fixed_pitches(many)) == 8

    def test_pitch_is_the_median_of_the_steps_near_the_smallest_and_the_size_the_largest_of_the_line(self):
        from opendockit.extractors._pdf_chars import _fixed_pitches

        chars = self._chars("Account No  Type", own_spaces=False)
        from opendockit.extractors._pdf_chars import _fixed_pitch_text

        for index, offset in enumerate((0.0, 0.4, 0.0, 0.4, 0.0, 0.4, 0.0)):  # steps of 5.82 and 5.02 in turn: 16% apart
            chars[index]["x0"], chars[index]["x1"] = chars[index]["x0"] + offset, chars[index]["x1"] + offset
        chars[0]["size"] = 12.0

        assert _fixed_pitches([chars]) == [(pytest.approx(5.42, abs=0.01), 12.0)]
        assert _fixed_pitch_text(chars, [(5.42, 12.0)]) == "Account No Type" and _fixed_pitch_text(chars, [(5.42, 9.0)]) is None

    @pytest.mark.parametrize(("text", "named"), [("ab cd ef gh i j", True), ("ab cd ef g h i j", False)],
                             ids=["four-steps-of-one-cell", "three"])
    def test_four_characters_in_neighbouring_cells_name_a_pitch(self, text, named):
        from opendockit.extractors._pdf_chars import _fixed_pitches

        assert bool(_fixed_pitches([self._chars(text, own_spaces=False)])) is named

    def test_digits_written_with_a_space_between_each_two_keep_their_spaces(self):
        """Digits of one width with a space character between stand on a grid too, of half their distance, a space in
        every other cell: no two digits are neighbours, so the line names no grid, and on a page that has one it reads
        as it is written."""
        from opendockit.extractors._pdf_chars import _fixed_pitch_text, _fixed_pitches

        chars = self._typed("1 2 3 4 5 6 7 8 9")

        assert _fixed_pitches([chars]) == []
        assert _fixed_pitch_text(chars, [(3.75, 9.0)]) == "1 2 3 4 5 6 7 8 9"
        assert _fixed_pitch_text(chars, [(7.5, 9.0)]) is None  # the grid of the digits alone is none: the spaces are the line's

    def test_empty_cell_without_a_space_character_is_a_word_gap(self):
        from opendockit.extractors._pdf_chars import _fixed_pitch_text, _fixed_pitches

        chars = self._chars("Account No  Type of Account", own_spaces=False)

        assert _fixed_pitches([chars]) == [(pytest.approx(5.42), 9.0)]
        assert _fixed_pitch_text(chars, [(5.42, 9.0)]) == "Account No Type of Account"

    def test_text_of_a_line_on_the_grid_and_of_one_that_is_not(self):
        from opendockit.extractors._pdf_chars import _fixed_pitch_text

        grid = [(5.42, 9.0)]
        assert _fixed_pitch_text(self._chars("8,923.07    20"), grid) == "8,923.07 20"
        assert _fixed_pitch_text(self._chars("20"), grid) == "20"
        assert _fixed_pitch_text(self._chars("2"), grid) is None
        assert _fixed_pitch_text(self._chars("20"), []) is None
        assert _fixed_pitch_text(self._chars("20", size=12.0), grid) is None  # another size is another text
        assert _fixed_pitch_text(self._chars("20", pitch=7.0), grid) is None
        assert _fixed_pitch_text(self._chars("20", pitch=5.42 * 2), grid) == "2 0"


class TestDigitsNarrowerThanTheirPlace:
    """E-BZ, the font of digits of many Chinese journals, says that its '1' is 0.38 of the size wide and sets each digit half a size
    from the next. The gap after a '1' was a word gap: `0.0121` of a table read `0.01 2 1`."""

    _WIDTHS = {".": 500, "0": 443, "1": 380, "9": 401}

    def _read(self, texts: list[tuple[float, int, str]], turned: bool = False, last: int = 1) -> str:
        """Each digit put in its place by itself, as such a file does; those of the last text in the font `last`."""
        content = ""
        for number, (left, base, text) in enumerate(texts, 1):
            for place, sign in enumerate(text):
                along = left + 5 * place
                matrix = f"0 1 -1 0 {800 - base} {along}" if turned else f"1 0 0 1 {along} {base}"
                content += f"BT /F{last if number == len(texts) else 1} 10 Tf {matrix} Tm ({sign}) Tj ET "
        return self._page(content)

    def _page(self, drawn: str) -> str:
        """The text of a page with this content; the font F1 has the widths of E-BZ, F2 another name, F3 is Helvetica."""
        content = drawn.encode()
        widths = " ".join(str(self._WIDTHS.get(chr(code), 430)) for code in range(32, 127))
        font = (f"<< /Type /Font /Subtype /TrueType /BaseFont /EBZ /Encoding /WinAnsiEncoding /FirstChar 32 /LastChar 126 /Widths [{widths}] "
                "/FontDescriptor << /Type /FontDescriptor /FontName /EBZ /Flags 32 /Ascent 880 /Descent -220 /CapHeight 700 /ItalicAngle 0 "
                "/StemV 80 /FontBBox [-100 -220 1000 880] >> >>").encode()
        data = _raw_pdf({
            1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R /F2 6 0 R /F3 7 0 R >> >> >>",
            4: b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content), 5: font, 6: font.replace(b"/EBZ", b"/EHZ"),
            7: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"})
        return convert(data, "a.pdf", ConvertOptions(page_markers=False)).text

    _ROWS = [(100, 700, "0.0121"), (200, 700, "0.1900"), (300, 700, "0.8471"), (100, 680, "0.0911"), (200, 680, "0.1191"), (300, 680, "0.9914")]

    @pytest.mark.parametrize("turned", [False, True])
    def test_the_numbers_of_a_table_are_whole(self, turned):
        text = self._read(self._ROWS, turned=turned)

        assert [part for part in text.replace("|", " ").split() if part[0].isdigit()] == [number for _, _, number in self._ROWS]

    @pytest.mark.parametrize("apart, written", [(5, "0.190.91"), (5.4, "0.190.91"), (6.7, "0.19 0.91"), (7.5, "0.19 0.91")])
    def test_two_numbers_a_space_apart_stay_two(self, apart, written):
        assert self._read([(100, 700, "0.19"), (115 + apart, 700, "0.91")]) == written

    @pytest.mark.parametrize("scaling", [70, 65, 60, 50])
    def test_numbers_of_a_condensed_font_stay_apart(self, scaling):
        """The numbers stand as near as two digits of a wider font, but not as near as the digits of theirs."""
        drawn = f"BT /F3 10 Tf {scaling} Tz 1 0 0 1 72 700 Tm (Years) Tj [-278 (2019) -278 (2020) -278 (2021)] TJ ET"

        assert self._page(drawn) == "Years 2019 2020 2021"

    def test_a_letter_spaced_line_is_known_by_its_letters(self):
        drawn = "BT /F3 10 Tf 70 Tz 1.5 Tc 1 0 0 1 72 700 Tm (TOTAL AMOUNT 12345 WON 67890) Tj 1 0 0 1 72 680 Tm (Paid in 2019 by 3 banks) Tj ET"

        assert self._page(drawn) == "TOTAL AMOUNT 12345 WON 67890\nPaid in 2019 by 3 banks"

    def test_a_spaced_line_of_digits_of_one_width_is_left_to_its_spacing(self):
        """The usual step is that of the lines above, set a little closer: the digits stood nearer than the letters, and the line fell apart."""
        close = "BT /F3 10 Tf 0.8 Tc 1 0 0 1 72 720 Tm (from 2019 to 2021 and 100250) Tj ET "
        drawn = close + "BT /F3 10 Tf 1.1 Tc 1 0 0 1 72 700 Tm (at 7.5 mmol and 1250 or 10-30 mmol) Tj ET"

        assert self._page(drawn) == "from 2019 to 2021 and 100250\nat 7.5 mmol and 1250 or 10-30 mmol"

    def test_a_small_number_before_a_number_stays_its_own(self):
        drawn = "BT /F3 10 Tf 1 0 0 1 72 700 Tm (Page 2021 ) Tj /F3 6 Tf (1) Tj /F3 10 Tf [-115 (2020 was the year)] TJ ET"

        assert self._page(drawn) == "Page 2021 1 2020 was the year"

    @pytest.mark.parametrize("matrix", ["1 0 0 1 {} 600", "0 1 -1 0 300 {}", "-1 0 0 1 -{} 600", "0 -1 1 0 300 -{}"])
    def test_digits_that_are_not_shown_stay_unseen(self, matrix):
        """They are known by the corner of their box, which stays where it was whatever the direction of the text."""
        digits = "".join(f"{matrix.format(100 + 5 * place if '-{}' not in matrix else 0).replace('-0', str(400 - 5 * place))} Tm ({sign}) Tj "
                         for place, sign in enumerate("0121001"))

        assert self._page(f"BT /F3 10 Tf 1 0 0 1 72 700 Tm (Seen) Tj ET BT /F1 10 Tf 3 Tr {digits} ET") == "Seen"

    def test_digits_of_two_fonts_are_not_asked(self):
        """The number of a note set in another font may stand beside a figure."""
        texts = [(100, 700, "0.01"), (120, 700, "1")]

        assert (self._read(texts), self._read(texts, last=2)) == ("0.011", "0.01 1")


class TestAWordSetApart:
    """Words set with character spacing in a line whose other words are not, or whose capitals are set closer. The file writes its
    spaces, so it says itself where a word ends."""

    @staticmethod
    def _line(*pieces: tuple[str, float], size: float = 10) -> str:
        """A line of `pieces`, each a text and its character spacing in pt, written one after the other."""
        def draw(pdf, index):
            run = pdf.beginText(72, 700)
            run.setFont("Helvetica", size)
            for text, spacing in pieces:
                run.setCharSpace(spacing)
                run.textOut(text)
            pdf.drawText(run)

        return convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text.lstrip("# ")

    def test_one_word_among_others(self):
        assert self._line(("crowded nuclei ", 0), ("showing", 1.4), (" prominent parts", 0)) == "crowded nuclei showing prominent parts"

    def test_letters_in_the_order_of_their_alphabet_are_items(self):
        assert self._line(("Choose one of the answers: ", 0), ("ABCDE", 3)) == "Choose one of the answers: A B C D E"

    def test_capitals_set_closer(self):
        """The narrowest gap of the line said that it had no spacing."""
        assert self._line(("ANN", 1.4), ("U", 0.7), ("AL REPORT ON PROPERTY", 1.4)) == "ANNUAL REPORT ON PROPERTY"

    def test_short_words_and_numbers_beside_a_word_of_their_spacing(self):
        assert self._line(("COM", 2.6), ("U", 0.7), ("NE DI EMPOLI 2011", 2.6)) == "COMUNE DI EMPOLI 2011"

    def test_the_space_after_a_comma_stays(self):
        assert self._line(("Shih,", 1.4), ("Meyer", 1.4), (" and others", 0)) == "Shih, Meyer and others"

    @pytest.mark.parametrize("pieces", [
        [("Days ", 0), ("MTWTFSS", 6)],      # half a size apart or more: a typed space, or the head of a calendar
        [("Points ", 0), ("12345", 2)],      # the numbers of an axis, beside no word of their spacing
        [("Vector ", 0), ("xyz", 2)],        # too short to say so alone
        [("Map ", 0), ("A=B+Cby", 2)],       # a formula, set apart by its signs
    ])
    def test_what_only_stands_apart_stays_apart(self, pieces):
        assert self._line(*pieces) == f"{pieces[0][0]}{' '.join(pieces[1][0])}"

    @staticmethod
    def _label(*pieces: tuple[str, float], prose: str = "the words of a line that the file parts with spaces") -> str:
        """The line of `pieces`, alone over two lines of `prose`."""
        def draw(pdf, index):
            run = pdf.beginText(72, 700)
            run.setFont("Helvetica", 10)
            for text, spacing in pieces:
                run.setCharSpace(spacing)
                run.textOut(text)
            pdf.drawText(run)
            pdf.setFont("Helvetica", 10)
            for row in range(2):
                pdf.drawString(72, 640 - 14 * row, prose)

        return convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text.lstrip("# ").splitlines()[0]

    @pytest.mark.parametrize("pieces", [
        [("S", 1.7), ("TA", 0.9), ("TUS", 1.7)], [("D", 1.7), ("A", 0.9), ("TE", 1.7)], [("TO", 1.7), ("T", 0.9), ("AL", 1.7)],
        [("FABRIC", 2.5)], [("YEAR", 1.7)]])
    def test_a_label_on_a_line_of_its_own(self, pieces):
        """Its line has no space to say where a word ends, but the page writes its spaces."""
        assert self._label(*pieces) == "".join(text for text, _ in pieces)

    def test_a_label_of_a_page_that_writes_no_spaces_stays(self):
        assert self._label(("S", 1.7), ("TA", 0.9), ("TUS", 1.7), prose="nospaces") == "S TAT U S"

    @pytest.mark.parametrize("pieces", [
        [("1", 2), ("23", 1.2), ("45", 2)],           # numbers, a pair of them closer
        [("AB", 1.2), ("CD", 2), ("EF", 3.4)]])       # no spacing most of the gaps have
    def test_what_is_no_word_of_its_own_stays_apart(self, pieces):
        assert self._label(*pieces) == " ".join("".join(text for text, _ in pieces))

    def test_a_link_over_the_word_stays(self):
        """The text of a link is read letter by letter, and was not found in the line any more."""
        def draw(pdf, index):
            run = pdf.beginText(72, 700)
            run.setFont("Helvetica", 10)
            for text, spacing in (("see ", 0), ("showing", 1.4), (" the page", 0)):
                run.setCharSpace(spacing)
                run.textOut(text)
            pdf.drawText(run)
            start = 72 + pdf.stringWidth("see ", "Helvetica", 10)
            width = pdf.stringWidth("showing", "Helvetica", 10) + 7 * 1.4
            pdf.linkURL("http://example.org/a", (start, 697, start + width, 710))

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text == "see [showing](http://example.org/a) the page"

    def test_a_line_with_a_formula_is_not_asked(self):
        """The space before a formula is none of the file, whose words may be parted by gaps alone ('Add $r_i$toR;')."""
        from tests.test_pdf_formulas import _Sheet

        sheet = _Sheet().put("Return").put("r", "italic", gap=2.5).lowered("i")
        for word in ("if", "A", "B", "C", ";"):
            sheet.put(word, "italic" if word in "AC" else "text", gap=2.5)

        assert sheet.text() == "Return $r_i$ if A B C ;"

    def test_a_line_without_a_space_character_is_not_asked(self):
        """Its words may be parted by gaps alone, which only `_letter_spaced_text` weighs, over the whole line."""
        assert self._line(("SHOW", 1.4), ("I", 0.4), ("NG", 1.4)) == "S H O W IN G"
