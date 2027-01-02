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
        {"size": 7, "under": 7},               # far smaller than the body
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


def _headings(text: str) -> list[str]:
    return [line for line in text.split("\n") if line.startswith("#")]


def _sections(*titles: str, first: str = "On the Flow of Water in Narrow Channels") -> _Lines:
    """A title, 'Abstract' over its text and sections with these titles."""
    return [(60, first, 17, _BOLD), (110, "Abstract", 10, _BOLD), *_body(128, 10, lines=_SMALL),
            *(line for place, title in enumerate(titles)
              for line in [(220 + 120 * place, title, 14, _BOLD), *_body(250 + 120 * place, 11)])]


class TestTheLevel:
    @pytest.mark.parametrize("titles", [("The river", "The road", "The mill"), ("Introduction", "The road", "The mill")])
    def test_a_title_that_begins_with_a_number_is_no_section(self, titles):
        assert _headings(_paper(_sections(*titles, first="25 Years of Stone Bridges"))) == [
            "# 25 Years of Stone Bridges", "## Abstract", *(f"## {title}" for title in titles)]

    def test_a_document_that_begins_with_a_section(self):
        """An article without its title: the section it begins with is no title, though it stands alone on its level."""
        assert _headings(_paper(_sections("Introduction")[1:])) == ["# Abstract", "# Introduction"]

    def test_a_title_in_two_languages(self):
        """Two titles on the first level are no sections: those with numbers are."""
        page = [(60, "Die Brücken am Fluss", 17, _BOLD), *_body(80, 11), (190, "The Bridges on the River", 17, _BOLD),
                (230, "Abstract", 10, _BOLD), *_body(248, 10, lines=_SMALL), (330, "1. The river", 14, _BOLD), *_body(360, 11),
                (450, "2. The road", 14, _BOLD), *_body(480, 11)]

        assert _headings(_paper(page))[2:] == ["## Abstract", "## 1. The river", "## 2. The road"]

    def test_the_steps_of_a_manual_are_no_sections(self):
        steps = [line for place in range(4)
                 for line in [(60 + 90 * place, f"{place + 1}. Open the valve {place}", 12.5, _BOLD), *_body(80 + 90 * place, 11)]]

        found = _headings(_paper(_sections("Starting", "Stopping"), steps))

        assert found[:4] == ["# On the Flow of Water in Narrow Channels", "## Abstract", "## Starting", "## Stopping"]
        assert found[4:] == [f"### {place + 1}. Open the valve {place}" for place in range(4)]

    def test_a_document_without_headings_is_given_none(self):
        assert not _headings(_paper([(60, "Summary", 9, _BOLD), *_body(78, 9, lines=_SMALL), *_body(200, 11), *_body(300, 11)]))


class TestNamesThatAreNone:
    """Each of them on the second page of a document with sections."""

    @staticmethod
    def _after(page: _Lines) -> list[str]:
        return _headings(_paper(_sections("The river", "The road"), page))[4:]

    def test_a_list_of_names(self):
        names = ["Summary", "Funding", "References", "Declaration"]

        assert not self._after([*((60 + 20 * place, name, 9, _BOLD) for place, name in enumerate(names)), *_body(200, 11),
                                *_body(300, 11)])

    def test_the_label_of_a_figure(self):
        assert not self._after([(60, "References", 9, _BOLD), (84, "n = 31", 8, "Times-Roman"), *_body(200, 11), *_body(300, 11)])

    def test_a_name_over_one_sentence_is_a_heading(self):
        assert self._after([*_body(60, 11), (160, "Funding", 9, _BOLD), (172, "The authors had none.", 9, "Times-Roman"),
                            *_body(300, 11)]) == ["## Funding"]

    def test_a_name_over_a_first_line_that_stands_apart_is_a_heading(self):
        """The rest of the abstract is a paragraph of its own."""
        page = _sections("The river", "The road")
        del page[3:5]

        assert "## Abstract" in _headings(_paper(page))

    def test_a_name_met_twice(self):
        """The references of each of several papers, or of each chapter."""
        assert not self._after([(60, "References", 9, _BOLD), *_body(72, 9, lines=_SMALL), *_body(200, 11),
                                (400, "References", 9, _BOLD), *_body(412, 9, lines=_SMALL)])

    def test_a_name_over_the_next_subsection(self):
        """The references of a chapter: on the level of the chapters they would take its last subsections."""
        first = _sections("1. The river", "1.1. Its banks")
        page = [(60, "References", 9, _BOLD), *_body(72, 9, lines=_SMALL), (200, "1.2. Its floods", 14, _BOLD), *_body(230, 11),
                (350, "2. The road", 14, _BOLD), *_body(380, 11)]

        found = _headings(_paper(first, page))

        assert "### 1.2. Its floods" in found and "## References" not in found

    def test_the_first_page_of_a_paper_behind_a_cover(self):
        """Its title stands on both: a note on the authors beside the text is no section."""
        cover = [(60, "On the Flow of Water in Narrow Channels", 17, _BOLD), *_body(150, 11), *_body(300, 11)]
        note = [(640, "Author details", 8, _BOLD), *_body(652, 8, lines=_SMALL)]

        assert "## Author details" not in _headings(_paper(cover, [*_sections("The river", "The road", "The mill"), *note]))

    def test_the_names_of_the_columns_of_a_table(self):
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=A4)
        for y, text, size, font in _sections("The river", "The road"):
            pdf.setFont(font, size)
            pdf.drawString(72, A4[1] - y, text)
        pdf.showPage()
        for x, name in ((72, "Summary"), (310, "Coverage")):
            pdf.setFont(_BOLD, 9)
            pdf.drawString(x, A4[1] - 190, name)
            pdf.setFont("Times-Roman", 9)
            for place in range(4):
                pdf.drawString(x, A4[1] - 204 - 16.8 * place, f"{_SMALL[place % len(_SMALL)][x % 7:][:44].strip().capitalize()}.")
        pdf.setFont("Times-Roman", 11)
        for y, text, *_ in [*_body(60, 11), *_body(400, 11)]:
            pdf.drawString(72, A4[1] - y, text)
        pdf.save()

        assert "Summary" not in "".join(_headings(convert(buffer.getvalue(), "a.pdf").text))
