"""Words a line break divided with a hyphen (`_pdf_paragraphs._hyphenated_word`): joined where the document itself writes
the word a second time, or where its other words say that the halves are one (`_Words.divides`), and left as the page has
them where it says neither."""

from io import BytesIO

import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert
from tests.test_pdf import _raw_pdf


_PLAIN = ConvertOptions(page_markers=False)


def _text(*lines: str, link: tuple[float, float, float, float, str] | None = None) -> str:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.setFont("Helvetica", 10)
    for index, line in enumerate(lines):
        pdf.drawString(72, 760 - 14 * index, line)
    if link:
        pdf.linkURL(link[4], link[:4])
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", _PLAIN).text


class TestDividedWords:
    def test_a_word_the_document_writes_whole_elsewhere_is_joined(self):
        text = _text("The committee asked how the implemen-",
                     "tation of the plan would be paid for and",
                     "when the implementation would start.")

        assert text == ("The committee asked how the implementation of the plan would be paid for and\n"
                        "when the implementation would start.")

    def test_a_compound_the_document_writes_with_its_hyphen_keeps_it(self):
        text = _text("The fund is meant for the long-",
                     "term care of the harbour, and every",
                     "long-term plan is read by the board.")

        assert text.startswith("The fund is meant for the long-term care of the harbour, and every\n")

    @pytest.mark.parametrize(("above", "below"), [
        ("The report describes the inter-", "nal rules of the harbour board."),  # written nowhere else
        ("The talks were held by the Anglo-", "Saxon league in spring."),  # a capital starts a name
        ("The price rose in the years 2010-", "2015 and fell after that."),  # no word
        ("He gave the answer, which was no -", "more than a word, to the board."),  # a dash set apart
    ])
    def test_what_the_document_does_not_prove_stays_as_the_page_has_it(self, above, below):
        assert _text(above, below, "The board met again in the autumn.").startswith(f"{above}\n{below}")

    def test_a_word_written_both_ways_stays_as_the_page_has_it(self):
        text = _text("The curve is non-", "linear in the first test, nonlinear", "in the second and non-linear in the third.")

        assert text.startswith("The curve is non-\nlinear in the first test")

    def test_the_half_of_another_divided_word_proves_nothing(self):
        """'inter-' at the end of one line is no word 'inter' that a second 'in-' / 'ter' could be joined to."""
        text = _text("The board wrote down its inter-", "nal rules, and the clerk wrote in-", "ter alia the dates of each sitting.")

        assert "in-\nter alia" in text

    def test_the_last_part_of_a_longer_compound_is_joined_to_its_rest(self):
        text = _text("The shop sells mass-pro-", "duced cloth, which is produced", "in the mills of the north.")

        assert text.startswith("The shop sells mass-produced cloth, which is produced\n")

    def test_a_heading_over_two_lines_is_joined_too(self):
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer)
        pdf.setFont("Helvetica-Bold", 20)
        pdf.drawString(72, 760, "Plan for the implemen-")
        pdf.drawString(72, 736, "tation of the reform")
        pdf.setFont("Helvetica", 10)
        for index in range(6):
            pdf.drawString(72, 690 - 14 * index, "The implementation is described in the lines of this page, one after another.")
        pdf.save()

        assert convert(buffer.getvalue(), "a.pdf", _PLAIN).text.startswith("# Plan for the implementation of the reform\n")


class TestWordsWrittenOnce:
    """A divided word the document writes nowhere else (`_Words.divides`): the halves are no words of the document, and
    the letters across the break stand in other words of it."""

    def test_two_halves_that_are_no_words_are_joined_when_the_letters_across_the_break_are_seen(self):
        text = _text("The committee asked how the implemen-", "tation of the plan would be paid for", "after the presentation in spring.")

        assert text.startswith("The committee asked how the implementation of the plan would be paid for\n")

    def test_they_stay_apart_when_no_other_word_holds_those_letters(self):
        text = _text("The committee asked how the implemen-", "tation of the plan would be paid for", "after the talks in spring.")

        assert text.startswith("The committee asked how the implemen-\ntation of the plan")

    def test_the_half_the_next_line_starts_with_is_no_word_of_the_document(self):
        """'instrument' holds one of the three ('umen'), which is enough only where 'ments' is no word."""
        text = _text("The clerk keeps the docu-", "ments of the board beside the", "instrument in the hall.")

        assert text.startswith("The clerk keeps the documents of the board beside the\n")

    def test_one_half_that_is_a_word_needs_two_of_the_three(self):
        lines = ("The board could not under-", "stand the plan it held under the desk")

        assert _text(*lines, "in a thunderstorm.").startswith("The board could not understand the plan")  # 'ders', 'erst'
        assert _text(*lines, "on the first day.").startswith("The board could not under-\nstand the plan")  # neither
        assert _text(*lines, "of the elders.").startswith("The board could not under-\nstand the plan")  # 'ders' alone

    def test_a_half_that_stands_beside_a_hyphen_elsewhere_is_part_of_a_compound(self):
        text = _text("The model is trained with the cross-", "entropy of the essential parts, and", "the cross-section is presented to those who possess it.")

        assert "cross-\nentropy" in text

    def test_two_words_of_the_document_stay_a_compound(self):
        text = _text("The fund is meant for the long-", "term care of the harbour. The term is", "long, and the congterm is not.")

        assert text.startswith("The fund is meant for the long-\nterm care")


    def test_two_letters_that_are_a_word_may_start_a_divided_one(self):
        """'re' stands beside a hyphen elsewhere, and still 're-' / 'sults' is one word."""
        text = _text("The board read the re-", "sults of the vote. They presume", "that re is a prefix, as in re-open.")

        assert text.startswith("The board read the results of the vote.")

    def test_a_second_half_that_stands_beside_a_hyphen_elsewhere_is_part_of_a_compound(self):
        lines = ("The curve is of the scalo-", "free kind. It is free of the loofr", "and of the alofre, says the")

        assert _text(*lines, "report.").startswith("The curve is of the scalofree kind.")
        assert _text(*lines, "cost-free report.").startswith("The curve is of the scalo-\nfree kind.")

    def test_a_word_said_twice_keeps_its_hyphen(self):
        text = _text("They danced the cha-", "cha in the hall, and the chach and", "the hacha and the achac were seen.")

        assert text.startswith("They danced the cha-\ncha in the hall")


class TestHyphensThatAreTheTextsOwn:
    """Nothing is guessed of these (`_keeps_its_hyphen`), whatever letters the other words of the document hold."""

    @pytest.mark.parametrize("lines", [
        ("Das Amt ist f\u00fcr die Kinder-", "und Jugendhilfe zust\u00e4ndig und legt die", "F\u00f6rderung auf dieser Grundlage fest."),
        ("The report compares short-", "and long-term loans, and an important", "standard is set for the banks and funds."),
        ("The file is at https://example.org/annual-", "report-files/index.html and was reported", "in the manual. A valrep is an alrep."),
        ("Write it to the file annual-", "report.txt and say it was reported", "in the manual. A valrep is an alrep."),
        ("Run the program with --annual-", "report and see what was reported", "in the manual. A valrep is an alrep."),
        ("Write to anna.annual-", "report at the office, as reported", "in the manual. A valrep is an alrep."),
        ("The clerk keeps the list up-to-", "date and sends it today to the members", "of the board, who read it."),
        ("The house of the mother-in-", "law of the clerk is sold to a", "buyer who came from Finland."),
        ("They drew the multi-award-", "winning plan. The award is a wardwinn", "or an ardwin, or a dwinn."),
        ("The office labels every picture that is AI-", "generated, and explains what artificial", "intelligence did in the making of it."),
    ])
    def test_the_hyphen_stays_as_the_page_has_it(self, lines):
        assert _text(*lines).startswith("\n".join(lines[:2]))

    def test_a_piece_of_a_compound_that_is_no_word_is_joined(self):
        text = _text("The plan is price-depres-", "sing for all, and an expression", "of the pressing need.")

        assert text.startswith("The plan is price-depressing for all")


class TestLinksOfAJoinedLine:
    def test_a_link_on_the_line_whose_hyphen_went_is_still_written(self):
        text = _text("See the harbour site for the implemen-",
                     "tation of the plan; the implementation",
                     "starts in spring.", link=(72, 756, 105, 770, "https://example.org/harbour"))

        assert "](https://example.org/harbour)" in text
        assert "implementation of the plan" in text


class TestPagesReadWithoutTheirStructure:
    """The pages past the time budget are read with pdfium, which writes U+FFFE (U+0002 before) for the hyphen a line ends in and goes on with
    the next line: every divided word of the later pages of a long book was cut in two by a character nobody sees."""

    @staticmethod
    def _second_page(*lines: str) -> str:
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer)
        for page in (["A page read as usual."], lines):
            pdf.setFont("Helvetica", 10)
            for index, line in enumerate(page):
                pdf.drawString(72, 760 - 14 * index, line)
            pdf.showPage()
        pdf.save()
        result = convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False, pdf_time_budget=0))
        assert any("simple extraction" in warning for warning in result.warnings)
        return result.text

    def test_a_divided_word_is_read_as_on_any_page(self):
        text = self._second_page("The committee asked how the implemen-", "tation of the plan would be paid for and",
                                 "when the implementation would start.")

        assert "how the implementation of the plan" in text

    def test_a_hyphen_the_document_does_not_prove_to_be_the_lines_stays(self):
        text = self._second_page("The fund pays for the long-", "term care of the harbour.")

        assert "the long-\nterm care" in text

    def test_a_glyph_without_unicode_is_no_hyphen(self):
        """pdfium writes the same mark for a glyph its font maps to U+0000, as for the ligature of a paper: 'Insufficient' was
        cut in two behind a hyphen the page does not have."""
        cmap = (b"/CIDInit /ProcSet findresource begin begincmap 1 begincodespacerange <0000> <FFFF> endcodespacerange"
                b" 1 beginbfchar <0049> <0000> endbfchar endcmap end")
        content = (b"BT /F1 10 Tf 72 700 Td (Insuf) Tj ET BT /F2 10 Tf 94 700 Td <0049> Tj ET"
                   b" BT /F1 10 Tf 100 700 Td (cient services for the implemen-) Tj ET"
                   b" BT /F1 10 Tf 72 686 Td (tation of the plan. The implementation starts in May.) Tj ET")
        page = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents %d 0 R /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>"
        data = _raw_pdf({
            1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Kids [10 0 R 11 0 R] /Count 2 >>",
            3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            4: b"<< /Type /Font /Subtype /Type0 /BaseFont /ABCDEF+Cut /Encoding /Identity-H /DescendantFonts [5 0 R] /ToUnicode 7 0 R >>",
            5: b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /ABCDEF+Cut /DW 600 /FontDescriptor 6 0 R"
               b" /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> >>",
            6: b"<< /Type /FontDescriptor /FontName /ABCDEF+Cut /Flags 4 /Ascent 800 /Descent -200 >>",
            7: b"<< /Length %d >>\nstream\n%s\nendstream" % (len(cmap), cmap),
            10: page % 12, 11: page % 13, 12: b"<< /Length 45 >>\nstream\nBT /F1 10 Tf 72 700 Td (Read as usual.) Tj ET  \nendstream",
            13: b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content)})

        text = convert(data, "a.pdf", ConvertOptions(page_markers=False, pdf_time_budget=0)).text

        assert text.endswith("Insufcient services for the implementation of the plan. The implementation starts in May.")
