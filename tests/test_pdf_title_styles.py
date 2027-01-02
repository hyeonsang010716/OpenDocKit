"""Titles told by the style they are set in, whatever its size and weight."""

from io import BytesIO

import pytest

from opendockit import convert
from opendockit.extractors._pdf_model import _Line
from opendockit.extractors._pdf_title_styles import _LABEL, _SENTENCE_ENDS, _Heading, _levels_under_the_others, _mark_of


_ROMAN, _ITALIC, _SANS = "Times-Roman", "Times-Italic", "Helvetica"
# the text of every section is of its own: lines met at the edge of several pages are running heads
_TEXT = ("The samples of {} were measured twice by each of the two readers, who did not",
         "know of the result at {}, and the mean of the two was taken where they did not agree,",
         "which was so in one of ten. The reader of {} saw the others and decided.")
_PLACES = [first + second for first in ("Ald", "Bram", "Cold", "Dun", "East") for second in ("by", "ford", "ham", "ley", "ton", "wick")]
_SEA = ("harbour", "lighthouse", "island", "current", "anchorage", "channel", "shoal", "beacon", "estuary", "headland")


def _write(pages, *, gap=12.0, above=14.0, under=6.0, size=10.0, text=_TEXT) -> str:
    """Pages of (text, font, size) titles, each over three lines of text; the titles of a tuple stand right over each other."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(420, 595), invariant=1)
    places = iter(_PLACES)
    for titles in pages:
        top = 60.0
        for block in titles:
            top += above
            for title, font, height in block if isinstance(block[0], tuple) else (block,):
                pdf.setFont(font, height)
                pdf.drawString(50, 595 - top, title)
                top += gap + under
            pdf.setFont(_ROMAN, size)
            place = next(places)
            for line in text:
                pdf.drawString(50, 595 - top, line.format(place))
                top += gap
        pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "book.pdf").text


def _heads(text: str) -> list[tuple[int, str]]:
    return [(len(line) - len(line.lstrip("#")), line.lstrip("# ")) for line in text.split("\n") if line.startswith("#")]


def _titled(font, size, names, per_page=2):
    return [[(name, font, size) for name in names[at:at + per_page]] for at in range(0, len(names), per_page)]


def _line(text: str, run: int) -> _Line:
    line = _Line(0.0, 10.0, 50.0, 200.0, text, 10.0)
    line.title_run = run
    return line


_NAMES = [f"The {word} of the old town" for word in _SEA]


class TestAStyleOfTitles:
    @pytest.mark.parametrize(("font", "size", "names"), [
        (_ITALIC, 10, _NAMES), (_SANS, 10, _NAMES), (_ROMAN, 9, [name.upper() for name in _NAMES]), (_ROMAN, 11, _NAMES)])
    def test_its_lines_are_headings(self, font, size, names):
        assert [name for _, name in _heads(_write(_titled(font, size, names)))] == names

    @pytest.mark.parametrize("marks", [("I.", "II.", "III.", "IV.", "V.", "VI."), ("1.", "2.", "3.", "4.", "5.", "6."), ("a)", "b)", "c)", "a)", "b)", "c)")])
    def test_titles_told_by_their_numbers_alone(self, marks):
        names = [f"{mark} {name}" for mark, name in zip(marks, _NAMES, strict=False)]

        assert [name for _, name in _heads(_write(_titled(_ROMAN, 10, names)))] == names

    def test_a_title_at_the_top_of_pages_far_from_each_other(self):
        """The first title of every chapter is no running head, though it is met at the top of several pages."""
        pages = [[("The Beginning" if at % 3 == 0 else name, _ITALIC, 10)] for at, name in enumerate(_NAMES + _NAMES[:2])]

        assert [name for _, name in _heads(_write(pages))].count("The Beginning") == 4

    def test_a_style_stands_under_the_one_it_is_met_under(self):
        pages = [[((f"{word} waters".upper(), _ROMAN, 10), (f"Depth at the {word}", _ITALIC, 10)), (f"Winds at the {word}", _ITALIC, 10)]
                 for word in _SEA[:5]]

        heads = _heads(_write(pages))
        upper = {level for level, name in heads if name.isupper()}
        assert len(heads) == 15 and len(upper) == 1 and {level for level, name in heads if not name.isupper()} == {upper.pop() + 1}

    def test_the_sections_of_a_paper_stand_under_its_title(self):
        """Not under the affiliation set larger than the text between the two."""
        names = ["Introduction", "Methods", "Results", "Discussion", "References"]
        pages = [[(("Waters of the old town", "Times-Bold", 18), ("Institute of the Sea", "Times-Bold", 13), (names[0], _SANS, 10))],
                 *_titled(_SANS, 10, names[1:], per_page=1)]

        heads = {name: level for level, name in _heads(_write(pages))}
        assert heads["Waters of the old town"] == 1 and {heads[name] for name in names} == {2}

    def test_a_title_met_in_every_chapter(self):
        names = ["In Germany", "In Korea", "In France", "In Italy", "In Spain"] * 3

        assert [name for _, name in _heads(_write(_titled(_ITALIC, 10, names)))] == names

    def test_two_kinds_of_number_right_under_each_other_are_two_titles(self):
        pages = [[((f"{mark} {word} waters", _ITALIC, 10), (f"1. Depth at the {word}", _ITALIC, 10)), (f"2. Winds at the {word}", _ITALIC, 10)]
                 for mark, word in zip(("I.", "II.", "III.", "IV.", "V."), _SEA, strict=False)]

        heads = _heads(_write(pages, under=2.0))
        assert len(heads) == 15 and {level for level, name in heads if name[0] == "I" or name[0] == "V"} == {1}
        assert {level for level, name in heads if name[0].isdigit()} == {2}

    def test_a_larger_style_leaves_the_bold_headings_on_their_level(self):
        """Ranked by its size, the slanted 11 pt put the bold 10 pt a level down."""
        pages = [[("Waters of the old town", "Times-Bold", 18)], *[
            [(f"{word} waters".capitalize(), "Times-Bold", 10), (f"Depth at the {word}", _ITALIC, 11)] for word in _SEA[:6]]]

        heads = _heads(_write(pages))
        assert {level for level, name in heads if name.endswith("waters")} == {2}
        assert {level for level, name in heads if name.startswith("Depth")} == {3}

    def test_the_introduction_of_one_chapter_does_not_lift_its_style(self):
        pages = [[("Waters of the old town", "Times-Bold", 20)], *[
            [(f"{word} waters".capitalize(), "Times-Bold", 14), (f"Depth at the {word}" if place else "Introduction", _ITALIC, 10)]
            for place, word in enumerate(_SEA[:6])]]

        heads = {name: level for level, name in _heads(_write(pages))}
        assert heads["Harbour waters"] == 2 and heads["Introduction"] == heads["Depth at the island"] == 3

    def test_references_without_a_number_stand_beside_the_numbered_sections(self):
        names = ["1. Introduction", "2. Depth at the harbour", "3. Winds at the harbour", "4. Conclusion"]
        levels = _levels_under_the_others([_Heading(_line(name, run), level, own) for name, run, level, own in [
            ("Waters of the old town", 0, 1, False), ("Abstract", 0, 3, False), *((name, run, 3, True) for run, name in enumerate(names, start=1)),
            ("References", 5, 3, True), ("Ann Lee", 0, 3, False), ("Bo Marsh", 0, 3, False)]])

        assert list(levels.values()) == [3] * 5

    def test_after_a_sentence_that_ends_with_the_mark_of_a_note(self):
        assert _SENTENCE_ENDS.search("from seven judges to nine.[^p53-25]") and _SENTENCE_ENDS.search("so it is \u201cright.\u201d 12")
        assert not _SENTENCE_ENDS.search("as the keeper of the harbour wrote")


class TestNoTitles:
    def test_too_few(self):
        assert _heads(_write(_titled(_ITALIC, 10, _NAMES[:3], per_page=1))) == []

    def test_on_two_pages(self):
        assert _heads(_write(_titled(_ITALIC, 10, _NAMES[:6], per_page=3))) == []

    def test_sentences(self):
        assert _heads(_write(_titled(_ITALIC, 10, [f"{name} was lost." for name in _NAMES]))) == []

    def test_no_space_over_the_line(self):
        """The first words of a paragraph in slanted letters."""
        assert _heads(_write(_titled(_ITALIC, 10, _NAMES), above=0.0, under=0.0)) == []

    def test_the_author_under_the_title_of_a_chapter(self):
        people = ("Ann Lee", "Bo Chen", "Cy Young", "Di Marsh", "Ed Stone")
        pages = [[((f"{word} waters".capitalize(), "Times-Bold", 16), (name, _ITALIC, 10))] for word, name in zip(_SEA, people, strict=False)]

        assert [name for _, name in _heads(_write(pages))] == [f"{word} waters".capitalize() for word in _SEA[:5]]

    def test_the_items_of_a_list(self):
        names = [f"{number}. Keep the boat in the harbour when the wind comes from the north" for number in range(1, 11)]

        assert _heads(_write(_titled(_ROMAN, 10, names), above=0.0, under=0.0)) == []

    def test_the_persons_of_a_play(self):
        assert _heads(_write(_titled(_ROMAN, 10, ["THE KEEPER", "THE SAILOR"] * 6, per_page=3))) == []

    def test_the_examples_of_a_book_on_language(self):
        assert _heads(_write(_titled(_ROMAN, 10, [f"({number}) {name}" for number, name in enumerate(_NAMES, start=1)]))) == []

    def test_a_line_of_code(self):
        assert _heads(_write(_titled("Courier", 10, [f"R> plot({name})" for name in _SEA]))) == []

    def test_the_authors_under_the_titles_of_abstracts(self):
        pages = [[((f"{word} waters".capitalize(), "Times-Bold", 10), (f"Ann {place} and Bo {place}", _ITALIC, 10))]
                 for word, place in zip(_SEA, _PLACES, strict=False)]

        assert [name for _, name in _heads(_write(pages))] == [f"{word} waters".capitalize() for word in _SEA]

    @pytest.mark.parametrize("names", [[f"Theorem {number}" for number in range(1, 11)], [f"\u2022 {name}" for name in _NAMES],
                                       [f"{number} EUR" for number in range(3, 90, 9)]])
    def test_labels_items_and_values(self, names):
        assert _heads(_write(_titled(_SANS, 10, names))) == []

    def test_a_title_and_its_text_in_one_style(self):
        """The short line and the long one under it, both in the font of titles."""
        pages = [[((f"The {word}", _SANS, 10), (f"The {word} was measured by two readers at night and by one of them in the day", _SANS, 10))]
                 for word in _SEA]

        assert _heads(_write(pages, under=0.0)) == []

    def test_a_formula(self):
        assert _heads(_write(_titled(_ITALIC, 10, [f"Depth({word}) = tide + wind" for word in _SEA]))) == []

    def test_words_set_off_inside_a_sentence(self):
        """The text goes on under them in small letters."""
        text = ("and then the reader of {} closed the book, which was not opened again in that year at", *_TEXT[1:])

        assert _heads(_write(_titled(_ITALIC, 10, _NAMES), text=text)) == []

    def test_the_persons_of_a_hearing(self):
        """Twelve of them, each met two or three times."""
        names = [f"{first} {last}" for first, last in zip(("Ann", "Bo", "Cy", "Di", "Ed", "Flo"), ("Lee", "Marsh", "Chen", "Stone", "Young", "Hill"), strict=True)]

        assert _heads(_write(_titled(_ITALIC, 10, [names[place * 5 % 6] for place in range(18)], per_page=3))) == []

    @pytest.mark.parametrize("text", ["\u56f31 The harbour", "\ud45c3 The harbour", "\uadf8\ub9bc 3. The harbour", "\u51fa\u5178\uff1aThe harbour",
                                      "Foto: Ann Lee", "Theorem 2", "Table of the tides"])
    def test_labels_of_captions(self, text):
        assert _LABEL.match(text)

    def test_numbers_of_two_kinds_are_two_styles(self):
        """'1.' and the '1)' under it, as reports in Korean have them."""
        assert _mark_of("1. The harbour") != _mark_of("1) The harbour") and _mark_of("i) The harbour") == _mark_of("ii) The harbour")
