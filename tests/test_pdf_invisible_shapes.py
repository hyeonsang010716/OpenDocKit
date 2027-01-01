"""Pinned for docs/decisions/pdf.md: a shape painted wholly transparent is not on the page
(`_pdf_pdfminer._paint_path_inside_its_clip`)."""

from __future__ import annotations

from io import BytesIO

import pdfplumber
import pytest

from opendockit import convert


_ROWS = [("", "2025", "2026"), ("Revenues", "90,234", "109,896"), ("Cost of revenues", "36,361", "41,271"),
         ("Research", "13,556", "17,032"), ("Sales", "6,172", "7,606"), ("Income", "30,606", "39,696")]
_LEFT, _WIDE, _STEP = (62, 395, 464), (142, 68, 68), 17.5


def _slide(paint) -> str:
    """A table on light stripes with lines between its columns. Each text stands in a box that reaches over those of the rows
    above and below it, painted by `paint(pdf, box)`."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(600, 300))
    for number in range(0, len(_ROWS), 2):
        pdf.setFillColorRGB(0.95, 0.96, 0.97)
        pdf.rect(58, 236 - number * _STEP, 480, _STEP, stroke=0, fill=1)
    for x in (394, 463):
        pdf.line(x, 236 - (len(_ROWS) - 1) * _STEP, x, 236 + _STEP)
    for number, row in enumerate(_ROWS):
        y, inset = 241 - number * _STEP, 14 if number in (2, 3, 4) else 0
        for column, cell in enumerate(row):
            pdf.saveState()
            paint(pdf, (_LEFT[column] + inset, y - 8.4, _WIDE[column] - 2 * inset, 24.2))
            pdf.restoreState()
            pdf.setFillGray(0)
            pdf.setFont("Helvetica", 9)
            pdf.drawString(_LEFT[column] + inset + 7, y, cell)
    pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf").text


def _page(content: str, states: str) -> bytes:
    """A page with this content and these graphics states."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Contents 4 0 R /Resources << /ExtGState << {states} >> >> >>",
               f"<< /Length {len(content)} >>\nstream\n{content}\nendstream"]
    data, places = "%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        places.append(len(data))
        data += f"{number} 0 obj\n{body}\nendobj\n"
    table = "".join(f"{place:010d} 00000 n \n" for place in places)
    return (f"{data}xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}"
            f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(data)}\n%%EOF").encode()


def _has_rows(text: str) -> bool:
    return all(f"| {' | '.join(row)} |" in text for row in _ROWS[1:])


class TestShapesNobodySees:
    @pytest.mark.parametrize(("stroke", "fill"), [(0, 1), (1, 0), (1, 1)])
    def test_boxes_under_the_texts_of_a_slide_are_no_cells(self, stroke, fill):
        def paint(pdf, box):
            pdf.setFillAlpha(0)
            pdf.setStrokeAlpha(0)
            pdf.rect(*box, stroke=stroke, fill=fill)

        text = _slide(paint)

        assert _has_rows(text) and "\N{BLACK SQUARE}" not in text

    def test_lines_around_a_transparent_ground_are_cells(self):
        """A grid whose cells are filled with nothing: its lines are seen."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(520, 300))
        pdf.setFillAlpha(0)
        for row in range(3):
            for column in range(2):
                pdf.rect(60 + 100 * column, 200 - 20 * row, 100, 20, stroke=1, fill=1)
        pdf.setFillAlpha(1)
        for row, cells in enumerate((("Name", "Town"), ("Ann", "Oslo"), ("Ben", ""))):
            for column, cell in enumerate(cells):
                pdf.drawString(66 + 100 * column, 206 - 20 * row, cell)
        pdf.showPage()
        pdf.save()

        assert "| Name | Town |\n| --- | --- |\n| Ann | Oslo |\n| Ben | |" in convert(buffer.getvalue(), "a.pdf").text

    @pytest.mark.parametrize(("drawn", "seen"), [
        ("/Fill gs BOX B", [(True, False)]), ("/Line gs BOX B", [(False, True)]), ("/Both gs BOX B", []),
        ("/Fill gs BOX f", []), ("/Line gs BOX f", [(False, True)]),
        ("/Line gs BOX S", []), ("/Fill gs BOX S", [(True, False)]),
        ("/Faint gs BOX B", [(True, True)]), ("/Trace gs BOX B", []),
        ("q /Both gs Q BOX B", [(True, True)]), ("/Both gs q BOX B Q", []), ("/Both gs q /Seen gs Q BOX B", [])])
    def test_what_is_seen_of_a_box(self, drawn, seen):
        """Its line and its ground each by their own opacity, which the graphics state keeps and gives back."""
        states = {"Fill": "/ca 0", "Line": "/CA 0", "Both": "/ca 0 /CA 0", "Faint": "/ca 0.01 /CA 0.01", "Trace": "/ca 0.001 /CA 0.001",
                  "Seen": "/ca 1 /CA 1"}
        page = _page(drawn.replace("BOX", "100 100 50 50 re"), " ".join(f"/{name} << {state} >>" for name, state in states.items()))

        with pdfplumber.open(BytesIO(page)) as pdf:
            assert [(bool(rect["stroke"]), bool(rect["fill"])) for rect in pdf.pages[0].rects] == seen
