"""The title of a paper is a heading however long it is: three lines, six, more than a hundred characters
(`_pdf_paper_title`)."""

from io import BytesIO

import pytest

from opendockit import convert
from opendockit.extractors._pdf_bylines import _LARGER_BY
from opendockit.extractors._pdf_model import _Line, _Paragraph
from opendockit.extractors._pdf_paper_title import _journals_cited, _names_of_the_journal, _title_of_the_paper
from opendockit.extractors._pdf_paragraphs import _heading_shaped, _mark_the_title, _slightly_larger_text
from tests.test_pdf_bylines import _BODY, _headings, _paper


_AUTHORS = ("Mary A. Smith*, John van Doe\u2020 and Li Wei*", 12.0, "Helvetica")
_THREE = ("Reading the rows of a table from the rules of its grid\nand from the places of its words on four thousand pages\n"
          "of reports and papers", 17.0, "Helvetica")
_WHOLE = "Reading the rows of a table from the rules of its grid and from the places of its words on four thousand pages of reports and papers"
_SECTIONS = ["### Abstract", "## 1 Introduction", "## 2 Method"]
_ABSTRACT = ("Abstract", 10.0, "Helvetica-Bold")


class TestTheTitleOfAPaper:
    """Pinned by: the row 'The title of a paper is a heading however long it is' of docs/decisions/pdf.md."""

    def test_a_title_of_three_lines_is_a_heading(self):
        """17pt over a 10pt body: under twice the size of the text, three lines were a paragraph."""
        data = _paper([_THREE, _AUTHORS])

        assert _headings(data) == [f"# {_WHOLE}", *_SECTIONS]
        assert "\nMary A. Smith*, John van Doe\u2020 and Li Wei*\n" in convert(data, "a.pdf").text

    def test_a_title_of_two_long_lines_is_a_heading(self):
        """Two lines, and more than a hundred characters."""
        title = ("Reading the rows of a table from the rules of its grid and from the places of\n"
                 "its words on four thousand pages of reports and papers")
        data = _paper([(title, 14.0, "Helvetica-Bold"), _AUTHORS])

        assert len(_WHOLE) > 100
        assert _headings(data) == [f"# {_WHOLE}", *_SECTIONS]

    def test_a_title_of_four_lines_is_a_heading(self):
        title = "Reading the rows of a table from\nthe rules of its grid and from the\nplaces of its words on four thousand\npages of reports and papers"
        data = _paper([(title, 20.0, "Helvetica"), _AUTHORS])

        assert _headings(data) == [f"# {_WHOLE}", *_SECTIONS]

    def test_a_title_of_six_lines_is_a_heading(self):
        """Set large in a narrow measure, as on a poster or a working paper."""
        title = "Reading the rows of a\ntable from the rules of\nits grid and from the\nplaces of its words on\nfour thousand pages of\nreports and papers"
        data = _paper([(title, 24.0, "Helvetica"), _AUTHORS])

        assert _headings(data) == [f"# {_WHOLE}", *_SECTIONS]

    def test_a_word_divided_at_the_end_of_a_line_is_written_whole(self):
        title = "Reading the rows of a table from the rules of its grid and from the pla-\nces of its words on four thousand pages of reports and papers"
        data = _paper([(title, 14.0, "Helvetica-Bold"), _AUTHORS])

        assert _headings(data)[0] == f"# {_WHOLE}"

    def test_a_small_line_over_the_title_does_not_matter(self):
        data = _paper([("Report 2022-12 of the Institute of Documents", 9.0, "Helvetica"), _THREE, _AUTHORS])

        assert _headings(data)[0] == f"# {_WHOLE}"

    @pytest.mark.parametrize("opener", ["ABSTRACT", "Abstract.", "Abstract: We study the rows", "Abstract\u2014We study the rows"])
    def test_the_abstract_opens_in_any_of_its_ways(self, opener):
        assert _headings(_paper([_THREE, _AUTHORS], opener=opener))[0] == f"# {_WHOLE}"

    def test_a_title_over_an_abstract_without_a_name_and_the_first_section_is_a_heading(self):
        data = _paper([_THREE, _AUTHORS], opener=None)

        assert _headings(data) == [f"# {_WHOLE}", "## 1 Introduction", "## 2 Method"]

    def test_the_sections_stand_one_level_under_the_title(self):
        """With the title a paragraph, the sections were the first level of the document."""
        assert _headings(_paper([_THREE, _AUTHORS]))[2:] == ["## 1 Introduction", "## 2 Method"]
        assert _headings(_paper([_THREE, _AUTHORS], opener=None, first="1 Purpose"))[-2:] == ["# 1 Purpose", "# 2 Method"]

    @pytest.mark.parametrize("font", ["Helvetica", "Helvetica-Bold"])
    def test_a_title_a_little_larger_than_the_text_is_a_heading(self, font):
        """Under 1.2 times the text a long paragraph is text (`_slightly_larger_text`), and a bold one at the size of the
        sections (12 pt here) was text that left a level empty: 'Abstract' stood at the third level under nothing."""
        data = _paper([(_THREE[0], 11.9, font), (_AUTHORS[0], 10.0, "Helvetica")])

        assert _headings(data) == [f"# {_WHOLE}", "## Abstract", "# 1 Introduction", "# 2 Method"]

    @pytest.mark.parametrize(("font", "heads"), [("Helvetica-Bold", ["## {}", "### Abstract"]), ("Helvetica", ["## Abstract"])], ids=["bold", "plain"])
    def test_a_title_that_is_a_heading_by_its_shape_is_left_as_it_was(self, font, heads):
        """One line of 65 characters at 1.15 times the text: a heading by its weight in bold, a sentence set a little
        larger in a plain face. As a heading by its size it made that size a heading size of the document, and the
        labels of a drawing set at it in half points (11.28 pt beside 11.52) were headings: '## Co', '## 1373 K'."""
        title = "Phase relations and activities in the system of cobalt and nickel"
        data = _paper([(title, 11.52, font), (_AUTHORS[0], 10.0, "Helvetica")], after=[("Co", 11.28, "Helvetica"), ("1373 K", 11.28, "Helvetica")])
        text = convert(data, "a.pdf").text

        assert _headings(data) == [*(head.format(title) for head in heads), "# 1 Introduction", "# 2 Method"]
        assert text.endswith("\n\nCo\n\n1373 K")

    def test_the_title_of_a_paper_on_a_later_page_is_one(self):
        """A paper after the cover of its repository, or the second of a volume."""
        data = _pages([[("Proceedings of the meeting on documents", 24.0, "Helvetica-Bold")], [_THREE, _AUTHORS, _ABSTRACT]])

        assert _headings(data) == ["# Proceedings of the meeting on documents", f"# {_WHOLE}", "## Abstract"]


def _pages(pages: list[list[tuple[str, float, str]]], outline: dict[str, int] | None = None) -> bytes:
    """Pages of centred lines, each (text, size, font), a text with line feeds a paragraph of several lines; the text of a
    paper under them. The texts of `outline` are entries of the outline of the document, each at its depth (from 0)."""
    outline = outline or {}
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842))
    for head in pages:
        top = 770.0
        for text, size, font in head:
            pdf.setFont(font, size)
            if text in outline:
                pdf.bookmarkPage(text, fit="XYZ", left=0, top=top + size)
                pdf.addOutlineEntry(" ".join(text.split()), text, level=outline[text])
            for line in text.split("\n"):
                pdf.drawCentredString(297, top, line)
                top -= size * 1.2
            top -= size * 0.7
        for _ in range(3):
            top -= 14
            pdf.setFont("Helvetica", 10)
            for line in _BODY:
                pdf.drawString(72, top, line)
                top -= 13
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


class TestATitleAfterTheFirstHeadings:
    """`_heading_levels`: the long title of a paper on a page after the first headings of the document moves none of
    them. Pinned by: the row 'The title of a paper is a heading however long it is' of docs/decisions/pdf.md."""

    def test_a_title_at_the_end_leaves_the_sections_where_they_were(self):
        """The title in English over its abstract, on the last page of a paper in another language: ranked with the
        other headings it was the only one of the first level, and the sections stood under nothing."""
        sections = [("M\u00e9todo", 14.0, "Helvetica-Bold"), ("Resultados", 14.0, "Helvetica-Bold")]

        assert _headings(_pages([sections])) == ["# M\u00e9todo", "# Resultados"]
        assert _headings(_pages([sections, [_THREE, _AUTHORS, _ABSTRACT]])) == ["# M\u00e9todo", "# Resultados", f"# {_WHOLE}", "## Abstract"]

    def test_it_takes_the_level_its_size_has(self):
        """The papers of a volume: the long title stands where the short ones of its size do."""
        pages = [[("Proceedings of the meeting on documents", 24.0, "Helvetica-Bold")],
                 [("Reading the rows of a table", 17.0, "Helvetica"), _AUTHORS, _ABSTRACT], [_THREE, _AUTHORS, _ABSTRACT]]

        assert _headings(_pages(pages)) == ["# Proceedings of the meeting on documents", "## Reading the rows of a table", "### Abstract",
                                            f"## {_WHOLE}", "### Abstract"]

    def test_the_title_on_the_first_page_with_headings_is_ranked_with_them(self):
        """A first page without a heading (a cover in the size of the text) is none the title comes after."""
        paper = [_THREE, _AUTHORS, _ABSTRACT, ("Method", 14.0, "Helvetica-Bold")]

        assert _headings(_pages([[], paper])) == [f"# {_WHOLE}", "### Abstract", "## Method"]
        assert _headings(_pages([[("Notice of the repository", 14.0, "Helvetica-Bold")], paper])) == [
            "# Notice of the repository", f"# {_WHOLE}", "## Abstract", "# Method"]

    def test_a_short_title_on_a_later_page_is_ranked_as_it_was(self):
        """Only the title that is marked is kept out of the ranking: a short one is a heading as any other."""
        pages = [[("M\u00e9todo", 14.0, "Helvetica-Bold")], [("Reading the rows of a table", 17.0, "Helvetica"), _AUTHORS, _ABSTRACT]]

        assert _headings(_pages(pages)) == ["## M\u00e9todo", "# Reading the rows of a table", "### Abstract"]


class TestParagraphsThatStayText:
    """What is asked of the title, one condition at a time: without it the long paragraph is text, as it was."""

    def test_without_an_abstract_a_long_large_paragraph_is_text(self):
        """The sentence on a cover, a flyer or a slide is set so as often as a title."""
        data = _paper([_THREE, _AUTHORS], opener=None, first="1 Purpose")

        assert not any("Reading" in heading for heading in _headings(data))
        assert "Reading the rows of a table from the rules of its grid\nand from the places" in convert(data, "a.pdf").text

    def test_a_line_of_contents_opens_no_abstract(self):
        data = _paper([_THREE, _AUTHORS], opener="Abstract . . . . . . . . . . . . 3", first="1 Purpose")

        assert not any("Reading" in heading for heading in _headings(data))

    def test_another_paragraph_as_large_over_the_abstract(self):
        data = _paper([_THREE, ("A second line set as large as the title of the paper", 17.0, "Helvetica"), _AUTHORS])

        assert not any("Reading" in heading for heading in _headings(data))

    def test_a_larger_line_over_it(self):
        """The name of the journal: the largest paragraph alone is told from the authors, who are set large and long too."""
        data = _paper([("Journal of Documents", 20.0, "Helvetica-Bold"), _THREE, _AUTHORS])

        assert _headings(data)[0] == "# Journal of Documents"
        assert not any("Reading" in heading for heading in _headings(data))

    def test_the_long_line_of_the_authors_under_a_short_title(self):
        authors = ("Mary A. Smith*, John van Doe\u2020, Li Wei*, Anna Maria Rossi\u2020, Peter Paul Miller*,\nJoan of Arc Hernandez\u2020, "
                   "Ibrahim Al-Khafajy* and Wolfgang von Humboldt\u2020")
        data = _paper([("Reading the rows of a table from its rules", 17.0, "Helvetica"), (authors, 12.0, "Helvetica"),
                       ("*Institute of Documents, \u2020Paper Laboratory", 10.0, "Helvetica")])

        assert _headings(data) == ["# Reading the rows of a table from its rules", *_SECTIONS]

    def test_seven_lines_are_text(self):
        title = "Reading the rows\nof a table from the\nrules of its grid and\nfrom the places of\nits words on four\nthousand pages of\nreports and papers"
        data = _paper([(title, 24.0, "Helvetica"), _AUTHORS])

        assert not any("Reading" in heading for heading in _headings(data))

    def test_a_paragraph_longer_than_a_title_is_text(self):
        long = ("Reading the rows of a table from the rules of its grid and from the places of its words\n"
                "on four thousand pages of reports and papers and counting the errors that are left by\n"
                "their kind and by their cause on pages that were written by other programs than ours")
        data = _paper([(long, 12.0, "Helvetica"), ("Mary Smith", 10.0, "Helvetica")])

        assert len(long) > 250
        assert not any("Reading" in heading for heading in _headings(data))

    @pytest.mark.parametrize("font", ["Helvetica", "Helvetica-Bold"])
    def test_a_paragraph_no_larger_than_the_text(self, font):
        """Set in bold too: a long paragraph in bold at the size of the text is no title by standing over an abstract."""
        data = _paper([(_THREE[0], 11.0, font), ("Mary Smith", 10.0, "Helvetica")])

        assert not any("Reading" in heading for heading in _headings(data))

    @pytest.mark.parametrize("title", [
        "\u201cReading the rows of a table from the rules of its grid\nand from the places of its words on four thousand pages\nof reports and papers\u201d",
        "Reading the rows of a table from the rules of its grid\nand from the places of its words on four thousand pages\nof reports and papers;",
        "\u2022 Reading the rows of a table from the rules of its grid\nand from the places of its words on four thousand pages\nof reports and papers",
        "Reading the rows of a table from the rules of its grid\nand from the places of its words on four thousand pages\nwas the work of two years.",
    ], ids=["a quotation", "a clause of a list", "an item", "a sentence"])
    def test_what_no_heading_is_stays_text(self, title):
        """Only its length is forgiven the title, and a notice set large over an abstract ends in its full stop."""
        data = _paper([(title, 17.0, "Helvetica"), _AUTHORS])

        assert not any("Reading" in heading for heading in _headings(data))

    def test_a_title_of_the_outline_is_left_to_it(self):
        """It is a heading already, and marked, its size would be a heading size of the document. Where the outline tells
        the levels of the other headings that moves nothing; where it does not (here an entry of its second depth is set
        larger than those of its first), the sizes are ranked, and 'Funding' would stand one level deeper for it."""
        bold = "Helvetica-Bold"
        pages = [[_THREE, _AUTHORS, ("Abstract", 10.0, bold), ("Method", 12.0, bold), ("Samples", 13.0, bold)],
                 [("Results", 12.0, bold), ("Funding", 12.0, bold)]]
        outline = {_THREE[0]: 0, "Method": 0, "Samples": 1, "Results": 0}

        assert _headings(_pages(pages, outline)) == [f"# {_WHOLE}", "### Abstract", "# Method", "## Samples", "# Results", "## Funding"]

    def test_under_an_outline_of_the_sections_the_title_stands_over_them(self):
        """The outline of a paper begins at its sections: the long title is the first level as a short one is, and the
        sections and what the outline leaves out stand under it."""
        bold = "Helvetica-Bold"
        pages = [[_THREE, _AUTHORS, ("Abstract", 10.0, bold), ("Method", 12.0, bold)], [("Results", 12.0, bold), ("Funding", 12.0, bold)]]

        assert _headings(_pages(pages, {"Method": 0, "Results": 0})) == [f"# {_WHOLE}", "### Abstract", "## Method", "## Results", "## Funding"]


def _lines(*lines: tuple[str, float, float], x0: float = 100.0, x1: float = 500.0) -> _Paragraph:
    """A paragraph of the lines (text, size, top), each as high as its size."""
    return _Paragraph([_Line(top=top, bottom=top + size, x0=x0, x1=x1, text=text, size=size) for text, size, top in lines])


def _told(paragraphs: list[_Paragraph], body_size: float = 10.0) -> list[bool]:
    """Which of the paragraphs is the title of the paper."""
    title = _title_of_the_paper(paragraphs, body_size)
    return [paragraph is title for paragraph in paragraphs]


class TestTellingTheTitle:
    @staticmethod
    def _page(title: _Paragraph | None = None, *more: _Paragraph, opener: _Paragraph | None = None) -> list[_Paragraph]:
        return [title or _lines(("Reading the rows of a table from the rules", 17.0, 100.0), ("of its grid and the places of its words", 17.0, 120.0),
                                ("on four thousand pages", 17.0, 140.0)),
                _lines(("Mary Smith* and John Doe", 12.0, 180.0)), *more,
                opener or _lines(("Abstract", 10.0, 300.0), x0=280.0, x1=320.0),
                _lines(("We study how the rows of a table are read.", 10.0, 320.0), ("The method is tried on pages.", 10.0, 332.0))]

    def test_the_largest_paragraph_over_the_abstract_is_told(self):
        assert _told(self._page()) == [True, False, False, False]

    @pytest.mark.parametrize("body_size", [0.0, float("nan"), -10.0])
    def test_there_is_no_title_where_the_size_of_the_text_is_not_known(self, body_size):
        assert not any(_told(self._page(), body_size=body_size))

    def test_there_is_no_title_without_an_abstract(self):
        assert not any(_told(self._page(opener=_lines(("Introduction", 10.0, 300.0)))))

    def test_there_is_no_title_with_nothing_over_the_abstract(self):
        assert not any(_told([_lines(("Abstract", 10.0, 100.0)), _lines(("A larger line under it that goes on", 17.0, 200.0))]))

    def test_a_paragraph_under_the_abstract_is_not_looked_at(self):
        """A quotation set larger than the title in the text of the paper."""
        page = [*self._page(), _lines(("A sentence of the paper set very large", 24.0, 500.0))]

        assert _told(page) == [True, False, False, False, False]

    def test_a_paragraph_that_ends_under_the_opener_stands_beside_it(self):
        page = self._page(None, _lines(("A note beside the abstract", 24.0, 290.0), x0=520.0, x1=580.0))

        assert _told(page) == [True, False, False, False, False]

    def test_all_of_it_stands_over_the_opener(self):
        title = _lines(("Reading the rows of a table from the rules", 17.0, 270.0), ("of its grid and the places", 17.0, 290.0), ("of its words", 17.0, 310.0))

        assert not any(_told(self._page(title)))

    @pytest.mark.parametrize("bottom, told", [(301.0, True), (301.1, False)])
    def test_it_ends_a_point_under_the_top_of_the_opener_at_most(self, bottom, told):
        """The boxes of two lines that follow each other meet."""
        title = _Paragraph([_Line(top=bottom - 17.0 - 20 * index, bottom=bottom - 20 * index, x0=100.0, x1=500.0, text="Reading the rows of a table", size=17.0)
                            for index in (2, 1, 0)])

        assert _told(self._page(title))[0] is told

    @pytest.mark.parametrize("opener", ["Abstract", "   Abstract", "ABSTRACT:"])
    def test_the_line_that_opens_the_abstract(self, opener):
        assert _told(self._page(opener=_lines((opener, 10.0, 300.0), x0=280.0, x1=320.0)))[0] is True

    def test_the_abstract_may_run_on_after_its_opener(self):
        opener = _lines(("Abstract. We study how the rows of a table", 10.0, 300.0), ("are read from the rules of its grid.", 10.0, 312.0))

        assert _told(self._page(opener=opener))[0] is True

    def test_the_abstract_opens_with_the_first_line_of_a_paragraph(self):
        """'Abstract.' at the head of a later line is a sentence that begins with the word."""
        text = _lines(("The summary of each paper stands under its title.", 10.0, 300.0), ("Abstract. The word opens a sentence here.", 10.0, 312.0))

        assert not any(_told(self._page(opener=text)))

    @pytest.mark.parametrize("size, told", [(17.0, False), (16.8, False), (17.0 - _LARGER_BY, True), (16.6, True), (20.0, False)])
    def test_it_is_larger_than_every_other_paragraph_over_the_abstract(self, size, told):
        page = self._page(None, _lines(("Another line over the abstract", size, 220.0)))

        assert _told(page)[0] is told

    def test_a_paragraph_is_as_large_as_its_largest_line(self):
        other = _lines(("and", 10.0, 205.0), ("A second title of the same size", 17.0, 220.0))

        assert not any(_told(self._page(None, other)))

    @pytest.mark.parametrize("size, told", [(11.4, False), (11.5, True)])
    def test_it_is_larger_than_the_text(self, size, told):
        title = _lines(("Reading the rows of a table", size, 100.0))
        page = [title, _lines(("Mary Smith", 9.0, 180.0)), _lines(("Abstract", 9.0, 300.0), x0=280.0, x1=320.0)]

        assert _told(page)[0] is told

    @pytest.mark.parametrize("size, told", [(17.0, True), (16.8, True), (16.6, False), (12.0, False)])
    def test_its_lines_are_of_one_size(self, size, told):
        """A title and its authors in one paragraph are text."""
        title = _lines(("Reading the rows of a table from the rules", 17.0, 100.0), ("Mary Smith and John Doe", size, 120.0))

        assert _told(self._page(title))[0] is told

    @pytest.mark.parametrize("count, told", [(6, True), (7, False)])
    def test_it_has_six_lines_at_most(self, count, told):
        title = _lines(*[("Reading the rows", 17.0, 100.0 + 20 * index) for index in range(count)])
        page = self._page(title, opener=_lines(("Abstract", 10.0, 400.0), x0=280.0, x1=320.0))

        assert _told(page)[0] is told

    @pytest.mark.parametrize("length, told", [(250, True), (251, False)])
    def test_it_has_250_characters_at_most(self, length, told):
        first = "Reading the rows of a table from the rules of its grid and from the places of its words"
        title = _lines((first, 13.0, 100.0), ("x" * (length - len(first) - 1), 13.0, 115.0))

        assert _told(self._page(title))[0] is told

    @pytest.mark.parametrize("x0, x1, told", [(100.0, 251.0, True), (349.0, 500.0, True), (100.0, 250.0, False), (350.0, 500.0, False)])
    def test_it_stands_over_the_abstract_from_side_to_side(self, x0, x1, told):
        """A quotation at the head of the other column is no title of the paper."""
        title = _Paragraph([_Line(top=100.0 + 20 * index, bottom=117.0 + 20 * index, x0=x0, x1=x1, text="Reading the rows of a table", size=17.0)
                            for index in range(3)])
        page = [title, _lines(("Abstract", 10.0, 300.0), x0=280.0, x1=320.0),
                _lines(("We study how the rows of a table are read.", 10.0, 320.0), x0=250.0, x1=350.0)]

        assert _told(page)[0] is told

    def test_the_word_abstract_at_the_margin_stands_over_its_text(self):
        """A centred title is not over the word, set at the left margin, but over the text it opens."""
        def page(*text: _Paragraph) -> list[_Paragraph]:
            title = _Paragraph([_Line(top=100.0 + 20 * index, bottom=117.0 + 20 * index, x0=200.0, x1=400.0, text="Reading the rows of a table",
                                      size=17.0) for index in range(3)])
            return [title, _lines(("Abstract", 10.0, 300.0), x0=100.0, x1=140.0), *text]

        assert _told(page(_lines(("We study how the rows of a table are read.", 10.0, 320.0))))[0] is True
        assert not any(_told(page()))

    def test_the_text_of_the_abstract_is_the_paragraph_after_its_opener(self):
        """Not the one after that: the text of the paper, as wide as the page."""
        title = _Paragraph([_Line(top=100.0 + 20 * index, bottom=117.0 + 20 * index, x0=400.0, x1=500.0, text="Reading the rows of a table", size=17.0)
                            for index in range(3)])
        page = [title, _lines(("Abstract", 10.0, 300.0), x0=100.0, x1=140.0), _lines(("We study how the rows of a table are read.", 10.0, 320.0), x1=300.0),
                _lines(("Tables are the hardest part of a page to read.", 10.0, 360.0))]

        assert not any(_told(page))

    @pytest.mark.parametrize("first, second", [((100.0, 250.0), (100.0, 300.0)), ((350.0, 500.0), (300.0, 500.0))], ids=["from the left", "from the right"])
    def test_one_line_of_it_over_the_abstract_is_enough(self, first, second):
        title = _Paragraph([_Line(top=100.0 + 20 * index, bottom=117.0 + 20 * index, x0=x0, x1=x1, text="Reading the rows of a table", size=17.0)
                            for index, (x0, x1) in enumerate((first, second))])
        page = [title, _lines(("Abstract", 10.0, 300.0), x0=280.0, x1=320.0),
                _lines(("We study how the rows of a table are read.", 10.0, 320.0), x0=250.0, x1=350.0)]

        assert _told(page)[0] is True

    def test_the_first_opener_of_the_page_counts(self):
        page = [*self._page(), _lines(("A second title set larger than the first one", 24.0, 400.0)), _lines(("Abstract", 10.0, 440.0), x0=280.0, x1=320.0)]

        assert _told(page) == [True, False, False, False, False, False]

    def test_a_title_without_a_size_is_not_told(self):
        title = _lines(("Reading the rows of a table", float("nan"), 100.0), ("from the rules of its grid", 17.0, 120.0))
        title.lines[0].bottom = 117.0

        assert not any(_told([title, _lines(("Abstract", 10.0, 300.0)), _lines(("We study the rows of a table.", 10.0, 320.0))]))

    @pytest.mark.parametrize("last, told", [("on four thousand pages.", False), ("on four thousand pages. ", False), ("on four thousand pages", True),
                                              ("on pages. A study", True), ("on four thousand pages,", True)])
    def test_it_does_not_end_in_a_full_stop(self, last, told):
        """A notice or a sentence of a slide set large over the abstract; a full stop inside a title is none."""
        title = _lines(("Reading the rows of a table from the rules", 17.0, 100.0), ("of its grid and the places of its words", 17.0, 120.0), (last, 17.0, 140.0))

        assert _told(self._page(title))[0] is told

    @pytest.mark.parametrize("levels, told", [((1, 1, 1), False), ((2, 2, 2), False), ((1, 0, 0), True), ((0, 0, 0), True)])
    def test_a_heading_of_the_outline_is_not_told(self, levels, told):
        page = self._page()
        for line, level in zip(page[0].lines, levels, strict=True):
            line.outline_level = level

        assert _told(page)[0] is told

    def test_a_line_without_a_size_in_another_paragraph_hides_no_title(self):
        other = _lines(("A line without a size", float("nan"), 60.0), ("and a line with one", 12.0, 75.0))
        other.lines[0].bottom = 72.0

        assert _told([other, *self._page()]) == [False, True, False, False, False]

    @pytest.mark.parametrize("lines", [
        ("Mary Smith, John van Doe, Li Wei, Anna Maria Rossi,", "Peter Paul Miller and Wolfgang von Humboldt"),
        ("Mary Smith1, John van Doe2, Li Wei1,", "Anna Maria Rossi2 and Peter Paul Miller1"),
        ("Mary Smith*, John van Doe, Li Wei and Anna Maria Rossi", "Institute of Documents, 12 Paper Street, Springfield"),
        ("Mary Smith*", "Institute of Documents of the University of Springfield in Illinois", "Springfield"),
        ("Mary Smith, MD^1; John Doe, PhD^2", "Institute of Documents and of the Tables of the University of Springfield"),
    ], ids=["names alone", "names with numbers not raised", "names over their address", "one name", "names with degrees"])
    def test_names_are_no_title(self, lines):
        """Where the title is a picture, or went as the header of every page, the authors are the largest paragraph."""
        authors = _lines(*[(text, 12.0, 100.0 + 15 * index) for index, text in enumerate(lines)])
        page = [authors, _lines(("Abstract", 10.0, 300.0), x0=280.0, x1=320.0), _lines(("We study the rows of a table.", 10.0, 320.0))]

        assert not any(_told(page))

    @pytest.mark.parametrize("lines", [
        ("Denoising Models Develop Human-Like", "Perceptual Illusion Representations", "Across Architectures"),
        ("Automated Dysarthria Severity", "Classification Using Diadochokinetic Test", "and Speech Intelligibility"),
        ("Mary Smith and the", "rows of a table read from the rules", "of its grid"),
        ("Monetary Policy and Asset Prices", "in the rows of the tables of a central bank", "read from the rules of their grids"),
        ("Monetary Policy, Asset Prices,", "and the Rows of Tables*"),
        ("Reading the rows of a table from the rules of its grid and", "Tables*, Rows and Columns"),
    ], ids=["capitals word by word", "three words", "a name in a title", "two things that read as names", "the mark of its thanks",
            "a list with a mark on a later line"])
    def test_a_title_is_no_names(self, lines):
        """A first line that reads as names is that of a title as often, and a title ends with the mark of its thanks."""
        title = _lines(*[(text, 17.0, 100.0 + 20 * index) for index, text in enumerate(lines)])
        page = [title, _lines(("Abstract", 10.0, 300.0), x0=280.0, x1=320.0), _lines(("We study the rows of a table.", 10.0, 320.0))]

        assert _told(page)[0] is True


class TestMarkingALongTitle:
    """`_pdf_paragraphs._mark_the_title`: the title is marked where it is longer than a heading may be."""

    @staticmethod
    def _page(*title: tuple[str, float, float]) -> list[_Paragraph]:
        return [_lines(*title), _lines(("Mary Smith* and John Doe", 12.0, 180.0)), _lines(("Abstract", 10.0, 300.0), x0=280.0, x1=320.0),
                _lines(("We study how the rows of a table are read.", 10.0, 320.0), ("The method is tried on pages.", 10.0, 332.0))]

    @staticmethod
    def _marks(paragraphs: list[_Paragraph]) -> list[list[bool]]:
        _mark_the_title(paragraphs, 10.0)
        return [[line.title for line in paragraph.lines] for paragraph in paragraphs]

    def test_a_title_of_three_lines_is_marked_on_each_line(self):
        page = self._page(("Reading the rows of a table from the rules", 17.0, 100.0), ("of its grid and the places of its words", 17.0, 120.0),
                          ("on four thousand pages", 17.0, 140.0))

        assert self._marks(page) == [[True, True, True], [False], [False], [False, False]]

    def test_a_title_of_more_than_a_hundred_characters_is_marked(self):
        page = self._page(("Reading the rows of a table from the rules of its grid and", 17.0, 100.0),
                          ("from the places of its words on four thousand pages of reports", 17.0, 120.0))

        assert self._marks(page) == [[True, True], [False], [False], [False, False]]

    @pytest.mark.parametrize("title", [
        [("Reading the rows of a table", 17.0, 100.0)],
        [("Reading the rows of a table from the rules", 17.0, 100.0), ("of its grid and the places of its words", 17.0, 120.0)],
        [("Reading the rows of a table", 22.0, 90.0), ("from the rules of its grid", 22.0, 115.0), ("and the places of its words", 22.0, 140.0)],
    ], ids=["one line", "two lines", "three lines at twice the text"])
    def test_a_title_that_is_a_heading_by_its_shape_is_not_marked(self, title):
        page = self._page(*title)

        assert _title_of_the_paper(page, 10.0) is page[0]
        assert not any(mark for marks in self._marks(page) for mark in marks)

    def test_a_page_without_a_title_has_no_mark(self):
        page = self._page(("Reading the rows of a table from the rules", 17.0, 100.0), ("of its grid and the places of its words", 17.0, 120.0),
                          ("on four thousand pages.", 17.0, 140.0))

        assert not any(mark for marks in self._marks(page) for mark in marks)


class TestTheShapeOfAMarkedParagraph:
    @staticmethod
    def _paragraph(*texts: str, title: bool = True) -> _Paragraph:
        paragraph = _lines(*[(text, 17.0, 100.0 + 20 * index) for index, text in enumerate(texts)])
        for line in paragraph.lines:
            line.title = title
        return paragraph

    def test_a_marked_paragraph_of_four_lines_is_a_heading_shape(self):
        texts = ("Reading the rows of a table", "from the rules of its grid", "and from the places", "of its words")

        assert _heading_shaped(self._paragraph(*texts), 10.0)
        assert not _heading_shaped(self._paragraph(*texts, title=False), 10.0)

    def test_a_marked_paragraph_of_more_than_a_hundred_characters_is_a_heading_shape(self):
        texts = ("Reading the rows of a table from the rules of its grid and from", "the places of its words on four thousand pages of reports")

        assert _heading_shaped(self._paragraph(*texts), 10.0)
        assert not _heading_shaped(self._paragraph(*texts, title=False), 10.0)

    def test_every_line_has_the_mark(self):
        paragraph = self._paragraph("Reading the rows of a table", "from the rules of its grid", "and from the places")
        paragraph.lines[1].title = False

        assert not _heading_shaped(paragraph, 10.0)

    def test_a_marked_paragraph_a_little_larger_than_the_text_is_no_text(self):
        texts = ("Reading the rows of a table from the rules of its grid and from", "the places of its words on four thousand pages of reports")
        marked = self._paragraph(*texts)
        half = self._paragraph(*texts)
        half.lines[1].title = False

        assert not _slightly_larger_text(marked, 14.5)
        assert _slightly_larger_text(half, 14.5)
        assert _slightly_larger_text(self._paragraph(*texts, title=False), 14.5)

    @pytest.mark.parametrize("texts", [
        ("\u2022 Reading the rows of a table", "from the rules of its grid", "and from the places"),
        ("Reading the rows of a table", "from the rules of its grid", "and from the places;"),
        ("12 34 56", "78 90 12", "34 56 78"),
    ], ids=["an item", "a clause", "numbers"])
    def test_the_mark_forgives_the_length_alone(self, texts):
        assert not _heading_shaped(self._paragraph(*texts), 10.0)


_HOME = "https://www.example.org/journal/rows"


class TestTheNameOfTheJournal:
    """The name of the journal at the head of a paper, a link to its page, is often set larger than the title: it was the
    heading over all others, and a title of three lines was text."""

    @pytest.mark.parametrize("size", [25.0, 17.0, 12.0])
    @pytest.mark.parametrize("title", [_THREE, ("Reading the rows of a table", 17.0, "Helvetica")])
    def test_the_title_is_the_first_heading_and_the_name_is_none(self, size, title):
        data = _paper([("document rows", size, "Helvetica-Bold"), title, _AUTHORS], links={"document rows": _HOME})

        assert _headings(data)[0] == "# " + " ".join(title[0].split())
        assert f"\n[document rows]({_HOME})\n" in convert(data, "a.pdf").text

    def test_a_name_that_is_no_link_is_left_as_it_was(self):
        assert _headings(_paper([("document rows", 25.0, "Helvetica-Bold"), _THREE, _AUTHORS]))[0] == "# document rows"

    @staticmethod
    def _page(*links: tuple[str, str], name: tuple[str, ...] = ("Document", "Rows"), top: float = 40.0) -> list[_Paragraph]:
        named = _lines(*((text, 25.0, top + 26 * place) for place, text in enumerate(name)))
        for line, link in zip(named.lines, links, strict=True):
            line.links = ((*link, 0),)
        return [named, *TestTellingTheTitle._page()]

    def test_a_name_of_two_lines(self):
        page = self._page(("Document", _HOME), ("Rows", _HOME))

        assert _told(page) == [False, True, False, False, False]
        assert _names_of_the_journal(page, 10.0) == {0}

    @pytest.mark.parametrize("address", ["https://example.org/journal/articles/11-455/v2", "https://orcid.org/0000-0001", "https://example.org/journal?id=7",
                                         "https://rows.github.io/", "https://example.org/projects/rows",
                                         "mailto:journal@example.org", "https://[example.org/journal"])
    def test_an_address_of_an_article_or_a_person_names_no_journal(self, address):
        """The title of a paper of F1000Research is a link to itself."""
        assert not _names_of_the_journal(self._page(("Document", address), ("Rows", address)), 10.0)

    @pytest.mark.parametrize("links", [(("Document", _HOME), ("Rows", _HOME + "/other")), (("Docu", _HOME), ("Rows", _HOME))],
                             ids=["two addresses", "a part of the line"])
    def test_the_whole_of_it_is_one_link(self, links):
        assert not _names_of_the_journal(self._page(*links), 10.0)

    @pytest.mark.parametrize(("name", "told"), [("Journal of Document Rows", True), ("The Journal of Document Rows", False)])
    def test_a_line_of_it_has_four_words_at_most(self, name, told):
        assert bool(_names_of_the_journal(self._page((name, _HOME), name=(name,)), 10.0)) is told

    @pytest.mark.parametrize("under", ["A benchmark and a baseline for documents", "The Rows Team at Example Labs",
                                       "Institute of Documents, University of Somewhere,\nDepartment of Tables and of their many Rows,\nSome Street 1, Town"])
    def test_a_title_that_is_a_link_to_its_project_stays_the_title(self, under):
        """Whatever is set larger than the text under it."""
        data = _paper([("Reading Table Rows", 20.0, "Helvetica-Bold"), (under, 13.0, "Helvetica")],
                      links={"Reading Table Rows": "https://rows.github.io/"})

        assert _headings(data)[0] == "# [Reading Table Rows](https://rows.github.io/)"
        assert "# Institute" not in convert(data, "a.pdf").text

    def test_a_name_over_a_title_that_cannot_be_told(self):
        """It reads as the names of people."""
        data = _paper([("document rows", 25.0, "Helvetica-Bold"), ("Technology Use and Acceptance Using Personas", 17.0, "Helvetica"),
                       ("Mary Smith, John Doe", 10.0, "Helvetica")], links={"document rows": _HOME})

        assert _headings(data)[0] == "# Technology Use and Acceptance Using Personas"

    def test_a_name_with_nothing_else_large_stays_a_heading(self):
        data = _paper([("document rows", 25.0, "Helvetica-Bold"), ("Mary Smith, John Doe", 10.0, "Helvetica")], links={"document rows": _HOME})

        assert _headings(data)[0] == f"# [document rows]({_HOME})"

    def test_a_line_without_spaces_is_measured_by_its_characters(self):
        assert not _names_of_the_journal(self._page(("\u8868" * 41, _HOME), name=("\u8868" * 41,)), 10.0)

    def test_a_link_under_the_title_is_no_name(self):
        assert not _names_of_the_journal(self._page(("Document", _HOME), name=("Document",), top=200.0), 10.0)


class TestTheNameOfTheJournalThePageCites:
    """A name that is no link is told by the line in which the page cites the article, at its head or its foot."""

    @staticmethod
    def _paper(line: str, *, title: tuple[str, float, str] = _THREE) -> bytes:
        return _paper([("DOCUMENT ROWS", 25.0, "Helvetica-Bold"), title, _AUTHORS], after=[(line, 8.0, "Helvetica")])

    @pytest.mark.parametrize("line", ["Document Rows | https://doi.org/10.1000/rows.0295 December 1, 2026 1 / 19", "Document Rows (2026) 22:277",
                                      "Document Rows 9 (2026) e17271", "Document Rows 2026, 13, 641.", "Document Rows, 40(2): 707-727",
                                      "Document Rows, Vol. 5, No. 2, May 2026"])
    def test_the_title_is_the_first_heading_and_the_name_is_none(self, line):
        data = self._paper(line)

        assert _headings(data)[0] == f"# {_WHOLE}"
        assert "\nDOCUMENT ROWS\n" in convert(data, "a.pdf").text

    def test_the_line_may_be_repeated_on_every_page(self):
        """It is taken away as a footer, and read before."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        for number in range(4):
            lines = [("DOCUMENT ROWS", 25.0), *((line, 17.0) for line in _THREE[0].split("\n")), ("Abstract", 10.0)] if number == 0 else []
            top = 770.0
            for text, size in [*lines, *((f"{number} {line}", 10.0) for line in _BODY * 3)]:
                pdf.setFont("Helvetica", size)
                pdf.drawString(72, top, text)
                top -= size * (2.5 if size == 25.0 or text == "Abstract" else 1.2)
            pdf.setFont("Helvetica", 8)
            pdf.drawString(72, 30, "Document Rows | https://doi.org/10.1000/rows.0295")
            pdf.showPage()
        pdf.save()
        text = convert(buffer.getvalue(), "a.pdf").text

        assert f"\n# {_WHOLE}\n" in text and "\nDOCUMENT ROWS\n" in text
        assert text.count("https://doi.org/10.1000/rows.0295") <= 1

    @pytest.mark.parametrize("line", ["Document Rows, 2026", "Document Rows and Columns (2026) 22:277", "In Document Rows (2026) 22:277", "Document Rows"])
    def test_any_other_line_is_no_witness(self, line):
        assert _headings(self._paper(line))[0] == "# DOCUMENT ROWS"

    @pytest.mark.parametrize("line", ["{}. https://doi.org/10.5281/zenodo.123456", "{} | https://doi.org/10.5281/zenodo.123456",
                                      "{} (2026) 1", "{} (2026) 1/12", "{} 2026, 1", "{} | 2026; 3 March", "{} - Volume 1", "{} (2026) 22:277"])
    def test_a_page_that_cites_the_paper_by_its_title(self, line):
        """The names of the authors are no title, so what is cited is."""
        data = _paper([("Reading Ruled Tables", 17.0, "Helvetica-Bold"), ("Mary A. Smith and John van Doe", 12.0, "Helvetica")],
                      after=[(line.format("Reading Ruled Tables"), 8.0, "Helvetica")])

        assert _headings(data)[0] == "# Reading Ruled Tables"

    @pytest.mark.parametrize("line", ["{}. https://doi.org/10.5281/zenodo.123456", "{} doi: 10.5281/zenodo.123456", "{} (2026) 1"])
    def test_a_long_title_over_a_large_affiliation(self, line):
        title = "Reading the rows of a table from its rules"
        data = _paper([(title, 17.0, "Helvetica-Bold"), ("Mary A. Smith", 10.0, "Helvetica"), ("Institute of Documents", 12.0, "Helvetica")],
                      after=[(line.format(title), 8.0, "Helvetica")])

        assert _headings(data)[0] == f"# {title}"

    @pytest.mark.parametrize(("line", "names"), [
        ("Journal of the Rows and Columns of Documents 34 (2026) 100655", {"journaloftherowsandcolumnsofdocuments"}),
        ("The Rows and Columns of Documents 34 (2026) 100655", set()), ("COVID-19 (2020) 5", set()), ("Employment 120 (45)", set()),
        ("* * * 9 (2026) e1", set())])
    def test_the_names_of_a_line(self, line, names):
        assert _journals_cited([_Line(top=0, bottom=10, x0=0, x1=10, text=line, size=10)]) == names

    @pytest.mark.parametrize("size", [20.0, 12.0])
    def test_an_address_under_a_title_cites_nothing(self, size):
        """The DOI on a line of its own after the title, or after the authors."""
        data = _paper([("Document Rows", size, "Helvetica-Bold"), ("https://doi.org/10.1000/rows.0295", 8.0, "Helvetica"), _AUTHORS])

        assert _headings(data)[0].endswith("# Document Rows")

    def test_a_long_line_is_read_in_linear_time(self):
        lines = [_Line(top=0, bottom=10, x0=0, x1=10, text="a 1 (1" * 40_000, size=10)] * 200

        assert _journals_cited(lines) == frozenset()
