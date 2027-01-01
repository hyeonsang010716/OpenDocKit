"""Headings of a PDF told from the body by weight, and by a size a little above the body."""

from io import BytesIO

import pytest

from opendockit import convert
from tests.test_pdf import _raw_pdf


_BODY = [
    "The next step is to construct a model for the dynamics of the system as a whole, and",
    "the idea, which essentially goes back to Boltzmann, is that any given state at any",
    "given time is extremely likely to develop into a state with a higher entropy at the",
    "next moment of time, simply because there are so many more states of that kind.",
]


def _pdf(lines: list[tuple[float, str, float, str]], boxes: list[tuple[float, float]] = ()) -> bytes:
    """A one-page PDF drawing each (y from the top, text, size, font) at the left margin, and an 8pt check box at each
    (x, y from the top)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for y, text, size, font in lines:
        pdf.setFont(font, size)
        pdf.drawString(72, A4[1] - y, text)
    for x, y in boxes:
        pdf.rect(x, A4[1] - y, 8, 8)
    pdf.save()
    return buffer.getvalue()


def _body(top: float, size: float = 10, font: str = "Times-Roman", lines: list[str] = _BODY) -> list[tuple[float, str, float, str]]:
    return [(top + index * size * 1.25, line, size, font) for index, line in enumerate(lines)]


def _text(lines: list[tuple[float, str, float, str]], boxes: list[tuple[float, float]] = ()) -> str:
    return convert(_pdf(lines, boxes), "a.pdf").sections[0].text


class TestBoldHeadings:
    def test_a_bold_title_a_little_larger_than_the_body_is_a_heading(self):
        text = _text([*_body(80), (140, "5. The dynamics", 11, "Times-Bold"), *_body(156)])

        assert "# 5. The dynamics\n\nThe next step" in text

    def test_a_bold_title_at_the_body_size_and_spacing_is_split_from_the_text_below_it(self):
        """'Procedure:' sits at the usual line gap over the steps, so only its weight sets it apart."""
        steps = ["1. Prepare the yeast suspension and add seven grams of yeast to warm tap water.",
                 "2. Fill each tube with the solution and keep it upright for twenty minutes or so."]
        text = _text([*_body(80, 12), (80 + 4 * 15, "Procedure:", 12, "Times-Bold"), *_body(80 + 5 * 15, 12, lines=steps)])

        assert "# Procedure:\n\n1. Prepare the yeast" in text

    def test_a_bold_sentence_filling_the_line_keeps_its_paragraph(self):
        lines = [(80, _BODY[0], 10, "Times-Bold"), *_body(92.5, lines=_BODY[1:])]

        text = _text(lines)

        assert "#" not in text
        assert f"{_BODY[0]}\n{_BODY[1]}" in text

    def test_a_bold_caption_a_value_or_a_sentence_is_not_a_heading(self):
        text = _text([*_body(80), (140, "Figure 3. Sales by region", 10, "Times-Bold"), *_body(156),
                      (220, "2024", 10, "Times-Bold"), *_body(236), (300, "Please read this before you sign.", 10, "Times-Bold"),
                      *_body(316)])

        assert "#" not in text

    def test_a_line_that_is_one_quotation_is_no_heading(self):
        """The slogans of a list of companies, each bold and a little larger under its company's name, were headings
        (13 in one press release). A title that only holds a quotation is a title still."""
        text = _text([*_body(80), (140, "\u201cA workplace where people grow together\u201d", 11, "Times-Bold"), *_body(156),
                      (220, "'Every meal makes a job'", 14, "Times-Roman"), *_body(240),
                      (300, "The \u201cgreen\u201d programme", 11, "Times-Bold"), *_body(316)])

        assert [line for line in text.splitlines() if line.startswith("#")] == ["# The \u201cgreen\u201d programme"]

    def test_a_document_set_in_bold_has_no_bold_headings(self):
        text = _text([*_body(80, font="Times-Bold"), (140, "The dynamics", 10, "Times-Bold"), *_body(156, font="Times-Bold")])

        assert "#" not in text

    def test_a_bold_title_whose_number_is_set_apart_is_a_heading(self):
        """'3.' stands a tab before its title, so the two are joined into one line: the line keeps the weight of the title
        (`_join_row_fragments`). A numbered item in the weight of the body beside it stays body text."""
        body = [(y, text, size, font, 72) for y, text, size, font in _body(80)]
        after = [(y, text, size, font, 72) for y, text, size, font in _body(156)]
        title = [(140, "3.", 10, "Times-Bold", 72), (140, "Supply and demand of wood pellets", 10, "Times-Bold", 100)]
        plain = [(140, "3.", 10, "Times-Roman", 72), (140, "Supply and demand of wood pellets", 10, "Times-Roman", 100)]

        assert "# 3. Supply and demand of wood pellets\n\nThe next step" in convert(_pdf_at([*body, *title, *after]), "a.pdf").sections[0].text
        assert "#" not in convert(_pdf_at([*body, *plain, *after]), "a.pdf").sections[0].text

    def test_bold_headings_at_the_body_size_come_below_larger_headings(self):
        text = _text([(60, "Combinatorial Cosmology", 16, "Times-Bold"), *_body(90), (150, "5. The dynamics", 10.5, "Times-Bold"),
                      *_body(166)])

        assert text.startswith("# Combinatorial Cosmology")
        assert "## 5. The dynamics" in text

    def test_a_section_number_on_a_line_of_its_own_belongs_to_the_heading(self):
        text = _text([*_body(80), (140, "3.", 11, "Times-Bold"), (153, "Perspective of supply and demand", 11, "Times-Bold"),
                      (166, "balance of wood pellets", 11, "Times-Bold"), *_body(184)])

        assert "# 3. Perspective of supply and demand balance of wood pellets" in text

    def test_a_form_row_with_check_boxes_or_a_contents_row_is_not_a_heading(self):
        from reportlab.pdfbase.pdfmetrics import stringWidth

        row = "Lives at home: Yes"
        boxes = [(72 + stringWidth(row, "Times-Bold", 10) + 3, 140)]
        text = _text([*_body(80), (140, row, 10, "Times-Bold"), *_body(156), (220, "2.4. Results .......... 7", 10, "Times-Bold"),
                      *_body(236)], boxes)

        assert "☐" in text
        assert "#" not in text


class TestHeadingSizes:
    def test_a_subheading_a_fifth_larger_than_the_body_is_a_heading(self):
        text = _text([*_body(80, 10.5), (145, "Introduction to the Texts", 12.5, "Times-Roman"), *_body(165, 10.5)])

        assert "# Introduction to the Texts" in text

    def test_a_sentence_a_little_larger_than_the_body_is_body_text(self):
        """A pull quote 1.15 times the body, and a sentence at the size of a subheading of the same band."""
        text = _text([(50, "Report", 20, "Times-Bold"), *_body(80, 10.5), (145, "Introduction to the Texts", 12.5, "Times-Roman"),
                      *_body(165, 10.5), (230, "Revenue grew in every region this year.", 12.5, "Times-Italic"), *_body(250, 10.5)])

        assert "## Introduction to the Texts" in text
        assert "\n\nRevenue grew in every region this year.\n\n" in text

    def test_paragraphs_a_little_larger_than_a_small_body_are_body_text(self):
        rows = [f"Row {index} of the table data with several words in a smaller size for the report" for index in range(30)]
        text = _text([*_body(60, 9, lines=rows), (420, "This short paragraph is written in the normal text size of the report.", 10.5,
                      "Times-Roman")])

        assert "#" not in text

    def test_a_line_only_a_tenth_larger_is_body_text(self):
        text = _text([*_body(80, 10.5), (145, "Introduction to the Texts", 11.5, "Times-Roman"), *_body(165, 10.5)])

        assert "#" not in text

    def test_a_large_page_number_alone_is_not_a_heading(self):
        text = _text([(60, "12", 20, "Times-Roman"), *_body(90)])

        assert "# 12" not in text

    def test_a_large_year_is_a_heading(self):
        """The years of a timeline set large; a bold year at the body size stays a value."""
        text = _text([(50, "Company History", 20, "Times-Bold"), (90, "2023", 14, "Times-Bold"), *_body(110),
                      (170, "2024", 14, "Times-Bold"), *_body(190), (250, "2025", 10, "Times-Bold"), *_body(266)])

        assert "## 2023\n\nThe next step" in text and "## 2024\n\nThe next step" in text
        assert "# 2025" not in text

    def test_a_large_value_of_an_infographic_is_not_a_heading(self):
        text = _text([*_body(80), (150, "56%", 24, "Times-Bold"), (175, "47698", 16, "Times-Roman"), *_body(200)])

        assert "#" not in text and "56%" in text


class TestBodyTextMarks:
    def test_a_body_line_starting_with_a_heading_or_quote_mark_stays_text(self):
        text = _text([*_body(80), (140, "# DNA replications", 10, "Times-Roman"), (170, "> 50 participants", 10, "Times-Roman"),
                      *_body(200)])

        assert "\\# DNA replications" in text
        assert "\\> 50 participants" in text


class TestHeaderRows:
    @staticmethod
    def _row_page(titles: list[str], under: list[list[str]] | None = None, size: float = 14, pitch: float = 120) -> str:
        """Body text, then the bold titles side by side on one row `pitch` apart (1.4 times the body size by default), each
        with the lines of `under` (one row of them every 13pt; by default one line of text), then body text again."""
        under = under or [[f"text under {title.lower()}" for title in titles]]
        lines = [(y, text, size_, font, 72.0) for y, text, size_, font in [*_body(80), *_body(175 + 13 * len(under))]]
        for column, title in enumerate(titles):
            x = 72.0 + column * pitch
            lines.append((140, title, size, "Times-Bold", x))
            lines += [(158 + 13 * row, cells[column], 10, "Times-Roman", x) for row, cells in enumerate(under) if cells[column]]
        return convert(_pdf_at(lines), "a.pdf").sections[0].text

    def test_the_header_row_of_a_table_is_not_four_headings(self):
        """The header row of a table with three rows of short cells under it. A table with a single data row is not told
        from the panels of a slide, a line of text under each heading (an accepted gap of `_cell_rows_under`): this test had
        one line of text under each title until the four panels of a slide, which main kept as headings, were told from a
        table by the rows of cells under it."""
        text = self._row_page(["Service Stage", "Function", "Explanation", "Benefit"],
                              [["Intake", "Register", "Checks", "Faster"], ["Review", "Score", "", "Fairer"],
                               ["Payment", "Transfer", "Pays out", "Sooner"]])

        assert "#" not in text
        assert "Service Stage" in text and "Benefit" in text

    @pytest.mark.parametrize("size", [10, 12])
    def test_the_header_row_of_a_table_of_two_columns_is_no_heading(self, size):
        text = self._row_page(["Name", "Description"], [["alpha", "first letter"], ["beta", "second letter"]], size, 228)

        assert "#" not in text
        assert "Description" in text and "second letter" in text

    def test_three_panels_side_by_side_keep_their_headings(self):
        text = self._row_page(["Our Purpose", "Our Mission", "What We Do"])

        assert "# Our Purpose" in text and "# What We Do" in text

    @pytest.mark.parametrize("size", [10, 14])
    def test_headings_over_short_lines_of_prose_stay_headings(self, size):
        """Two headings 280pt apart, each over a column of short ragged prose at the same baselines as the other's."""
        full = ["The next step is to construct a model for the", "dynamics of the system as a whole and the idea",
                "which goes back to Boltzmann is that any state", "is likely to develop into a higher entropy."]
        narrow = ["Open Monday to Friday", "from nine to five and", "on Saturday mornings", "by appointment only."]
        items = [(x, 80 + index * 12.5, line, 10, "Times-Roman") for x in (40, 320) for index, line in enumerate(full)]
        items += [(40, 140, "Opening Hours", size, "Times-Bold"), (320, 140, "Our Location", size, "Times-Bold")]
        items += [(x, 140 + size * 1.6 + index * 12.5, line, 10, "Times-Roman") for x in (40, 320)
                  for index, line in enumerate(narrow)]
        text = _named_font_pdf(items)

        assert "# Opening Hours" in text and "# Our Location" in text

    def test_four_panels_of_a_slide_keep_their_headings(self):
        text = self._row_page(["Plan", "Build", "Test", "Ship"], [["Set goals", "Write code", "Check it", "Release"]])

        assert all(f"# {title}" in text for title in ["Plan", "Build", "Test", "Ship"])

    @pytest.mark.parametrize(("width", "words", "header"), [(200, "the text of the column", False), (60, "alpha", True)],
                             ids=["prose", "cells"])
    def test_lines_filling_their_column_under_headings_are_prose_not_cells(self, width, words, header):
        """Two headings of two columns on one row with the lines of their columns under them stay headings; with cells
        (narrower than half the column, under three words) under them they are the header of a table."""
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_paragraphs import _header_cells

        heads = [_Line(top=100, bottom=110, x0=x, x1=x + 40, text=text, size=10, bold=True)
                 for x, text in [(72, "Methods"), (300, "Results")]]
        under = [_Line(top=113 + 13 * row, bottom=123 + 13 * row, x0=x, x1=x + width, text=words, size=10)
                 for row in range(3) for x in (72, 300)]

        assert (_header_cells(heads + under, 10.0) == {id(line) for line in heads}) is header


def _pdf_at(lines: list[tuple[float, str, float, str, float]]) -> bytes:
    """A one-page PDF drawing each (y from the top, text, size, font, x)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for y, text, size, font, x in lines:
        pdf.setFont(font, size)
        pdf.drawString(x, A4[1] - y, text)
    pdf.save()
    return buffer.getvalue()


class TestFontNamesAndLabels:
    def test_a_demilight_line_is_not_bold(self):
        from opendockit.extractors._pdf_model import _is_bold_line

        def chars(font: str) -> list[dict]:
            return [{"text": letter, "fontname": font} for letter in "Heading"]

        assert not _is_bold_line(chars("ABCDEF+NotoSansCJKkr-DemiLight"))
        assert not _is_bold_line(chars("Academica-Regular"))
        assert _is_bold_line(chars("Garamond-Demi")) and _is_bold_line(chars("ABCDEF+NotoSansKR-Bold"))

    def test_a_bold_heading_about_a_week_is_not_a_note_label(self):
        from opendockit.extractors._pdf_model import _CAPTION_START

        assert not _CAPTION_START.match("주 52시간 근무제 개편") and not _CAPTION_START.match("주1회 점검 결과")
        assert _CAPTION_START.match("주: 단위 억원") and _CAPTION_START.match("주1) 잠정치")


def _named_fonts_pdf(bold_font: str, body_font: str = "SFRM1000") -> bytes:
    """A page whose section titles are set in `bold_font` at the size of the body, which is set in `body_font`: fonts
    that are not embedded, each named by its descriptor, with the widths of a fixed pitch."""
    widths = b" ".join([b"500"] * 95)
    fonts = {name: b"<< /Type /Font /Subtype /Type1 /BaseFont /%s /FirstChar 32 /LastChar 126 /Widths [%s]"
                   b" /FontDescriptor << /Type /FontDescriptor /FontName /%s /Flags 32 /FontBBox [0 -200 1000 800]"
                   b" /ItalicAngle 0 /Ascent 800 /Descent -200 /CapHeight 700 /StemV 80 >> >>"
                   % (font.encode(), widths, font.encode()) for name, font in (("F1", body_font), ("F2", bold_font))}
    drawn, top = [], 760
    for title in ("Background", "Methods"):
        drawn.append(b"BT /F2 10 Tf 72 %d Td (%s) Tj ET" % (top, title.encode()))
        top -= 16
        for line in _BODY:
            drawn.append(b"BT /F1 10 Tf 72 %d Td (%s) Tj ET" % (top, line.encode()))
            top -= 12.5
        top -= 10
    stream = b"\n".join(drawn)
    return _raw_pdf({
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R"
           b" /Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>",
        4: b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        5: fonts["F1"], 6: fonts["F2"]})


class TestBoldFontNames:
    """A bold face whose name does not hold the word: the titles set in it at the size of the body are headings."""

    @pytest.mark.parametrize("font", ["SFBX1000", "ABCDEF+SFBX1000", "SFBI1200", "AdvOT85fe19e1.B", "AdvTTaf7f9f4f.BI",
                                      "CMBX10", "Times-Bold"])
    def test_titles_in_a_bold_face_are_headings(self, font):
        text = convert(_named_fonts_pdf(font), "a.pdf").sections[0].text

        assert "# Background" in text and "# Methods" in text

    @pytest.mark.parametrize("font", ["SFRM1000", "SFTI1000", "SFSS1000", "AdvOT85fe19e1", "AdvOT85fe19e1.I",
                                      "H2hdrM", "H2gtrM", "F3"])
    def test_titles_in_a_face_not_known_as_bold_stay_text(self, font):
        text = convert(_named_fonts_pdf(font), "a.pdf").sections[0].text

        assert "#" not in text and "Background" in text and "Methods" in text

    @pytest.mark.parametrize("font", ["WarnockPro-Bold+20", "Noto-Sans-Bold+0", "LANPJU+TimesNewRomanDHMZ-Bold+RVWMRH",
                                      "ABCDEF+AdvOT85fe19e1.B+20", "CIDFont+Bold"])
    def test_a_bold_face_with_a_tag_after_its_name_is_bold(self, font):
        """What a writer puts after a '+' behind the name hid the name: the face was read as '20'."""
        text = convert(_named_fonts_pdf(font), "a.pdf").sections[0].text

        assert "# Background" in text and "# Methods" in text

    @pytest.mark.parametrize("font", ["WarnockPro-Regular+20", "CIDFont+F1", "ABCDEF+Minion+03"])
    def test_a_face_with_a_tag_that_is_not_bold_stays_text(self, font):
        text = convert(_named_fonts_pdf(font), "a.pdf").sections[0].text

        assert "#" not in text and "Background" in text

    def test_a_slanted_face_with_a_tag_after_its_name_is_slanted(self):
        from opendockit.extractors._pdf_model import _ITALIC_FONT, _named_like

        assert _named_like(_ITALIC_FONT, "WarnockPro-It+20") and _named_like(_ITALIC_FONT, "ABCDEF+Times-Italic")
        assert not _named_like(_ITALIC_FONT, "WarnockPro-Regular+20")

    def test_the_names_of_slanted_faces(self):
        from opendockit.extractors._pdf_model import _ITALIC_FONT, _named_like

        for name in ("NimbusRomNo9L-ReguItal", "ABCDEF+NimbusRomNo9L-ReguItal", "NimbusRomNo9L-MediItal", "URWPalladioL-Ital", "CMTI10",
                     "CMBXTI10", "CMSL10", "CMSLTT10", "CMITT10", "CMSSI10", "CMBXSL10", "SFIT1000", "SFSI1000", "SFTI1000", "SFSL1095", "SFBI1200", "LMRomanSlant10-Regular", "NimbusMonL-ReguObli",
                     "NimbusRomNo9L-Regu-Slant_167", "LinLibertineTI", "LinLibertineTBI", "LinLibertineOI", "LinLibertineI",
                     "LinBiolinumTBO", "LinBiolinumOBO", "Times-Italic", "Helvetica-Oblique", "WarnockPro-It"):
            assert _named_like(_ITALIC_FONT, name), name
        for name in ("NimbusRomNo9L-Regu", "NimbusRomNo9L-Medi", "CMR10", "CMBX10", "CMTT10", "CMSS10", "CMSY10", "CMMI10", "SFRM1000", "SFBX1000", "LinLibertineT",
                     "LinLibertineTB", "LinLibertineO", "LinBiolinumO", "LinLibertineOB", "HospitalSans", "DigitalSans-Bold", "Capital"):
            assert not _named_like(_ITALIC_FONT, name), name

    @pytest.mark.parametrize("font", ["LinBiolinumTB", "LinLibertineTZ", "NimbusRomNo9L-MediItal"])
    def test_titles_in_such_a_face_are_headings(self, font: str):
        text = convert(_named_fonts_pdf(font), "a.pdf").text
        assert "# Background\n" in text and "# Methods\n" in text

    def test_a_glyph_without_a_unicode_is_no_heading(self):
        """It is written as '(cid:13)' until it is left out, which left a heading without text."""
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_paragraphs import _is_bold_heading, _Paragraph

        def is_heading(text: str) -> bool:
            return _is_bold_heading(_Paragraph([_Line(text=text, size=10, bold=True, x0=72, x1=90, top=10, bottom=20)]), 10)

        assert not is_heading("(cid:13)") and not is_heading("(cid:13) (cid:2)") and is_heading("Methods") and is_heading("(cid:13) Methods")

    def test_the_names(self):
        from opendockit.extractors._pdf_model import _BOLD_FONT

        for name in ("SFBX1440", "SFBL1000", "SFSX0600", "SFXC1200", "AdvOT6c1def61.B", "AdvOTd0125be5.BI",
                     "NvryxbAdvTTaf7f9f4f.B", "LinBiolinumTB", "LinBiolinumTBO", "LinLibertineTB", "LinLibertineTBI", "LinLibertineTZ",
                     "LinLibertineOB", "LinLibertineOBI", "LinLibertineOZ", "LinLibertineB", "LinLibertineZ", "LinLibertineZI",
                     "NimbusRomNo9L-Medi", "NimbusRomNo9L-MediItal"):
            assert _BOLD_FONT.search(name), name
        for name in ("SFRM1000", "SFCC1000", "SFSL1000", "SFTT0900", "SFB", "SFBXRegular", "AdvOT.Bc", "A.Book",
                     "H2hdrM", "H2gtrE", "H2mjrE", "HCRBatang", "LMRoman10-Regular", "SFNS", "SFProText-Regular",
                     "SFMono-Regular", "CMMIB10", "LinLibertineT", "LinLibertineTI", "LinBiolinumO", "LinBiolinumT",
                     "LinLibertineDisplayO", "LinLibertineMT", "LinLibertineBook", "LibertineMathBMI", "URWChanceryL-MediItal", "Roboto-Medium", "Kp-Medium"):
            assert not _BOLD_FONT.search(name), name


class TestCaptionLabels:
    def test_a_word_beginning_like_a_label_is_no_figure_label(self):
        """A one-row box '| Tablet | iPad 10 units |' is a table, not a caption set in a box (`_is_caption_box`)."""
        from opendockit.extractors._pdf_model import _CAPTION_LABEL

        assert not any(_CAPTION_LABEL.fullmatch(word) for word in ("Tablet", "Maps", "Images", "Charts", "Photos"))
        assert all(_CAPTION_LABEL.fullmatch(label) for label in ("Diagram 4", "Figure A.1", "Table IV", "그림 2"))


class TestHeaderRowsTakeLinearTime:
    @pytest.mark.timing
    def test_a_row_of_a_thousand_pieces_is_looked_at_once(self):
        """The lines are grouped into rows once: comparing each line of a crowded row with the others, 400 bold pieces on one
        row took 0.8 seconds and 1,000 did not finish in two minutes."""
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_paragraphs import _header_cells
        from tests.timing import fastest

        def seconds(count: int) -> float:
            lines = [_Line(top=100, bottom=110, x0=10.0 * index, x1=10.0 * index + 8, text="Ab", size=14, bold=True)
                     for index in range(count)]
            return fastest(lambda: _header_cells(lines, 10.0))

        small, large = seconds(1_000), seconds(4_000)
        assert large < small * 8


class TestBoldSentences:
    """A bold line at the body size that is a sentence is emphasis in the text, not a heading."""

    def test_a_sentence_ending_in_a_number_is_no_heading(self):
        text = _text([*_body(80), (140, "Applications must be received by June 30.", 10, "Times-Bold"), *_body(156),
                      (220, "The full list of sites is given in Appendix C.", 10, "Times-Bold"), *_body(236)])

        assert "#" not in text
        assert "Applications must be received by June 30." in text and "given in Appendix C." in text

    @pytest.mark.parametrize("label", ["CHAPTER 1.", "Part IV.", "Section 2.3.", "Appendix C."])
    def test_a_numbered_label_with_a_full_stop_is_a_heading(self, label):
        text = _text([*_body(80), (140, label, 10, "Times-Bold"), *_body(156)])

        assert f"# {label}\n\nThe next step" in text


class TestAddressesSetLarge:
    """The address of a web page or of mail set larger than the body is the contact line of a cover, not a heading."""

    @pytest.mark.parametrize("contact", ["www.example.org", "https://example.org/apply", "office@example.org",
                                         "Informations et inscriptions sur www.example.com",
                                         "Tel. 02-123-4567 office@example.org"])
    def test_an_address_set_large_is_no_heading(self, contact):
        text = _text([(80, "Annual Report", 20, "Times-Roman"), *_body(110), (180, contact, 14, "Times-Roman"), *_body(210)])

        assert "# Annual Report" in text and contact in text
        assert f"# {contact}" not in text

    def test_a_size_only_addresses_are_set_in_is_no_heading_size(self):
        """The title under the contact line is set in a third size: it keeps its level."""
        with_contact = _text([(80, "Annual Report", 20, "Times-Roman"), (110, "www.example.org", 16, "Times-Roman"),
                              *_body(140), (210, "Outlook", 13, "Times-Roman"), *_body(240)])
        without = _text([(80, "Annual Report", 20, "Times-Roman"), *_body(140), (210, "Outlook", 13, "Times-Roman"),
                         *_body(240)])

        assert "# Annual Report" in with_contact and "\n## Outlook" in with_contact and "\n## Outlook" in without

    @pytest.mark.parametrize("title", ["Sales of 6,310 units in 2024", "Budget, staff, and the 2024 plan",
                                       "A grant of $3.3 billion", "1998-1999 Annual Report", "Amazon.com Annual Report",
                                       "About Booking.com", "World War II (1939-1945)", "Life @ Work"])
    def test_a_title_with_a_count_a_range_of_years_or_a_name_like_an_address_stays_a_heading(self, title):
        text = _text([*_body(80), (150, title, 14, "Times-Roman"), *_body(180)])

        assert f"# {title}" in text

    def test_a_numbered_address_at_a_size_of_its_own_is_no_numbered_title(self):
        """Its size is no heading size, and it is not counted among the section numbers (the document was refused)."""
        text = _text([(80, "1 Introduction", 14, "Times-Roman"), *_body(110), (180, "1.1 Method", 14, "Times-Roman"),
                      *_body(210), (280, "2 www.example.org", 16, "Times-Roman"), *_body(310)])

        assert "# 1 Introduction" in text and "# 1.1 Method" in text
        assert "www.example.org" in text and "# 2" not in text

    def test_contacts_in_a_row_of_labels_keep_the_row_together(self):
        """Four lines of one size in a row are labels, none a heading; a contact among them does not open the others."""
        lines = [(80, "Annual Report", 20, "Times-Roman"), *_body(110), (180, "Head office", 14, "Times-Roman"),
                 (200, "Springfield", 14, "Times-Roman"), (220, "www.example.org", 14, "Times-Roman"),
                 (240, "Open daily", 14, "Times-Roman")]
        text = _text(lines)

        assert "# Head office" not in text and "# Springfield" not in text and "# Open daily" not in text


class TestEastAsianSentences:
    """A line that ends with the full stop or a comma of Japanese or Chinese is a sentence, however it is set."""

    @staticmethod
    def _japanese(lines: list[tuple[float, str, float]]) -> str:
        from io import BytesIO

        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.pdfgen import canvas

        pdfmetrics.registerFont(UnicodeCIDFont("HeiseiMin-W3"))
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        body = [(500 + 16 * number, "\u4f1a\u793e\u306f\u4eca\u5e74\u3082\u5404\u5730\u3067\u88fd\u54c1\u3092\u8ca9\u58f2\u3057\u3066\u3044\u307e\u3059\u3002" * 2, 10.0) for number in range(12)]
        for top, text, size in [*lines, *body]:
            pdf.setFont("HeiseiMin-W3", size)
            pdf.drawString(60, 842 - top - size, text)
        pdf.save()
        return convert(buffer.getvalue(), "a.pdf").text

    @pytest.mark.parametrize("stop", ["\u3002", "\u3001", "\uff0c", "\uff1b"])
    def test_a_sentence_set_large_is_no_heading(self, stop):
        text = self._japanese([(80, "\u8ca9\u58f2\u306e\u72b6\u6cc1", 20), (160, "\u679a\u6570\u3092\u78ba\u8a8d\u3057\u307e\u3059" + stop, 14)])

        assert "# \u8ca9\u58f2\u306e\u72b6\u6cc1" in text
        assert "\u679a\u6570\u3092\u78ba\u8a8d\u3057\u307e\u3059" + stop in text and "# \u679a\u6570" not in text

    def test_a_sentence_at_the_size_of_the_titles_is_none(self):
        text = self._japanese([(80, "\u8ca9\u58f2\u306e\u72b6\u6cc1", 16), (160, "\u679a\u6570\u3092\u78ba\u8a8d\u3057\u307e\u3059\u3002", 16), (240, "\u914d\u5f53\u65b9\u91dd", 16)])

        assert "# \u8ca9\u58f2\u306e\u72b6\u6cc1" in text and "# \u914d\u5f53\u65b9\u91dd" in text and "# \u679a\u6570" not in text

    @pytest.mark.parametrize(("words", "title", "written"), [
        ("\u679a\u6570\u3092\u78ba\u8a8d\u3057\u307e\u3059", False, True), ("\u679a\u6570\u3092\u78ba\u8a8d\u3057\u307e\u3059\u3002", False, False),
        ("\u679a\u6570\u3092\u78ba\u8a8d\u3057\u307e\u3059\uff61", False, False), ("\u65e5\u672c\u306e\u7814\u7a76\u3002", True, True)])
    @pytest.mark.parametrize("bold", [False, True])
    def test_which_paragraphs_are_written_as_headings(self, words, title, written, bold):
        from opendockit.extractors._pdf_model import _Line, _Paragraph
        from opendockit.extractors._pdf_paragraphs import _heading_key

        size = 10.0 if bold else 16.0
        line = _Line(top=0, bottom=size, x0=60, x1=300, text=words, size=size, bold=bold, title=title)

        assert (_heading_key(_Paragraph([line]), {(size, bold): 1}, 10.0) == (size, bold)) is written

    def test_its_size_is_no_heading_size(self):
        """The title set smaller than the sentence is the second heading of the document, not the third."""
        text = self._japanese([(80, "\u8ca9\u58f2\u306e\u72b6\u6cc1", 20), (160, "\u679a\u6570\u3092\u78ba\u8a8d\u3057\u307e\u3059\u3002", 16),
                               (240, "\u914d\u5f53\u65b9\u91dd", 13)])

        assert "\n## \u914d\u5f53\u65b9\u91dd" in text

    def test_the_other_lines_of_a_text_set_large_stay_text(self):
        """Each of its lines is a paragraph. They are told by standing in a row, which the last one still closes."""
        lines = ["\u6771\u5317\u306e\u5927\u5b66\u306f\u7523\u696d\u754c\u3068\u9023\u643a\u3057\u3066", "\u7814\u7a76\u306e\u6210\u679c\u3092\u793e\u4f1a\u306b\u5c4a\u3051\u308b\u305f\u3081\u306b",
                 "\u65b0\u3057\u3044\u4e8b\u696d\u306e\u5275\u51fa\u306b\u5411\u3051\u3066\u5171\u306b", "\u8ca2\u732e\u3057\u3066\u307e\u3044\u308a\u307e\u3059\u3002"]
        text = self._japanese([(80 + 60 * number, line, 11.8) for number, line in enumerate(lines)])

        assert all(line in text and f"# {line}" not in text for line in lines)


class TestTitlesCutShort:
    """A bold line of its own that ends in three full stops is a title cut short where it was copied, not a sentence."""

    @pytest.mark.parametrize("title", ["Lanterne Rouge: The Last Man in the Tour de France by ...",
                                       "Bioprocess Engineering Basic Concepts Free...",
                                       "Minimum And Maximum Modes For ..."])
    def test_a_bold_title_cut_short_is_a_heading(self, title):
        text = _text([*_body(80), (140, title, 10, "Times-Bold"), *_body(156)])

        assert f"# {title}\n\nThe next step" in text

    @pytest.mark.parametrize("line", ["He said no....", "Please bring the following, ...",
                                      "Do you really want to discard this notice now?...",
                                      "The following documents must be attached: ..."])
    def test_what_stands_before_the_full_stops_is_still_judged(self, line):
        text = _text([*_body(80), (140, line, 10, "Times-Bold"), *_body(156)])

        assert "#" not in text and line in text

    def test_a_line_that_is_not_bold_stays_text(self):
        text = _text([*_body(80), (140, "Minimum And Maximum Modes For ...", 10, "Times-Roman"), *_body(156)])

        assert "#" not in text

    def test_only_a_bold_paragraph_of_its_own_is_asked(self):
        from opendockit.extractors._pdf_paragraphs import _ends_like_a_sentence

        assert _ends_like_a_sentence("Minimum And Maximum Modes For ...")
        assert not _ends_like_a_sentence("Minimum And Maximum Modes For ...", capitals=True)
        assert _ends_like_a_sentence("...", capitals=True) and _ends_like_a_sentence("and so on, ...", capitals=True)
        assert _ends_like_a_sentence("....", capitals=True) and _ends_like_a_sentence("Results . . .", capitals=True)

    def test_a_label_before_the_full_stops_is_a_title_as_it_is_without_them(self):
        from opendockit.extractors._pdf_paragraphs import _ends_like_a_sentence

        # 'Name:' and 'Why entropy?' are titles of a bold line of its own, so they are with the stops after them
        assert not _ends_like_a_sentence("Name: ...", capitals=True)
        assert not _ends_like_a_sentence("Why entropy?...", capitals=True)


_KOREAN_BODY = [
    "본 계약은 갑과 을 사이의 용역 제공에 관한 기본적인 사항을 정하는 것을 목적으로",
    "하며 당사자는 신의에 따라 성실하게 이 계약을 이행하여야 하고 상대방의 권리를",
    "존중하여야 한다. 계약의 내용은 서면으로 변경할 수 있으며 변경된 내용은 즉시",
    "효력이 발생한다. 을은 갑의 사전 동의 없이 제3자에게 업무를 위탁할 수 없다.",
]


def _named_font_pdf(items: list[tuple[float, float, str, float, str]],
                    pictures: tuple[tuple[float, float, float, float], ...] = ()) -> str:
    """The text of a one-page PDF drawing each (x, y from the top, text, size, font name) in a font of exactly that name (not
    embedded, Identity-H, a character's code is its code point, 500 units wide below U+3000 and 1000 above), so a Korean
    line can be set in a bold font name ('Batang-Bold') as Korean PDFs do. Each of `pictures` (x, y from the top, width,
    height) is a grey picture drawn there."""
    return _named_font_pages([items], pictures)[0]


def _named_font_pages(pages: list[list[tuple[float, float, str, float, str]]],
                      pictures: tuple[tuple[float, float, float, float], ...] = ()) -> list[str]:
    """The text of each page of a PDF drawn as `_named_font_pdf` draws one; the pictures are on the first page."""
    names = list(dict.fromkeys(item[4] for items in pages for item in items))
    highs = sorted({ord(char) >> 8 for items in pages for item in items for char in item[2]})
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /U def 1 begincodespacerange <0000> <FFFF>"
            f" endcodespacerange {len(highs)} beginbfrange " + " ".join(f"<{h:02X}00> <{h:02X}FF> <{h:02X}00>" for h in highs)
            + " endbfrange endcmap CMapName currentdict /CMap defineresource pop end end").encode()
    fonts = b" ".join(b"/F%d %d 0 R" % (index, 100 + 3 * index) for index in range(len(names)))
    objects = {1: b"<< /Type /Catalog /Pages 2 0 R >>",
               2: b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % (10 + 2 * index) for index in range(len(pages))),
                                                               len(pages)),
               5: b"<< /Length %d >>\nstream\n%s\nendstream" % (len(cmap), cmap)}
    for number, items in enumerate(pages):
        content = "\n".join(f"BT /F{names.index(font)} {size} Tf {x} {842 - y} Td <{''.join(f'{ord(c):04X}' for c in text)}> Tj ET"
                             for x, y, text, size, font in items).encode()
        drawn = pictures if number == 0 else ()
        content += "".join(f"\nq {width} 0 0 {height} {x} {842 - y - height} cm /Im0 Do Q" for x, y, width, height in drawn).encode()
        objects[10 + 2 * number] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents %d 0 R /Resources << /Font << %s >> %s >> >>"
                                    % (11 + 2 * number, fonts, b"/XObject << /Im0 6 0 R >>" if drawn else b""))
        objects[11 + 2 * number] = b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content)
    if pictures:
        objects[6] = (b"<< /Type /XObject /Subtype /Image /Width 64 /Height 64 /ColorSpace /DeviceGray /BitsPerComponent 8"
                      b" /Length 4096 >>\nstream\n" + bytes(range(64)) * 64 + b"\nendstream")
    for index, name in enumerate(names):
        base = 100 + 3 * index
        objects[base] = (b"<< /Type /Font /Subtype /Type0 /BaseFont /%s /Encoding /Identity-H /DescendantFonts [%d 0 R]"
                         b" /ToUnicode 5 0 R >>" % (name.encode(), base + 1))
        objects[base + 1] = (b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /%s /CIDSystemInfo << /Registry (Adobe)"
                             b" /Ordering (Identity) /Supplement 0 >> /FontDescriptor %d 0 R /DW 1000 /W [0 12287 500]"
                             b" /CIDToGIDMap /Identity >>"
                             % (name.encode(), base + 2))
        objects[base + 2] = (b"<< /Type /FontDescriptor /FontName /%s /Flags 32 /FontBBox [0 -200 1000 900] /ItalicAngle 0"
                             b" /Ascent 880 /Descent -120 /CapHeight 700 /StemV 80 >>" % name.encode())
    return [section.text for section in convert(_raw_pdf(objects), "a.pdf").sections]


def _named_body(top: float, font: str = "Batang", lines: list[str] = _KOREAN_BODY) -> list[tuple[float, float, str, float, str]]:
    return [(72, top + index * 12.5, line, 10, font) for index, line in enumerate(lines)]


class TestBoldSentenceEnds:
    """A bold sentence ending in '!', '?' or ':', holding two sentences, or ending like a Korean sentence is no heading; a
    short title ending so, and a Korean title, is."""

    @pytest.mark.parametrize("line", ["Do not discard this notice!", "Questions? Call 1-800-555-0100",
                                      "The following documents must be attached:", "The applicant must provide:",
                                      "Please note the following:", "THE PARTIES AGREE AS FOLLOWS:",
                                      "NOW, THEREFORE, THE PARTIES AGREE AS FOLLOWS:", "PLEASE READ THE FOLLOWING CAREFULLY:",
                                      "Please Read The Following Carefully:", "Applicants Must Submit The Following Documents:",
                                      "Payment Is Due Within 30 Days Of:", "To Apply, Please Include:", "You Will Need The Following:",
                                      "In This Section You Will Learn:"])
    def test_a_bold_sentence_with_another_end_is_no_heading(self, line):
        text = _text([*_body(80), (140, line, 10, "Times-Bold"), *_body(156)])

        assert "#" not in text and line in text

    @pytest.mark.parametrize("line", ["신청서는 반드시 기한 내에 제출하여야 합니다", "을은 갑의 사전 동의 없이 업무를 위탁할 수 없다"])
    def test_a_korean_sentence_without_a_full_stop_is_no_heading(self, line):
        text = _named_font_pdf([*_named_body(80), (72, 140, line, 10, "Batang-Bold"), *_named_body(156)])

        assert "#" not in text and line in text

    @pytest.mark.parametrize("line", ["서류는 기한 내 제출함", "본 계약은 무효임", "위와 같이 신청함", "다음과 같음", "제출 서류는 다음과 같음:",
                                      "다음 각 호의 서류를 첨부하여 제출:", "신청자는 다음 서류를 제출:", "외부 회의 참여함", "사업 계획 수립됨",
                                      "반드시 원본을 제출할 것", "기한 내 제출 바람", "협조하기 바람", "협조 바람", "확인 바람",
                                      "참석 바람", "내용 확인 바람", "업무 개선 바람", "청렴 실천 바람", "기한 내 회신 바람",
                                      "청렴 문화 확산 바람", "관련 부서의 협조 바람", "확인해 주세요", "서명하십시오",
                                      "반드시 확인하라", "결과를 얻는다", "제출하였음"])
    def test_a_korean_notice_is_no_heading(self, line):
        text = _named_font_pdf([*_named_body(80), (72, 140, line, 10, "Batang-Bold"), *_named_body(156)])

        assert "#" not in text and line in text

    @pytest.mark.parametrize("title", ["핵 잠수함", "미 해군 항공모함", "고객 건의함", "우편 사서함", "받은 편지함", "분석 프레임",
                                       "재난 대응 골든타임", "자바 런타임", "교수 정년퇴임", "회장 이취임", "사외이사 재선임",
                                       "운영위원회 정기모임", "기업의 사회적책임", "부가세 불포함",
                                       "에너지 산업의 새로운 패러다임", "해군 이지스 구축함", "모바일 결제의 편리함", "일상 속 작은 소중함",
                                       "자연이 주는 따뜻함", "시민이 겪는 불편함", "행정 절차의 투명함"])
    def test_a_korean_compound_noun_ending_like_a_notice_is_a_heading(self, title):
        text = _named_font_pdf([*_named_body(80), (72, 140, title, 10, "Batang-Bold"), *_named_body(156)])

        assert f"# {title}\n\n본 계약은" in text

    @pytest.mark.parametrize("title", ["변화의 바람", "교육계에 부는 변화의 바람", "따뜻한 봄바람", "한류 바람", "따뜻한 바람", "부는 바람",
                                       "세계를 움직이는 바람", "새로운 변화 바람"])
    def test_a_korean_title_about_the_wind_is_a_heading(self, title):
        text = _named_font_pdf([*_named_body(80), (72, 140, title, 10, "Batang-Bold"), *_named_body(156)])

        assert f"# {title}\n\n본 계약은" in text

    @pytest.mark.parametrize("title", ["꼭 알아야 할 것", "창업 전 알아야 할 것"])
    def test_a_korean_title_of_things_to_know_is_a_heading(self, title):
        text = _named_font_pdf([*_named_body(80), (72, 140, title, 10, "Batang-Bold"), *_named_body(156)])

        assert f"# {title}\n\n본 계약은" in text

    @pytest.mark.parametrize("title", ["안녕하세요", "어서 오세요", "사하라"])
    def test_a_korean_greeting_or_name_is_a_heading(self, title):
        text = _named_font_pdf([*_named_body(80), (72, 140, title, 10, "Batang-Bold"), *_named_body(156)])

        assert f"# {title}\n\n본 계약은" in text

    @pytest.mark.parametrize("title", ["제1조(목적)", "1. 사업 개요", "추진 배경", "개요", "필요", "다음", "정기 모임", "사회적 책임",
                                       "추진 현황 및 계획:", "1. 추진 경과 및 향후 계획:",
                                       "신청 방법 및 절차 안내:", "우리 마을 소개:", "캐나다", "참고 자료", "향후 과제", "제5조(계약의 해지)", "왜 필요한가?", "100억원 투자 계획"])
    def test_a_korean_title_in_bold_is_a_heading(self, title):
        text = _named_font_pdf([*_named_body(80), (72, 140, title, 10, "Batang-Bold"), *_named_body(156)])

        assert f"# {title}\n\n본 계약은" in text

    @pytest.mark.parametrize("title", ["Why entropy?", "Read this first!", "Key findings", "1.1 Scope", "Requirements:",
                                       "Key findings:", "Chapter 3: Results", "Part 1: Getting Started:",
                                       "Summary of Key Findings:", "Terms of the Agreement:", "Risks and Mitigation Measures:",
                                       "Q&A Session with Panelists:", "Section 2. Payment Terms:", "1. Scope of Work:",
                                       "2.1 Data and Methods:", "III. Terms of Payment:",
                                       "Article 12 - Governing Law:", "1.2.3 Results and Discussion:"])
    def test_a_short_title_is_a_heading(self, title):
        text = _text([*_body(80), (140, title, 10, "Times-Bold"), *_body(156)])

        assert f"# {title}\n\nThe next step" in text

    def test_a_bold_sentence_closing_a_paragraph_keeps_it(self):
        text = _text([(80, _BODY[0], 10, "Times-Roman"), (92.5, "of time, simply because there are so many more of that kind.", 10,
                       "Times-Roman"), (105, "Do not discard this notice!", 10, "Times-Bold"), *_body(130)])

        assert "#" not in text and "many more of that kind.\n\nDo not discard this notice!\n\nThe next step" in text


class TestBoldValues:
    """A total, a date line, an address or the name under a letter's closing set in bold at the body size is no heading."""

    @pytest.mark.parametrize("line", ["Total due USD 1,234.00", "March 3, 2024", "Q3 2024", "Acme Corp, PO Box 12, Springfield"])
    def test_a_bold_value_is_no_heading(self, line):
        text = _text([*_body(80), (140, line, 10, "Times-Bold"), *_body(156)])

        assert "#" not in text and line in text

    def test_a_bold_korean_total_is_no_heading(self):
        text = _named_font_pdf([*_named_body(80), (72, 140, "합계 금액 1,000,000원", 10, "Batang-Bold"), *_named_body(156)])

        assert "#" not in text and "합계 금액 1,000,000원" in text

    def test_the_name_under_the_closing_of_a_letter_is_no_heading(self):
        text = _named_font_pdf([*_named_body(80, "Times-Roman", _BODY), (72, 150, "Sincerely,", 10, "Times-Roman"),
                                (72, 190, "Jane Smith", 10, "Times-Bold"), (72, 202.5, "Director of Sales", 10, "Times-Roman")])

        assert "#" not in text and "Jane Smith" in text

    @pytest.mark.parametrize("title", ["Results for 2023", "Planning, design and construction", "5. The dynamics"])
    def test_a_title_with_a_number_or_commas_is_a_heading(self, title):
        text = _text([*_body(80), (140, title, 10, "Times-Bold"), *_body(156)])

        assert f"# {title}\n\nThe next step" in text


class TestStackedLabels:
    """Bold labels stacked in one column with their values beside them are a form, not a heading over two lines."""

    def test_stacked_bold_labels_with_values_beside_them_keep_their_lines(self):
        form = [(72, 150, "Name", 10, "Times-Bold"), (150, 150, "Kim", 10, "Times-Roman"), (250, 150, "Date", 10, "Times-Bold"),
                (330, 150, "2024", 10, "Times-Roman"), (72, 163, "Phone", 10, "Times-Bold"), (150, 163, "010", 10, "Times-Roman"),
                (250, 163, "Email", 10, "Times-Bold"), (330, 163, "a@b.c", 10, "Times-Roman")]
        text = _named_font_pdf([*_named_body(80, "Times-Roman", _BODY), *form, *_named_body(190, "Times-Roman", _BODY)])

        assert "#" not in text
        assert "Name\nPhone" in text and "Date\nEmail" in text

    @pytest.mark.parametrize(("labels", "values", "label_font", "value_font", "value_size"), [
        (["Name", "Phone"], ["Kim Minsu", "010-1234-5678"], "Times-Bold", "Times-Bold", 10),
        (["Name", "Phone"], ["Kim Minsu", "010-1234-5678"], "Times-Bold", "Times-Roman", 11),
        (["Invoice No.", "Due Date"], ["INV-2024-001", "March 3, 2024"], "Times-Bold", "Times-Bold", 10),
        (["성명", "연락처"], ["김민수", "010-1234-5678"], "Batang-Bold", "Batang-Bold", 10),
        (["신청인", "소속"], ["김민수", "기획조정실"], "Batang-Bold", "Batang-Bold", 10),
    ], ids=["bold-values", "larger-values", "invoice", "korean", "korean-names"])
    def test_stacked_labels_with_bold_or_larger_values_are_no_heading(self, labels, values, label_font, value_font, value_size):
        items = [*_named_body(80, "Times-Roman", _BODY)]
        for row, (label, value) in enumerate(zip(labels, values, strict=True)):
            items += [(72, 140 + 12.5 * row, label, 10, label_font), (250, 140 + 12.5 * row, value, value_size, value_font)]
        text = _named_font_pdf([*items, *_named_body(185, "Times-Roman", _BODY)])

        assert "#" not in text
        assert all(label in text and value in text for label, value in zip(labels, values, strict=True))

    @pytest.mark.parametrize(("labels", "values", "font", "body_font", "lines"), [
        (["Email", "Phone"], ["kim@example.com", "+82 10 1234 5678"], "Times-Bold", "Times-Roman", [line[:55] for line in _BODY]),
        (["성명", "연락처"], ["김민수", "010-1234-5678"], "Batang-Bold", "Batang", [line[:30] for line in _KOREAN_BODY]),
    ], ids=["english", "korean"])
    def test_margin_labels_whose_values_line_up_with_the_prose_are_no_heading(self, labels, values, font, body_font, lines):
        """A resume: bold labels in the left margin, their values at the left edge of the prose column."""
        items = [(200, 40 + 12.5 * index, line, 10, body_font) for index, line in enumerate(lines)]
        for row, (label, value) in enumerate(zip(labels, values, strict=True)):
            items += [(72, 110 + 12.5 * row, label, 10, font), (200, 110 + 12.5 * row, value, 10, body_font)]
        items += [(200, 150 + 12.5 * index, line, 10, body_font) for index, line in enumerate(lines)]
        text = _named_font_pdf(items)

        assert "#" not in text
        assert f"{labels[0]}\n{labels[1]}" in text

    _COLUMN = ["The study covers twelve regions and all", "of the people who took part in the survey",
               "were asked the same questions in the same", "order over a period of three months."]

    @pytest.mark.parametrize(("right_x", "body_x", "right", "size"), [
        (320, 332, ("Market", "Outlook"), 10), (360, 320, ("Market", "Outlook"), 10), (308, 320, ("2. Market", "Outlook"), 10),
        (320, 332, ("Market", "Outlook"), 11)], ids=["indented-body", "centred", "hanging-number", "larger"])
    def test_two_line_headings_of_two_columns_off_their_prose_stay_headings(self, right_x, body_x, right, size):
        column = [(x, 135 + 12.5 * index, line, 10, "Times-Roman") for x in (72, body_x) for index, line in enumerate(self._COLUMN)]
        text = _named_font_pdf([*_named_body(60, "Times-Roman", _BODY[:2]), (72, 100, "Annual", 10, "Times-Bold"),
                                (72, 112.5, "Results", 10, "Times-Bold"), (right_x, 100, right[0], size, "Times-Bold"),
                                (right_x, 112.5, right[1], size, "Times-Bold"), *column])

        assert "# Annual Results" in text and f"# {right[0]} {right[1]}" in text

    def test_two_line_korean_headings_of_two_columns_over_indented_prose_stay_headings(self):
        prose = ["본 사업은 지역 주민의 삶의 질을 높이기 위하여", "추진되었으며 그 결과 참여율이 크게 높아졌다",
                 "향후 예산을 확대하여 더 많은 주민이 참여할", "수 있도록 할 계획이다"]
        items = [(x, 135 + 12.5 * index, line, 10, "Batang") for x in (84, 332) for index, line in enumerate(prose)]
        items += [(72, 100, "1. 추진", 10, "Batang-Bold"), (72, 112.5, "배경", 10, "Batang-Bold"), (320, 100, "2. 추진", 10, "Batang-Bold"),
                  (320, 112.5, "성과", 10, "Batang-Bold")]
        text = _named_font_pdf(items)

        assert "# 1. 추진 배경" in text and "# 2. 추진 성과" in text

    def test_a_title_beside_bold_metadata_stays_a_heading(self):
        """'Author' / 'Date' with their values in bold, and the title of the page on their right on the same rows."""
        text = _named_font_pdf([(72, 60, "Author", 10, "Times-Bold"), (130, 60, "Kim", 10, "Times-Bold"),
                                (72, 72.5, "Date", 10, "Times-Bold"), (130, 72.5, "May 2024", 10, "Times-Bold"),
                                (300, 60, "Quarterly", 10, "Times-Bold"), (300, 72.5, "Review", 10, "Times-Bold"),
                                *_named_body(110, "Times-Roman", _BODY)])

        assert "# Quarterly Review" in text and "# Author" not in text

    def test_a_title_beside_larger_bold_lines_stays_a_heading(self):
        """The lines on the right of a slide's title are a heading by their size, not its values."""
        text = _named_font_pdf([(72, 100, "Our Growth", 10, "Times-Bold"), (72, 112.5, "Strategy", 10, "Times-Bold"),
                                (300, 100, "Grow sales", 11.5, "Times-Bold"), (300, 112.5, "Cut costs", 11.5, "Times-Bold"),
                                *_named_body(160, "Times-Roman", _BODY)])

        assert "# Our Growth Strategy" in text

    def test_a_bold_heading_over_two_lines_stays_one_heading(self):
        text = _named_font_pdf([*_named_body(80, "Times-Roman", _BODY),
                                (72, 140, "A Very Long Heading That Is Set In Bold Over", 10, "Times-Bold"),
                                (72, 152.5, "Two Lines Of The Page", 10, "Times-Bold"), *_named_body(170, "Times-Roman", _BODY)])

        assert "# A Very Long Heading That Is Set In Bold Over Two Lines Of The Page\n\nThe next step" in text

    def test_a_large_title_beside_short_lines_stays_one_heading(self):
        """A cover title over two lines with 'Draft' and the date at the right of its lines: a heading by its size is no
        form label."""
        text = _named_font_pdf([(72, 100, "Annual Report on", 24, "Times-Bold"), (72, 130, "Water Quality", 24, "Times-Bold"),
                                (450, 100, "Draft", 10, "Times-Roman"), (450, 130, "May 2024", 10, "Times-Roman"),
                                *_named_body(200, "Times-Roman", _BODY)])

        assert "# Annual Report on Water Quality" in text

    def test_a_bold_heading_beside_margin_notes_stays_one_heading(self):
        text = _named_font_pdf([*_named_body(80, "Times-Roman", _BODY), (72, 140, "Annual Results of the", 10, "Times-Bold"),
                                (72, 152.5, "Regional Offices", 10, "Times-Bold"), (480, 140, "Page 3", 10, "Times-Roman"),
                                (480, 152.5, "Draft", 10, "Times-Roman"), *_named_body(170, "Times-Roman", _BODY)])

        assert "# Annual Results of the Regional Offices" in text

    @pytest.mark.parametrize("size", [10, 14])
    def test_two_line_headings_of_two_columns_on_the_same_rows_stay_headings(self, size):
        column = ["The next step is to construct a model for", "the dynamics of the system as a whole and",
                  "the idea which goes back to Boltzmann is", "that any state develops into a higher one."]
        items = [(x, top + index * 12.5, line, 10, "Times-Roman") for x in (40, 320) for top in (80, 176)
                 for index, line in enumerate(column)]
        items += [(40, 140, "Methods and", size, "Times-Bold"), (40, 140 + size * 1.2, "Materials", size, "Times-Bold"),
                  (320, 140, "Results and", size, "Times-Bold"), (320, 140 + size * 1.2, "Discussion", size, "Times-Bold")]
        text = _named_font_pdf(items)

        assert "# Methods and Materials" in text and "# Results and Discussion" in text

    def test_a_two_line_heading_beside_the_other_column_stays_one_heading(self):
        """The lines of the right column beside the heading are prose, not values."""
        left = ["The next step is to build a model of the whole", "system and the idea which goes back to the past",
                "is that any state is likely to develop into one"]
        right = [f"line {index} of the right column holds several words" for index in range(10)]
        text = _named_font_pdf([*[(60, 80 + index * 12.5, line, 9, "Times-Roman") for index, line in enumerate(left)],
                                (60, 130, "Results Of The Study Set", 9, "Times-Bold"), (60, 142.5, "Over Two Lines", 9, "Times-Bold"),
                                *[(60, 160 + index * 12.5, line, 9, "Times-Roman") for index, line in enumerate(left)],
                                *[(320, 80 + index * 12.5, line, 9, "Times-Roman") for index, line in enumerate(right)]])

        assert "# Results Of The Study Set Over Two Lines" in text


class TestLargeCaptions:
    """A numbered caption of a figure or table set larger than the body is no heading (`_is_numbered_caption`)."""

    @staticmethod
    def _pdf(large: list[str]) -> bytes:
        from io import BytesIO

        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        top = 780.0
        for title in large:
            pdf.setFont("Helvetica", 15)
            pdf.drawString(72, top, title)
            pdf.setFont("Helvetica", 10)
            for index in range(4):
                pdf.drawString(72, top - 26 - 14 * index, f"Body line {index} of the paragraph under it, long enough to be a sentence of the text.")
            top -= 110
        pdf.save()
        return buffer.getvalue()

    def test_a_numbered_table_or_figure_caption_is_not_a_heading(self):
        text = convert(self._pdf(["Soil colloids", "Table 13.2. Effect of cations on flocculation", "Figure 1.6. Work permits, Thailand",
                                  "TABLE 28: BREAKDOWN OF CLAUSES"]), "a.pdf").text

        assert "# Soil colloids" in text
        for caption in ("Table 13.2. Effect of cations on flocculation", "Figure 1.6. Work permits, Thailand", "TABLE 28: BREAKDOWN OF CLAUSES"):
            assert caption in text and f"# {caption}" not in text

    def test_a_label_without_a_number_stays_a_heading(self):
        text = convert(self._pdf(["Table of Contents", "Figures and their sources"]), "a.pdf").text

        assert "# Table of Contents" in text and "# Figures and their sources" in text


class TestTitleOverItsFirstSubsection:
    """The title of a section and the title of its first subsection right under it, at the size and the spacing of the
    text: two lines of one paragraph to the eye of a rule on gaps, and neither was a heading."""

    @staticmethod
    def _page(first: str, second: str, first_font: str = "Times-Bold", second_font: str = "Times-Italic", under: list | None = None) -> str:
        return _text([*_body(80), (150, first, 10, first_font), (162.5, second, 10, second_font),
                      *(under if under is not None else _body(181)), *_body(300)])

    @pytest.mark.parametrize("first, second", [("2. Materials and Methods", "2.1. Study Design"), ("3 Results", "3.1 Patients"),
                                               ("2. Studies on SARS-CoV-2", "2.1. Patients")])
    def test_both_are_headings(self, first, second):
        text = self._page(first, second)

        assert f"# {first}\n\n" in text and f"# {second}\n\nThe next step" in text

    def test_two_slanted_titles_are_headings(self):
        text = self._page("2.2. Modeling of the Coal", "2.2.1. Carbon Atoms", first_font="Times-Italic")

        assert "# 2.2. Modeling of the Coal\n\n" in text and "# 2.2.1. Carbon Atoms\n\nThe next step" in text

    def test_a_title_of_two_lines_over_its_first_subsection(self):
        text = _text([*_body(80), (150, "2. Materials of the Study and All of the Methods That Were", 10, "Times-Bold"),
                      (162.5, "Used in the Laboratory", 10, "Times-Bold"), (175, "2.1. Study Design", 10, "Times-Italic"), *_body(194)])

        assert "Used in the Laboratory\n\n" in text and "# 2.1. Study Design\n\nThe next step" in text

    def test_three_titles_one_under_the_other(self):
        text = _text([*_body(80), (150, "3. Treatment of All of the Patients", 10, "Times-Bold"), (162.5, "3.1. Chemotherapy and More", 10, "Times-Italic"),
                      (175, "3.1.1. Efficacy", 10, "Times-Italic"), *_body(194)])

        assert all(f"# {title}\n\n" in text for title in (
            "3. Treatment of All of the Patients", "3.1. Chemotherapy and More", "3.1.1. Efficacy"))

    def test_the_clauses_of_a_contract_are_no_headings(self):
        """Neither line is bold or slanted."""
        text = self._page("2. Term and Termination of the Agreement", "2.1. Beginning", "Times-Roman", "Times-Roman")

        assert "2. Term and Termination of the Agreement\n2.1. Beginning" in text and "#" not in text

    def test_the_entries_of_a_list_of_contents_stay_together(self):
        """The number of a page ends both, or the second subsection follows the first at once."""
        assert "2. Materials and Methods 14\n2.1. Design 15" in self._page("2. Materials and Methods 14", "2.1. Design 15")
        entries = [(175 + 12.5 * index, text, 10, "Times-Italic") for index, text in enumerate(("2.2. Patients", "2.3. Statistics"))]
        assert "2. Materials and Methods\n2.1. Design\n2.2. Patients" in self._page("2. Materials and Methods", "2.1. Design", under=entries)

    def test_chapters_of_one_subsection_in_a_list_of_contents_stay_together(self):
        """Without numbers of pages, chapter after chapter: the next number follows at once."""
        lines = [(100 + 12.5 * (2 * chapter + part), text, 10, font) for chapter in range(4) for part, (text, font) in enumerate((
            (f"{chapter + 1}. The chapter on the matter", "Times-Bold"), (f"{chapter + 1}.1. Part of it", "Times-Italic")))]

        assert "#" not in _text([*lines, *_body(230)])
        apart = [(y + 10 * (index // 2), *rest) for index, (y, *rest) in enumerate(lines)]
        assert "#" not in _text([*apart, *_body(260)])
        deeper = [(100 + 12.5 * (3 * chapter + part), text, 10, font) for chapter in range(3) for part, (text, font) in enumerate((
            (f"{chapter + 1}. The chapter on the matter", "Times-Bold"), (f"{chapter + 1}.1. Part of it", "Times-Italic"),
            (f"{chapter + 1}.1.1. Piece", "Times-Italic")))]
        assert "#" not in _text([*deeper, *_body(230)])

    def test_another_number_under_a_title_is_left_where_it_was(self):
        """'3.1' is no subsection of '2', and '2.2' not the first."""
        assert "2. Materials and Methods\n3.1. Design" in self._page("2. Materials and Methods", "3.1. Design")
        assert "2. Materials and Methods\n2.2. Design" in self._page("2. Materials and Methods", "2.2. Design")


class TestSectionNumberSetApart:
    """A book and a paper set the number of a section a tab or an em before its title, with no mark after it. pdfminer
    reads the two as lines of their own: the number came out as a paragraph before a heading that had lost it ('12'
    and '# Conclusion'), or as a heading of its own ('# B.4' and '# Instruction Tuning')."""

    @staticmethod
    def _page(number: str, title: str, gap: float, font: str = "Times-Bold", number_font: str | None = None, size: float = 11,
              number_size: float | None = None) -> str:
        from reportlab.pdfbase.pdfmetrics import stringWidth

        number_font, number_size = number_font or font, number_size or size
        start = 72 + stringWidth(number, number_font, number_size) + gap
        lines = [*((y, text, size, f, 72) for y, text, size, f in _body(80, 11)),
                 (165, number, number_size, number_font, 72), (165, title, size, font, start),
                 *((y, text, size, f, 72) for y, text, size, f in _body(195, 11))]
        return convert(_pdf_at(lines), "a.pdf").sections[0].text

    @pytest.mark.parametrize("number, title, gap", [
        ("12", "Conclusion", 26), ("7", "Variants of the Observer Models", 30), ("B.4", "Instruction Tuning", 11),
        ("4.3.1", "Instruction Tuning", 11), ("IV", "Discussion of the Results", 18), ("2", "Related work", 11),
    ])
    def test_a_bold_number_before_a_bold_title_is_one_heading(self, number, title, gap):
        text = self._page(number, title, gap)

        assert f"# {number} {title}\n\nThe next step" in text
        assert f"\n{number}\n" not in text

    def test_a_number_in_the_weight_of_the_body_is_left_where_it_was(self):
        """The tick of an axis, a value beside its label, a line number."""
        plain = self._page("12", "Conclusion of the matter", 26, font="Times-Roman")
        mixed = self._page("12", "Conclusion", 26, number_font="Times-Roman")

        assert "12 Conclusion" not in plain and "12 Conclusion" not in mixed

    def test_a_number_before_a_title_in_capitals_is_one_heading(self):
        """'1' and 'INTRODUCTION' larger than the text and not bold; '3.1' at the size of the text."""
        larger = {"font": "Times-Roman", "size": 13}
        assert "# 1 INTRODUCTION\n" in self._page("1", "INTRODUCTION", 15, **larger)
        assert "3.1 IMPLEMENTATION DETAILS\n" in self._page("3.1", "IMPLEMENTATION DETAILS", 15, font="Times-Roman")

    def test_a_number_before_other_capitals_is_left_where_it_was(self):
        """At the size of the text a number of one part is a value; 'IDLE' is a label; a number of another size is none of it."""
        assert "1 INTRODUCTION" not in self._page("1", "INTRODUCTION", 15, font="Times-Roman")
        assert "2.5 IDLE" not in self._page("2.5", "IDLE", 15, font="Times-Roman")
        assert "3 INTRODUCTION" not in self._page("3", "INTRODUCTION", 15, font="Times-Roman", size=14, number_size=13)
        assert "3.1 IMPLEMENTATION" not in self._page("3.1", "IMPLEMENTATION", 15, font="Times-Roman", size=8)
        assert "3.1 Implementation" not in self._page("3.1", "Implementation", 15, font="Times-Roman")
        assert "3.1 IMPLEMENTATION" not in self._page("3.1", "IMPLEMENTATION", 26, font="Times-Roman")

    def test_a_number_does_not_make_a_title_too_long(self):
        """A title 1.17 times the text is one up to 60 characters, its number not counted."""
        title = "Certificates on the Rules of Building in Seismic Areas of It"
        assert len(title) == 60
        text = _text([*_body(80, 11), (160, "2.2.1. Rules", 12.9, "Times-Bold"), *_body(190, 11),
                      (270, f"2.2.2. {title}", 12.9, "Times-Bold"), *_body(300, 11)])
        assert "# 2.2.1. Rules\n" in text and f"# 2.2.2. {title}\n" in text

    def test_a_price_is_no_number_of_a_section(self):
        for price in ("4.50", "4.05"):
            assert f"{price} IBERIAN HAM" not in self._page(price, "IBERIAN HAM", 15, font="Times-Roman")

    @pytest.mark.parametrize("number, title", [("2", "| METHODS"), ("2.1", "| Study design"), ("2.4.", "Idioms and Their Translation")])
    def test_a_bar_before_the_title_and_a_full_stop_after_the_number(self, number, title):
        assert f"# {number} {title}\n\nThe next step" in self._page(number, title, 14)

    def test_a_larger_number_is_left_where_it_was(self):
        """A large figure before a label is the figure of a chart."""
        assert "40 Conclusion" not in self._page("40", "Conclusion", 26, number_size=16)
        assert "40 Conclusion" not in self._page("40", "Conclusion", 26, number_size=12)

    def test_a_number_a_little_smaller_than_its_title_is_one_heading_with_it(self):
        """'4.2.1' at 9pt before 'Location of crossing' at 11pt, both in bold."""
        text = self._page("4.2.1", "Location of crossing", 17, number_size=9)

        assert "# 4.2.1 Location of crossing\n\nThe next step" in text
        assert "\n4.2.1\n" not in text

    def test_a_number_much_smaller_than_the_line_is_left_where_it_was(self):
        """The number of a note."""
        assert "1.2 Conclusion" not in self._page("1.2", "Conclusion", 17, number_size=8)
        assert "1.2 Conclusion" in self._page("1.2", "Conclusion", 17, number_size=8.5)

    def test_a_smaller_number_of_one_part_is_left_where_it_was(self):
        """The number of a page before the first heading under it, the figure of a chart."""
        assert "15 Artikel 16" not in self._page("15", "Artikel 16", 17, number_size=9)

    def test_a_number_far_from_the_line_is_left_where_it_was(self):
        assert "12 Conclusion" not in self._page("12", "Conclusion", 60)

    def test_a_bold_line_that_starts_small_is_no_title_of_the_number(self):
        """'3  per cent of the total' in a bold row of figures."""
        assert "# 3 per cent" not in self._page("3", "per cent of the total", 20)

    @pytest.mark.parametrize("number, title", [
        ("3.2", "pandas and its tables"), ("2.1", "sNCA() and its arguments"), ("6.5", "5 steps to the result"),
        ("2.2", "\u201cGenerics for the Masses\u201d"), ("4.1", "\\rpRead and its options"), ("A.2", "(Valid) sparse convolutions"),
    ])
    def test_behind_a_number_of_two_parts_a_title_may_start_small(self, number, title):
        """The name of a function or a command, a figure, a quotation: '3.2' and 'pandas 사용법' of a thesis, '2.2' and a
        title in quotation marks of a paper."""
        text = self._page(number, title, 17)

        assert f"# {number} {title}\n\nThe next step" in text
        assert f"\n{number}\n" not in text

    def test_two_figures_side_by_side_are_no_number_and_its_title(self):
        """The values of a chart, the cells of a row of sums."""
        assert "381.8 256.4" not in self._page("381.8", "256.4", 17)
        assert "50.1 0.58 0.07" not in self._page("50.1", "0.58 0.07", 17)

    def test_a_long_bold_line_is_no_title_of_the_number(self):
        long = "This bold line runs on and on to say a great many things about the matter at hand and then some more of it, too, to the end"

        assert len(long) > 120 and "3 This bold" not in self._page("3", long, 20, size=7)
        assert "3 This bold line runs on" in self._page("3", long[:100], 20, size=7)

    def test_a_title_in_the_weight_of_the_body_is_no_title_of_a_bold_number(self):
        assert "12 Conclusion" not in self._page("12", "Conclusion", 26, font="Times-Roman", number_font="Times-Bold")

    def test_a_number_a_point_larger_than_the_title_is_left_where_it_was(self):
        assert "12 Conclusion" not in self._page("12", "Conclusion", 26, number_size=12)
        assert "# 12 Conclusion" in self._page("12", "Conclusion", 26, number_size=11.4)

    @pytest.mark.parametrize("piece", ["CIVIL", "XL", "C", "L", "MIX", "A", "D", "2024", "007", "0"])
    def test_what_is_no_number_of_a_section_is_left_where_it_was(self, piece):
        """A roman numeral is one from I to XXXIX as it is written: any run of the letters took a word, a size and a
        grade for numbers. A year and a number that starts with a nought are none either."""
        assert f"# {piece} Results of the survey" not in self._page(piece, "Results of the survey", 20)

    @pytest.mark.parametrize("numeral", ["I", "V", "IX", "XIV", "XXXIX"])
    def test_a_roman_numeral_before_its_title_is_joined(self, numeral):
        assert f"# {numeral} Results of the survey" in self._page(numeral, "Results of the survey", 20)

    def test_a_bold_item_that_looks_like_a_number_stays_the_item_of_its_bullet(self):
        """As a marker whatever stood beside it, 'IV' was no longer the item of the bullet before it."""
        lines = [*((y, text, size, f, 72) for y, text, size, f in _body(80, 11))]
        for row, item in enumerate(("IV", "Vitamin", "XL")):
            lines += [(165 + row * 16, "\u2022", 11, "Times-Bold", 72), (165 + row * 16, item, 11, "Times-Bold", 90)]
        text = convert(_pdf_at(lines), "a.pdf").sections[0].text

        assert "\u2022 IV" in text and "\u2022 XL" in text and "# IV" not in text


class TestQuestionsInCapitals:
    def test_a_bold_question_set_in_capitals_is_a_heading(self):
        """The title of a section of a textbook, a question of seven words in capitals: it ended in '?' after five words
        or more and was a sentence."""
        text = _text([*_body(80), (140, "ARE CIGARETTE SMOKERS HYPERBOLIC TIME DISCOUNTERS?", 10, "Times-Bold"), *_body(156)])

        assert "# ARE CIGARETTE SMOKERS HYPERBOLIC TIME DISCOUNTERS?\n\nThe next step" in text

    @pytest.mark.parametrize("line", ["Are cigarette smokers hyperbolic time discounters?", "DO NOT DISCARD THIS NOTICE AT ALL!",
                                      "Did the applicant attach every document asked for?",
                                      "ARE cigarette smokers hyperbolic time discounters?"])
    def test_a_question_in_small_letters_and_a_notice_in_capitals_are_sentences(self, line):
        text = _text([*_body(80), (140, line, 10, "Times-Bold"), *_body(156)])

        assert "#" not in text and line in text


    def test_a_question_in_capitals_inside_a_paragraph_stays_in_it(self):
        """Asked only of a bold paragraph of its own: the question that closes a paragraph is not cut out of it."""
        body = _body(80)
        text = _text([*body, (body[-1][0] + 12.5, "DO YOU HAVE ANY ALLERGIES TO MEDICINE?", 10, "Times-Bold")])

        assert "#" not in text and "DO YOU HAVE ANY ALLERGIES TO MEDICINE?" in text

    def test_a_question_in_capitals_a_little_larger_than_the_body_is_a_sentence(self):
        text = _text([*_body(80), (140, "ARE YOU SURE YOU WANT TO LEAVE NOW?", 11.8, "Times-Roman"), *_body(160)])

        assert "#" not in text

    @pytest.mark.parametrize("text", ["AI 는 우리 삶을 어떻게 바꿀 것인가?", "PDF と は 何 です か?"])
    def test_letters_without_a_case_are_no_capitals(self, text):
        from opendockit.extractors._pdf_paragraphs import _ends_like_a_sentence

        assert _ends_like_a_sentence(text, capitals=True)
        assert not _ends_like_a_sentence("ARE CIGARETTE SMOKERS HYPERBOLIC TIME DISCOUNTERS?", capitals=True)
        assert _ends_like_a_sentence("ARE CIGARETTE SMOKERS HYPERBOLIC TIME DISCOUNTERS?")


class TestTitlesOfThreeLines:
    @staticmethod
    def _cover(size: float, lines: list[str]) -> str:
        return _text([*[(200 + index * size * 1.2, line, size, "Times-Bold") for index, line in enumerate(lines)],
                      *_body(420, size=10.5), *_body(500, size=10.5)])

    def test_the_title_of_a_cover_set_large_in_three_lines_is_a_heading(self):
        """26pt over a 10.5pt body: the title was body text, being three lines."""
        text = self._cover(26, ["Restrictions on Land Ownership", "by Foreigners in Selected", "Jurisdictions"])

        assert "# Restrictions on Land Ownership by Foreigners in Selected Jurisdictions\n" in text

    def test_three_lines_under_twice_the_body_size_are_body_text(self):
        text = self._cover(18, ["Restrictions on Land Ownership", "by Foreigners in Selected", "Jurisdictions"])

        assert "#" not in text

    def test_four_large_lines_are_body_text(self):
        text = self._cover(26, ["Restrictions on Land", "Ownership by Foreigners", "in Selected", "Jurisdictions"])

        assert "#" not in text

    @pytest.mark.parametrize("lines", [
        ["All Masses including Weekday", "Masses are suspended and the", "Church is closed until further notice."],
        ["Meeting ID: 895 6660 7648", "Passcode: 1111", "Dial In: 646 558 8656"],
        ["We are here for you all day", "1-844-626-4673", "www.example.org"],
        ["Hate is on the rise", "How will we respond", "to it this year?"],
        ["Ready", "for the", "summer?"],
        ["Write to the office", "of the registrar", "registrar@example.org"],
    ], ids=["a notice", "numbers of a meeting", "a telephone line", "a question", "a short question", "an address"])
    def test_a_sentence_and_lines_of_values_set_large_are_no_title(self, lines):
        assert "#" not in self._cover(26, lines)

    @pytest.mark.parametrize(("size", "heading"), [(21, True), (20.5, False)])
    def test_from_twice_the_body_size_on(self, size, heading):
        text = self._cover(size, ["Restrictions on Land Ownership", "by Foreigners in Selected", "Jurisdictions"])

        assert ("# Restrictions on Land Ownership" in text) is heading

    def test_three_bold_lines_at_the_body_size_are_body_text(self):
        text = _text([*_body(80), (150, "Restrictions on Land Ownership", 10, "Times-Bold"), (162.5, "by Foreigners in Selected", 10, "Times-Bold"),
                      (175, "Jurisdictions", 10, "Times-Bold"), *_body(200)])

        assert "#" not in text

    @pytest.mark.parametrize("end", ["!", "\u2026", "\u3002", "\u3001", "\uff0c", "\uff01", "\uff1f"])
    def test_what_a_title_does_not_end_in(self, end):
        from opendockit.extractors._pdf_paragraphs import _title_text

        assert _title_text("Welcome to the summer fair") and not _title_text("Welcome to the summer fair" + end)

    def test_a_fifth_of_digits_is_a_line_of_values(self):
        from opendockit.extractors._pdf_paragraphs import _title_text

        assert _title_text("Plan 2030 of the whole region") and not _title_text("Room 12345")
        assert not _title_text("Plan 12 of it") and _title_text("Plan 12 of its")  # 2 of 10 characters, 2 of 11

    def test_three_lines_are_a_title_only_where_the_body_size_is_known(self):
        """The bold heading at the body size asks without a body size, and keeps its two lines."""
        from opendockit.extractors._pdf_model import _Line, _Paragraph
        from opendockit.extractors._pdf_paragraphs import _heading_shaped

        lines = [_Line(top=100 + index * 30, bottom=126 + index * 30, x0=72, x1=400, text=text, size=26.0, bold=True)
                 for index, text in enumerate(["Restrictions on Land Ownership", "by Foreigners in Selected", "Jurisdictions"])]

        assert _heading_shaped(_Paragraph(lines), 10.5) and not _heading_shaped(_Paragraph(lines))
        assert not _heading_shaped(_Paragraph(lines), 13.5) and _heading_shaped(_Paragraph(lines[:2]))


def _small_caps_pdf(title: str, large: float = 14.0, small: float = 11.0, top: float = 100.0) -> bytes:
    """A page with `title` drawn as small capitals over a body at the size of the small ones: each word's first letter at
    `large`, its other letters as capitals at `small`."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    text = pdf.beginText(72, A4[1] - top)
    for index, word in enumerate(title.split()):
        if index:
            text.setFont("Helvetica", small)
            text.textOut(" ")
        text.setFont("Helvetica", large)
        text.textOut(word[0].upper())
        text.setFont("Helvetica", small)
        text.textOut(word[1:].upper())
    pdf.drawText(text)
    for index, line in enumerate(_BODY):
        pdf.setFont("Helvetica", small)
        pdf.drawString(72, A4[1] - top - 22 - index * small * 1.25, line)
    pdf.save()
    return buffer.getvalue()


class TestSmallCapitals:
    """A heading in small capitals draws each word's first letter at the size of the font and the rest as capitals made
    smaller: by the median the line had the size of the body and was read as the first line of the paragraph under it."""

    def test_a_title_in_small_capitals_is_a_heading(self):
        text = convert(_small_caps_pdf("3. Recollection of national initiatives"), "a.pdf").sections[0].text

        assert "# 3. RECOLLECTION OF NATIONAL INITIATIVES\n" in text

    def test_capitals_of_one_size_are_the_body(self):
        """A line in capitals of one size, the size of the body, is no heading by its size."""
        text = convert(_small_caps_pdf("Recollection of national initiatives", large=11.0), "a.pdf").sections[0].text

        assert "# RECOLLECTION" not in text

    def test_the_size_is_measured_by_the_first_letters(self):
        from opendockit.extractors.pdf import _small_caps_size

        def chars(sizes: list[tuple[str, float]]) -> list[dict]:
            found, x = [], 0.0
            for text, size in sizes:
                found.append({"text": text, "size": size, "x0": x, "x1": x + size * 0.6})
                x += size * 0.6
            return found

        word = [("R", 14.0), ("E", 11.0), ("C", 11.0)]
        assert _small_caps_size(chars([*word, (" ", 11.0), *word])) == 14.0
        acronym = [("C", 14.0), ("C", 14.0), ("T", 14.0), ("V", 14.0)]
        assert _small_caps_size(chars([*word, (" ", 11.0), *acronym])) == 14.0  # a word in full capitals among them
        assert _small_caps_size(chars(acronym)) == 0.0  # one size: no small capitals
        story = [("T", 14.0), ("H", 10.0), ("E", 10.0), (" ", 10.0), *[(letter, 10.0) for letter in "STORY"], (" ", 10.0),
                 *[(letter, 10.0) for letter in "BEGINS"]]
        assert _small_caps_size(chars(story)) == 0.0  # a raised initial over a line in capitals
        assert _small_caps_size(list(reversed(chars([*word, (" ", 11.0), *word])))) == 14.0  # in any order
        small_word = [("O", 11.0), ("F", 11.0)]
        assert _small_caps_size(chars([*word, (" ", 11.0), *small_word, (" ", 11.0), *word])) == 14.0  # 'OF' in the text
        assert _small_caps_size(chars([("R", 11.0), ("E", 14.0), ("C", 11.0), ("A", 11.0)])) == 0.0  # larger inside a word
        assert _small_caps_size(chars([("R", 14.0), ("e", 11.0), ("c", 11.0), ("a", 11.0)])) == 0.0  # not all capitals
        assert _small_caps_size(chars([("R", 14.0), ("E", 7.0), ("C", 7.0), ("A", 7.0)])) == 0.0  # too far apart


class TestTitlesUnderRomanNumbers:
    """The style of the IEEE: sections 'I. INTRODUCTION' in capitals and subsections 'A. System Model' slanted, all in the size
    and weight of the text."""

    _SECTIONS = [(60, "I. INTRODUCTION", 10, "Times-Roman"), *_body(80), (150, "II. MODEL", 10, "Times-Roman"), *_body(170),
                 (240, "III. RESULTS", 10, "Times-Roman"), *_body(260)]

    @staticmethod
    def _heads(*pages: list) -> list[str]:
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        for lines in pages:
            for y, text, size, font in lines:
                pdf.setFont(font, size)
                pdf.drawString(72, 842 - y, text)
            pdf.showPage()
        pdf.save()
        text = convert(buffer.getvalue(), "a.pdf").text
        return [line for line in text.splitlines() if line.startswith("#")]

    def test_a_letter_with_its_neighbour_on_another_page(self):
        first = [*self._SECTIONS, (330, "A. System Model", 10, "Times-Italic"), *_body(350)]
        second = [(60, "B. Measured Values", 10, "Times-Italic"), *_body(80)]

        assert self._heads(first, second) == ["# I. INTRODUCTION", "# II. MODEL", "# III. RESULTS", "## A. System Model", "## B. Measured Values"]

    def test_a_subsection_right_under_its_section(self):
        page = [*self._SECTIONS, (330, "IV. DISCUSSION", 10, "Times-Roman"), (346, "A. System Model", 10, "Times-Italic"), *_body(362),
                (430, "B. Measured Values", 10, "Times-Italic"), *_body(446)]

        assert self._heads(page)[3:] == ["# IV. DISCUSSION", "## A. System Model", "## B. Measured Values"]

    def test_a_third_level(self):
        page = [*self._SECTIONS, (330, "A. System Model", 10, "Times-Italic"), *_body(346), (410, "1) First Part", 10, "Times-Italic"), *_body(426),
                (490, "B. Measured Values", 10, "Times-Italic"), *_body(506)]

        assert self._heads(page)[3:] == ["## A. System Model", "### 1) First Part", "## B. Measured Values"]

    def test_a_section_measured_by_its_small_capitals(self):
        page = [(60, "I. INTRODUCTION", 10, "Times-Roman"), *_body(80), (150, "II. RAA BACKGROUND", 8, "Times-Roman"), *_body(170),
                (240, "III. RESULTS", 10, "Times-Roman"), *_body(260), (330, "A. System Model", 10, "Times-Italic"), *_body(350),
                (420, "B. Measured Values", 10, "Times-Italic"), *_body(440)]

        assert [head.lstrip("# ") for head in self._heads(page)] == [
            "I. INTRODUCTION", "II. RAA BACKGROUND", "III. RESULTS", "A. System Model", "B. Measured Values"]
        assert len({head.split()[0] for head in self._heads(page)[:3]}) == 1

    @pytest.mark.parametrize("sections", [
        [(60, "I. INTRODUCTION", 10, "Times-Roman"), *_body(80), (150, "II. MODEL", 10, "Times-Roman"), *_body(170)],
        [(60, "1. INTRODUCTION", 10, "Times-Roman"), *_body(80), (150, "2. MODEL", 10, "Times-Roman"), *_body(170),
         (240, "3. RESULTS", 10, "Times-Roman"), *_body(260)]])
    def test_in_other_documents_a_letter_needs_its_neighbour_on_the_page(self, sections: list):
        """Two Roman numbers or none: 'A. Johnson' and 'B. Smith' on two pages are names."""
        heads = self._heads([*sections, (330, "A. Johnson", 10, "Times-Italic"), *_body(350)], [(60, "B. Smith", 10, "Times-Italic"), *_body(80)])

        assert not any("Johnson" in head or "Smith" in head for head in heads)

    def test_a_third_level_right_under_a_section(self):
        """No level is skipped: '1)' under 'II.' with no 'A.' between."""
        page = [*self._SECTIONS, (330, "1) First Part", 10, "Times-Italic"), *_body(346), (410, "IV. DISCUSSION", 10, "Times-Roman"), *_body(430),
                (500, "A. System Model", 10, "Times-Italic"), *_body(516), (580, "B. Measured Values", 10, "Times-Italic"), *_body(596)]

        assert self._heads(page)[3:] == ["## 1) First Part", "# IV. DISCUSSION", "## A. System Model", "## B. Measured Values"]

    def test_text_under_a_subsection_that_begins_with_its_indent(self):
        """Its only line stands an indent in from the title, as the first of a paragraph cut by the foot of the page does."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        for y, text, size, font in [*self._SECTIONS, (330, "A. System Model", 10, "Times-Italic"), (430, "B. Measured Values", 10, "Times-Italic")]:
            pdf.setFont(font, size)
            pdf.drawString(72, 842 - y, text)
        pdf.setFont("Times-Roman", 10)
        for y in (346, 446):
            pdf.drawString(82, 842 - y, _BODY[0])
        pdf.save()
        text = convert(buffer.getvalue(), "a.pdf").text

        assert "## A. System Model\n" in text and "## B. Measured Values\n" in text

    @pytest.mark.parametrize("sections", [("II. MODEL", "III. RESULTS", "IV. END"), ("I. Introduction", "II. Model", "III. Results")])
    def test_sections_without_the_first_or_in_small_letters(self, sections: tuple):
        """The items of another list, or titles that only look like it: 'A.' alone on its page is no title."""
        first = [line for place, title in enumerate(sections) for line in [(60 + 90 * place, title, 10, "Times-Roman"), *_body(80 + 90 * place)]]
        heads = self._heads([*first, (330, "A. System Model", 10, "Times-Italic"), *_body(350)],
                            [(60, "B. Measured Values", 10, "Times-Italic"), *_body(80)])

        assert not any("System" in head or "Measured" in head for head in heads)

    def test_the_author_on_the_cover(self):
        cover = [(100, "On the Dynamics of Systems", 18, "Times-Roman"), (160, "A. Johnson", 10, "Times-Italic"), *_body(180)]
        later = [(60, "B. Measured Values", 10, "Times-Italic"), *_body(80), (150, "C. Other Values", 10, "Times-Italic"), *_body(170)]

        assert not any("Johnson" in head for head in self._heads(cover, self._SECTIONS, later))

    def test_the_author_over_the_first_section(self):
        """'A. Johnson' beside a subsection 'B.' of a later page."""
        first = [(60, "A. Johnson", 10, "Times-Italic"), *_body(80), *[(y + 90, *rest) for y, *rest in self._SECTIONS]]
        second = [(60, "B. Measured Values", 10, "Times-Italic"), *_body(80), (150, "C. Other Values", 10, "Times-Italic"), *_body(170)]

        assert self._heads(first, second)[0] == "# I. INTRODUCTION"

    def test_a_letter_without_a_neighbour_in_the_document(self):
        heads = self._heads([*self._SECTIONS, (330, "E. Johnson", 10, "Times-Italic"), *_body(350)])

        assert len(heads) == 3


class TestNumberedTitlesAtTheBodySize:
    """A paper or report numbers its section titles and sets them at the size and weight of the body ('I. INTRODUCTION',
    'A. Citizens Sourcing and Reporting'): only the number and the shape tell them."""

    def test_a_numbered_title_over_its_body_is_a_heading(self):
        """In capitals, or slanted: the titles of a paper's sections and subsections."""
        text = _text([(100, "II. RELATED WORK", 10, "Times-Roman"), *_body(120),
                      (190, "A. Citizens Sourcing and Reporting", 10, "Times-Italic"), *_body(210),
                      (280, "B. Motivational Theory", 10, "Times-Italic"), *_body(300)])

        assert "# II. RELATED WORK\n" in text.replace("## ", "# ")
        assert "# A. Citizens Sourcing and Reporting\n" in text.replace("## ", "# ")
        assert "# B. Motivational Theory\n" in text.replace("## ", "# ")

    def test_a_numbered_line_in_the_letters_of_the_body_is_no_heading(self):
        """In the body's own letters, at its left edge, a numbered line is part of the text: capitals, a slanted face or a
        place in the middle set a title apart."""
        text = _text([(100, "A. Citizens Sourcing and Reporting", 10, "Times-Roman"), *_body(120)])

        assert "#" not in text

    def test_a_numbered_list_is_no_heading(self):
        """The next item under it, with a number of the same kind, makes a list, however long the items are."""
        text = _text([(100, "1. Embodying sustainability values", 10, "Times-Roman"),
                      (125, "2. Embracing complexity in sustainability, as the framework puts it for every", 10, "Times-Roman"),
                      (137.5, "learner and every teacher alike", 10, "Times-Roman"), *_body(165)])

        assert "#" not in text

    def test_a_slanted_line_over_slanted_text_is_no_heading(self):
        """The conditions of a theorem, set in italics as the whole statement is."""
        text = _text([(100, "A. Suppose that the operator is compact", 10, "Times-Italic"), *_body(120, font="Times-Italic"),
                      (190, "B. The kernel is finite", 10, "Times-Italic"), *_body(210, font="Times-Italic"), *_body(280), *_body(340)])

        assert "#" not in text

    def test_a_line_whose_sentence_goes_on_is_no_heading(self):
        """The next line starts in small letters: the item wraps, it is no title over a body."""
        text = _text([(100, "3. WAIT TO SEE WHETHER", 10, "Times-Roman"), *_body(120, lines=["the plan works " * 6] * 3)])

        assert "#" not in text

    def test_a_letter_alone_is_the_initial_of_a_name(self):
        """'A. Johnson' centred under a title is its author: a letter numbers a section beside the next or the one before."""
        text = _text([(60, "On the Dynamics of Systems", 16, "Times-Bold"), (90, "A. Johnson", 10, "Times-Italic"), *_body(110)])

        assert "A. Johnson" in text and "# A. Johnson" not in text.replace("## ", "# ")

    def test_a_list_of_letters_reaching_c_is_a_list(self):
        """'C.' after 'B.' is the next letter, not a Roman hundred: the two are items of one list."""
        text = _text([(100, "B. Methods and Data", 10, "Times-Italic"),
                      (115, "C. Results of the whole experiment, as measured on every sample we have", 10, "Times-Italic"),
                      *_body(135)])

        assert "#" not in text

    def test_a_running_head_far_over_the_text_is_no_heading(self):
        """A numbered title in the top margin, far over the first line of the page, is the running head."""
        text = _text([(40, "2. METHODS", 10, "Times-Roman"), *_body(80)])

        assert "#" not in text

    def test_a_line_of_names_is_no_heading(self):
        """'M.' before a name is an initial: 'M. Schmidt, W. Kessel' under a title names its authors."""
        text = _text([(100, "M. SCHMIDT, W. KESSEL", 10, "Times-Roman"), *_body(120)])

        assert "#" not in text

    def test_a_numbered_sentence_is_no_heading(self):
        text = _text([(100, "1. Add the flour and stir.", 10, "Times-Roman"), *_body(120)])

        assert "#" not in text

    def test_a_numbered_line_set_in_from_the_body_is_an_item(self):
        """A heading stands at the left edge of its body or at its middle; a numbered line set in is a list item."""
        lines = [(100, "2. The Lost Homeland", 10, "Times-Roman", 90.0)]
        lines += [(120 + index * 12.5, line, 10, "Times-Roman", 72.0) for index, line in enumerate(_BODY)]
        text = convert(_pdf_at(lines), "a.pdf").sections[0].text

        assert "#" not in text


class TestDatesAreNoHeadings:
    """A date set large on a cover or over a letter ('June 2023', 'Le 19 janvier 2021') is no heading of the text: of
    the date lines written as headings among 108 tagged office PDFs, 12 were no tagged heading and 2 were."""

    @pytest.mark.parametrize("date", ["June 2023", "Le 19 janvier 2021", "29. März 2019", "JULY 2009 - JUNE 2010"])
    def test_a_date_set_large_is_body_text(self, date):
        text = _text([(80, "Annual Report", 20, "Times-Bold"), (110, date, 14, "Times-Roman"), *_body(140)])

        assert "# Annual Report" in text and f"# {date}" not in text.replace("## ", "# ")

    def test_a_day_of_a_programme_is_left_to_the_other_rules(self):
        """A date led by its weekday heads the day of a programme."""
        text = _text([(80, "Wednesday, September 22, 2021", 16, "Times-Bold"), *_body(110),
                      (180, "Thursday, September 23, 2021", 16, "Times-Bold"), *_body(210)])

        assert "# Wednesday, September 22, 2021" in text

    def test_dates_that_head_the_sections_of_a_report_are_headings(self):
        """A monthly report heads its sections with dates: two different ones set as headings make them headings."""
        text = _text([(80, "January 2024", 16, "Times-Bold"), *_body(110), (180, "February 2024", 16, "Times-Bold"), *_body(210)])

        assert "# January 2024" in text and "# February 2024" in text

    @pytest.mark.parametrize("date", ["JULY 2009 \u2014 JUNE 2010", "Dec 2019 to Jan 2020", "June 2023.", "3 setiembre 2021"])
    def test_ranges_and_stops_are_dates(self, date):
        text = _text([(80, "Annual Report", 20, "Times-Bold"), (110, date, 14, "Times-Roman"), *_body(140)])

        assert f"# {date}" not in text.replace("## ", "# ")

    def test_the_choice_does_not_leak_into_the_next_document(self):
        from opendockit.extractors._pdf_paragraphs import _DATES_HEAD_SECTIONS

        _text([(80, "January 2024", 16, "Times-Bold"), *_body(110), (180, "February 2024", 16, "Times-Bold"), *_body(210)])

        assert _DATES_HEAD_SECTIONS.get() is False

    def test_a_year_alone_is_still_a_heading(self):
        """The years of a timeline are its headings."""
        text = _text([(80, "2023", 16, "Times-Bold"), *_body(110), (180, "2024", 16, "Times-Bold"), *_body(210)])

        assert "# 2023" in text


class TestRowsOfLabels:
    """Four or more would-be headings of one size in a row, with nothing between them, are labels
    (`_pdf_paragraphs._label_runs`)."""

    _LABELS = ("Producing mine", "Development project", "Exploration project", "Closed mine")

    def _labels(self, top: float, count: int, size: float = 14, font: str = "Times-Roman") -> list[tuple[float, str, float, str]]:
        return [(top + index * 40, self._LABELS[index], size, font) for index in range(count)]

    def test_four_large_lines_in_a_row_are_no_headings(self):
        text = _text([*_body(80), *self._labels(160, 4), *_body(340)])

        assert "#" not in text
        assert all(label in text for label in self._LABELS)

    def test_three_in_a_row_stay_headings(self):
        """A chapter's number, its title and its first section stand in a row."""
        text = _text([*_body(80), *self._labels(160, 3), *_body(300)])

        assert [line for line in text.splitlines() if line.startswith("#")] == [f"# {label}" for label in self._LABELS[:3]]

    def test_headings_with_their_text_under_them_stay(self):
        lines = []
        for index, label in enumerate(self._LABELS):
            lines += [(80 + index * 110, label, 14, "Times-Roman"), *_body(100 + index * 110)]

        text = _text(lines)

        assert [line for line in text.splitlines() if line.startswith("#")] == [f"# {label}" for label in self._LABELS]

    def test_the_one_with_text_under_it_stays_a_heading(self):
        """Five in a row and the text right under the last: four labels, and the heading of the text."""
        labels = [(160 + index * 40, label, 14, "Times-Roman") for index, label in enumerate((*self._LABELS, "Purpose"))]

        text = _text([*_body(80), *labels, *_body(340)])

        assert [line for line in text.splitlines() if line.startswith("#")] == ["# Purpose"]

    def test_fewer_than_four_without_text_under_them_all_stay(self):
        """The last label of the head of a form heads the text: three are left, and three in a row are headings."""
        text = _text([*_body(80), *self._labels(160, 4), *_body(300)])

        assert [line for line in text.splitlines() if line.startswith("#")] == [f"# {label}" for label in self._LABELS]

    def test_bold_labels_at_the_body_size(self):
        text = _text([*_body(80), *self._labels(160, 4, 10, "Times-Bold"), *_body(340)])

        assert "#" not in text

    def test_the_size_of_the_labels_takes_no_level(self):
        """The labels are larger than the heading of the page: the heading is the first level all the same."""
        text = _text([(70, "The mines of the company", 12, "Times-Bold"), *_body(90), *self._labels(170, 4, 16), *_body(350)])

        assert [line for line in text.splitlines() if line.startswith("#")] == ["# The mines of the company"]

    def test_a_heading_of_the_same_size_elsewhere_stays(self):
        text = _text([(70, "The mines of the company", 14, "Times-Roman"), *_body(90), *self._labels(170, 4), *_body(350)])

        assert [line for line in text.splitlines() if line.startswith("#")] == ["# The mines of the company"]

    def test_a_table_or_a_picture_between_them_or_a_title_of_the_author_keeps_them(self):
        from opendockit.extractors._pdf_model import _Line, _Page, _Paragraph, _Table
        from opendockit.extractors._pdf_paragraphs import _label_runs

        def paragraphs(outlined: int = -1) -> list[_Paragraph]:
            return [_Paragraph([_Line(top=100 + index * 40, bottom=114 + index * 40, x0=72, x1=200, text=label, size=14,
                                      outline_level=int(index == outlined))])
                    for index, label in enumerate(self._LABELS)]

        def page(**fields) -> _Page:
            return _Page(number=1, width=595, height=842, lines=[], tables=fields.pop("tables", []), has_images=False,
                         view=(0, 0, 595, 842), **fields)

        keys = [(14.0, False)] * 4
        assert _label_runs(page(), paragraphs(), keys) == frozenset(range(4))
        assert not _label_runs(page(), paragraphs(), [(14.0, False), (14.0, False), (16.0, False), (14.0, False)])
        assert not _label_runs(page(), paragraphs(), [(14.0, False), (14.0, False), None, (14.0, False)])
        assert not _label_runs(page(tables=[_Table(top=150, text="", bottom=170, x0=72, x1=300)]), paragraphs(), keys)
        assert not _label_runs(page(figures=[(72, 190, 300, 210, 1.0)]), paragraphs(), keys)
        assert not _label_runs(page(), paragraphs(outlined=1), keys)

    def test_a_title_set_in_several_lines_about_one_axis_stays(self):
        """The lines of a title on a cover are centred on one axis and of different widths; labels of one width in a
        column have one middle as well, and are labels."""
        from opendockit.extractors._pdf_model import _Line, _Page, _Paragraph
        from opendockit.extractors._pdf_paragraphs import _label_runs

        def stack(extents: list[tuple[float, float]]) -> list[_Paragraph]:
            return [_Paragraph([_Line(top=100 + index * 60, bottom=126 + index * 60, x0=x0, x1=x1, text="Line", size=26)])
                    for index, (x0, x1) in enumerate(extents)]

        page = _Page(number=1, width=612, height=792, lines=[], tables=[], has_images=False, view=(0, 0, 612, 792))
        keys = [(26.0, False)] * 4

        assert not _label_runs(page, stack([(174, 444), (189, 430), (232, 387), (278, 341)]), keys)
        assert _label_runs(page, stack([(174, 444), (174, 444), (174, 444), (174, 444)]), keys) == frozenset(range(4))
        assert _label_runs(page, stack([(72, 300), (72, 240), (72, 180), (72, 150)]), keys) == frozenset(range(4))
        # one line of the four off the axis: labels that happen to stand near each other
        assert _label_runs(page, stack([(174, 444), (189, 430), (232, 387), (300, 420)]), keys) == frozenset(range(4))

    def test_headings_in_the_margin_with_their_text_beside_them_stay(self):
        """A page set with its headings on the left, each level with the first line of its text; one line beside a label
        is the value of a field of a form."""
        from opendockit.extractors._pdf_model import _Line, _Page, _Paragraph
        from opendockit.extractors._pdf_paragraphs import _label_runs

        def rows(lines_beside: int) -> tuple[list[_Paragraph], list]:
            heads = [_Paragraph([_Line(top=100 + index * 80, bottom=114 + index * 80, x0=57, x1=180, text=label, size=14)])
                     for index, label in enumerate(self._LABELS)]
            texts = [_Paragraph([_Line(top=100 + index * 80 + line * 12, bottom=110 + index * 80 + line * 12, x0=213, x1=520,
                                       text="Text of the section.", size=10) for line in range(lines_beside)])
                     for index in range(4)]
            return heads + texts, [(14.0, False)] * 4 + [None] * 4

        page = _Page(number=1, width=595, height=842, lines=[], tables=[], has_images=False, view=(0, 0, 595, 842))

        assert not _label_runs(page, *rows(3))
        assert _label_runs(page, *rows(1)) == frozenset(range(4))

    def test_two_rows_of_labels_of_two_sizes_are_both_labels(self):
        """Found once for the document: the smaller row is no text of the larger one, whether or not its size is the
        size of a heading elsewhere."""
        small = [(330 + index * 30, label, 12, "Times-Roman") for index, label in enumerate(("North", "South", "East", "West"))]
        page = [(70, "The mines of the company", 14, "Times-Roman"), *_body(90), *self._labels(170, 4), *small]

        assert [line for line in _text(page).splitlines() if line.startswith("#")] == ["# The mines of the company"]

        elsewhere = [*page, (480, "Regions served", 12, "Times-Roman"), *_body(500)]
        assert [line for line in _text(elsewhere).splitlines() if line.startswith("#")] == [
            "# The mines of the company", "## Regions served"]

    def _row(self, count: int = 4, x0: float = 72, x1: float = 200, **fields):
        from opendockit.extractors._pdf_model import _Line, _Paragraph

        return [_Paragraph([_Line(top=100 + index * 40, bottom=114 + index * 40, x0=x0, x1=x1, text="Label", size=14, **fields)])
                for index in range(count)]

    def _found(self, paragraphs, keys, **fields) -> frozenset[int]:
        from opendockit.extractors._pdf_model import _Page
        from opendockit.extractors._pdf_paragraphs import _label_runs

        page = _Page(number=1, width=595, height=842, lines=[], tables=fields.pop("tables", []), has_images=False,
                     view=(0, 0, 595, 842), **fields)
        return _label_runs(page, paragraphs, keys)

    def _paragraph(self, top: float, x0: float, x1: float, lines: int = 1, size: float = 10, **fields):
        from opendockit.extractors._pdf_model import _Line, _Paragraph

        return _Paragraph([_Line(top=top + index * 12, bottom=top + index * 12 + size, x0=x0, x1=x1, text="Text.", size=size,
                                 **fields) for index in range(lines)])

    def test_a_line_that_is_not_written_is_not_there(self):
        """A running head that goes by its mark is no member of the row, and a page number that goes is no text."""
        key = (14.0, False)
        head = self._paragraph(40, 72, 200, size=14, gone=True)

        assert not self._found([head, *self._row(3)], [key] * 4)
        assert self._found([*self._row(4), self._paragraph(275, 72, 90, gone=True)], [key] * 4 + [None]) == frozenset(range(4))

    def test_what_a_heading_stands_over(self):
        from opendockit.extractors._pdf_model import _Table

        key = (14.0, False)
        keys = [key] * 4 + [None]
        # text under the last of four: three are left, and three in a row are headings
        assert not self._found([*self._row(4), self._paragraph(264, 72, 400, 3)], keys)
        # under it but not under its width: the text of another column
        assert self._found([*self._row(4), self._paragraph(240, 300, 500, 3)], keys) == frozenset(range(4))
        # too far under it
        assert self._found([*self._row(4), self._paragraph(300, 72, 400, 3)], keys) == frozenset(range(4))
        # level with it and across it: neither under it nor beside it
        rows = [self._paragraph(100 + index * 80, 57, 180, size=14) for index in range(4)]
        across = [self._paragraph(100 + index * 80, 100, 520, 2) for index in range(4)]
        assert self._found([*rows, *across], [key] * 4 + [None] * 4) == frozenset(range(4))
        # a table or a picture under it is what it stands over as well
        assert not self._found(self._row(4), [key] * 4, tables=[_Table(top=240, text="", bottom=300, x0=72, x1=400)])
        assert not self._found(self._row(4), [key] * 4, figures=[(72, 240, 400, 300, 1.0)])
        assert self._found(self._row(4), [key] * 4, figures=[(300, 240, 500, 300, 1.0)]) == frozenset(range(4))

    def test_what_stands_beside_a_heading(self):
        key = (14.0, False)

        def beside(lines: int, x0: float = 213, x1: float = 520, rows_x0: float = 57, rows_x1: float = 180):
            rows = self._row(4, rows_x0, rows_x1)
            return [*rows, *[self._paragraph(100 + index * 40, x0, x1, lines) for index in range(4)]], [key] * 4 + [None] * 4

        assert not self._found(*beside(2))
        assert self._found(*beside(1)) == frozenset(range(4))
        # headings in the right margin, or a page read from the right
        assert not self._found(*beside(2, 57, 400, 420, 540))
        # not level with it
        rows = self._row(4, 57, 180)
        lower = [self._paragraph(120 + index * 40, 213, 520, 2) for index in range(4)]
        assert self._found([*rows, *lower], [key] * 4 + [None] * 4) == frozenset(range(4))

    def test_a_heading_of_another_size_beside_it_with_text_of_its_own(self):
        """'Education' in the margin, beside 'Research assistant' in bold over the lines of the entry."""
        key, other = (14.0, False), (10.0, True)
        rows = [self._paragraph(100 + index * 80, 57, 180, size=14) for index in range(4)]
        leads = [self._paragraph(102 + index * 80, 213, 330) for index in range(4)]
        entries = [self._paragraph(116 + index * 80, 213, 520, 3) for index in range(4)]

        assert not self._found([*rows, *leads, *entries], [key] * 4 + [other] * 4 + [None] * 4)
        # labels of two sizes side by side, with no text: both rows are labels
        assert self._found([*rows, *leads], [key] * 4 + [other] * 4) == frozenset(range(8))

    def test_text_under_the_last_of_a_column_set_close_is_the_last_ones(self):
        """Labels a line apart: the text under the last is within reach of the one before it too, and is not its own."""
        key = (14.0, False)
        close = [self._paragraph(100 + index * 22, 72, 200, size=14) for index in range(5)]
        text = self._paragraph(210, 72, 400, 3)

        assert self._found([*close, text], [key] * 5 + [None]) == frozenset(range(4))
        # level with the next one under it, the text is the upper one's as well: a heading over a label and its text
        assert not self._found([*close[:4], self._paragraph(166, 72, 400, 3)], [key] * 4 + [None])
        # a would-be heading of another size under it ends what is its own just the same
        other = self._paragraph(205, 72, 200, size=12)
        assert self._found([*close[:4], other, self._paragraph(225, 72, 400, 3)], [key] * 4 + [(12.0, False), None]) == frozenset(range(4))

    def test_a_table_between_them_that_none_of_them_stands_over(self):
        from opendockit.extractors._pdf_model import _Table

        key = (14.0, False)
        apart = [self._paragraph(100 + index * 80, 72, 200, size=14) for index in range(5)]

        assert self._found(apart, [key] * 5) == frozenset(range(5))
        assert not self._found(apart[:4], [key] * 4, tables=[_Table(top=170, text="", bottom=175, x0=72, x1=500)])
        assert not self._found(apart[:4], [key] * 4, figures=[(72, 170, 500, 175, 1.0)])
        # the four under it are a row of their own
        assert self._found(apart, [key] * 5, tables=[_Table(top=170, text="", bottom=175, x0=72, x1=500)]) == frozenset(range(1, 5))

    def test_a_label_of_two_lines(self):
        """What it stands over begins under its last line and under the width of all its lines."""
        from opendockit.extractors._pdf_model import _Line, _Paragraph

        key = (14.0, False)
        rows = [self._paragraph(100 + index * 80, 72, 200, size=14) for index in range(3)]
        last = _Paragraph([_Line(top=340, bottom=354, x0=72, x1=200, text="Label", size=14),
                           _Line(top=356, bottom=370, x0=72, x1=400, text="of two lines", size=14)])

        assert self._found([*rows, last], [key] * 4) == frozenset(range(4))
        assert not self._found([*rows, last, self._paragraph(405, 72, 190, 3)], [key] * 4 + [None])  # beyond the reach of the first line
        assert not self._found([*rows, last, self._paragraph(380, 300, 500, 3)], [key] * 4 + [None])  # under the second line alone

    def test_labels_of_two_lines_are_no_headings(self):
        """Where their size is a heading's elsewhere, too: each is known by its lines."""
        lines = [(60, "The mines of the company", 14, "Times-Roman"), *_body(80)]
        for index, label in enumerate(self._LABELS):
            lines += [(160 + index * 60, label, 14, "Times-Roman"), (176 + index * 60, "of the northern region", 14, "Times-Roman")]

        text = _text([*lines, *_body(460)])

        assert [line for line in text.splitlines() if line.startswith("#")] == ["# The mines of the company"]
        assert all(label in text for label in self._LABELS)

    def test_a_heading_of_the_same_size_beside_it_is_one_of_the_row(self):
        """Only a heading of another size or weight beside it makes it the name of a section in the margin."""
        key = (14.0, False)
        rows = [self._paragraph(100 + index * 80, 57, 180, size=14) for index in range(4)]
        leads = [self._paragraph(102 + index * 80, 213, 330, size=14) for index in range(4)]
        entries = [self._paragraph(120 + index * 80, 213, 520, 3) for index in range(4)]

        assert self._found([*rows, *leads, *entries], [key] * 8 + [None] * 4) == frozenset(range(4))

    def test_a_heading_of_another_size_across_it_is_not_beside_it(self):
        key, other = (14.0, False), (10.0, True)
        rows = [self._paragraph(100 + index * 80, 57, 180, size=14) for index in range(4)]
        leads = [self._paragraph(102 + index * 80, 100, 330) for index in range(4)]
        entries = [self._paragraph(116 + index * 80, 213, 520, 3) for index in range(4)]

        assert self._found([*rows, *leads, *entries], [key] * 4 + [other] * 4 + [None] * 4) == frozenset(range(4))

    def test_a_label_among_more_headings_or_blocks_than_are_looked_at_stays_a_heading(self):
        """The same bound (`_HEADED_TEXT_WALK`) for the headings level with a label, and for what begins under it."""
        key, other = (14.0, False), (10.0, True)
        rows = [self._paragraph(100 + index * 80, 57, 180, size=14) for index in range(4)]

        def level(count: int):
            heads = [self._paragraph(100 + index * 80, 213, 330) for index in range(4) for _ in range(count)]
            return frozenset(range(4)) & self._found([*rows, *heads], [key] * 4 + [other] * len(heads))

        def under(count: int, keyed: bool):
            # in another column: none of them is under a label
            more = [self._paragraph(120 + index * 80, 213, 330) for index in range(4) for _ in range(count)]
            return frozenset(range(4)) & self._found([*rows, *more], [key] * 4 + [other if keyed else None] * len(more))

        assert level(99) == frozenset(range(4)) and not level(100)  # the label is one of those level with it
        assert under(100, keyed=False) == frozenset(range(4)) and not under(101, keyed=False)
        assert under(100, keyed=True) == frozenset(range(4)) and not under(101, keyed=True)

    def test_a_title_of_the_author_at_the_head_of_the_row(self):
        from opendockit.extractors._pdf_model import _Line, _Paragraph

        key = (14.0, False)
        titled = _Paragraph([_Line(top=60, bottom=74, x0=72, x1=200, text="Title", size=14, outline_level=1)])

        assert not self._found([titled, *self._row(3)], [key] * 4)
        assert self._found([titled, *self._row(4)], [key] * 5) == frozenset(range(1, 5))

    def test_a_label_among_more_paragraphs_than_are_looked_at_stays_a_heading(self):
        """A page with hundreds of paragraphs level with each label is not walked for each of them
        (`_HEADED_TEXT_WALK`): the row is left as it was."""
        def crowded(count: int):
            rows = [self._paragraph(100 + index * 80, 57, 180, size=14) for index in range(4)]
            level = [self._paragraph(100 + index * 80, 100, 520) for index in range(4) for _ in range(count)]
            return [*rows, *level], [(14.0, False)] * 4 + [None] * len(level)

        assert self._found(*crowded(100)) == frozenset(range(4))
        assert not self._found(*crowded(101))


class TestNeverAHeading:
    """What no heading holds, by size or by weight (`_pdf_paragraphs._heading_shaped`): a semicolon at its end, the end of a
    clause of a list; a letter of the mathematical alphabets, a piece of a formula set large; and the number of a page among
    the number of pages, the header of a page whose words change from page to page. On the web PDFs whose headings were judged
    twice, the half the rule was found on held 26 such headings and every one was text there; none of the headings of either
    truth holds one."""

    @pytest.mark.parametrize("line", ["(1) the strength of the claimants' case;", "2. Remote work places;",
                                      "DE AT LU | Seite 1 von 4", "Annual Report Page 2 of 9", "end", "else", "end for", "End If",
                                      "22 end", "5: end if", "17: end while", "else if", "endfor", "3:end for", "_{9:} end for"])
    def test_a_large_line_that_no_heading_holds_is_text(self, line):
        text = _text([*_body(80), (140, line, 14, "Times-Roman"), *_body(160)])

        assert "#" not in text and line in text

    @pytest.mark.parametrize("line", ["Page Layout Guidelines", "Results; Discussion and Outlook", "Seite an Seite", "End", "Input", "Output",
                                      "End User Functions", "4 Else Where", "End of Life", "For Loops", "Ending"])
    def test_a_title_near_those_shapes_is_still_a_heading(self, line):
        assert f"# {line}" in _text([*_body(80), (140, line, 14, "Times-Roman"), *_body(160)])

    def test_such_a_word_does_not_cut_a_row_of_labels(self):
        """The labels of a flow chart are text because four or more stand in a row (`_label_runs`), with an 'else' among them too."""
        labels = [(180 + 50 * at, label, 16, "Times-Roman") for at, label in enumerate(["Start", "Read input", "else", "Write output", "Finish"])]

        assert "#" not in _text([*_body(80), *labels, *_body(520)])

    def test_a_piece_of_a_formula_is_no_heading_shape(self):
        from opendockit.extractors._pdf_model import _Line, _Paragraph
        from opendockit.extractors._pdf_paragraphs import _heading_shaped

        def shaped(text: str) -> bool:
            return _heading_shaped(_Paragraph([_Line(top=100, bottom=114, x0=72, x1=300, text=text, size=14.0)]), 10.0)

        assert not shaped("\U0001d451\U0001d467 = μ\U0001d45e\U0001d45f")
        assert not shaped("2\U0001d45a")
        assert not shaped("− \U0001d452_0\U0001d435\U0001d45f\U0001d453(\U0001d467))")  # three symbols in a row are no word yet
        assert not shaped("(a) 当事者の費用；")  # the wide semicolon
        assert shaped("Mathematical model")
        assert shaped("4.2 The case \U0001d45b = 2")  # a symbol in a title
        assert shaped("Wektor polaryzacji \U0001d40f")
        assert shaped("\U0001d400\U0001d41b\U0001d42c\U0001d42d\U0001d42b\U0001d41a\U0001d41c\U0001d42d")  # a title made bold with the letters of the bold alphabet

    @pytest.mark.parametrize("line", ["Materialprüf. 28 (1986) No. 1-2 p. 20/24",
                                      "Manual RD-XV47 (Página 3 de 10)", "Pag. 2 di 5"])
    def test_other_forms_of_those_shapes(self, line):
        text = _text([*_body(80), (140, line, 14, "Times-Roman"), *_body(160)])

        assert "#" not in text
