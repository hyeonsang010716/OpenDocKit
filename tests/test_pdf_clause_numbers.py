"""Pinned for docs/decisions/pdf-flow.md: a clause number set in the gutter, its text an inch to its right on the same
baseline, is read in front of its text (`_pdf_pieces._clause_number_joints`)."""

from __future__ import annotations

from io import BytesIO

import pytest

from opendockit import convert
from opendockit.extractors._pdf_pieces import _CLAUSE_NUMBER, _clause_number_joints


_CLAUSES = [("5.3.", "Warning signals for the first race of each day are made at eleven."),
            ("5.4.", "On the last day no warning signal is made after three in the afternoon."),
            ("5.5.", "No more than three races are sailed a day, whatever the weather.")]
# a paragraph at the left edge right above the numbers: pdfminer reads the numbers on with it, as a column of their own
_ABOVE = ("The schedule below is set by the race committee and may be changed by a notice posted",
          "on the official notice board no later than two hours before the first warning signal.")


def _pdf(draw) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setFont("Helvetica", 11)
    draw(pdf)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _clauses(pdf, rows=_CLAUSES, text_x=107, top=760) -> None:
    for index, line in enumerate(_ABOVE):
        pdf.drawString(71, top - index * 14, line)
    for index, row in enumerate(rows):
        y = top - 36 - index * 20
        pdf.drawString(71, y, row[0])
        pdf.drawString(text_x, y, row[1])
        if len(row) > 2:  # a third piece on the row
            pdf.drawRightString(520, y, row[2])


def _text(draw) -> str:
    return convert(_pdf(draw), "a.pdf").text


def _chapter(pdf, rows=_CLAUSES) -> None:
    """'1.0 Introduction' at 16pt over clauses at 11pt, all on the same two places: '1.0' ends nearer its text than
    16pt, the clause numbers farther than 11pt. The space drawn after '1.0' (as Word writes it) is what makes pdfminer
    split the two."""
    pdf.setFont("Helvetica", 16)
    pdf.drawString(71, 700, "1.0 ")
    pdf.drawString(107, 700, "Introduction")
    pdf.setFont("Helvetica", 11)
    _clauses(pdf, rows, top=690)


def _pieces(pdf_bytes: bytes) -> list:
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LAParams, LTTextLineHorizontal

    found = []

    def walk(item) -> None:
        if isinstance(item, LTTextLineHorizontal):
            found.append(item)
        for child in getattr(item, "_objs", ()):
            walk(child)

    for page in extract_pages(BytesIO(pdf_bytes), laparams=LAParams()):
        walk(page)
    return found


class TestClauseNumbersInTheGutter:
    def test_each_number_is_read_in_front_of_its_text(self):
        lines = _text(_clauses).split("\n")

        assert all(f"{number} {line}" in lines for number, line in _CLAUSES)

    def test_numbers_of_more_levels_and_wider_gutters(self):
        rows = [("2.6.4", "biometric information;"), ("2.6.5", "personal opinions, views or preferences; and"),
                ("2.6.6", "correspondence sent by a person of a personal nature.")]

        lines = _text(lambda pdf: _clauses(pdf, rows, text_x=135)).split("\n")

        assert all(f"{number} {line}" in lines for number, line in rows)

    def test_rows_with_more_than_two_pieces_are_not_clauses(self):
        # a row of a table: the number, its item and an amount
        rows = [("1.1", "Survey of the site", "1,200"), ("1.2", "Drawings and permits", "3,400"),
                ("1.3", "Foundations and walls", "15,600")]

        assert "1.1 Survey" not in _text(lambda pdf: _clauses(pdf, rows))

    def test_a_value_repeated_down_a_column_is_not_a_numbering(self):
        rows = [("5.3.", line) for _, line in _CLAUSES]

        lines = _text(lambda pdf: _clauses(pdf, rows)).split("\n")

        # (the first row is one line already: pdfminer draws it with the line above)
        assert not any(f"5.3. {line}" in lines for _, line in rows[1:])
        assert all(line in lines for _, line in rows[1:])

    def test_a_larger_number_of_the_place_is_joined(self):
        lines = _text(_chapter).split("\n")

        assert any(line.endswith("1.0 Introduction") for line in lines)
        assert "1.0" not in lines

    def test_a_larger_number_does_not_show_the_place(self):
        # one clause number a size from its text ('5.3.' is one line with its text already) and '1.0' nearer: one
        # number shows no gutter
        pieces = _pieces(_pdf(lambda pdf: _chapter(pdf, _CLAUSES[:2])))

        joined = _clause_number_joints(pieces, {})

        assert not any(pieces[number].get_text().strip() == "1.0" for number in joined)
        assert joined == {}

@pytest.mark.parametrize(("text", "number"), [
    ("5.", True), ("5.4.", True), ("2.6.5", True), ("13.1", True), ("100.2.3.", True),
    ("2024", False), ("1,200", False), ("5.4.a", False), ("(a)", False), ("1234.5", False), (".5", False),
    ("0.5", False), ("0.75", False), ("05.1", False),
])
def test_what_is_a_clause_number(text, number):
    assert bool(_CLAUSE_NUMBER.fullmatch(text)) is number
