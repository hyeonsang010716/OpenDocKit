"""Where a paragraph of a PDF ends when no space is set between paragraphs (`_pdf_paragraphs._ends_its_paragraph`).

A document set without space between its paragraphs shows where one ends only by the line that stops short: the next
line begins with a word that would still have fit. Such lines were written as lines of one paragraph, so a title, a
number and the text under them were one block, and so were the items of a list. On the 321 office PDFs of the fresh
round, whose tags say where each paragraph ends, three paragraphs in ten were joined to a neighbour
(`evals/README.md`, `docs/decisions/pdf-flow.md`).
"""

from reportlab.pdfbase.pdfmetrics import stringWidth

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_model import _Line
from opendockit.extractors._pdf_paragraphs import _ends_its_paragraph, _first_word_width, _reads_from_the_right
from tests.test_pdf_headings import _named_font_pdf, _pdf_at


_FULL = ["The meeting will be held under the general regulations of the national club and the",
         "provisions of the international code, these regulations and any written instructions"]
_LAST = "that the organising clubs may issue for the event."


def _text(lines: list[tuple[str, float]] | list[str], font: str = "Times-Roman") -> str:
    """The text of a page drawing each line (or each (line, x)) under the one before at the spacing of running text."""
    placed = [(line, 72.0) if isinstance(line, str) else line for line in lines]
    drawn = [(80 + index * 12.5, text, 10, font, x) for index, (text, x) in enumerate(placed)]
    return convert(_pdf_at(drawn), "a.pdf", ConvertOptions(page_markers=False)).text


def _line(text: str, x0: float, x1: float, top: float = 0.0, size: float = 10.0) -> _Line:
    return _Line(top, top + size, x0, x1, text, size)


class TestALineThatStopsShort:
    def test_the_last_line_of_a_paragraph_ends_it(self):
        text = _text([*_FULL, _LAST, *_FULL, _LAST])

        assert text == "\n".join([*_FULL, _LAST]) + "\n\n" + "\n".join([*_FULL, _LAST])

    def test_a_title_a_number_and_the_text_under_them_are_three_paragraphs(self):
        text = _text(["SUPPLEMENTARY REGULATIONS", "2 Jurisdiction", *_FULL, _LAST, "3 Authorisation", "Permits have been issued as follows:"])

        assert text == ("SUPPLEMENTARY REGULATIONS\n\n2 Jurisdiction\n\n" + "\n".join([*_FULL, _LAST])
                        + "\n\n3 Authorisation\n\nPermits have been issued as follows:")

    def test_lines_that_ran_to_the_margin_stay_lines_of_one_paragraph(self):
        """Set ragged: each line ends where its next word did not fit."""
        ragged = ["The meeting will be held under the general regulations of the national club and",
                  "the provisions of the international code, these regulations and any instructions",
                  "that the organising clubs may issue for the event in the course of the summer."]

        assert _text(ragged) == "\n".join(ragged)

    def test_a_long_word_that_would_not_have_fit_proves_nothing(self):
        lines = [_FULL[0], "provisions of the international code, these written and",
                 "Donaudampfschifffahrtsgesellschaftskapitaene of the organising clubs."]

        assert _text(lines) == "\n".join(lines)

    def test_the_longest_line_of_a_block_is_not_found_to_be_a_last_line(self):
        """Nothing says how far a line might have run but the lines around it."""
        lines = ["Permit number of the historic rally: applied for.", "Permit number of the road rally of the clubs: applied for."]

        assert _text(lines[::-1]) == "\n".join(lines[::-1])
        assert _text(lines) == "\n\n".join(lines)


class TestALineSetShortForAnotherReason:
    def test_a_word_divided_at_the_end_of_the_line_goes_on(self):
        lines = [_FULL[0], "provisions of the inter-", "national code and any written instructions of the organising clubs."]

        assert "inter-\nnational" in _text(lines)

    def test_a_sentence_that_goes_on_in_small_letters_is_not_cut(self):
        """Beside a picture, or broken by the writer in the middle of a title."""
        assert _text([_FULL[0], "provisions of the international code", "and any written instructions of the organising clubs."]
                     ).count("\n\n") == 0
        assert _text(["Opinion of the standing committee on the bill", "to amend article 103", "of the harbour workers act"]).count("\n\n") == 0

    def test_a_new_sentence_in_small_letters_after_a_full_stop_is_a_paragraph(self):
        assert "follows.\n\nthe permits" in _text([_FULL[0], "Permits have been issued as follows.", "the permits of the clubs are shown on the board."])

    def test_lines_that_end_at_one_edge_short_of_the_widest_ran_to_an_edge_of_their_own(self):
        """The text beside a picture is set narrower than the text under it: its lines are no last lines."""
        narrow = "The text beside a picture runs to the picture."
        text = _text([narrow, narrow, narrow, *_FULL, _LAST])

        assert text == "\n".join([narrow, narrow, narrow, *_FULL, _LAST])

    def test_the_lines_of_a_note_stay_with_it(self):
        note = _line("1 The first note ends here.", 72, 200)
        note.footnote = True
        following = _line("It goes on in a second sentence.", 72, 230)
        following.footnote = True

        assert not _ends_its_paragraph(None, note, following, 72, 400)


class TestItemsOfAList:
    def test_each_bullet_opens_an_item_whatever_the_length_of_the_line_above(self):
        items = ["• The clubs organise the rally together and share its cost between them.", "• Entries close in July.",
                 "• The route is secret until the morning of the start of the rally."]

        assert _text(items) == "\n\n".join(items)

    def test_the_wrapped_line_of_an_item_stays_with_it(self):
        lines = [("• The clubs organise the rally together and share its cost between them, as they", 72.0),
                 ("have done since the first rally.", 82.0), ("• Entries close in July.", 72.0)]

        assert _text(lines) == "• The clubs organise the rally together and share its cost between them, as they\nhave done since the first rally.\n\n• Entries close in July."


    def test_a_bullet_on_a_line_of_its_own_opens_an_item_and_is_joined_to_its_line(self):
        """The bullet and its text are two lines at one height: the item is 'bullet text', and it ends the item above."""
        drawn = [(80, "The clubs organise the rally together and share its cost.", 10, "Times-Roman", 72),
                 (92.5, "-", 10, "Times-Roman", 72), (92.5, "Entries close in July.", 10, "Times-Roman", 90),
                 (105, "-", 10, "Times-Roman", 72), (105, "The route is secret.", 10, "Times-Roman", 90)]
        text = convert(_pdf_at(drawn), "a.pdf", ConvertOptions(page_markers=False)).text

        assert "\n-\n" not in text and "\n\n-\n" not in text
        assert _ends_its_paragraph(None, _line("The clubs share its cost.", 72, 300), _line("\u25a1", 72, 80), 72, 300)


class TestCentredLines:
    @staticmethod
    def _centred(lines: list[str]) -> list[tuple[str, float]]:
        return [(line, 300 - stringWidth(line, "Times-Roman", 10) / 2) for line in lines]

    def test_a_centred_paragraph_wrapped_at_its_measure_is_one_paragraph(self):
        lines = ["A quotation set in the middle of the page runs from one side of its measure to the", "other side on each of its lines and ends",
                 "where its words end."]

        assert _text(self._centred(lines)).count("\n\n") == 0

    def test_centred_lines_with_room_on_both_sides_are_paragraphs(self):
        lines = ["Annual report", "Tuesday", "Minutes of the regular meeting of the board of the harbour"]

        assert _text(self._centred(lines)) == "\n\n".join(lines)


class TestOtherScripts:
    def test_a_korean_line_that_stops_short_ends_its_paragraph(self):
        full = "본 계약은 갑과 을 사이의 용역 제공에 관한 기본적인 사항을 정하는 것을 목적으로"
        text = _named_font_pdf([(72, 80, full, 10, "Batang"), (72, 92.5, "하며 성실하게 이행한다.", 10, "Batang"),
                                (72, 105, full, 10, "Batang"), (72, 117.5, "하며 성실하게 이행한다.", 10, "Batang")])

        assert text == f"{full}\n하며 성실하게 이행한다.\n\n{full}\n하며 성실하게 이행한다."

    def test_a_korean_line_broken_where_the_next_word_did_not_fit_goes_on(self):
        lines = ["본 계약은 갑과 을 사이의 용역 제공에 관한 기본적인 사항을 정하는 것을 목적으로", "하며 당사자는 신의에 따라 성실하게 이 계약을 이행하여야 하고 상대방의",
                 "권리를존중하여야한다는점을 확인한다."]
        text = _named_font_pdf([(72, 80 + index * 12.5, line, 10, "Batang") for index, line in enumerate(lines)])

        assert text.count("\n\n") == 0

    def test_a_wide_character_is_as_wide_as_the_text_is_high(self):
        """The share of a word in the letters of its line would make '원으로' as narrow as three digits."""
        text = "원으로 영업이익률 7.7%를 2026. 12. 31. (12:00) 1,234,567"
        line = _line(text, 72, 72 + 9 * 10 + (len(text) - 9) * 5)  # nine syllables of 10pt, the rest 5pt each

        assert _first_word_width(line, "원으로") == 3 * 10 + 5

    def test_a_mark_set_on_another_character_takes_no_room(self):
        """A Tamil line full of viramas made the word after it, which has none, look narrow enough to have fit."""
        marked = "\u0b95\u0bcd\u0b95\u0bcd\u0b95\u0bcd\u0b95\u0bcd \u0b87\u0b9f\u0bc8\u0baf\u0bb1\u0bbe\u0ba4\u0bc1"  # four letters with a virama each, a word
        line = _line(marked, 72, 72 + 13 * 6)

        assert _first_word_width(line, "\u0b95\u0bcd\u0b95\u0bcd") == 3 * 6  # two letters and the space
        assert _first_word_width(_line("word and word", 72, 72 + 13 * 5), "word") == 5 * 5

    def test_a_line_that_reads_from_the_right_ends_at_its_left(self):
        assert _reads_from_the_right("שלום 2026") and _reads_from_the_right("(مرحبا)")
        assert not _reads_from_the_right("Shalom שלום") and not _reads_from_the_right("2026")
        hebrew = "שלום עולם שלום"
        full, short, following = _line(hebrew * 4, 100, 400), _line(hebrew, 300, 400), _line(hebrew * 4, 100, 400, 12)

        assert _ends_its_paragraph(full, short, following, 100, 400)
        assert not _ends_its_paragraph(None, full, short, 100, 400)
