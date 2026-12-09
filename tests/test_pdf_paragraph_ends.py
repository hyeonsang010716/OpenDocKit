"""Where a paragraph of a PDF ends when no space is set between paragraphs (`_pdf_paragraphs._ends_its_paragraph`).

A document set without space between its paragraphs shows where one ends only by the line that stops short: the next
line begins with a word that would still have fit. Such lines were written as lines of one paragraph, so a title, a
number and the text under them were one block, and so were the items of a list. On the 321 office PDFs of the fresh
round, whose tags say where each paragraph ends, three paragraphs in ten were joined to a neighbour
(`evals/README.md`, `docs/decisions/pdf-flow.md`).
"""

import pytest
from reportlab.pdfbase.pdfmetrics import stringWidth

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_model import _first_word, _Line
from opendockit.extractors._pdf_paragraphs import (
    _PARAGRAPH_END_SLACK,
    _WORD_SPACE,
    _Block,
    _block_of,
    _ends_its_paragraph,
    _first_word_width,
    _reads_from_the_right,
    _set_from_the_right,
)
from tests.builder import pdf_of_glyphs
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


def _ends(above: _Line | None, previous: _Line, line: _Line, left: float, right: float, from_the_right: bool = True) -> bool:
    return _ends_its_paragraph(above, previous, line, _Block(left, right, from_the_right))


def _wrapped(text: str, width: float, font: str = "Times-Roman") -> list[str]:
    """`text` at 10pt broken where the next word does not fit into `width`, as a program that sets text breaks it."""
    lines, line = [], ""
    for word in text.split():
        longer = f"{line} {word}".strip()
        if stringWidth(longer, font, 10) <= width:
            line = longer
        else:
            lines.append(line)
            line = word
    return [*lines, line]


_REPORT = ("The committee met on Tuesday to consider the proposals put forward by the members of the board, and after a long "
           "discussion it was agreed that the work should be continued by UNESCO and the WHO together with the national "
           "authorities of each member state. Mr Brown said that the International Organization would report in March. Dr "
           "Williams added that MAXIMUM effort would be needed, and that NATO, OECD and the WTO had been asked for their "
           "views on the matter before the end of the year, which Professor MacDonald thought was too soon.")


class TestALineThatStopsShort:
    def test_the_last_line_of_a_paragraph_ends_it(self):
        text = _text([*_FULL, _LAST, *_FULL, _LAST])

        assert text == "\n".join([*_FULL, _LAST]) + "\n\n" + "\n".join([*_FULL, _LAST])

    def test_a_title_a_number_and_the_text_under_them_are_three_paragraphs(self):
        text = _text(["SUPPLEMENTARY REGULATIONS", "2 Jurisdiction", *_FULL, _LAST, "3 Authorisation", "Permits have been issued as follows:"])

        assert text == ("SUPPLEMENTARY REGULATIONS\n\n2 Jurisdiction\n\n" + "\n".join([*_FULL, _LAST])
                        + "\n\n3 Authorisation\n\nPermits have been issued as follows:")

    @pytest.mark.parametrize(("font", "width"), [("Times-Roman", 380), ("Times-Roman", 440), ("Helvetica", 420), ("Times-Roman", 314)])
    def test_a_paragraph_set_ragged_is_not_cut(self, font, width):
        """Each line ends where its next word did not fit. The word is measured from its characters: taken for as wide as
        the letters of its line are on average, 'UNESCO' and 'WTO' at the start of a line seemed to have fit."""
        lines = _wrapped(_REPORT, width, font)

        assert max(stringWidth(line, font, 10) for line in lines) - min(stringWidth(line, font, 10) for line in lines[:-1]) > 20
        assert _text(lines, font) == "\n".join(lines)

    def test_the_first_word_of_a_line_is_measured_from_its_characters(self):
        chars = [{"text": text, "x0": 72 + 6.0 * index, "x1": 78 + 6.0 * index} for index, text in enumerate("WTO had")]

        assert _first_word(chars, "WTO had") == ("WTO", 18.0)
        assert _first_word(chars[::-1], "WTO had") == ("WTO", 18.0)
        assert _first_word(chars, "[^1]: WTO had") is None and _first_word([], "WTO") is None and _first_word(chars, " ") is None

    def test_words_a_writer_keeps_together_are_measured_together(self):
        """The blank that ties them arrives as a plain space, or as itself: the line above was broken before all of them."""
        def measured(text: str) -> tuple[str, float] | None:
            return _first_word([{"text": character, "x0": 72 + 6.0 * index, "x1": 78 + 6.0 * index}
                                for index, character in enumerate(text)], text.replace("\u00a0", " "))

        assert measured("v Praze dnes") == ("v", 7 * 6.0) and measured("a pak") == ("a", 5 * 6.0)
        assert measured("10 000 000 euros") == ("10", 10 * 6.0) and measured("10 pages") == ("10", 12.0)
        assert measured("trop ? oui") == ("trop", 6 * 6.0) and measured("25 % de plus") == ("25", 4 * 6.0)
        assert measured("Dr.\u00a0Brown said") == ("Dr.", 9 * 6.0) and measured("Dr. Brown said") == ("Dr.", 18.0)
        assert measured("1. The first") == ("1.", 12.0) and measured("A man") == ("A", 6.0) and measured("In March") == ("In", 12.0)
        assert measured("a b c d e f") == ("a", 7 * 6.0)  # three words after the first at most
        assert measured("in march") == ("in", 12.0) and measured("10 12 pages") == ("10", 12.0) and measured("10 000. Then") == ("10", 7 * 6.0)

    def test_tied_words_are_measured_on_a_page_that_draws_no_blank(self):
        """Each word placed by itself: the character after a word is the first letter of the next."""
        def measured(text: str) -> tuple[str, float] | None:
            return _first_word([{"text": character, "x0": 72 + 6.0 * index, "x1": 78 + 6.0 * index}
                                for index, character in enumerate(text) if character != " "], text)

        assert measured("v Praze dnes") == ("v", 7 * 6.0) and measured("10 000 euros") == ("10", 6 * 6.0)
        assert measured("trop ? oui") == ("trop", 6 * 6.0) and measured("WTO had") == ("WTO", 18.0)

    def test_a_measured_word_needs_its_space_and_the_slack(self):
        previous, line = _line("Permit number of the rally:", 72, 300), _line("WTO had been asked for its views.", 72, 400)
        line.first_word = ("WTO", 18.0)
        room = 18.0 + 2.5 + 5.0  # the word, a space of a quarter of the size, half the size to spare
        assert room == 18.0 + 10 * (_WORD_SPACE + _PARAGRAPH_END_SLACK)

        assert _ends(None, previous, line, 72, 300 + room + 0.1)
        assert not _ends(None, previous, line, 72, 300 + room - 0.1)
        line.first_word = ("NATO", 18.0)  # not the word the line begins with now: estimated from the line
        assert _ends(None, previous, line, 72, 300 + room + 0.1) is (_first_word_width(line, "WTO") < 18.0 + 10 * _WORD_SPACE)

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

    def test_the_label_of_an_item_in_small_letters_is_no_sentence_going_on(self):
        above = _line("a) Keep the quay clear of gear", 72, 220)

        assert _ends(None, above, _line("b) Store the nets in the shed", 72, 260), 72, 400)
        assert _ends(None, above, _line("(c) store the nets", 72, 160), 72, 400) and _ends(None, above, _line("iv. store the nets", 72, 160), 72, 400)
        assert not _ends(None, above, _line("because the nets are stored there.", 72, 260), 72, 400)
        assert not _ends(None, above, _line("p. 45 of the report", 72, 160), 72, 400) and not _ends(None, above, _line("etc. as said", 72, 160), 72, 400)

    def test_a_new_sentence_in_small_letters_after_a_full_stop_is_a_paragraph(self):
        assert "follows.\n\nthe permits" in _text([_FULL[0], "Permits have been issued as follows.", "the permits of the clubs are shown on the board."])

    def test_lines_that_end_at_one_edge_short_of_the_widest_ran_to_an_edge_of_their_own(self):
        """The text beside a picture is set narrower than the text under it: its lines are no last lines."""
        narrow = "The text beside a picture runs to the picture."
        text = _text([narrow, narrow, narrow, *_FULL, _LAST])

        assert text == "\n".join([narrow, narrow, narrow, *_FULL, _LAST])

    def test_the_mark_of_a_note_at_the_end_of_a_line_is_not_what_the_line_ends_in(self):
        previous, line = _line("Revenue grew over the year[^1]", 72, 200), _line("and costs fell.", 72, 140)

        assert not _ends(None, previous, line, 72, 400)
        assert _ends(None, _line("Revenue grew over the year.[^1]", 72, 200), line, 72, 400)
        assert not _ends(None, _line("Revenue grew over the year[^1][^2]", 72, 200), line, 72, 400)

    def test_a_raised_mark_of_several_characters_is_set_aside_too(self):
        assert not _ends(None, _line("Revenue grew to 482^{12}", 72, 200), _line("million in the year.", 72, 160), 72, 400)

    def test_an_indented_first_line_is_not_centred_over_the_next(self):
        """Its indent and the room its last word left are about as wide, so its middle is the middle of the line
        under it: with the room counted on both sides the first line of one Korean paragraph in five was cut off."""
        above, first, second, third = (_line("끝난다.", 72, 180), _line("인사 발령은", 92, 380, 12), _line("인사 시스템에", 72, 400, 24),
                                       _line("등록하여야 한다.", 72, 395, 36))
        second.first_word = ("인사", 20.0)
        block = _block_of([above, first, second, third])

        assert block.is_margin_of(second) and not block.is_margin_of(first)
        assert _block_of([_line("a", 80, 400), _line("b", 90, 400), _line("c", 100, 300)]).is_margin_of(_line("d", 70, 400.8))
        assert not _ends_its_paragraph(above, first, second, block)
        assert _ends_its_paragraph(above, first, second, _Block(72, 400))  # no line shares an edge: centred, room on both sides

    def test_a_line_set_far_in_on_both_sides_is_centred_whatever_stands_under_it(self):
        title, first, second = _line("Minutes of the board", 132, 340), _line("Extraordinarily long", 72, 400, 12), _line("words go on.", 72, 400, 24)
        first.first_word = ("Extraordinarily", 70.0)
        block = _block_of([title, first, second])

        assert _ends_its_paragraph(None, title, first, block)  # 60pt at its right alone would not have held the word
        assert not _ends_its_paragraph(None, _line("Minutes of the board of the city", 102, 370), first, block)  # 30pt: an indent

    def test_the_lines_of_a_note_stay_with_it(self):
        note = _line("1 The first note ends here.", 72, 200)
        note.footnote = True
        following = _line("It goes on in a second sentence.", 72, 230)
        following.footnote = True

        assert not _ends(None, note, following, 72, 400)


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
        """The item above is the longest line of the block: only the bullet says that it ends."""
        assert _ends(None, _line("The clubs share its cost.", 72, 300), _line("\u25a1", 72, 80), 72, 300)
        assert not _ends(None, _line("The clubs share its cost.", 72, 300), _line("Entries close.", 72, 130), 72, 300)


    def test_a_row_of_boxes_that_went_on_to_the_next_line_is_no_item(self):
        """'□ Widowed' under a line that holds the mark inside is the rest of the choices of one question."""
        question = _line("Marital status: \u25a1 Single \u25a1 Married \u25a1 Divorced", 72, 400)

        assert not _ends(None, question, _line("\u25a1 Widowed \u25a1 Prefer not to say", 72, 250), 72, 400)
        assert not _ends(None, question, _line("\u25a1 Widowed", 72, 130), 72, 400)
        assert not _ends(None, _line("The clubs share its cost.", 72, 400), _line("\u25a1 New \u25a1 Change", 72, 160), 72, 400)
        assert _ends(None, _line("The clubs share its cost.", 72, 400), _line("\u25a1 New entries close in July.", 72, 200), 72, 400)


class TestCentredLines:
    @staticmethod
    def _centred(lines: list[str]) -> list[tuple[str, float]]:
        return [(line, 300 - stringWidth(line, "Times-Roman", 10) / 2) for line in lines]

    def test_a_centred_paragraph_wrapped_at_its_measure_is_one_paragraph(self):
        lines = ["A quotation set in the middle of the page runs from one side of its measure to the", "other side on each of its lines and ends",
                 "where its words end."]

        assert _text(self._centred(lines)).count("\n\n") == 0

    def test_a_centred_line_has_the_room_on_both_sides_of_it(self):
        """The line above is 25pt short on either side: the first word of the next would not have fit into one of
        them, and would have into both."""
        full = "Minutes of the regular meeting of the board of the harbour of the city, held on Tuesday"
        lines = self._centred(["Present: the chair, the secretary and the members of the board of this city", full, "Tuesday"])
        short, wide = (stringWidth(line, "Times-Roman", 10) for line, _ in lines[:2])

        needed = stringWidth("Minutes", "Times-Roman", 10) + 10 * (_WORD_SPACE + _PARAGRAPH_END_SLACK)
        assert (wide - short) / 2 < needed < wide - short
        assert _text(lines) == f"{lines[0][0]}\n\n{full}\nTuesday"

    def test_two_lines_alone_are_not_centred_by_an_indent(self):
        """The first two lines of a paragraph at the foot of a page: no third line shows where the margin is."""
        first, second = _line("The budget for the coming year,", 92, 380), _line("which the Board had examined", 72, 400, 12)
        second.first_word = ("which", 22.0)
        block = _block_of([first, second])

        assert block.is_margin_of(second) and not _ends_its_paragraph(None, first, second, block)
        assert not _ends_its_paragraph(None, _line("Chair thanked Mr. Brown. The", 92, 380), _line("Board", 72, 400, 12), block)

    def test_centred_lines_with_room_on_both_sides_are_paragraphs(self):
        lines = ["Annual report", "Tuesday", "Minutes of the regular meeting of the board of the harbour"]

        assert _text(self._centred(lines)) == "\n\n".join(lines)


class TestOtherScripts:
    def test_a_korean_line_that_stops_short_ends(self):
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

    def test_hebrew_typed_into_a_paragraph_set_from_the_left_wraps_at_the_right(self):
        """Its lines start at one left edge and end ragged: the indent of the first line is no room left over."""
        hebrew = "\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd \u05e9\u05dc\u05d5\u05dd"
        first, second, third = _line(hebrew * 4, 136, 380), _line(hebrew * 4, 100, 400, 12), _line(hebrew * 4, 100, 390, 24)
        lines = [first, second, third]

        assert not _set_from_the_right(lines, 100, 400)
        assert not _ends(None, first, second, 100, 400, _set_from_the_right(lines, 100, 400))
        assert _ends(None, first, second, 100, 400)  # set from the right, 36pt at its left are room
        flush = [_line(hebrew * 4, 105, 400), _line(hebrew * 4, 100, 400, 12), _line(hebrew, 300, 400, 24)]
        assert _set_from_the_right(flush, 100, 400)

    def test_the_short_last_lines_say_which_edge_a_justified_block_is_set_from(self):
        """Every other line touches both edges, and a first line set in at the right ends short of it."""
        hebrew = "\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd \u05e9\u05dc\u05d5\u05dd"
        paragraph = [_line(hebrew * 4, 100, 364), _line(hebrew * 4, 100, 400, 12), _line(hebrew, 300, 400, 24)]
        nearly_full = [_line(hebrew * 4, 100, 364, 36), _line(hebrew * 4, 103, 400, 48)]

        assert _set_from_the_right([*paragraph, *nearly_full], 100, 400)
        assert _set_from_the_right(paragraph[1:2] * 3, 100, 400)  # nothing says: as the letters read
        assert not _set_from_the_right([_line(hebrew, 100, 200), *paragraph[1:2] * 2], 100, 400)

    def test_a_hebrew_paragraph_set_from_the_right_ends_at_its_short_line(self):
        full, short = "\u05dd\u05d5\u05dc\u05e9 " * 9 + "\u05dd\u05d5\u05dc\u05e9", "\u05dd\u05d5\u05dc\u05e9 \u05dd\u05dc\u05d5\u05e2"
        runs = [(500 - 5.8 * len(line), 760 - 12.5 * row, 10, line, False) for row, line in enumerate([full, short, full, full])]
        text = convert(pdf_of_glyphs(runs), "a.pdf", ConvertOptions(page_markers=False)).text

        assert [block.count("\n") for block in text.split("\n\n")] == [1, 1]

    def test_a_line_that_reads_from_the_right_ends_at_its_left(self):
        assert _reads_from_the_right("שלום 2026") and _reads_from_the_right("(مرحبا)")
        assert not _reads_from_the_right("Shalom שלום") and not _reads_from_the_right("2026")
        hebrew = "שלום עולם שלום"
        full, short, following = _line(hebrew * 4, 100, 400), _line(hebrew, 300, 400), _line(hebrew * 4, 100, 400, 12)

        assert _ends(full, short, following, 100, 400)
        assert not _ends(None, full, short, 100, 400)
