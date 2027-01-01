"""The names of sections set smaller than the body ('Abstract' over the abstract, 'Funding' at the end) are headings
(`_pdf_section_names._named_sections`)."""

from io import BytesIO

import pytest

from opendockit import convert
from tests.test_pdf_headings import _BODY, _body


_BOLD = "Times-Bold"
_SMALL = [line[:70] for line in _BODY]
_Lines = list[tuple[float, str, float, str]]


def _paper(*pages: _Lines) -> str:
    """The text of a PDF with these pages, each a list of (y from the top, text, size, font) at the left margin."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for lines in pages:
        for y, text, size, font in lines:
            pdf.setFont(font, size)
            pdf.drawString(72, A4[1] - y, text)
        pdf.showPage()
    pdf.save()
    return "\n".join(section.text for section in convert(buffer.getvalue(), "a.pdf").sections)


def _first_page(name: str = "Abstract", size: float = 10, font: str = _BOLD, under: float = 10, gap: float = 18) -> _Lines:
    """The title, the abstract in `under` points and two numbered sections over a text in 11 points."""
    return [(60, "On the Flow of Water in Narrow Channels", 17, _BOLD), (110, name, size, font), *_body(110 + gap, under, lines=_SMALL),
            (220, "1. Introduction", 14, _BOLD), *_body(250, 11), *_body(330, 11), (420, "2. Methods", 14, _BOLD), *_body(450, 11),
            *_body(530, 11)]


class TestTheNameOfTheAbstract:
    def test_it_is_a_heading_on_the_level_of_the_sections(self):
        text = _paper(_first_page())

        assert "\n## Abstract\n" in text and "\n## 1. Introduction\n" in text
        assert text.startswith("# On the Flow")

    @pytest.mark.parametrize("name", ["ABSTRACT", "Summary", "Resumen", "Zusammenfassung"])
    def test_its_other_names(self, name):
        assert f"## {name}\n" in _paper(_first_page(name))

    @pytest.mark.parametrize("change", [
        {"name": "Our method"},                # not the name of a section
        {"name": "Abstract: water"},           # text goes on after it
        {"font": "Times-Roman"},               # not bold
        {"size": 7},                           # far smaller than the text
        {"size": 9, "under": 10},              # smaller than the text under it
        {"gap": 75},                           # not over the text
    ])
    def test_what_is_none(self, change):
        text = _paper(_first_page(**change))

        assert f"# {change.get('name', 'Abstract')}" not in text and change.get("name", "Abstract") in text

    def test_a_paper_whose_sections_have_names_we_do_not_know(self):
        """In Turkish: on the level the titles of its sections share."""
        lines = [(y, text.replace("1. Introduction", "Analiz").replace("2. Methods", "Gereçler"), size, font)
                 for y, text, size, font in _first_page()]

        text = _paper(lines)

        assert "\n## Abstract\n" in text and "\n## Analiz\n" in text


class TestTheNamesAtTheEnd:
    _END: _Lines = [*_body(60, 11), *_body(150, 11), (260, "Funding", 8, _BOLD), *_body(272, 8, lines=_SMALL),
                    (330, "Consent for publication", 8, _BOLD), *_body(342, 8, lines=_SMALL), (400, "References", 8, _BOLD),
                    *_body(412, 8, lines=_SMALL)]

    def test_they_are_headings_on_the_level_of_the_sections(self):
        text = _paper(_first_page(), self._END)

        assert all(f"\n## {name}\n" in text for name in ("Funding", "Consent for publication", "References"))

    def test_a_note_on_the_first_page_is_none(self):
        """'Funding information' beside the text, over a note on the authors."""
        note = [(640, "Funding information", 8, _BOLD), *_body(652, 8, lines=_SMALL)]

        text = _paper([*_first_page(), *note])

        assert "Funding information" in text and "# Funding information" not in text

    def test_other_small_bold_lines_are_none(self):
        page = [(y, text.replace("Funding", "Panel of the left"), size, font) for y, text, size, font in self._END]

        text = _paper(_first_page(), page)

        assert "Panel of the left" in text and "# Panel of the left" not in text and "\n## References\n" in text
