"""Page numbers a PDF keeps outside its margins (`_pdf_margins._remove_counted_page_numbers`) and page counts written in
other languages (`_PAGE_COUNT_WORDS`)."""
from io import BytesIO

import pytest
from reportlab.pdfgen import canvas

from opendockit import convert
from opendockit.extractors._pdf_margins import _number_of_the_page


BODY = ["The committee met on the first Monday of the month and heard the report of the treasurer,",
        "who set out the income of the quarter and the costs that had been met from the reserve.",
        "A member asked whether the reserve would last the year, and was told that it would."]


def _document(pages: int, draw) -> str:
    """The text of a PDF of `pages` pages of body text, each finished by `draw(pdf, number)`."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842))
    for number in range(1, pages + 1):
        pdf.setFont("Helvetica", 10)
        for index, line in enumerate(BODY * 6):
            pdf.drawString(72, 760 - index * 14, f"{line} ({number}.{index})")
        draw(pdf, number)
        pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf").text


def _footer_of_three_lines(text):
    """A page count over two more lines of a footer: at 86% of the page height, outside the margin and not one of the last
    two rows of the page."""
    def draw(pdf, number):
        pdf.setFont("Helvetica", 8)
        pdf.drawString(72, 118, text(number))
        pdf.drawString(72, 60, "The life science business of the company operates under another name in the United States.")
        pdf.drawString(72, 50, "Registered office: 1 Harbour Road. This sheet replaces every earlier one.")
    return draw


class TestPageNumbersThatCount:
    @pytest.mark.parametrize("text", [lambda n: f"Page {n} of 6", lambda n: f"Page {n}/6", lambda n: f"- {n} -", lambda n: str(n),
                                      lambda n: f"Page {n + 11} of 30"],
                             ids=["page n of m", "page n/m", "dashes", "bare", "counting from 12"])
    def test_a_number_that_counts_with_the_pages_at_one_height_goes(self, text):
        """'Page 2 of 9' over a three-line footer stayed on every page: it is outside the margin band, where a piece is
        compared down to its digits."""
        out = _document(6, _footer_of_three_lines(text))

        assert not any(line.strip() == text(number) for number in range(1, 7) for line in out.split("\n"))
        assert out.count("The committee met") == 36

    @pytest.mark.parametrize("text", [lambda n: str(n), lambda n: f"{n}/6", lambda n: f"({n})", lambda n: str(2018 + n)],
                             ids=["a title", "a step", "a field", "a year"])
    def test_a_number_in_the_middle_of_the_page_stays(self, text):
        """The title of a chart, a step '3/6', the number of a form field, the year of an annual page: each alone in its row
        in the middle of pages that count with it. Only the two ends of a page hold its number."""
        def draw(pdf, number):
            pdf.setFont("Helvetica", 10)
            pdf.drawString(72, 380, text(number))
            pdf.drawString(72, 360, f"The figures of the part of the report that follows, as they stood in part {number * 7}.")

        out = _document(6, draw)

        assert all(text(number) in out.split("\n") for number in range(1, 7))

    def test_a_number_at_the_size_of_a_heading_stays(self):
        """11.5pt over a 10pt body is a heading by its size, and no page number."""
        def draw(pdf, number):
            pdf.setFont("Helvetica", 11.5)
            pdf.drawString(72, 118, str(2018 + number))
            pdf.setFont("Helvetica", 10)
            pdf.drawString(72, 60, f"Closing note of the year, as agreed by the committee in session {number * 3}.")
            pdf.drawString(72, 46, f"Filed with the papers of the session numbered {number * 5} in the register.")

        out = _document(6, draw)

        assert all(any(line.lstrip("# ").strip() == str(2018 + number) for line in out.split("\n")) for number in range(1, 7))

    def test_half_of_the_pages_is_enough_and_less_is_not(self):
        on_six = _document(12, _footer_of_three_lines(lambda n: f"Page {n} of 12" if n % 2 == 0 else "Minutes of the board"))
        on_five = _document(12, _footer_of_three_lines(lambda n: f"Page {n} of 12" if n in (2, 4, 6, 8, 10) else f"Minutes, part {n * 7}"))

        assert "Page 4 of 12" not in on_six and all(f"Page {number} of 12" in on_five for number in (2, 4, 6, 8, 10))

    def test_a_page_number_with_a_running_line_far_to_its_left_goes(self):
        def draw(pdf, number):
            pdf.setFont("Helvetica", 8)
            pdf.drawString(72, 118, f"Report of the treasurer for district {['north', 'south', 'east', 'west', 'upper', 'lower'][number - 1]}")
            pdf.drawRightString(520, 118, f"Page {number} of 6")
            pdf.drawString(72, 60, "The life science business of the company operates under another name in the United States.")
            pdf.drawString(72, 50, "Registered office: 1 Harbour Road. This sheet replaces every earlier one.")

        out = _document(6, draw)

        assert not any(f"Page {number} of 6" in out for number in range(1, 7)) and out.count("Report of the treasurer") == 6

    def test_a_count_with_its_total_first_stays(self):
        out = _document(6, _footer_of_three_lines(lambda n: f"6 / {n}"))

        assert all(f"6 / {number}" in out for number in range(1, 7))

    def test_on_fewer_than_four_pages_it_stays(self):
        out = _document(3, _footer_of_three_lines(lambda n: f"Page {n} of 3"))

        assert all(f"Page {number} of 3" in out for number in (1, 2, 3))

    def test_a_number_that_does_not_count_stays(self):
        """The same number on every page, and numbers that count by tens: neither is the number of its page."""
        out = _document(6, _footer_of_three_lines(lambda n: "Form 12"))
        tens = _document(6, _footer_of_three_lines(lambda n: str(n * 10)))

        assert out.count("Form 12") >= 1 and all(str(number * 10) in tens.split("\n") for number in range(1, 7))

    def test_the_items_of_a_list_numbered_anew_on_every_page_stay(self):
        """Item 3 stands on page 3 as on every page, a line further down than item 2: not at one height."""
        def draw(pdf, number):
            pdf.setFont("Helvetica", 10)
            for item in range(1, 7):
                pdf.drawString(72, 200 - item * 28, str(item))
                pdf.drawString(72, 186 - item * 28, f"A point of the agenda of meeting {number}, set under its number.")

        out = _document(6, draw)

        assert all(out.split("\n").count(str(item)) == 6 for item in range(1, 7))

    def test_a_chapter_number_set_large_stays(self):
        def draw(pdf, number):
            pdf.setFont("Helvetica-Bold", 20)
            pdf.drawString(72, 118, str(number))

        out = _document(6, draw)

        assert all(any(line.lstrip("# ").strip() == str(number) for line in out.split("\n")) for number in range(1, 7))

    def test_a_number_beside_text_to_its_right_stays(self):
        """A number right before its text is the number of an item, whatever it counts with."""
        rooms = ["north", "south", "east", "west", "upper", "lower"]

        def draw(pdf, number):
            pdf.setFont("Helvetica", 10)
            pdf.drawString(72, 118, str(number))
            pdf.drawString(100, 118, f"Minutes of the meeting held in the {rooms[number - 1]} room.")
            pdf.drawString(72, 60, f"Signed by the chair of the {rooms[number - 1]} committee on the day of the meeting.")
            pdf.drawString(72, 46, f"Filed under the name of the {rooms[number - 1]} room in the register of minutes.")

        out = _document(6, draw)

        lines = out.split("\n")
        assert all(str(number) in lines for number in range(1, 7)) and out.count("Minutes of the meeting held") == 6


# Past the margins, where a line is compared with its numbers, and in the band where page numbers stand
_FOOT, _HEAD = 100, 732


def _with_line(pages: int, draw) -> str:
    """The text of a PDF whose body stands between `_FOOT` and `_HEAD`."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842))
    for number in range(1, pages + 1):
        pdf.setFont("Helvetica", 10)
        for index, line in enumerate(BODY * 6):
            pdf.drawString(72, 640 - index * 14, f"{line} ({number}.{index})")
        draw(pdf, number)
        pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf").text


def _line_at(height, *pieces, size=8):
    """A line at `height` of each page, its pieces (x, text of the page) in one row."""
    def draw(pdf, number):
        pdf.setFont("Helvetica", size)
        for x, text in pieces:
            pdf.drawString(x, height, text(number))
    return draw


class TestRunningLinesThatCount:
    """A line with words and the number of the page in one piece: `_pdf_margins._remove_counted_running_lines`."""

    @pytest.mark.parametrize("text", [
        lambda n: f"The committee - {n} / 6", lambda n: f"The committee | Page {n} of 6", lambda n: f"Seite {n} von 6 | The committee",
        lambda n: f"The committee, page {n}", lambda n: f"The committee (p. {n})", lambda n: f"The committee - {n + 11} / 30"])
    def test_a_line_that_names_the_number_goes(self, text):
        out = _with_line(6, _line_at(_FOOT, (72, text)))

        assert not any(text(number) in out for number in range(1, 7))
        assert out.count("The committee met") == 36

    def test_it_goes_at_the_size_of_a_heading_at_the_foot(self):
        out = _with_line(6, _line_at(_FOOT, (72, lambda n: f"The committee - {n} of 6"), size=16))

        assert "of 6" not in out

    def test_words_found_nowhere_else_stay_once(self):
        out = _with_line(6, _line_at(_FOOT, (72, lambda n: f"Ledger Harbourside - {n} / 6")))

        assert out.count("Harbourside") == 1 and out.count("Ledger") == 1

    @pytest.mark.parametrize("height", [_FOOT, _HEAD], ids=["foot", "head"])
    @pytest.mark.parametrize("text", [
        lambda n: f"Task {n}", lambda n: f"Question {n} of 6", lambda n: f"Clause text of page {n}.", lambda n: f"Continued on page {n + 1}",
        lambda n: f"Certificate No. {n}", lambda n: f"Volume - {n}", lambda n: f"Page {n} shows the plan of the house",
        lambda n: f"Amount due - ${n} / 6", lambda n: f"Lot A-{n} / 6", lambda n: f"Due | {n} / 5 / 2021"])
    def test_words_the_number_belongs_to_stay(self, text, height):
        """Titles, sentences and values count with the pages as well."""
        out = _with_line(6, _line_at(height, (72, text), size=10))

        assert all(text(number) in out for number in range(1, 7))

    def test_a_total_alone_says_nothing_at_the_head(self):
        text = lambda n: f"Reading exercise - {n} / 6"  # noqa: E731
        out = _with_line(6, _line_at(_HEAD, (72, text), size=10))

        assert all(text(number) in out for number in range(1, 7))

    def test_a_title_with_the_word_stays(self):
        out = _with_line(6, _line_at(_HEAD, (72, lambda n: f"Design | Page {n}"), size=20))

        assert all(f"Design | Page {number}" in out for number in range(1, 7))

    def test_a_number_that_does_not_count_stays(self):
        out = _with_line(6, _line_at(_FOOT, (72, lambda n: f"See the plan, page {[4, 9, 2, 7, 5, 1][n - 1]}")))

        assert out.count("See the plan, page") == 6

    def test_on_less_than_half_of_the_pages_it_stays(self):
        def draw(pdf, number):
            if number <= 4:
                _line_at(_FOOT, (72, lambda n: f"The committee | Page {n}"))(pdf, number)

        assert _with_line(10, draw).count("The committee | Page") == 4

    def test_at_another_height_on_each_page_it_stays(self):
        out = _with_line(6, lambda pdf, number: _line_at((86, 104, 122)[number % 3], (72, lambda n: f"The committee | Page {n}"))(pdf, number))

        assert out.count("The committee | Page") == 6


class TestTheNumberOfThePageInALine:
    @pytest.mark.parametrize(("text", "number"), [
        ("First - CONSO2017 - 44 / 46", "44"), ("First - CONSO2017 - 44 /", "44"), ("14 of 14", "14"), ("- 15 von 20", None),
        ("Question 3 of 20", None), ("Total - 3 of 2", None), ("Task 6", None), ("RAG-38", None), ("Due | 3 / 5 / 2020", None)])
    def test_the_number_of_all_pages_names_it_in_the_last_row(self, text, number):
        found = _number_of_the_page(text, last=True)

        assert (text[found[0]:found[1]] if found else None) == number
        assert _number_of_the_page(text, last=False) is None

    @pytest.mark.parametrize(("text", "number", "certain"), [
        ("2021年4月27日  2/5 ページ", "2", True), ("Gestiona | Página 11 de 12", "11", True), ("Pletronics Inc.  Pg 6", "6", False),
        ("PAGE 12, June 21, 2018", "12", False), ("3쪽의 1번째 문장", None, False), ("Clause text of page 5.", None, False),
        ("p. 12-14", None, False), ("Version 1.2 page 3", None, False)])
    def test_a_word_for_the_page_names_it_anywhere(self, text, number, certain):
        found = _number_of_the_page(text, last=False)

        assert (text[found[0]:found[1]] if found else None) == number
        assert found is None or found[2] is certain


class TestPageCountsInOtherLanguages:
    @pytest.mark.parametrize("count", [lambda n: f"Seite {n}/6", lambda n: f"Página {n} de 6", lambda n: f"Pagina {n} di 6",
                                       lambda n: f"Sida {n} av 6", lambda n: f"Blz. {n} van 6", lambda n: f"Page {n} sur 6", lambda n: f"Seite {n} von 6"],
                             ids=["German", "Spanish", "Italian", "Swedish", "Dutch", "French", "German von"])
    def test_a_page_count_beside_the_line_of_a_footer_goes_with_it(self, count):
        """'Auftrag: 89239 - Durchlauf: 1' and 'Seite 2/6' at the foot of every page of a questionnaire: with 'Seite' no
        page word the two pieces differed from page to page and stayed."""
        def draw(pdf, number):
            pdf.setFont("Helvetica", 8)
            pdf.drawString(72, 30, "Auftrag: 89239 - Durchlauf: 1 - Check: 4")
            pdf.drawRightString(520, 30, count(number))

        out = _document(6, draw)

        assert out.count("Auftrag: 89239") <= 1 and not any(count(number) in out for number in range(2, 7))

    @pytest.mark.parametrize(("text", "count"), [
        ("3 de 10", True), ("3 von 10", True), ("3 sur 10", True), ("3 di 10", True), ("3 van 10", True), ("3 av 10", True),
        ("Página 3 de 10", True), ("Seite 3", True), ("Pagina 3", True), ("Blz. 3", True),
        ("de 5", False), ("Di 12", False), ("Di 12.03.2024", False), ("van 2020", False), ("von 2020", False), ("AV 3", False),
        ("Sur 5", False), ("12 de 2020", False), ("3 de 2024", False), ("7 de 5", False), ("Side 2", False),
        ("3 van 10 stuks", False), ("Calle 12 de Mayo", False)])
    def test_a_word_for_of_names_a_count_only_between_two_numbers(self, text, count):
        """'de', 'di', 'van', 'von', 'sur' and 'av' are words of dates and values too: 'Di 12' is a Tuesday. Each names a
        page count only between the number of a page and a total no smaller, of three digits at most."""
        from opendockit.extractors._pdf_margins import _is_page_count

        assert _is_page_count(text) is count

    def test_dates_beside_a_running_line_stay(self):
        """A weekly report with its date at the foot of every page: counted like 'of', 'Di' took the dates out."""
        days = ["Di 05.03.2024", "Di 12.03.2024", "Di 19.03.2024", "Di 26.03.2024", "Di 02.04.2024", "Di 09.04.2024"]

        def draw(pdf, number):
            pdf.setFont("Helvetica", 8)
            pdf.drawString(72, 30, f"Wochenbericht Hafen, Ausgabe fuer {['Nord', 'Sued', 'Ost', 'West', 'Mitte', 'Aussen'][number - 1]}")
            pdf.drawRightString(520, 30, days[number - 1])

        out = _document(6, draw)

        assert all(day in out for day in days)
