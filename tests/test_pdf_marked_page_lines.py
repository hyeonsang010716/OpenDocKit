"""What a PDF marks as no part of its content (`/Artifact`: the header and the footer of a page, its number) is a repeated
line on two pages already, wherever it stands on them: its first copy stays, the later ones are left out
(`_pdf_margins._leave_out_marked_copies`)."""

from io import BytesIO

import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert


_OPTIONS = ConvertOptions(page_markers=False)
_HEADER = "/Artifact <</Type /Pagination /Subtype /Header>> BDC"
_FOOTER = "/Artifact <</Type /Pagination /Subtype /Footer>> BDC"
_TITLE = ["Opinion of the Standing Committee", "on the bill to amend article 103", "of the Harbour Workers Act"]


def _marked(pdf: canvas.Canvas, x: float, y: float, text: str, mark: str | None = _HEADER, size: float = 10) -> None:
    """One line inside a marked-content sequence `mark`, or outside any with None."""
    pdf.setFont("Helvetica", size)
    if mark:
        pdf._code.append(mark)
    pdf.drawString(x, y, text)
    if mark:
        pdf._code.append("EMC")


def _body(pdf: canvas.Canvas, page: int, lines: int = 12, top: float = 600) -> None:
    pdf.setFont("Helvetica", 10)
    for line in range(lines):
        pdf.drawString(72, top - 14 * line, f"Sentence {page * lines + line + 1} of the text says what the committee found that day.")


def _document(draw, pages: int = 2, options: ConvertOptions = _OPTIONS, **body) -> str:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    for page in range(pages):
        draw(pdf, page)
        _body(pdf, page, **body)
        pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", options).text


def _title_over_each_page(mark: str | None = _HEADER):
    """The title of the document in the header of each page, four lines deep: below the margin and more rows than the
    two at the edge of a page."""
    def draw(pdf, page):
        _marked(pdf, 72, 760, "Harbour Assembly", mark)
        for index, line in enumerate(_TITLE):
            _marked(pdf, 72, 720 - 14 * index, line, mark)
    return draw


class TestMarkedHeaders:
    def test_a_header_below_the_margin_goes_from_the_second_page(self):
        """The title of a decree over each of its ten pages, four lines deep, stood between the two halves of the sentence
        that runs from one page to the next."""
        text = _document(_title_over_each_page(), pages=3)

        assert text.count("on the bill to amend article 103") == 1
        assert "found that day.\n\nSentence 13 of the text" in text

    def test_two_pages_are_enough(self):
        text = _document(_title_over_each_page())

        assert text.count("Opinion of the Standing Committee") == text.count("Harbour Assembly") == 1

    def test_the_same_lines_without_the_mark_stay(self):
        """Two pages prove nothing by themselves: it is the mark that says the lines are no part of the content."""
        text = _document(_title_over_each_page(None))

        assert text.count("on the bill to amend article 103") == 2

    def test_a_marked_line_on_one_page_alone_stays_where_it_is(self):
        def draw(pdf, page):
            if page == 0:
                _marked(pdf, 72, 720, "Minutes of the ninth sitting")

        text = _document(draw)

        assert text.startswith("Minutes of the ninth sitting\n\nSentence 1 ")

    @pytest.mark.parametrize("mark", ["/Artifact BMC", "/Artifact <</Type /Pagination>> BDC", _FOOTER])
    def test_an_artifact_of_any_kind_counts(self, mark):
        def draw(pdf, page):
            _marked(pdf, 72, 400, "Digitally signed under decree 82 of the year", mark)

        assert _document(draw, top=700).count("Digitally signed under decree 82") == 1

    def test_a_sequence_inside_an_artifact_is_part_of_it(self):
        """`/Artifact BDC … /Span <</ActualText …>> BDC … EMC … EMC`: the tag of the span took the place of the artifact's."""
        def draw(pdf, page):
            pdf.setFont("Helvetica", 10)
            pdf._code.append(_HEADER)
            pdf._code.append("/Span <</Lang (en)>> BDC")
            pdf.drawString(72, 400, "Quarterly bulletin of the harbour")
            pdf._code.append("EMC")
            pdf._code.append("EMC")

        assert _document(draw, top=700).count("Quarterly bulletin of the harbour") == 1

    def test_the_number_of_the_page_goes_from_every_page(self):
        def draw(pdf, page):
            _marked(pdf, 72, 150, "Form 242-052 Work status", _FOOTER)
            _marked(pdf, 400, 150, f"Page {page + 1} of 2", _FOOTER)

        text = _document(draw)

        assert "Page 1 of 2" not in text and "Page 2 of 2" not in text
        assert text.count("Form 242-052 Work status") == 1

    def test_every_copy_stays_when_repeated_lines_are_kept(self):
        text = _document(_title_over_each_page(), options=ConvertOptions(page_markers=False, remove_repeated_page_lines=False))

        assert text.count("on the bill to amend article 103") == 2


class TestTheFirstCopyStays:
    """Whole and where it stands: the lines of its page that it was."""

    def test_the_header_of_the_first_page_stays_whole(self):
        """Its words are those of the text ('the committee', 'the bill'): kept by its new words alone, as the rows of the
        margins are, a title of three lines lost the middle one."""
        def draw(pdf, page):
            _title_over_each_page()(pdf, page)
            pdf.setFont("Helvetica", 10)
            pdf.drawString(72, 640, "The standing committee read the opinion on the bill and the harbour assembly heard it.")

        assert _document(draw).startswith("Harbour Assembly\n\n" + "\n".join(_TITLE) + "\n\n")

    def test_it_is_the_heading_and_the_link_it_was(self):
        """Written apart as text, the title of a newsletter in its header was no heading any more and the link on a line
        of the header was lost."""
        def draw(pdf, page):
            _marked(pdf, 72, 760, "Harbour Orchid Society", size=22)
            _marked(pdf, 72, 735, "Growing tips of the month")
            pdf.linkURL("http://example.org/tips.htm", (72, 733, 200, 746))

        text = _document(draw)

        assert text.startswith("# Harbour Orchid Society\n\n[Growing tips of the month](http://example.org/tips.htm)")
        assert text.count("Harbour Orchid Society") == text.count("Growing tips") == text.count("example.org") == 1

    def test_a_line_without_a_word_of_letters_stays_too(self):
        """The year under a title, a tax number, a telephone number: kept by their words they went with every copy
        (an independent review, on eight real documents)."""
        lines = ["FINAL RANKING", "CUP OF THE ISLANDS", "2018", "N.I.F.: B01465046", "945 21 42 00"]

        def draw(pdf, page):
            for index, line in enumerate(lines):
                _marked(pdf, 72, 760 - 14 * index, line)

        text = _document(draw, top=640)

        # each a line of the header, in order; a line that stops short of the longest ends its paragraph
        assert text.startswith("FINAL RANKING\n\nCUP OF THE ISLANDS\n2018\n\nN.I.F.: B01465046\n\n945 21 42 00\n\n")
        assert all(text.count(line) == 1 for line in lines)

    def test_a_running_head_that_starts_on_a_later_page_stays_on_that_page(self):
        def draw(pdf, page):
            if page:
                _marked(pdf, 72, 720, "Minutes of the ninth sitting")

        text = _document(draw, pages=3)

        assert text.count("Minutes of the ninth sitting") == 1
        assert "found that day.\n\nMinutes of the ninth sitting\n\nSentence 13 of the text" in text

    def test_a_footer_stays_at_the_foot_of_the_first_page(self):
        def draw(pdf, page):
            _marked(pdf, 72, 150, "Harbour Authority Press", _FOOTER)

        text = _document(draw)

        assert text.count("Harbour Authority Press") == 1
        assert text.index("Sentence 12 of the text") < text.index("Harbour Authority Press") < text.index("Sentence 13 of the text")

    def test_a_line_that_goes_for_its_place_too_is_kept_as_it_was_before_the_marks_were_read(self):
        """On six pages the top row of the header is a repeated line by its place (`test_pdf.py::
        TestRepeatedLineKeptOnce`): it is written as that rule writes it, and the rest of the header, which stood on
        every page, once where it stands."""
        def draw(pdf, page):
            _marked(pdf, 72, 800, "Harbour Assembly Gazette")
            for index, line in enumerate(_TITLE):
                _marked(pdf, 72, 720 - 14 * index, line)

        text = _document(draw, pages=6)

        assert text.startswith("Harbour Assembly Gazette\n\n")
        assert text.count("Gazette") == text.count("of the Harbour Workers Act") == text.count(_TITLE[0]) == 1


class TestWhatIsACopy:
    def test_lines_that_differ_in_a_number_are_no_copies(self):
        """Compared without their digits, as a row in the margin is, each of these went from both pages."""
        def draw(pdf, page):
            _marked(pdf, 72, 720, f"Annex {page + 1} to decree 14")
            _marked(pdf, 72, 400, f"Total due {page + 3}00 EUR")
            _marked(pdf, 72, 380, f"Section {page + 1}")

        text = _document(draw, top=680)

        assert text.count("Annex") == text.count("Total due") == text.count("Section") == 2

    def test_rows_one_under_another_are_compared_as_one_block(self):
        """The statements of a report, each titled in its header: the title of the fourth page was two lines that each
        stood on an earlier page, and both went."""
        titles = [("Statement of Activities", "For the Year Ended June 30, 2020"),
                  ("Statement of Activities", "For the Year Ended June 30, 2019"),
                  ("Statement of Functional Expenses", "For the Year Ended June 30, 2020"),
                  ("Statement of Functional Expenses", "For the Year Ended June 30, 2019")]

        def draw(pdf, page):
            _marked(pdf, 72, 700, titles[page][0])
            _marked(pdf, 72, 686, titles[page][1])
            _marked(pdf, 72, 100, "The accompanying notes are part of this statement.", _FOOTER)

        text = _document(draw, pages=4, top=640)

        assert text.count("Statement of Activities") == text.count("Statement of Functional Expenses") == 2
        assert text.count("June 30, 2019") == 2 and text.count("The accompanying notes") == 1

    def test_a_year_under_a_title_stays_though_the_number_of_the_page_goes(self):
        """A piece is the number of its page by itself, not with its block: '2018' reads the same on both pages."""
        def draw(pdf, page):
            _marked(pdf, 72, 700, "Final ranking of the cup")
            _marked(pdf, 72, 686, "2018")
            _marked(pdf, 72, 672, f"Page {page + 1}")

        text = _document(draw, top=620)

        assert text.count("Final ranking of the cup") == text.count("2018") == 1
        assert "Page 1" not in text and "Page 2" not in text

    def test_an_amount_set_apart_from_its_label_is_no_page_number(self):
        """'300' on one page and '400' on the next do not count the pages: the two rows are no copies."""
        def draw(pdf, page):
            _marked(pdf, 72, 660, "Total due in euro")
            _marked(pdf, 400, 660, f"{page + 3}00")

        text = _document(draw, top=600)

        assert text.count("Total due in euro") == 2 and "300" in text and "400" in text

    @pytest.mark.parametrize("numbers", [["2018/01", "2018/02", "2018/03"], ["25.05.2021 | Seite 1", "25.05.2021 | Seite 2", "25.05.2021 | Seite 3"],
                                         ["41", "43", "44"]])
    def test_the_number_of_a_page_is_any_of_its_numbers_that_counts_on(self, numbers):
        """A sheet number after its year, a page after its date, and pages numbered with a gap."""
        def draw(pdf, page):
            _marked(pdf, 72, 660, "Minutes of the council")
            _marked(pdf, 400, 660, numbers[page])

        text = _document(draw, pages=3, top=600)

        assert text.count("Minutes of the council") == 1
        assert not any(number in text for number in numbers)

    def test_numbers_that_start_again_with_a_second_part_count_on(self):
        def draw(pdf, page):
            _marked(pdf, 72, 660, "Form of the harbour office")
            _marked(pdf, 400, 660, f"Page {page % 3 + 1}/3")

        text = _document(draw, pages=6, top=600)

        assert text.count("Form of the harbour office") == 1 and "Page" not in text

    def test_numbers_marked_along_a_chart_are_no_page_numbers(self):
        """Each stood on both pages beside others and went as the number of its page."""
        ticks = [["52", "68", "78"], ["53", "69", "79"]]

        def draw(pdf, page):
            for index, tick in enumerate(ticks[page]):
                _marked(pdf, 72, 760 - 150 * index, tick)

        lines = _document(draw, top=250).split("\n")

        assert all(tick in lines for page in ticks for tick in page)

    def test_the_slides_of_a_handout_two_a_page_are_numbered_one_by_one(self):
        def draw(pdf, page):
            for index, y in enumerate((700, 380)):
                _marked(pdf, 72, y, "Planet 2021, Lars Mikkelsen")
                _marked(pdf, 400, y, str(51 + page * 2 + index))

        text = _document(draw, lines=8, top=640)

        assert text.count("Planet 2021, Lars Mikkelsen") == 2
        assert not any(f"\n{number}" in text or f" {number}\n" in text for number in range(51, 55))

    def test_copies_that_lead_to_two_addresses_both_stay(self):
        def draw(pdf, page):
            _marked(pdf, 72, 300, "Visit the harbour site", _FOOTER)
            pdf.linkURL(f"http://example.org/site{page}", (72, 298, 200, 311))

        text = _document(draw, top=700)

        assert "http://example.org/site0" in text and "http://example.org/site1" in text

    def test_rows_far_from_each_other_are_blocks_of_their_own(self):
        """More than a line apart: the name over each page is a copy though the line under it differs."""
        def draw(pdf, page):
            _marked(pdf, 72, 700, "Harbour Assembly of the northern quay")
            _marked(pdf, 72, 675, ["Minutes of the session of March", "Minutes of the session of April"][page])

        text = _document(draw, top=620)

        assert text.count("Harbour Assembly of the northern quay") == 1 and text.count("Minutes of the session") == 2

    def test_a_block_twice_on_each_page_stays_twice_on_the_first(self):
        def draw(pdf, page):
            _marked(pdf, 72, 720, "Draft of the house rules")
            _marked(pdf, 72, 380, "Draft of the house rules")

        text = _document(draw, lines=8, top=640)

        assert text.count("Draft of the house rules") == 2
        assert text.rindex("Draft of the house rules") < text.index("Sentence 9 ")

    def test_a_line_only_part_of_which_is_marked_stays(self):
        def draw(pdf, page):
            _marked(pdf, 72, 400, "Signed by the master")
            pdf.drawString(72 + pdf.stringWidth("Signed by the master", "Helvetica", 10), 400, " of the vessel")

        assert _document(draw, top=700).count("Signed by the master of the vessel") == 2

    def test_a_marked_label_beside_a_value_that_is_not_marked_stays(self):
        """The labels of a form set as artifacts, its values as content: the second page read its values without them."""
        def draw(pdf, page):
            _marked(pdf, 72, 400, "Name of the applicant")
            pdf.drawString(300, 400, ["Alice Johnson of Rotterdam", "Bob Stone of Hamburg"][page])

        assert _document(draw, top=700).count("Name of the applicant") == 2

    def test_a_marked_label_beside_the_same_value_on_both_pages_stays_too(self):
        """A row is the furniture of its page only when every piece of it is marked."""
        def draw(pdf, page):
            _marked(pdf, 72, 400, "Name of the vessel")
            pdf.drawString(300, 400, "Aurora of Rotterdam")

        text = _document(draw, top=700)

        assert text.count("Name of the vessel") == text.count("Aurora of Rotterdam") == 2

    def test_every_row_of_the_same_text_on_a_page_goes(self):
        """Four marked rows of one text on each page: only the last went."""
        def draw(pdf, page):
            for index in range(4):
                _marked(pdf, 72, 400 - 14 * index, "Draft of the house rules")

        assert _document(draw, top=700).count("Draft of the house rules") == 4

    def test_a_row_of_two_lines_side_by_side_goes_as_one(self):
        """The two are joined into one line of their row (`_pdf_row_joins`): it is left out when both are."""
        def draw(pdf, page):
            _marked(pdf, 72, 400, "Harbour Authority", _FOOTER)
            _marked(pdf, 180, 400, "Annual report of the year", _FOOTER)

        text = _document(draw, top=700)

        assert text.count("Harbour Authority") == text.count("Annual report of the year") == 1


class TestPagesNotBelieved:
    def test_a_document_marked_as_a_whole_keeps_every_line(self):
        """A program that tags nothing wraps the content of each page in one artifact: the labels of a form that stand on
        both pages are no headers."""
        def draw(pdf, page):
            pdf._code.append("/Artifact BMC")
            pdf.setFont("Helvetica", 10)
            pdf.drawString(72, 700, "Name of the applicant and of the vessel")
            pdf.drawString(72, 600, f"Entry {page + 1} was signed at the harbour office")
            pdf._code.append("EMC")

        text = _document(draw, lines=0)

        assert text.count("Name of the applicant and of the vessel") == 2

    def test_a_cover_of_little_but_its_letterhead_keeps_it_and_the_next_page_does_not_write_it_again(self):
        def draw(pdf, page):
            for index, line in enumerate(["Harbour Audit Partners", "51 Quay Road, Grenoble", "Telephone 04 76 90 80 80"]):
                _marked(pdf, 72, 760 - 14 * index, line)

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer)
        draw(pdf, 0)
        pdf.setFont("Helvetica", 10)
        pdf.drawString(72, 500, "Special report")
        pdf.showPage()
        for page in (1, 2):
            draw(pdf, page)
            _body(pdf, page)
            pdf.showPage()
        pdf.save()
        text = convert(buffer.getvalue(), "a.pdf", _OPTIONS).text

        assert text.count("51 Quay Road, Grenoble") == 1
        assert text.index("51 Quay Road, Grenoble") < text.index("Special report")


    def test_a_page_not_believed_holds_the_first_copy_all_the_same(self):
        """The letterhead in the middle of a cover that holds little else stays there, and the page after it, which is
        believed, does not write it again."""
        def draw(pdf, page):
            _marked(pdf, 72, 500, "Harbour Audit Partners of Grenoble")

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer)
        draw(pdf, 0)
        pdf.setFont("Helvetica", 10)
        pdf.drawString(72, 300, "Special report")
        pdf.showPage()
        draw(pdf, 1)
        _body(pdf, 1, top=460)
        pdf.showPage()
        pdf.save()
        text = convert(buffer.getvalue(), "a.pdf", _OPTIONS).text

        assert text.count("Harbour Audit Partners of Grenoble") == 1
        assert text.index("Harbour Audit Partners of Grenoble") < text.index("Special report")


class TestTheLimitCountsNoMarkedLine:
    def test_marked_rows_in_the_margins_do_not_change_what_is_counted(self):
        """Long marked rows at the top and the foot made the marked lines the greater part of each page as it was read:
        the marked rows in its middle were counted, and went all the same once the rule of the margins had taken the
        others. A text under its limit was cut at the eighteenth of twenty pages."""
        def draw(pdf, page):
            for index in range(2):
                long = f"line {index} of the gazette of the harbour assembly for the month of March printed by the office of the quay"
                _marked(pdf, 40, 825 - 10 * index, f"Top {long}", size=7)
                _marked(pdf, 40, 22 - 10 * index, f"Foot {long}", _FOOTER, size=7)
            for index in range(8):
                _marked(pdf, 72, 700 - 14 * index, f"Standing notice {index} of the office to readers")

        def result(limit):
            buffer = BytesIO()
            pdf = canvas.Canvas(buffer)
            for page in range(8):
                draw(pdf, page)
                _body(pdf, page, lines=10, top=500)
                pdf.showPage()
            pdf.save()
            return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False, max_chars=limit))

        whole = result(None).text

        assert whole.count("Standing notice 0") == 1
        assert not result(len(whole)).exceeded
        assert result(len(whole)).text == whole


    def test_a_document_under_the_limit_is_not_stopped_for_headers_that_go(self):
        """`exceeded` is 'the characters of the whole conversion are over the limit': the header of each page, which goes
        from all but the first, is not counted while the pages are read (`pdf._countable_chars`)."""
        whole = _document(_title_over_each_page(), pages=6)
        size = len(whole)

        def result(limit):
            buffer = BytesIO()
            pdf = canvas.Canvas(buffer)
            for page in range(6):
                _title_over_each_page()(pdf, page)
                _body(pdf, page)
                pdf.showPage()
            pdf.save()
            return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False, max_chars=limit))

        assert not result(size).exceeded
        assert result(size).text == whole
        assert result(size - 1).exceeded


class TestThePageIsReadAsItWas:
    """A marked line that goes is left out when its page is written, not before the page is read: the columns, the tables
    and the headings are those of the page with it."""

    @staticmethod
    def _two_columns(mark: str | None) -> str:
        """Two columns that end at one height, and under the left one a short line and a paragraph that close it, down
        to the footer set beside them at the right: without the footer nothing of the right column is below them, and
        they are text under both columns."""
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer)
        for page in range(2):
            pdf.setFont("Helvetica", 9)
            for line in range(29):
                pdf.drawString(60, 760 - 12 * line, f"Left {page}.{line} of the column says what the right to be heard is and")
                pdf.drawString(320, 760 - 12 * line, f"Right {page}.{line} of the column names the offices that answer it")
            pdf.drawString(60, 395, f"Right {page} to be limited")
            for line in range(32, 37):
                pdf.drawString(60, 760 - 12 * line, f"Close {page}.{line} of the column says what the right to be heard is")
            _marked(pdf, 480, 300, "V1.1 - Info13 (GGST)", mark, size=8)
            pdf.showPage()
        pdf.save()
        return convert(buffer.getvalue(), "a.pdf", _OPTIONS).text

    def test_the_end_of_a_left_column_beside_the_footer_is_read_before_the_right_column(self):
        with_footer, without = self._two_columns(None), self._two_columns(_FOOTER)

        assert with_footer.count("V1.1 - Info13 (GGST)") == 2 and without.count("V1.1 - Info13 (GGST)") == 1
        assert without.index("Right 0 to be limited") < without.index("Right 0.0 of the column")
        assert ([line for line in without.splitlines() if "Info13" not in line and line]
                == [line for line in with_footer.splitlines() if "Info13" not in line and line])

    def test_a_page_whose_text_is_in_a_ruled_table_is_believed(self):
        """Its lines outside the table are the header alone: counted against the lines, the header was the whole page and
        stayed, each of its lines a heading."""
        def draw(pdf, page):
            _marked(pdf, 72, 780, "Version 2021-02-08 DGAPA-001 REV2")
            pdf.grid([72, 250, 520], [740 - 30 * row for row in range(8)])
            pdf.setFont("Helvetica", 10)
            for row in range(7):
                pdf.drawString(78, 722 - 30 * row, f"Measure {page}.{row} of the plan")
                pdf.drawString(256, 722 - 30 * row, "Open to the visitors of each ward on every day")

        text = _document(draw, lines=0)

        assert text.count("Version 2021-02-08 DGAPA-001 REV2") == 1
        assert "#" not in text


class TestCopiesTheMarginRuleTook:
    def test_the_first_copy_it_left_stays(self):
        """A certificate of seven pages: the name in its header went from five by its place, and stood lower on two. The
        rule of the margins writes a first copy only for words the text left does not hold, and those two held them:
        left out both, the name was nowhere."""
        def draw(pdf, page):
            if page in (2, 3):
                pdf.setFont("Helvetica", 10)
                pdf.drawString(72, 800, f"Batch record {page} of the harbour laboratory")
                pdf.drawString(72, 786, f"Sample register {page} of the same laboratory")
            _marked(pdf, 72, 760, "CERTIFICATE OF ANALYSIS")

        text = _document(draw, pages=6)

        assert text.count("CERTIFICATE OF ANALYSIS") == 1
