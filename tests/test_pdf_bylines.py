"""The names of the authors of a paper are set larger than its text, between its title and its abstract: they are text,
not headings (`_pdf_bylines`)."""

from io import BytesIO

import pytest

from opendockit import convert
from opendockit.extractors._pdf_bylines import _addresses, _bylines, _listed_with_marks, _read_names, _written_with
from opendockit.extractors._pdf_model import _Line, _Paragraph


_BODY = ("We study how the rows of a table are read from a page, and show that the rules of its",
         "grid say more than the places of its words. The method is tried on four thousand pages",
         "of reports and papers, and the errors that are left are counted by their kind and cause.",
         "A second experiment repeats the count on pages that were written by other programs.")


def _paper(head: list[tuple[str, float, str]], *, opener: str | None = "Abstract", after: list[tuple[str, float, str]] = (),
           first: str = "1 Introduction", links: dict[str, str] | None = None) -> bytes:
    """The first page of a paper: the lines of `head`, each (text, size, font) and centred (one with a line feed is a
    paragraph of several lines), then the opener of the abstract in bold, a paragraph, a numbered section (`first`) with a
    paragraph, and the lines of `after`. The lines of the head in `links` are links to their addresses."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842))
    top = 770.0
    for text, size, font in head:
        pdf.setFont(font, size)
        for line in text.split("\n"):
            pdf.drawCentredString(297, top, line)
            if links and line in links:
                half = pdf.stringWidth(line, font, size) / 2 + 2
                pdf.linkURL(links[line], (297 - half, top - size * 0.3, 297 + half, top + size))
            top -= size * 1.2
        top -= size * 0.7
    top -= 10
    if opener is not None:
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawCentredString(297, top, opener)
        top -= 20
    for heading in (None, first, "2 Method"):
        if heading:
            pdf.setFont("Helvetica-Bold", 12)
            pdf.drawString(72, top, heading)
            top -= 20
        pdf.setFont("Helvetica", 10)
        for line in _BODY:
            pdf.drawString(72, top, line)
            top -= 13
        top -= 14
    for text, size, font in after:
        pdf.setFont(font, size)
        pdf.drawCentredString(297, top, text)
        top -= size * 1.9
    pdf.save()
    return buffer.getvalue()


_TITLE = ("Reading the rows of a table from its rules", 17.0, "Helvetica")


def _headings(data: bytes) -> list[str]:
    return [line for line in convert(data, "a.pdf").text.splitlines() if line.startswith("#")]


class TestNamesOverAnAbstract:
    """Pinned by: the row 'The names of the authors over the abstract of a paper' of docs/decisions/pdf.md."""

    def test_names_with_the_marks_of_their_notes_are_text(self):
        data = _paper([_TITLE, ("Mary A. Smith*, John van Doe\u2020 and Li Wei*", 12.0, "Helvetica"),
                       ("*Institute of Documents, \u2020Paper Laboratory", 10.0, "Helvetica")])
        text = convert(data, "a.pdf").text

        assert _headings(data) == ["# Reading the rows of a table from its rules", "### Abstract", "## 1 Introduction", "## 2 Method"]
        assert "\nMary A. Smith*, John van Doe\u2020 and Li Wei*\n" in text

    def test_names_over_an_address_of_mail_are_text(self):
        data = _paper([_TITLE, ("Mary Smith", 12.0, "Helvetica"), ("Institute of Documents", 10.0, "Helvetica"),
                       ("mary.smith@example.org", 10.0, "Helvetica"), ("John Doe", 12.0, "Helvetica"),
                       ("Paper Laboratory", 10.0, "Helvetica"), ("{john,li}@example.org", 10.0, "Helvetica")])
        text = convert(data, "a.pdf").text

        assert "# Mary Smith" not in text and "# John Doe" not in text
        assert "Mary Smith" in text and "John Doe" in text
        assert "# Reading the rows of a table from its rules" in text

    def test_names_over_addresses_listed_with_commas_are_text(self):
        """The braces of '{taa,obaltzer,cjordan}@…' are lost in some fonts: the list has no space in it."""
        data = _paper([_TITLE, ("Tony Abou-Assaleh, Oliver Baltzer and Chris Jordan", 12.0, "Helvetica"),
                       ("Institute of Documents", 10.0, "Helvetica"), ("ftaa,obaltzer,cjordang@cs.example.org", 10.0, "Helvetica")])

        assert _headings(data)[:2] == ["# Reading the rows of a table from its rules", "### Abstract"]

    def test_the_size_of_the_names_takes_no_level(self):
        """With the names a heading, the title was '#', the names '##' and the sections '###'."""
        with_names = _paper([_TITLE, ("Mary Smith*", 13.0, "Helvetica")])

        assert "## 1 Introduction" in _headings(with_names)

    def test_a_name_set_in_capitals_stays_as_it_was(self):
        """A title in small capitals has lines of its own size that read as names in capitals do."""
        data = _paper([_TITLE, ("MARY SMITH*", 12.0, "Helvetica")])

        assert "## MARY SMITH*" in _headings(data)

    def test_names_over_a_heading_that_is_no_name_stay_as_they_were(self):
        """The address must stand under the names: 'Research Article' over the title and the authors has one far below."""
        data = _paper([("Journal of Documents", 20.0, "Helvetica-Bold"), ("Research Article", 12.0, "Helvetica"),
                       ("Reading the rows of a table from its rules", 15.0, "Helvetica-Bold"),
                       ("Mary Smith and John Doe", 10.0, "Helvetica"), ("mary.smith@example.org", 10.0, "Helvetica")])

        assert any("Research Article" in heading for heading in _headings(data))
        assert "## Reading the rows of a table from its rules" in _headings(data)

    def test_names_in_a_row_over_their_addresses_are_text(self):
        data = _paper([_TITLE, ("Mary Smith", 12.0, "Helvetica"), ("John Doe", 12.0, "Helvetica"),
                       ("Institute of Documents, {mary,john}@example.org", 10.0, "Helvetica")])

        assert _headings(data)[:2] == ["# Reading the rows of a table from its rules", "### Abstract"]

    def test_a_name_under_the_named_ones_stays_as_it_was(self):
        """'brian@…' is not written with 'Yi Sun': three names of one size over three addresses, and the last stands
        where a heading stands under the authors."""
        data = _paper([_TITLE, ("Xiangdong Xie", 12.0, "Helvetica"), ("Jianhua Guo", 12.0, "Helvetica"), ("Yi Sun", 12.0, "Helvetica"),
                       ("xiexd569@example.org", 10.0, "Helvetica"), ("jhguo@example.org", 10.0, "Helvetica"),
                       ("brian@example.org", 10.0, "Helvetica")])

        assert _headings(data)[:3] == ["# Reading the rows of a table from its rules", "## Yi Sun", "### Abstract"]

    def test_names_with_marks_over_more_names_stay_as_they_were(self):
        """The title of an article carries the mark of its note the same way, over its authors."""
        data = _paper([_TITLE, ("Mary Smith^1, John Doe^2", 12.0, "Helvetica"), ("Yi Sun^1", 12.0, "Helvetica"),
                       ("^1Institute of Documents", 10.0, "Helvetica")])

        assert _headings(data)[:3] == ["# Reading the rows of a table from its rules", "## Mary Smith^1, John Doe^2", "### Abstract"]

    def test_a_name_over_the_named_one_stays_as_it_was(self):
        """As many addresses as names, and 'Yi Sun' stands where the title of a talk stands over its speaker."""
        data = _paper([_TITLE, ("Yi Sun", 12.0, "Helvetica"), ("Mary Smith", 12.0, "Helvetica"),
                       ("mary.smith@example.org", 10.0, "Helvetica"), ("brian@example.org", 10.0, "Helvetica")])

        assert "## Yi Sun" in _headings(data)
        assert not any("Mary Smith" in heading for heading in _headings(data))

    def test_the_names_of_a_line_are_counted_each(self):
        """Three names over two addresses, in two lines."""
        data = _paper([_TITLE, ("Mary Smith, John Doe", 12.0, "Helvetica"), ("Yi Sun", 12.0, "Helvetica"),
                       ("mary.smith@example.org", 10.0, "Helvetica"), ("brian@example.org", 10.0, "Helvetica")])

        assert "## Yi Sun" in _headings(data)
        assert not any("Mary Smith" in heading for heading in _headings(data))

    def test_the_address_of_an_office_is_not_counted(self):
        """Two names over the address of one and the address of the journal."""
        data = _paper([_TITLE, ("Mary Smith", 12.0, "Helvetica"), ("Yi Sun", 12.0, "Helvetica"),
                       ("mary.smith@example.org", 10.0, "Helvetica"), ("office@example.org", 10.0, "Helvetica")])

        assert "## Yi Sun" in _headings(data)
        assert not any("Mary Smith" in heading for heading in _headings(data))

    def test_a_label_over_the_title_does_not_share_the_addresses_under_it(self):
        """'Research Article' at the size of the names, over the title and over an address more than there are names."""
        data = _paper([("Journal of Documents", 20.0, "Helvetica-Bold"), ("Research Article", 12.0, "Helvetica"),
                       ("Reading the rows of a table from its rules", 15.0, "Helvetica-Bold"), ("Mary Smith", 12.0, "Helvetica"),
                       ("John Doe", 12.0, "Helvetica"),
                       ("mary.smith@example.org, john.doe@example.org, brian@example.org", 10.0, "Helvetica")])

        assert any("Research Article" in heading for heading in _headings(data))
        assert not any("Mary Smith" in heading or "John Doe" in heading for heading in _headings(data))

    def test_a_name_without_an_address_of_its_own_stays_as_it_was(self):
        """Two names over one address."""
        data = _paper([_TITLE, ("Mary Smith", 12.0, "Helvetica"), ("John Doe", 12.0, "Helvetica"),
                       ("mary.smith@example.org", 10.0, "Helvetica")])

        assert "## John Doe" in _headings(data)
        assert not any("Mary Smith" in heading for heading in _headings(data))

    def test_an_address_written_with_no_name_is_no_sign(self):
        data = _paper([_TITLE, ("Mary Smith", 12.0, "Helvetica"), ("Institute of Documents", 10.0, "Helvetica"),
                       ("brian@example.org", 10.0, "Helvetica")])

        assert "## Mary Smith" in _headings(data)

    def test_the_names_over_affiliations_that_begin_with_their_marks_are_text(self):
        """'^1Fudan University ^2Duke University' reads as two names with marks, set smaller than the names over it."""
        data = _paper([_TITLE, ("Mary Smith^1, John Doe^2", 12.0, "Helvetica"), ("^1Fudan University ^2Duke University", 9.0, "Helvetica")])

        assert _headings(data)[:2] == ["# Reading the rows of a table from its rules", "### Abstract"]

    @pytest.mark.parametrize("names", ["Mary Smith\u00b9, John Doe\u00b2", "^1Mary Smith, ^1M.H. Doe and ^{2,3}Li Wei"])
    def test_the_marks_of_names(self, names):
        data = _paper([_TITLE, (names, 12.0, "Helvetica")])

        assert _headings(data)[:2] == ["# Reading the rows of a table from its rules", "### Abstract"]

    def test_a_name_with_a_mark_at_its_end_over_its_affiliation_is_text(self):
        data = _paper([_TITLE, ("Mary Smith*", 12.0, "Helvetica"), ("Institute of Documents, Paper Laboratory", 10.0, "Helvetica")])

        assert _headings(data)[:2] == ["# Reading the rows of a table from its rules", "### Abstract"]

    def test_a_name_with_a_mark_at_its_end_over_what_reads_as_names_stays_as_it_was(self):
        """The mark of a note at the end is what a title carries: 'Duke University' under it reads as its author does."""
        data = _paper([_TITLE, ("Mary Smith*", 12.0, "Helvetica"), ("Duke University", 10.0, "Helvetica")])

        assert "## Mary Smith*" in _headings(data)

    def test_names_with_nothing_that_says_so_stay_as_they_were(self):
        """No mark and no address: 'Graph Networks' reads as a name as much as 'Mary Smith' does."""
        data = _paper([_TITLE, ("Mary Smith", 12.0, "Helvetica"), ("Institute of Documents", 10.0, "Helvetica")])

        assert "## Mary Smith" in _headings(data)

    def test_a_page_without_an_abstract_is_left_alone(self):
        data = _paper([_TITLE, ("Mary Smith*", 12.0, "Helvetica")], opener=None, first="1 Purpose")

        assert "## Mary Smith*" in _headings(data)

    @pytest.mark.parametrize("first", ["1 Introduction", "1. INTRODUCTION", "I. Introduction and motivation"])
    def test_the_first_section_stands_for_an_abstract_without_a_name(self, first):
        """Some journals and workshops print the abstract without the word."""
        data = _paper([_TITLE, ("Mary Smith*", 12.0, "Helvetica")], opener=None, first=first)

        assert not any("Mary" in heading for heading in _headings(data))

    @pytest.mark.parametrize("first", ["Introduction", "2 Introduction", "11 Introduction", "1 Introductions", "1 Introduction . . . . . 3"])
    def test_what_is_no_first_section(self, first):
        """A chapter of a manual, a later section, an entry of a list of contents."""
        data = _paper([_TITLE, ("Mary Smith*", 12.0, "Helvetica")], opener=None, first=first)

        assert "## Mary Smith*" in _headings(data)

    @pytest.mark.parametrize("opener", ["ABSTRACT", "Abstract.", "Abstract:", "A B S T R A C T", "Abstract\u2014We study tables.",
                                        "Abstract\u2013We study tables.", "Abstract-We study tables.", "Abstract - we study tables.",
                                        "Abstract. We study tables.", "* Abstract"])
    def test_the_ways_an_abstract_opens(self, opener):
        data = _paper([_TITLE, ("Mary Smith*", 12.0, "Helvetica")], opener=opener)

        assert not any("Mary Smith" in heading for heading in _headings(data))

    @pytest.mark.parametrize("opener", ["Abstract algebra and its uses", "Abstract-based methods of reading", "abstract.py reads the page",
                                        "Abstract . . . . . . . . 3", "Abstract ..... 3", "The abstract", "1 Abstract"])
    def test_a_line_that_begins_with_the_word_opens_no_abstract(self, opener):
        data = _paper([_TITLE, ("Mary Smith*", 12.0, "Helvetica")], opener=opener, first="1 Purpose")

        assert any("Mary Smith" in heading for heading in _headings(data))

    def test_the_title_under_the_name_of_its_journal_stays_a_heading(self):
        """The largest line of the page is the journal: the title under it is smaller, and stands over the names and an
        address as the names do."""
        data = _paper([("Journal of Documents", 20.0, "Helvetica-Bold"), ("Reading the rows of a table from its rules", 15.0, "Helvetica-Bold"),
                       ("Mary Smith and John Doe", 10.0, "Helvetica"), ("mary.smith@example.org", 10.0, "Helvetica")])

        assert "## Reading the rows of a table from its rules" in _headings(data)

    def test_the_largest_line_is_the_title_whatever_it_reads_like(self):
        data = _paper([("Graph Attention Networks*", 17.0, "Helvetica"), ("Mary Smith*", 12.0, "Helvetica")])

        assert _headings(data)[0] == "# Graph Attention Networks*"
        assert not any("Mary Smith" in heading for heading in _headings(data))

    def test_a_small_line_over_the_title_makes_it_no_name(self):
        data = _paper([("Proceedings of the meeting, volume 3", 8.0, "Helvetica"), ("Graph Attention Networks*", 17.0, "Helvetica"),
                       ("Mary Smith*", 12.0, "Helvetica")])

        assert "# Graph Attention Networks*" in _headings(data)
        assert not any("Mary Smith" in heading for heading in _headings(data))

    def test_a_heading_between_the_title_and_the_abstract_that_is_no_name_stays(self):
        data = _paper([_TITLE, ("Mary Smith*", 12.0, "Helvetica"), ("Key points of the paper", 12.0, "Helvetica")])

        assert "## Key points of the paper" in _headings(data)
        assert not any("Mary Smith" in heading for heading in _headings(data))

    def test_names_under_the_abstract_stay_as_they_were(self):
        data = _paper([_TITLE], after=[("Mary Smith*", 14.0, "Helvetica"), ("mary.smith@example.org", 10.0, "Helvetica")])

        assert any("Mary Smith" in heading for heading in _headings(data))


_JOURNAL = ("Journal of Documents", 20.0, "Helvetica-Bold")


class TestTitlesThatReadAsNames:
    """A title of two to four capitalised words reads as names do. Each page here was found by a review on articles the
    rule had not seen, or built by one: with any address under the line for a sign, and the names over it sharing it,
    the title of three articles of 410 was text. Pinned by: the same row of docs/decisions/pdf.md."""

    def test_the_title_under_the_kind_of_its_article(self):
        """'Case Report' is set larger than the title, and the author under it carries her marks."""
        data = _paper([("Case Report", 14.0, "Helvetica-Bold"), ("Perforated Appendicitis", 13.0, "Helvetica-Bold"),
                       ("Mary Smith^{1*}", 11.0, "Helvetica-Bold"),
                       ("*Correspondence to: Mary Smith; Email: mary.smith@example.org", 10.0, "Helvetica")])

        assert "## Perforated Appendicitis" in _headings(data)
        assert not any("Mary Smith" in heading for heading in _headings(data))

    def test_the_title_under_the_letters_of_the_mark_of_its_journal(self):
        """The author in bold at the size of the text, over her address: the title over her is over it too."""
        data = _paper([("JH AP", 25.0, "Helvetica"), ("Frank Ramsey\u2019s Anti-Intellectualism", 17.0, "Helvetica-Bold"),
                       ("Mary Smith", 10.0, "Helvetica-Bold"), ("mary.smith@example.org", 10.0, "Helvetica"),
                       ("Duke University", 10.0, "Helvetica")], opener="ABSTRACT")

        assert "## Frank Ramsey\u2019s Anti-Intellectualism" in _headings(data)
        assert not any("Mary Smith" in heading for heading in _headings(data))

    def test_the_title_over_authors_at_the_size_of_the_text(self):
        data = _paper([_JOURNAL, ("Reading Tables", 15.0, "Helvetica-Bold"),
                       ("Mary Smith and John Doe", 10.0, "Helvetica"), ("mary.smith@example.org", 10.0, "Helvetica")])

        assert "## Reading Tables" in _headings(data)

    @pytest.mark.parametrize("addresses", ["mary.smith@example.org", "mary.smith@example.org, msmith@example.com",
                                           "mary.smith@example.org, brian@example.org"])
    def test_the_title_of_a_talk_at_the_size_of_its_speaker(self, addresses):
        """However many addresses stand under them: the line over the one that is named shares nothing."""
        data = _paper([("Morning Session of Monday", 18.0, "Helvetica"), ("Random Matrix Theory", 12.0, "Helvetica-Bold"),
                       ("Mary Smith", 12.0, "Helvetica-Bold"), (addresses, 10.0, "Helvetica")])

        assert "## Random Matrix Theory" in _headings(data)
        assert not any("Mary Smith" in heading for heading in _headings(data))

    @pytest.mark.parametrize("line", ["Write to office@example.org for a copy of the form.",
                                      "Write to contact@example.org for a copy of the form.", "brian@example.org"])
    def test_a_heading_over_a_paragraph_with_an_address(self, line):
        data = _paper([("Annual Report", 20.0, "Helvetica-Bold"), ("Contact Information", 14.0, "Helvetica-Bold"), (line, 10.0, "Helvetica")])

        assert "## Contact Information" in _headings(data)

    @pytest.mark.parametrize(("title", "authors", "address"), [
        ("Deep Learning Applications", "SANDEEP KUMAR and MARY SMITH", "sandeep.kumar@example.org"),
        ("Long Noncoding Molecules", "Xiaolong Wang1, Mary Smith2", "wangxiaolong@example.org"),
        ("Changing Rainfall Patterns", "Wei Chang (1), Mary Smith (2)", "chang@example.org"),
        ("Monte Carlo Methods", "Carlos Silva, PhD", "carlos.silva@example.org"),
    ])
    def test_a_title_over_an_address_that_holds_one_of_its_words(self, title, authors, address):
        """The address of an author the rule cannot read, with a word of the title inside one of its own."""
        data = _paper([_JOURNAL, (title, 15.0, "Helvetica-Bold"), (authors, 10.0, "Helvetica"), (address, 10.0, "Helvetica")])

        assert f"## {title}" in _headings(data)

    @pytest.mark.parametrize("authors", ["MARY YOUNG and JOHN DOE", "Mary Young1, John Doe2", "Mary Young, MD^1; John Doe, PhD^2"])
    def test_a_title_over_the_address_of_an_author_whose_name_is_one_of_its_words(self, authors):
        """'young' is written with 'Young Stellar Objects' as it is with 'Mary Young': her line under the title, read
        loosely, is the smaller names."""
        data = _paper([_JOURNAL, ("Young Stellar Objects", 15.0, "Helvetica-Bold"), (authors, 10.0, "Helvetica"),
                       ("mary.young@example.org", 10.0, "Helvetica")])

        assert "## Young Stellar Objects" in _headings(data)

    def test_a_title_with_the_star_of_its_note_over_authors_with_theirs(self):
        """Both hold a mark: the names are the smaller ones."""
        data = _paper([_JOURNAL, ("Deep Residual Learning*", 15.0, "Helvetica-Bold"),
                       ("Mary Smith\u2020 and John Doe\u2021", 12.0, "Helvetica"), ("Institute of Documents", 10.0, "Helvetica")])

        assert "## Deep Residual Learning*" in _headings(data)
        assert not any("Mary Smith" in heading for heading in _headings(data))

    @pytest.mark.parametrize("authors", [
        "Mary Smith\u2020 and John Doe\u2021", "Mary Smith and John Doe", "MARY SMITH and JOHN DOE", "Mary Smith1, John Doe2",
        "Mary Smith, MD^1; John Doe, PhD^2", "Mary Smith ^1 (ID) and John Doe ^2", "Mary Smith# and John Doe#", "Mary Smith^12 and John Doe^13",
        "Madonna and John Doe",
    ])
    def test_a_title_with_the_star_of_its_note_over_authors_at_the_size_of_the_text(self, authors):
        """Whatever the line of its authors holds: marks, none, capitals, numbers that were not raised, degrees."""
        data = _paper([_JOURNAL, ("Deep Residual Learning*", 15.0, "Helvetica-Bold"), (authors, 10.0, "Helvetica"),
                       ("Institute of Documents", 10.0, "Helvetica")])

        assert "## Deep Residual Learning*" in _headings(data)

    @pytest.mark.parametrize("authors", ["Mary Smith^1 and John Doe^2", "Mary Smith*", "Mary Smith"])
    def test_a_title_with_the_star_of_its_note_at_the_size_of_its_authors(self, authors):
        data = _paper([_JOURNAL, ("Deep Residual Learning*", 12.0, "Helvetica-Bold"), (authors, 12.0, "Helvetica")])

        assert "## Deep Residual Learning*" in _headings(data)

    def test_the_marked_authors_under_a_marked_title_of_their_size_are_text(self):
        data = _paper([_JOURNAL, ("Deep Residual Learning*", 12.0, "Helvetica-Bold"), ("Mary Smith^1 and John Doe^2", 12.0, "Helvetica")])

        assert not any("Mary Smith" in heading for heading in _headings(data))

    def test_the_second_line_of_a_title_that_begins_with_an_article(self):
        data = _paper([_TITLE, ("A Survey*", 14.0, "Helvetica-Bold"), ("Mary Smith", 10.0, "Helvetica")])

        assert "## A Survey*" in _headings(data)

    @pytest.mark.parametrize("head", [
        [("Mary Smith", 12.0, "Helvetica-Bold"), ("Random Matrix Theory", 12.0, "Helvetica-Bold"),
         ("mary.smith@example.org, msmith@example.com", 10.0, "Helvetica")],
        [("Mary Smith^1, John Doe^2", 12.0, "Helvetica-Bold"), ("Random Matrix Theory", 12.0, "Helvetica-Bold"),
         ("{mary,john,doe}@example.org", 10.0, "Helvetica")],
    ])
    def test_the_title_of_a_talk_under_its_speaker_at_her_size(self, head):
        """As many addresses as names, 'Random Matrix Theory' counted for one: built by the third review."""
        data = _paper([_JOURNAL, *head])

        assert "## Random Matrix Theory" in _headings(data)
        assert not any("Mary Smith" in heading for heading in _headings(data))

    @pytest.mark.parametrize("heading", ["Graphical Abstract", "Concluding Remarks"])
    def test_a_heading_under_the_named_authors_at_their_size(self, heading):
        data = _paper([_JOURNAL, _TITLE, ("Mary Smith", 12.0, "Helvetica-Bold"), ("mary.smith@example.org, m@example.com", 10.0, "Helvetica"),
                       (heading, 12.0, "Helvetica-Bold")])

        assert f"### {heading}" in _headings(data)
        assert not any("Mary Smith" in heading for heading in _headings(data))

    @pytest.mark.parametrize("authors", ["Mary Smith\nDuke University", "By Mary Smith and John Doe", "by Mary Smith"])
    def test_a_title_with_the_star_of_its_note_under_the_name_of_its_series(self, authors):
        """Each author over her university in one paragraph, as preprints of economics set them, or after 'by': such a
        title was one larger line away from being text on a paper of the third review."""
        data = _paper([("Working Paper Series", 22.0, "Helvetica-Bold"), ("Spectrally Residualized Instruments*", 17.0, "Helvetica"),
                       (authors, 12.0, "Helvetica"), ("December 23, 2026", 12.0, "Helvetica")])

        assert "## Spectrally Residualized Instruments*" in _headings(data)

    def test_the_kind_of_an_article_with_a_star_over_larger_authors(self):
        """Names of any size under a line with a mark at its end make it no name."""
        data = _paper([_JOURNAL, ("Open Access*", 12.0, "Helvetica-Bold"), ("Reading the rows of a table from its rules", 16.0, "Helvetica-Bold"),
                       ("Mary Smith and John Doe", 13.0, "Helvetica")])

        assert "### Open Access*" in _headings(data)

    def test_the_names_under_an_affiliation_in_bold_that_shares_their_addresses(self):
        """Only a line at the size of a name that is named shares its sign: 'Paper Laboratory' in bold under 'Mary Smith'
        would be the smaller names, and she the title over them."""
        data = _paper([_TITLE, ("Mary Smith", 12.0, "Helvetica"), ("Paper Laboratory", 10.0, "Helvetica-Bold"),
                       ("mary.smith@example.org", 10.0, "Helvetica"), ("brian@example.org", 10.0, "Helvetica")])

        assert not any("Mary Smith" in heading for heading in _headings(data))


def _page(*lines: tuple[str, float, float] | tuple[str, float, float, float], body: tuple[int, ...] = (),
          outline_level: int = 0) -> tuple[list[_Paragraph], list[object | None]]:
    """Paragraphs of one line, each (text, size, top) or (text, size, top, bottom), and their keys: a would-be heading
    each but the ones of `body`; the second has `outline_level`."""
    paragraphs = [_Paragraph([_Line(top=line[2], bottom=line[3] if len(line) > 3 else line[2] + line[1], x0=72.0, x1=300.0,
                                    text=line[0], size=line[1], outline_level=outline_level if place == 1 else 0)])
                  for place, line in enumerate(lines)]
    return paragraphs, [None if place in body else (line[1], False) for place, line in enumerate(lines)]


_OVER = ("Reading the rows of a table", 17.0, 100.0)
_OPENER = ("Abstract", 10.0, 300.0)


class TestTheParagraphsOfAPage:
    _LINES = (_OVER, ("Mary Smith*", 12.0, 130.0), ("Institute of Documents", 10.0, 160.0),
              ("Abstract", 10.0, 190.0), ("We study how the rows of a table are read.", 10.0, 220.0))

    def test_the_names_are_found(self):
        assert _bylines(*_page(*self._LINES, body=(2, 4))) == frozenset({1})

    def test_a_title_of_the_authors_own_outline_is_never_one(self):
        assert _bylines(*_page(*self._LINES, body=(2, 4), outline_level=2)) == frozenset()

    def test_a_line_of_the_outline_in_a_paragraph_of_names_makes_it_no_title(self):
        paragraphs, keys = _page(*self._LINES, body=(2, 4), outline_level=2)
        paragraphs[1] = _Paragraph([paragraphs[1].lines[0], _Line(top=143.0, bottom=155.0, x0=72.0, x1=300.0, text="John Doe*", size=12.0)])

        assert _bylines(paragraphs, keys) == frozenset({1})

    @pytest.mark.parametrize(("size", "found"), [(12.2, frozenset()), (12.4, frozenset({1})), (13.0, frozenset({1}))])
    def test_how_much_larger_the_paragraph_over_the_names_is(self, size, found):
        assert _bylines(*_page(("Reading the rows of a table", size, 100.0), *self._LINES[1:], body=(2, 4))) == found

    @pytest.mark.parametrize("top", [130.0, 160.0])
    def test_the_larger_paragraph_stands_over_the_names(self, top):
        """Under them and over the abstract, or beside them, it is no title of theirs."""
        assert _bylines(*_page(("Mary Smith^1, John Doe^2", 12.0, 130.0), ("Reading the rows of a table", 17.0, top), _OPENER)) == frozenset()

    def test_the_paragraphs_are_asked_by_their_height_on_the_page(self):
        """The title of a page in columns may be read after the names it stands over."""
        assert _bylines(*_page(("Mary Smith^1, John Doe^2", 12.0, 130.0), ("Institute of Documents", 9.0, 145.0), _OVER, _OPENER)) == frozenset({0})

    @pytest.mark.parametrize(("bottom", "found"), [(189.0, frozenset({1})), (190.8, frozenset({1})), (195.0, frozenset())])
    def test_the_names_end_over_the_opener(self, bottom, found):
        """A line beside the opener, in the next column, ends under its top."""
        lines = (self._LINES[0], ("Mary Smith*", 12.0, 130.0, bottom), *self._LINES[3:])

        assert _bylines(*_page(*lines, body=(3,))) == found

    def test_a_paragraph_is_as_large_as_its_largest_line_and_ends_with_its_last(self):
        title, names, opener = _page(("Reading the rows of a table", 12.2, 100.0), ("Mary Smith*", 10.0, 130.0), ("Abstract", 10.0, 190.0))[0]
        second = _Line(top=145.0, bottom=157.0, x0=72.0, x1=300.0, text="John Doe*", size=12.0)
        low = _Line(top=200.0, bottom=212.0, x0=72.0, x1=300.0, text="John Doe*", size=10.0)
        keys = [(12.0, False), (12.0, False), (10.0, True)]

        assert _bylines([title, _Paragraph([names.lines[0], second]), opener], keys) == frozenset()  # 12.0 under 12.2
        larger = _page(("Reading the rows of a table", 17.0, 100.0))[0][0]
        assert _bylines([larger, _Paragraph([names.lines[0], second]), opener], keys) == frozenset({1})
        assert _bylines([larger, _Paragraph([names.lines[0], low]), opener], keys) == frozenset()  # ends under the opener

    def test_the_lines_of_a_paragraph_are_read_as_one_with_a_space_between_them(self):
        paragraphs, keys = _page(_OVER, ("Mary Smith^1 and John", 12.0, 130.0), _OPENER)
        paragraphs[1] = _Paragraph([paragraphs[1].lines[0], _Line(top=143.0, bottom=155.0, x0=72.0, x1=300.0, text="Doe^2", size=12.0)])

        assert _bylines(paragraphs, keys) == frozenset({1})

    def test_the_opener_is_the_first_line_of_a_paragraph_and_the_first_of_the_page(self):
        paragraphs, keys = _page(_OVER, ("Mary Smith^1, Li Wei^2", 12.0, 130.0), ("We call a table", 10.0, 160.0), ("Abstract", 10.0, 250.0),
                                 ("^1Jane Roe, ^2Li Wei", 12.0, 220.0), ("^1John Doe, ^2Li Wei", 12.0, 300.0), ("Abstract", 10.0, 400.0), body=(2,))
        inside = _Line(top=172.0, bottom=182.0, x0=72.0, x1=300.0, text="Abstract: the short form of a text.", size=10.0)
        paragraphs[2] = _Paragraph([paragraphs[2].lines[0], inside])

        assert _bylines(paragraphs, keys) == frozenset({1, 4})  # the second names stand over the first opener, at 250
        assert _bylines(paragraphs[:3] + paragraphs[4:], keys[:3] + keys[4:]) == frozenset({1, 3, 4})  # all over the one at 400

    @pytest.mark.parametrize(("opener", "found"), [(" Abstract ", frozenset({1})), ("* Abstract", frozenset({1})), ("  * Abstract", frozenset({1})),
                                                   ("** Abstract", frozenset())])
    def test_what_stands_before_the_word_of_the_opener(self, opener, found):
        assert _bylines(*_page(_OVER, ("Mary Smith*", 12.0, 130.0), (opener, 10.0, 190.0))) == found

    @pytest.mark.parametrize(("last", "length", "found"), [("John Doe^2, Li Wei^3", 1000, frozenset({1})), ("John Doe^2, Li Weis^3", 1001, frozenset())])
    def test_a_paragraph_of_a_thousand_characters_is_read_and_a_longer_one_is_not(self, last, length, found):
        names = "Mary Smith^1, " * 70 + last

        assert len(names) == length
        assert _bylines(*_page(_OVER, (names, 12.0, 130.0), _OPENER)) == found

    def test_names_beside_a_named_one_under_a_title_that_is_no_heading(self):
        """A title of three lines is text: nothing that would be a heading stands over the names."""
        lines = (("Reading the rows of a table from the rules of its grid", 17.0, 100.0), ("Xiangdong Xie", 12.0, 130.0), ("Yi Sun", 12.0, 131.0),
                 ("xiexd569@example.org", 10.0, 170.0), ("brian@example.org", 10.0, 185.0), ("Abstract", 10.0, 220.0))

        assert _bylines(*_page(*lines, body=(0, 3, 4))) == frozenset({1, 2})

    @pytest.mark.parametrize(("top", "size", "found"), [
        (131.0, 12.0, frozenset({1, 2})), (128.0, 12.0, frozenset({1, 2})), (127.9, 12.0, frozenset({1})), (132.0, 12.0, frozenset({1, 2})),
        (132.1, 12.0, frozenset({1})), (150.0, 12.0, frozenset({1})), (100.0, 12.0, frozenset({1})),
        (131.0, 12.2, frozenset({1, 2})), (131.0, 12.3, frozenset({1})), (131.0, 11.8, frozenset({1, 2})), (131.0, 11.7, frozenset({1})),
    ])
    def test_a_name_shares_the_sign_of_one_of_its_size_on_its_row(self, top, size, found):
        """Not of one over it, where a heading stands under the authors, nor of one under it, where the title of a talk
        stands over its speaker."""
        lines = (("Reading the rows of a table", 17.0, 60.0), ("Xiangdong Xie", 12.0, 130.0), ("Yi Sun", size, top),
                 ("xiexd569@example.org", 10.0, 170.0), ("brian@example.org", 10.0, 185.0), ("Abstract", 10.0, 220.0))

        assert _bylines(*_page(*lines, body=(3, 4))) == found

    @pytest.mark.parametrize(("lines", "addresses", "found"), [
        ((("Yi Sun", 12.0, 130.0), ("Bo Li", 12.0, 131.0)), "brian@example.org, kate@example.org", frozenset()),  # none written with one
        ((("Mary Smith*", 12.0, 130.0), ("Yi Sun", 12.0, 131.0)), "brian@example.org, kate@example.org", frozenset({1})),  # a mark at the end gives nothing
        ((("Mary Smith, Li Wei", 12.0, 130.0), ("Yi Sun", 12.0, 131.0)), "mary.smith@example.org, kate@example.org", frozenset({1})),  # three names
        ((("Mary Smith, Li Wei", 12.0, 130.0), ("Yi Sun", 12.0, 131.0)), "{mary.smith,kate,qq}@example.org", frozenset({1, 2})),
        ((("Mary Smith, Li Wei", 12.0, 130.0), ("Yi Sun", 12.0, 131.0)), "{mary.smith,kate}@example.org, office@example.org", frozenset({1})),
        ((("Mary Smith^1, Li Wei^2", 12.0, 130.0), ("Yi Sun", 12.0, 131.0)), "{brian,kate,qq}@example.org", frozenset({1})),  # nor do marks between names
        ((("Mary Smith^1, Li Wei^2", 12.0, 130.0), ("Brian Sun", 12.0, 150.0)), "brian@example.org, kate@example.org", frozenset({2})),  # named itself
    ])
    def test_what_the_names_on_the_row_of_a_name_share(self, lines, addresses, found):
        page = _page(("Reading the rows of a table", 17.0, 60.0), *lines, (addresses, 10.0, 170.0), ("Abstract", 10.0, 220.0), body=(3,))

        assert _bylines(*page) == found

    def test_the_affiliations_between_names_are_not_counted_as_names(self):
        """'Duke University' at the size of the text reads as a name does: two names over two addresses."""
        lines = (("Reading the rows of a table", 17.0, 60.0), ("Mary Smith", 12.0, 130.0), ("Yi Sun", 12.0, 131.0),
                 ("Duke University", 10.0, 150.0), ("Brown University", 10.0, 151.0), ("mary.smith@example.org", 10.0, 170.0),
                 ("brian@example.org", 10.0, 171.0), ("Abstract", 10.0, 220.0))

        assert _bylines(*_page(*lines, body=(3, 4, 5, 6))) == frozenset({1, 2})

    def test_a_heading_that_reads_as_names_only_loosely_is_no_name(self):
        """It ends the reach of the addresses under it as any other heading does: it may be a title."""
        lines = (("Reading the rows of a table", 17.0, 60.0), ("Xiangdong Xie", 12.0, 130.0), ("Madonna and John Doe", 12.0, 140.0), ("Yi Sun", 12.0, 131.0),
                 ("xiexd569@example.org", 10.0, 170.0), ("brian@example.org", 10.0, 185.0), ("Abstract", 10.0, 220.0))

        assert _bylines(*_page(*lines, body=(4, 5))) == frozenset()
        assert _bylines(*_page(*lines, body=(2, 4, 5))) == frozenset({1, 3})
        over = (lines[0], ("Madonna and John Doe", 12.0, 120.0), lines[1], *lines[3:])  # and its names are not counted with theirs
        assert _bylines(*_page(*over, body=(4, 5))) == frozenset({2, 3})

    def test_the_names_over_a_heading_that_is_no_name_do_not_share_with_the_ones_under_it(self):
        """Read after them and standing over them, as in the next column."""
        lines = (("Reading the rows of a table", 17.0, 60.0), ("Yi Sun", 12.0, 131.0), ("brian@example.org, kate@example.org", 10.0, 165.0),
                 ("Key points of the paper", 12.0, 180.0), ("Xiangdong Xie", 12.0, 130.0), ("xiexd569@example.org", 10.0, 140.0), ("Abstract", 10.0, 220.0))

        assert _bylines(*_page(*lines, body=(2, 5))) == frozenset({4})
        assert _bylines(*_page(*lines, body=(2, 3, 5))) == frozenset({1, 4})

    def test_the_addresses_under_a_heading_that_is_no_name_are_not_counted_over_it(self):
        """Two names over one address, and three more under 'Key points'."""
        lines = (_OVER, ("Mary Smith", 12.0, 130.0), ("Yi Sun", 12.0, 131.0), ("mary.smith@example.org", 10.0, 150.0),
                 ("Key points of the paper", 12.0, 170.0), ("{qq,zz}@example.org, post@example.org", 10.0, 190.0), _OPENER)

        assert _bylines(*_page(*lines, body=(3, 5))) == frozenset({1})
        assert _bylines(*_page(*lines, body=(3, 4, 5))) == frozenset({1, 2})

    def test_names_in_capitals_over_their_address_stay_as_they_were(self):
        lines = (_OVER, ("MARY SMITH and JOHN DOE", 12.0, 130.0), ("mary.smith@example.org", 10.0, 160.0), _OPENER)

        assert _bylines(*_page(*lines, body=(2,))) == frozenset()

    @pytest.mark.parametrize(("addresses", "found"), [("mary.smith@example.org, m.smith@example.com", frozenset({3})),
                                                      ("mary.smith@example.org", frozenset({3}))])
    def test_the_kind_of_an_article_over_a_title_that_is_no_heading(self, addresses, found):
        """'Research Article' at the size of the name, a title of three lines that is text, and her two addresses."""
        lines = (("Journal of Documents", 20.0, 60.0), ("Research Article", 12.0, 100.0), ("Reading the rows of a table from its rules", 12.0, 120.0),
                 ("Mary Smith*", 12.0, 160.0), (addresses, 10.0, 180.0), ("Abstract", 10.0, 220.0))

        assert _bylines(*_page(*lines, body=(2, 4))) == found

    def test_names_set_smaller_under_a_line_make_it_no_name(self):
        """Under a line that an address names: whether they would be headings or not; names beside it, or over it, do not."""
        graph, mary, address = "Graph Networks, Deep Learning", "Mary Smith^1, John Doe^2", ("graph.networks@example.org", 10.0, 180.0)

        def found(*lines: tuple[str, float, float], body: tuple[int, ...] = (3,)) -> frozenset[int]:
            return _bylines(*_page(_OVER, *lines, address, _OPENER, body=body))

        assert found((graph, 14.0, 130.0), (mary, 12.0, 160.0)) == frozenset({2})
        assert found((graph, 14.0, 130.0), (mary, 12.0, 160.0), body=(2, 3)) == frozenset()
        assert found((graph, 14.0, 130.0), (mary, 12.0, 130.0)) == frozenset({1, 2})
        assert found((graph, 12.2, 130.0), (mary, 12.0, 160.0)) == frozenset({1, 2})
        assert found((graph, 12.3, 130.0), (mary, 12.0, 160.0)) == frozenset({2})
        assert found((graph, 14.0, 130.0), ("Mary Smith^1 John Doe^2 Li Wei", 12.0, 160.0)) == frozenset({2})  # marks before the next name
        assert found((mary, 12.0, 130.0), (graph, 14.0, 160.0)) == frozenset({2})  # 'Graph Networks' under them could be names
        assert found((mary, 12.0, 130.0), ("Networks of Graphs", 14.0, 160.0)) == frozenset({1})

    @pytest.mark.parametrize("under", ["Mary Smith, MD^1; John Doe, PhD^2", "MARY SMITH and JOHN DOE^1", "Mary Smith1 and John Doe2*"])
    def test_a_list_with_marks_set_smaller_under_a_line_makes_it_no_name(self, under):
        assert _bylines(*_page(_OVER, ("Graph Networks^1, Deep Learning^2", 14.0, 130.0), (under, 12.0, 160.0), _OPENER)) == frozenset()

    def test_what_begins_with_its_mark_under_a_line_is_its_affiliation(self):
        lines = (_OVER, ("Mary Smith^1, John Doe^2", 12.0, 130.0), ("^1Fudan University, ^2Duke University", 10.0, 160.0),
                 ("*Paper Laboratory", 10.0, 175.0), _OPENER)

        assert _bylines(*_page(*lines, body=(2, 3))) == frozenset({1})

    @pytest.mark.parametrize(("lines", "found"), [
        ((("Mary Smith*", 12.0, 130.0),), frozenset({1})),
        ((("Mary Smith*", 12.0, 130.0), ("Jane Roe*", 12.0, 160.0)), frozenset({2})),  # the first may be the title of the second
        ((("Mary Smith*", 12.0, 130.0), ("Jane Roe*", 12.0, 132.0)), frozenset({1, 2})),  # on one row
        ((("Mary Smith*", 12.0, 130.0), ("Jane Roe*", 12.0, 132.1)), frozenset({2})),
        ((("Mary Smith*", 12.0, 132.0), ("Jane Roe*", 12.0, 130.0)), frozenset({1, 2})),
        ((("Mary Smith*", 12.0, 130.0), ("John Doe\u2020", 12.2, 130.0), ("Jane Roe*", 12.0, 160.0)), frozenset({1, 2, 3})),
        ((("Mary Smith*", 12.0, 130.0), ("John Doe\u2020", 12.3, 130.0), ("Jane Roe*", 12.0, 160.0)), frozenset({3})),  # of another size
        ((("Mary Smith*", 12.0, 130.0), ("Graph Networks", 12.0, 160.0)), frozenset()),  # what reads as names under it, of any size
        ((("Mary Smith*", 12.0, 130.0), ("Graph Networks", 14.0, 160.0)), frozenset()),
        ((("Mary Smith*", 12.0, 130.0), ("Graph Networks", 9.0, 160.0)), frozenset()),
        ((("Mary Smith*", 12.0, 130.0), ("By Graph Networks", 9.0, 160.0)), frozenset()),
        ((("Mary Smith*", 12.0, 130.0), ("Graph Networks", 9.0, 132.0)), frozenset({1})),  # on its row
        ((("Mary Smith*", 12.0, 130.0), ("Graph Networks", 9.0, 132.1)), frozenset()),
        ((("^1Mary Smith", 12.0, 130.0), ("Graph Networks", 9.0, 160.0)), frozenset()),  # a mark before the only name is one at its end
        ((("^1Mary Smith", 12.0, 130.0),), frozenset({1})),
        ((("Mary Smith*", 12.0, 130.0), ("GRAPH NETWORKS", 9.0, 160.0)), frozenset()),
        ((("Mary Smith*", 12.0, 130.0), ("Madonna and John Doe", 9.0, 160.0)), frozenset()),
        ((("Mary Smith*", 12.0, 130.0), ("Graph Networks", 9.0, 131.0)), frozenset({1})),  # beside it
        ((("Mary Smith*", 12.0, 130.0), ("^1Graph Networks", 9.0, 160.0)), frozenset({1, 2})),  # an affiliation after its mark
        ((("Mary Smith*", 12.0, 130.0), ("Networks of Graphs", 9.0, 160.0)), frozenset({1})),
        ((("Graph Networks", 9.0, 110.0), ("Mary Smith*", 12.0, 130.0)), frozenset({2})),  # over it
        ((("Mary Smith*", 12.0, 130.0), ("Jane Roe*", 12.0, 160.0), ("Graph Networks", 12.0, 190.0)), frozenset()),  # the one over it is not on its row
        ((("Mary Smith*", 12.0, 130.0), ("Jane Roe", 12.0, 131.0), ("Graph Networks", 12.0, 160.0)), frozenset()),  # the one on its row has no mark
        ((("Mary Smith*", 12.0, 130.0), ("Jane Roe*", 12.0, 132.0), ("Graph Networks", 12.0, 160.0)), frozenset({1, 2})),
        ((("Mary Smith*", 12.0, 130.0), ("JANE ROE*", 12.0, 132.0), ("Graph Networks", 12.0, 160.0)), frozenset()),  # the one on its row is no name
        ((("Jane Roe*", 12.0, 160.0), ("Mary Smith*", 12.0, 130.0), ("John Doe\u2020", 12.0, 131.0)), frozenset({1, 2, 3})),  # read in another order
    ])
    def test_a_name_with_a_mark_at_its_end(self, lines, found):
        """It is a name beside another marked name of its size, or with nothing under it that could be names."""
        assert _bylines(*_page(_OVER, *lines, _OPENER)) == found

    def test_the_addresses_within_reach(self):
        """The nearest sixteen words of the addresses under a name are tried."""
        def page(*others: str) -> tuple[list[_Paragraph], list[object | None]]:
            lines = [("Reading the rows of a table", 17.0, 100.0), ("Mary Smith", 12.0, 130.0),
                     *[(other, 10.0, 160.0 + 12 * place) for place, other in enumerate(others)],
                     ("smith@example.org", 10.0, 160.0 + 12 * len(others)), ("Abstract", 10.0, 200.0 + 12 * len(others))]
            return _page(*lines, body=tuple(range(2, 3 + len(others))))

        assert _bylines(*page(*["qq.zz@example.org"] * 7, "qq@example.org")) == frozenset({1})  # the sixteenth word
        assert _bylines(*page(*["qq.zz@example.org"] * 8)) == frozenset()

    def test_a_heading_that_is_no_name_ends_the_reach_of_the_addresses_under_it(self):
        lines = (_OVER, ("Mary Smith", 12.0, 130.0), ("Key points of the paper", 12.0, 150.0), ("mary.smith@example.org", 10.0, 170.0), _OPENER)

        assert _bylines(*_page(*lines, body=(3,))) == frozenset()

    def test_an_address_set_as_large_as_a_name_ends_nothing(self):
        lines = (_OVER, ("Mary Smith", 12.0, 130.0), ("john.doe@example.org", 12.0, 150.0), ("mary.smith@example.org", 10.0, 170.0), _OPENER)

        assert _bylines(*_page(*lines, body=(3,))) == frozenset({1})

    def test_an_address_without_letters_set_as_large_as_a_name_ends_nothing(self):
        """The number of a student for a mailbox: it is counted, and no word of it is tried."""
        lines = (_OVER, ("Mary Smith", 12.0, 130.0), ("12345@example.org", 12.0, 150.0), ("mary.smith@example.org", 10.0, 170.0), _OPENER)

        assert _bylines(*_page(*lines, body=(3,))) == frozenset({1})

    def test_the_address_of_an_office_set_as_large_as_a_name_ends_the_reach(self):
        lines = (_OVER, ("Mary Smith", 12.0, 130.0), ("office@example.org", 12.0, 150.0), ("mary.smith@example.org", 10.0, 170.0), _OPENER)

        assert _bylines(*_page(*lines, body=(3,))) == frozenset()

    def test_a_paragraph_that_begins_with_a_line_of_names_under_a_name_with_a_mark_at_its_end(self):
        """'Mary Smith' over her university in one paragraph: the line over them may be their title."""
        def page(*under: str) -> tuple[list[_Paragraph], list[object | None]]:
            paragraphs, keys = _page(_OVER, ("Deep Residual Learning*", 12.0, 130.0), ("", 10.0, 160.0), _OPENER, body=(2,))
            paragraphs[2] = _Paragraph([_Line(top=160.0 + 12 * place, bottom=170.0 + 12 * place, x0=72.0, x1=300.0, text=text, size=10.0)
                                        for place, text in enumerate(under)])
            return paragraphs, keys

        assert _bylines(*page("Mary Smith", "University of Documents, 12 High Street")) == frozenset()
        assert _bylines(*page("MARY SMITH", "University of Documents, 12 High Street")) == frozenset()
        assert _bylines(*page("University of Documents, 12 High Street", "Mary Smith")) == frozenset({1})  # not its first line
        assert _bylines(*page("^1Mary Smith", "University of Documents, 12 High Street")) == frozenset({1})  # after its mark
        assert _bylines(*page("Mary Smith, " * 83 + "Li Tao", "University of Documents, 12 High Street")) == frozenset({1})  # 1,002 characters
        assert _bylines(*page("Mary Smith, " * 83 + "Li T", "University of Documents, 12 High Street")) == frozenset()  # 1,000

    def test_a_size_that_is_no_number(self):
        """Not met in a document: a line without a size is as small as can be, and the page is read. The two without
        one stand on a row, and 'Li Wei*' under 'John Doe*' could be the names under a title."""
        nan = float("nan")
        lines = (_OVER, ("Mary Smith*", nan, 130.0, 142.0), ("John Doe*", 12.0, 131.0), ("Jane Roe*", nan, 132.0, 144.0), ("Li Wei*", 12.0, 160.0), _OPENER)

        assert _bylines(*_page(*lines)) == frozenset({1, 3, 4})

    def test_a_letter_that_folds_to_nothing(self):
        """U+FF9E is a letter and all mark: the page was refused."""
        lines = (_OVER, ("\uff9e. Li Tao and \uff9e Li", 12.0, 130.0), ("li@example.org", 10.0, 160.0), _OPENER)

        assert _bylines(*_page(*lines, body=(2,))) == frozenset()
        assert _read_names("\uff9e. Li Tao").words == (("li", "tao"),)

    @pytest.mark.timing
    def test_a_page_of_names_over_an_abstract_is_read_in_time(self):
        """Each name asked what stands over and under it, 4,000 names took the square of their number."""
        from time import perf_counter

        names = [("Mary Smith", 12.0, 10.0 * place, 10.0 * place + 8) for place in range(1, 20001)]
        page = _page(("Reading the rows", 17.0, 0.0, 9.0), *names, ("Abstract", 10.0, 300000.0))
        start = perf_counter()

        assert _bylines(*page) == frozenset()
        assert perf_counter() - start < 5.0

    @pytest.mark.timing
    def test_a_page_of_names_over_their_addresses_is_read_in_time(self):
        """Every name is tried against the addresses within reach, not against all under it (4,000 names against the
        36,000 words under them took over a minute)."""
        from time import perf_counter

        lines = [("Reading the rows", 17.0, 0.0, 9.0)]
        for place in range(1, 4001):
            lines += [("Aaaab Aaaaab Aaaaaab Aaaaaaab", 12.0, 20.0 * place, 20.0 * place + 8),
                      ("{aaaac.aaaaac, aaaaaac.caaaa, caaaaa}@example.org " * 3, 10.0, 20.0 * place + 10, 20.0 * place + 18)]
        page = _page(*lines, ("Abstract", 10.0, 300000.0), body=tuple(range(2, 8001, 2)))
        start = perf_counter()

        assert _bylines(*page) == frozenset()
        assert perf_counter() - start < 5.0

    @pytest.mark.timing
    def test_a_page_of_names_beside_named_ones_is_read_in_time(self):
        """Each name of 20,000 asked each of 20,000 named ones for its size and its row: 26 seconds."""
        from time import perf_counter

        lines = [("Reading the rows", 17.0, 0.0, 9.0)]
        lines += [("Mary Smith", 12.0 - place * 1e-6, 100.0, 108.0) for place in range(20000)]
        lines += [("Jane Roe", 12.0 + place * 1e-6, 101.0, 109.0) for place in range(20000)]
        lines += [("mary.smith@example.org", 10.0, 200.0, 208.0), (("{" + ",".join(["qq"] * 60) + "}@example.org ") * 1001, 10.0, 220.0, 228.0),
                  ("Abstract", 10.0, 250.0)]
        page = _page(*lines, body=(40001, 40002))
        start = perf_counter()

        assert len(_bylines(*page)) == 40000
        assert perf_counter() - start < 5.0

    @pytest.mark.timing
    def test_a_page_of_names_with_marks_at_their_ends_is_read_in_time(self):
        from time import perf_counter

        names = [("Mary Smith*", 12.0 + (place % 3) * 0.1, 1.5 * place, 1.5 * place + 8) for place in range(1, 20001)]
        page = _page(("Reading the rows", 17.0, 0.0, 9.0), *names, ("Abstract", 10.0, 300000.0))
        start = perf_counter()

        assert len(_bylines(*page)) == 20000
        assert perf_counter() - start < 5.0


class TestReadsAsNames:
    @pytest.mark.parametrize("text", [
        "Mary Smith", "Mary A. Smith, John van Doe and Li Wei", "M. A. Smith & J. Doe Doe", "Mary McSmith, Li LeDoe",
        "Jean-Pierre O'Brien", "Mary Smith \u2013 John Doe", "Bruno C. d. S. Oliveira and Jeremy Gibbons", "A.B. Smith", "J.-P. Serre",
        "Leonardo d\u2019Alessandro", "Mohammed al-Khwarizmi", "Maria do Carmo Silva", "M M Akbar; P D Akrobotu", "Le Wang", "Yingge Du",
        "Mary Smith \u00b7 John Doe", "A B Smith", "F. Ancona", "Maria Luisa Garcia Lopez", "Madonna, Mary Smith and John Doe",
        "Smith A and Doe J", "Wang An", "Lee In, Nguyen To", "Mary Smith, John Doe, Li Wei, Madonna, Pele",
    ])
    def test_names(self, text):
        reading = _read_names(text)

        assert (reading.names, reading.marked, reading.loosely) == (True, False, True)

    @pytest.mark.parametrize("text", [
        "Mary Smith*", "Mary Smith^1, John Doe^{2,3}", "Mary Smith \u2217a,b and John Doe \u2020b", "Mary Smith,\u2020,\u2021 John Doe\u00a7",
        "Mary Smith ^1 ^2 John Doe ^1", "Mary Smith\u204e", "Mary Smith\u00b6 and John Doe\u2016", "Mary Smith\u00b9, John Doe\u00b2\u2070",
        "^1Mary Smith, ^1M.H. Doe and ^{2,3}Li Wei", "Mary Smith\u2709", "Mary Smith\u2709\ufe0f and John Doe", "^1Mary Smith",
    ])
    def test_names_with_marks(self, text):
        reading = _read_names(text)

        assert (reading.names, reading.marked) == (True, True)

    def test_the_raised_letter_among_the_raised_digits_is_no_mark(self):
        """U+2071 stands between U+2070 and U+2074."""
        assert _read_names("Mary Smith\u2071").marked is False
        assert [_read_names(f"Mary Smith{mark}").marked for mark in "\u00b9\u00b2\u00b3\u2070\u2074\u2079"] == [True] * 6

    @pytest.mark.parametrize("word", [
        "about", "against", "among", "as", "at", "between", "beyond", "by", "during", "for", "from", "how", "into", "its", "not", "of",
        "onto", "our", "the", "their", "these", "this", "those", "through", "toward", "towards", "upon", "versus", "via", "what", "when",
        "where", "which", "whose", "why", "with", "within", "without"])
    def test_every_word_no_name_is_written_with(self, word):
        assert _read_names(f"Mary {word.title()} Smith").loosely is False
        assert _read_names(f"Mary Jones and {word.title()} Smith").loosely is False

    @pytest.mark.parametrize("word", ["An", "In", "On", "To"])
    def test_every_word_no_name_begins_with(self, word):
        assert _read_names(f"{word} Smith").loosely is False
        assert _read_names(f"Mary {word}").names is True

    @pytest.mark.parametrize("particle", ["af", "al", "av", "bin", "da", "das", "de", "del", "della", "den", "der", "di", "do", "dos", "du",
                                          "el", "ibn", "la", "le", "ten", "ter", "van", "von", "zu"])
    def test_every_particle_of_a_family_name(self, particle):
        assert _read_names(f"Mary {particle} Smith").words == (("mary", "smith"),)

    @pytest.mark.parametrize(("text", "words"), [
        ("Ahmed el-Sayed", (("ahmed", "sayed"),)), ("Omar al-Khwarizmi", (("omar", "khwarizmi"),)),
        ("Mary d\u2019Alessandro", (("mary", "alessandro"),)), ("Mary Smith^1 John Doe^2 Li Wei^3", (("mary", "smith"), ("john", "doe"), ("li", "wei"))),
        ("Mary Smith - John Doe", (("mary", "smith"), ("john", "doe"))), ("Mary Smith \u2014 John Doe", (("mary", "smith"), ("john", "doe"))),
        ("Mary Smith \u2013 John Doe", (("mary", "smith"), ("john", "doe"))), ("Hai-Liang Li", (("hai-liang", "li"),)),
    ])
    def test_the_words_between_marks_dashes_and_joined_particles(self, text, words):
        reading = _read_names(text)

        assert (reading.names, reading.words) == (True, words)

    @pytest.mark.parametrize(("text", "loosely"), [("By Mary Smith and John Doe", True), ("by Mary Smith", True), ("BY MARY SMITH", True),
                                                   ("Byron Smith", True), ("Mary by Smith", False), ("by the Sea", False),
                                                   ("Mary Smith 12", False), ("Mary Smith12", True), ("Mary Smith123", False),
                                                   ("Mary by John Smith", False), ("Byron Smith1", True)])
    def test_what_reads_loosely(self, text, loosely):
        reading = _read_names(text)

        assert (reading.loosely, reading.names) == (loosely, text == "Byron Smith")

    @pytest.mark.parametrize("text", [
        "Reading the rows of a table from its rules", "Contents", "Abstract", "Release 3.13", "Mary Smith on behalf of the group",
        "Results of 2024", "Attention Is All You Need", "A Study Of Five Long Words Here", "smith and doe", "",
        "VIA REASONING IN TABLES", "M. A. S.", "A Survey", "A Structural Approach", "van der Berg",
        "Mary Smith\u00bd", "Mary Sm1th", "Mary Smith (Duke)", "Mary Smith: Duke",
        "The Welfare State", "Reading The Rows", "Life Without Parole", "Rows Of Tables", "On Liberty", "An Empirical Study", "In Cold Blood",
        "To Kill Time", "Cinema, a Fluid Dualist Continuum", "Mary Smith and a Friend", "\uff9e Li", "Germany", "Contents and Figures",
    ])
    def test_other_lines(self, text):
        reading = _read_names(text)

        assert (reading.names, reading.loosely, reading.words) == (False, False, ())

    @pytest.mark.parametrize(("text", "words"), [
        ("Madonna and John Doe", (("madonna",), ("john", "doe"))),
        ("Zeolite and Neurodegenerative Diseases", (("zeolite",), ("neurodegenerative", "diseases"))),
        ("Body, Possibility and Biographical Interpretation", (("body",), ("possibility",), ("biographical", "interpretation"))),
        ("MARY SMITH, JOHN DOE", (("mary", "smith"), ("john", "doe"))),
        ("MARY SMITH and JOHN DOE", (("mary", "smith"), ("john", "doe"))),
        ("M. SMITH AND J. O\u2019DOE", (("m", "smith"), ("j", "o\u2019doe"))),
        ("Mary Smith1, John Doe2", (("mary", "smith"), ("john", "doe"))),
        ("MARY SMITH12 AND JOHN DOE3", (("mary", "smith"), ("john", "doe"))),
        ("MARY SMITH^1 and JOHN DOE^2", (("mary", "smith"), ("john", "doe"))),
    ])
    def test_lines_that_read_as_names_only_loosely(self, text, words):
        """A list of things with one of two words, capitals, numbers that were not raised: enough for the names under a
        title, not for a line to be taken for names."""
        reading = _read_names(text)

        assert (reading.names, reading.loosely, reading.words) == (False, True, words)

    @pytest.mark.parametrize("text", ["Mary Sm1th, John Doe", "Mary Smith123, John Doe", "Mary Smith1x", "ANDERSON AND SANDY", "MARY, JOHN",
                                      "Mary SMITH and John DOE", "MARY SMITH and John Doe on tables"])
    def test_lines_that_do_not_read_as_names_loosely_either(self, text):
        assert _read_names(text).loosely is False

    def test_a_mark_alone_makes_no_name(self):
        reading = _read_names("Cordiality of digraphs*")

        assert (reading.names, reading.marked) == (False, True)

    def test_the_words_of_the_names(self):
        """Folded as an address of mail writes them, the initials by their letter and without the particles."""
        assert _read_names("Beno\u00eet Ch\u00e8ze*, J.-P. van Doe").words == (("benoit", "cheze"), ("j", "doe"))
        assert _read_names("Mary Wei\u00df, Li Grif\ufb01n").words == (("mary", "weiss"), ("li", "griffin"))


class TestListsWithMarks:
    @pytest.mark.parametrize("text", [
        "Mary Smith, MD^1; John Doe, PhD^2", "MARY SMITH^1 and JOHN DOE^2", "Mary Smith ^1 (ID) and John Doe ^2", "Mary Smith# and John Doe#",
        "Hassan Eltayeb * \u2611 and Said Mesloub \u2611", "Mary Smith^12 and John Doe^13", "Mary Smith*",
        "Mary Smith (Duke)* and John Doe", "Mary Smith, MD* and John Doe, PhD", "Fatima Ali Amer jid Almahri ^{1,2,}*, David Bell ^2",
        "Mary Smith\u2606, John Doe", "Mary Smith\u22c6, John Doe", "Mary Smith \u2611 and John Doe",
        "Mary Ann Smith Jones^1 John Paul Doe Roe^2", "One two three four; five six seven eight^1",
    ])
    def test_a_list_with_a_mark_after_one_of_its_things(self, text):
        assert _listed_with_marks(text)

    @pytest.mark.parametrize("text", [
        "(cid:128) Website \u00a7 Code", "Department of Chemistry; x@example.org (V.B.) * Correspondence: y@example.org",
        "Agency for Science, Technology and Research (A*STAR) Singapore", "We study how the rows of a table are read^1", "^1 Duke University",
        "^1Fudan University ^2Duke University", "Mary Smith and John Doe", "3 * 4", "Mary Smith, MD^1; " * 60,
    ])
    def test_other_lines(self, text):
        assert not _listed_with_marks(text)

    def test_the_things_of_a_list_are_six_words_long_at_most(self):
        assert _listed_with_marks("One two three four five six^1")
        assert not _listed_with_marks("One two three four five six seven^1")


class TestNamesInAddresses:
    @pytest.mark.parametrize("office", ["admin", "contact", "editor", "editorial", "editors", "enquiries", "help", "info", "information",
                                        "inquiries", "journal", "journals", "mail", "office", "permissions", "press", "secretariat",
                                        "secretary", "support"])
    def test_every_office(self, office):
        assert _addresses(f"Write to {office}@example.org or {office}.documents@example.org") == ([], 0)

    @pytest.mark.parametrize(("word", "name"), [
        ("smith", ("mary", "smith")), ("mary", ("mary", "smith")), ("msmith", ("mary", "smith")), ("smithm", ("mary", "smith")),
        ("marysmith", ("mary", "smith")), ("smithmary", ("mary", "smith")), ("masmith", ("mary", "a", "smith")), ("li", ("li", "tao")),
        ("tli", ("li", "tao")), ("lit", ("li", "tao")), ("jhguo", ("jianhua", "guo")), ("xiexd", ("xiangdong", "xie")),
        ("ejlang", ("eric", "lang")), ("nikolaid", ("stefanos", "nikolaidis")), ("nikolai", ("stefanos", "nikolaidis")),
        ("mfontain", ("matthew", "c", "fontaine")), ("mfon", ("matthew", "fontaine")), ("liwei", ("li", "wei")), ("xzhe", ("xianda", "zheng")),
        ("yulunzha", ("yulun", "zhang")), ("chrisbrown", ("christopher", "brown")), ("cheze", ("benoit", "cheze")),
        ("obaltzer", ("oliver", "baltzer")), ("pobrien", ("philip", "o\u2019brien")), ("jpdoe", ("jean-pierre", "doe")),
        ("smitha", ("anna", "smith")), ("lili", ("li", "li")), ("ypkchen", ("yu-pei-kai", "chen")), ("maryannsmith", ("mary", "smith")),
    ])
    def test_a_word_of_an_address_written_with_a_name(self, word, name):
        assert _written_with(word, name)

    @pytest.mark.parametrize(("word", "name"), [
        ("office", ("contact", "information")), ("info", ("contact", "information")), ("brian", ("yi", "sun")),
        ("ml", ("machine", "learning")), ("mali", ("li", "tao")), ("xli", ("li", "tao")), ("lix", ("li", "tao")), ("lli", ("li", "tao")),
        ("ma", ("mary", "a", "smith")), ("xl", ("xiang", "li")), ("niko", ("stefanos", "nikolaidis")), ("nikola", ("stefanos", "nikolaidis")),
        ("xfont", ("matthew", "fontaine")), ("mfo", ("matthew", "fontaine")), ("dee", ("deep", "learning")),
        ("s", ("mary", "smith")), ("m", ("mary", "a", "smith")),
        ("theresa", ("welfare", "state", "the")), ("sandeep", ("deep", "learning", "applications")),
        ("wangxiaolong", ("long", "noncoding", "molecules")), ("chang", ("changing", "rainfall", "patterns")),
        ("carlos", ("monte", "carlo", "methods")), ("kreddy", ("red", "blood", "cells")), ("hathaig", ("hathai", "tanta-ngai")),
        ("xysmith", ("mary", "smith")), ("mxysmith", ("mary", "smith")), ("mxli", ("li", "mary")), ("smithxy", ("mary", "smith")),
        ("masmit", ("mary", "smith")), ("li", ("", "l")), ("mxysmith", ("m", "smith")),
    ])
    def test_a_word_of_an_address_written_with_no_name(self, word, name):
        assert not _written_with(word, name)

    @pytest.mark.parametrize(("text", "words", "count"), [
        ("mary.smith@example.org", ["mary", "smith"], 1), ("Mail: Mary.Smith2@Example.org, j@example.org", ["mary", "smith"], 2),
        ("{mary, john.doe,li}@example.org", ["mary", "john", "doe", "li"], 3), ("mary [@] example.org", ["mary"], 1), ("mary[@]example.org", ["mary"], 1),
        ("{mary,john} @example.org", ["mary", "john"], 2),
        ("Beno\u00eet.Ch\u00e8ze@example.org", ["benoit", "cheze"], 1), ("follow @smith.example.org", [], 0), ("mary@example", [], 0),
        ("at 3 @ 5", [], 0), ("ftaa,obaltzer,cjordang@cs.example.org", ["ftaa", "obaltzer", "cjordang"], 3),
        ("mary, john@example.org", ["john"], 1), ("mary+lists@example.org", ["mary", "lists"], 1), ("mary@example.c", [], 0),
        ("mary@example.co1", [], 0), ("12345@example.org", [], 1),
        ("office@example.org", [], 0), ("Write to contact@example.org.", [], 0), ("{mary,info}@example.org, editorial.office@example.org", ["mary"], 1),
        ("{info,mary}@example.org", ["mary"], 1),
        ("{" + ",".join(["qq"] * 64) + ",mary}@example.org", ["qq"] * 64 + ["mary"], 65),
        ("{" + "q" * 198 + "}@example.org", ["q" * 198], 1), ("{" + "q" * 199 + "}@example.org", [], 0),
        ("{" + ", ".join(["qq"] * 66) + ", mary}@example.org", [], 0),
    ])
    def test_the_addresses_of_a_line(self, text, words, count):
        assert _addresses(text) == (words, count)
