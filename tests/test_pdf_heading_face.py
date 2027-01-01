"""Pinned for docs/decisions/pdf.md: a line in the font and colour a document keeps for its headings is asked as a bold
line is (`_pdf_heading_face._mark_lines_in_the_face_of_headings`)."""

from __future__ import annotations

from dataclasses import replace
from io import BytesIO

import pytest

from opendockit import convert
from opendockit.extractors._pdf_heading_face import _face_of, _mark_lines_in_the_face_of_headings
from opendockit.extractors._pdf_model import _Line, _Page


_PLUM, _BLACK, _GREY = (0.51, 0.0, 0.32), (0, 0, 0), (0.45, 0.45, 0.45)
_TEXT = ("The company sold more in every region of the world than it did in the same", "months of the year before, and the margin rose with the sales it made there.")


def _page(pdf, parts, *, large, colour=_PLUM, text=_BLACK) -> None:
    """A large heading in the face of the headings, then the parts: a text of the body, or (text, font, colour, link)."""
    y = 780
    if large:
        pdf.setFillColorRGB(*colour)
        pdf.setFont("Helvetica", 18)
        pdf.drawString(60, y, large)
    y -= 40
    for part in parts:
        words, font, ink, link = part if isinstance(part, tuple) and len(part) == 4 else (part, "Times-Roman", text, False)
        pdf.setFillColorRGB(*ink)
        pdf.setFont(font, 10)
        for line in (words if isinstance(words, tuple) else (words,)):
            pdf.drawString(60, y, line)
            if link:
                pdf.linkURL("https://example.com/more", (60, y - 2, 60 + pdf.stringWidth(line, font, 10), y + 9))
            y -= 12
        y -= 10
    pdf.showPage()


def _convert(*pages, large=("Results of the year", "Outlook of the company"), **colours) -> list[str]:
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842))
    for parts, title in zip(pages, large, strict=True):
        _page(pdf, parts, large=title, **colours)
    pdf.save()
    return convert(buffer.getvalue(), "report.pdf").text.split("\n")


def _heading(text, *, font="Helvetica", colour=_PLUM, link=False):
    return text, font, colour, link


def _level(lines: list[str], text: str) -> int:
    """How many '#' the line with the text begins with; the text has to be there, as a line of its own."""
    line = next(line for line in lines if line.lstrip("# ") == text or line.lstrip("# ").startswith(f"[{text}]"))
    return len(line) - len(line.lstrip("#"))


_BODY = [_TEXT] * 6


class TestTheFaceOfHeadings:
    def test_a_line_at_the_size_of_the_text_in_the_face_of_the_headings_is_one(self):
        lines = _convert([_TEXT, _heading("Product sales"), *_BODY], [_TEXT, _heading("Dividend policy"), *_BODY])

        assert 0 < _level(lines, "Results of the year")
        assert _level(lines, "Product sales") > _level(lines, "Results of the year")
        assert _level(lines, "Dividend policy") == _level(lines, "Product sales")

    @pytest.mark.parametrize("line", [
        _heading("Product sales", colour=_BLACK), _heading("Product sales", colour=_GREY), _heading("Product sales", font="Times-Roman"),
        _heading("Product sales", link=True), _heading("Figure 3. Product sales"), _heading("The sales rose in all of the regions.")],
        ids=["black", "grey", "another font", "link", "caption", "sentence"])
    def test_a_line_that_is_not_set_as_the_headings_are_or_is_no_title_stays_text(self, line):
        lines = _convert([_TEXT, line, *_BODY], [_TEXT, _heading("Dividend policy"), *_BODY])

        assert _level(lines, line[0]) == 0
        assert _level(lines, "Dividend policy") > 0

    @pytest.mark.parametrize(("colour", "text"), [(_GREY, _BLACK), (_BLACK, _GREY), (_PLUM, _PLUM)])
    def test_headings_told_by_their_font_or_a_grey_alone_say_nothing(self, colour, text):
        lines = _convert([_TEXT, _heading("Product sales", colour=colour), *_BODY], [_TEXT, _heading("Dividend policy", colour=colour), *_BODY],
                         colour=colour, text=text)

        assert _level(lines, "Product sales") == _level(lines, "Dividend policy") == 0

    def test_long_lines_in_the_face_are_notes(self):
        note = "This is a note of the board on the sales of the company, which it has set in a colour of its own here"
        lines = _convert([_TEXT, _heading("Product sales"), *_BODY, _heading(note), *_BODY], [*_BODY, _TEXT])

        assert _level(lines, "Product sales") == 0

    def test_a_face_seen_large_on_one_page_alone_is_not_kept_for_headings(self):
        lines = _convert([_TEXT, _heading("Product sales"), *_BODY], [_TEXT, _heading("Dividend policy"), *_BODY],
                         large=("Results of the year", None))

        assert _level(lines, "Product sales") == _level(lines, "Dividend policy") == 0

    def test_lines_that_follow_each_other_in_the_face_are_a_text(self):
        names = [_heading("Anna Berg"), _heading("Carl Dahl"), _heading("Eva Falk")]
        lines = _convert([_TEXT, *(part for name in names for part in (name, "")), *_BODY], [_TEXT, _heading("Dividend policy"), *_BODY])

        assert [_level(lines, name[0]) for name in names] == [0, 0, 0]
        assert _level(lines, "Dividend policy") > 0

    def test_a_face_much_of_the_text_is_set_in_says_nothing(self):
        notes = [part for number in range(6) for part in (_TEXT, _heading(f"Note of the board on region {'ABCDEF'[number]}"))]
        lines = _convert([*notes, _TEXT], [*notes, _TEXT])

        assert _level(lines, "Note of the board on region A") == 0

    def test_a_line_half_in_the_face_is_none(self):
        """The words of a link or a name are set in the colour inside a line of the text."""
        plum = [{"text": letter, "fontname": "ABCDEF+Helvetica-Light", "non_stroking_color": _PLUM} for letter in "sales"]
        black = [{**char, "non_stroking_color": (0,)} for char in plum]

        assert _face_of(plum) == ("Helvetica", _PLUM)
        assert _face_of(plum + black) is None
        assert _face_of([{"text": "3", "fontname": "Helvetica", "non_stroking_color": _PLUM}]) is None

    def test_a_number_set_apart_from_its_title_keeps_the_face(self):
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        for number, title in enumerate(("Results of the year", "Outlook of the company"), start=1):
            pdf.setFillColorRGB(*_PLUM)
            pdf.setFont("Helvetica", 10)
            pdf.drawString(60, 700, f"{number}.")
            pdf.drawString(90, 700, f"Product sales {'ab'[number - 1]}")
            _page(pdf, [_TEXT, "", "", *_BODY], large=title)
        pdf.save()
        lines = convert(buffer.getvalue(), "report.pdf").text.split("\n")

        assert _level(lines, "1. Product sales a") > 0


def _line(text, *, size=10.0, face=("Helvetica", _PLUM), top=0.0, x0=60.0):
    return _Line(top=top, bottom=top + size, x0=x0, x1=x0 + len(text) * size / 2, text=text, size=size, face=face)


_TEXT_FACE = ("Times", (0.0,))


def _marked(lines, *, large="Results of the year", face=("Helvetica", _PLUM), body=2000) -> list[bool]:
    """Which of the lines come out with the weight of a heading, where two pages have a large line in the face."""
    pages = [_Page(number=number, width=595, height=842, tables=[], has_images=False, view=None,
                   lines=[_line(large, size=20, face=face), _line("a" * (body // 2), face=_TEXT_FACE, top=40),
                          *(lines if number == 1 else [])]) for number in (1, 2)]
    _mark_lines_in_the_face_of_headings(pages, 10.0)
    return [line.bold for line in lines]


class TestWhichLinesAreMarked:
    def test_a_heading_of_two_lines(self):
        assert _marked([_line("Sales in the north", top=100), _line("and in the south", top=112)]) == [True, True]

    def test_titles_with_a_table_between_them_do_not_follow_each_other(self):
        """The lines of a table that was found are none of the lines of the page."""
        assert _marked([_line(f"Sales {name}", top=top) for name, top in (("north", 100), ("south", 200), ("west", 300))]) == [True] * 3

    @pytest.mark.parametrize("large", ["12.4 bn", "44 sites", "38 %", "We sold more in all of the regions."])
    def test_a_figure_or_a_sentence_set_large_is_no_heading_to_learn_from(self, large):
        assert _marked([_line("Product sales", top=100)], large=large) == [False]

    def test_the_number_of_a_section_is_no_figure(self):
        assert _marked([_line("Product sales", top=100)], large="2 Results of the year") == [True]

    @pytest.mark.parametrize(("under", "marked"), [("Chief of finance", False), ("44 %", False), ("\u2022 sold more", True),
                                                   ("The company sold more in every region", True)])
    def test_a_line_right_over_a_short_one_is_a_name_or_a_label(self, under, marked):
        assert _marked([_line("Anna Berg", top=100), _line(under, face=_TEXT_FACE, top=112)]) == [marked, False]

    def test_a_short_line_further_down_or_beside_is_not_its_value(self):
        assert _marked([_line("Product sales", top=100), _line("North", face=_TEXT_FACE, top=140)]) == [True, False]
        assert _marked([_line("Product sales", top=100), _line("North", face=_TEXT_FACE, top=112, x0=400)]) == [True, False]

    @pytest.mark.parametrize("text", ["the plan for the region", "발행 책임자\u3002", "\u767a\u884c\u8005\u3067\u3057\u305f\u3002", "[그림 1] 공장 전경", "<표 2> 매출 추이",
                                      "図1 工場の全景", "出典 総務省"])
    def test_the_middle_of_a_sentence_its_end_and_captions_are_none(self, text):
        assert _marked([_line(text, top=100)]) == [False]

    @pytest.mark.parametrize("text", ["제품 판매 현황", "表彰", "【概要】", "[부록] 용어"])
    def test_titles_that_look_like_captions_are_titles(self, text):
        assert _marked([_line(text, top=100)]) == [True]

    @pytest.mark.parametrize(("share", "marked"), [(0.04, True), (0.07, False)])
    def test_a_twentieth_of_the_text_at_most_is_in_the_face(self, share, marked):
        lines = [_line("x" * 40, top=100 + 100 * number, face=("Helvetica", _PLUM)) for number in range(round(2000 * share / 40))]
        lines = [replace(line, text="Sales " + line.text[6:]) for line in lines]
        assert _marked(lines) == [marked] * len(lines)

    @pytest.mark.parametrize(("colour", "marked"), [
        ((0.0, 0.9, 0.3, 0.4), True), ((0.0, 0.0, 0.0, 0.6), False), ((0.3, 0.3, 0.3, 0.6), False),
        ((0.3, 0.3, 0.4), False), ((0.2, 0.2, 0.4), True), ((40.0, 0.0, 0.0), False), ((1.0,), False)],
        ids=["ink", "grey ink", "rich grey ink", "almost grey", "navy", "a grey of Lab", "one part"])
    def test_what_is_a_colour(self, colour, marked):
        face = ("Helvetica", colour)
        assert _marked([_line("Product sales", top=100, face=face)], face=face) == [marked]
