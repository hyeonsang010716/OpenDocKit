"""The title of a section whose number the headings of the document skip."""

import pytest

from opendockit.extractors._pdf_model import _Line, _Page, _Paragraph
from opendockit.extractors._pdf_paragraphs import _ends_like_a_sentence, _section_number
from opendockit.extractors._pdf_skipped_sections import _Numbered, _reads_as_a_title, _skipped_sections
from tests.test_pdf_headings import _body, _text


_Row = tuple[float, str, float, str]


def _sections(*titles: tuple[str, str], between: dict[int, list[str]] | None = None) -> str:
    """A page with each (title, font) over two lines of text, at the size and the line gap of the text. `between`: lines
    of text set after the section with that place. The font 'gap' is that of the text, the title set apart from the text."""
    lines: list[_Row] = []
    top = 60.0
    for place, (title, font) in enumerate(titles):
        for part in title.split("\n"):
            lines.append((top, part, 10, "Times-Roman" if font == "gap" else font))
            top += 12.5
        top += 10 if font == "gap" else 0
        lines += _body(top, lines=["The samples were measured twice by each of the two readers, who did not know of the",
                                   "result of the other, and the mean of the two was taken where they did not agree."])
        top += 12.5 * 2
        for text in (between or {}).get(place, []):
            lines.append((top + 8, text, 10, "Times-Roman"))
            top += 20.5
        top += 12
    return _text(lines)


def _levels(text: str) -> dict[str, int]:
    return {line.lstrip("# "): line.count("#") for line in text.split("\n") if line.startswith("#")}


_BOLD, _PLAIN = "Times-Bold", "Times-Roman"
_BEFORE = (("1. Introduction", _BOLD), ("2. Methods", _BOLD), ("2.1. Patients", _BOLD))


class TestTheSectionTheHeadingsSkip:
    def test_the_title_between_two_numbers_is_a_heading(self):
        """'2.2. Devices' in the letters of the text, between '2.1.' and '2.3.' in bold."""
        text = _sections(("1. Introduction", _BOLD), ("2. Methods", _BOLD), ("2.1. Patients", _BOLD), ("2.2. Devices", _PLAIN),
                         ("2.3. Statistics", _BOLD), ("3. Results", _BOLD))

        levels = _levels(text)
        assert levels["2.2. Devices"] == levels["2.1. Patients"] == levels["2.3. Statistics"] == levels["3. Results"] + 1

    def test_two_titles_in_a_row_are_found(self):
        text = _sections(("1. Introduction", _BOLD), ("1.1. Aims", _BOLD), ("2. Methods", _PLAIN), ("2.1. Patients", _PLAIN),
                         ("2.2. Statistics", _BOLD), ("3. Results", _BOLD))

        levels = _levels(text)
        assert levels["2. Methods"] == levels["1. Introduction"] and levels["2.1. Patients"] == levels["1.1. Aims"]

    def test_nothing_is_skipped_before_the_first_and_after_the_last(self):
        """No heading after it says that '3.' is one."""
        text = _sections(("1. Introduction", _BOLD), ("2. Methods", _BOLD), ("2.1. Patients", _BOLD), ("2.2. Statistics", _BOLD),
                         ("3. Results", _PLAIN))

        assert "3. Results" in text and "# 3. Results" not in text

    def test_a_number_met_twice_says_nothing(self):
        """An item of a list has the number too."""
        text = _sections(("1. Introduction", _BOLD), ("2. Methods", _BOLD), ("2.1. Patients", _BOLD), ("2.2. Devices", _PLAIN),
                         ("2.3. Statistics", _BOLD), ("3. Results", _BOLD), between={2: ["2.2. Scales and rulers"]})

        assert "# 2.2." not in text

    def test_a_title_of_two_lines_is_one_heading(self):
        text = _sections(("1. Introduction", _BOLD), ("2. Methods", _BOLD), ("2.1. Patients", _BOLD),
                         ("2.2. Devices Used for the Measurement of the Samples of All of the Patients of\nthe Second Group", "gap"),
                         ("2.3. Statistics", _BOLD), ("3. Results", _BOLD))

        assert "# 2.2. Devices Used for the Measurement of the Samples of All of the Patients of the Second Group\n" in text

    def test_a_title_whose_first_line_is_the_shorter_one_is_whole(self):
        for first, second in (("Devices used in", "The Measurement of All of the Samples of the Group"),
                              ("Devices and methods", "used for the measurement of all of the samples of the group")):
            text = _sections(*_BEFORE, (f"2.2. {first}\n{second}", "gap"), ("2.3. Statistics", _BOLD), ("3. Results", _BOLD))
            assert f"# 2.2. {first} {second}\n" in text

    def test_the_text_right_under_the_title_is_not_taken_into_it(self):
        """Two lines of one paragraph, the text cut before its end."""
        text = _sections(*_BEFORE, ("2.2. Devices\nEach of the two devices was made in the year before the study and was used by", "gap"),
                         ("2.3. Statistics", _BOLD), ("3. Results", _BOLD))

        assert "# 2.2. Devices\n\nEach of the two" in text

    def test_the_second_item_of_a_list_is_no_chapter(self):
        """Under 'Chapter 2' the numbers go from '1.2' to '2.1': no heading has one part, so '2.' is an item."""
        text = _sections(("Chapter 1", _BOLD), ("1.1. Parts", _BOLD), ("1.2. Battery", _BOLD), ("2.1. Radio", _BOLD), ("2.2. Clock", _BOLD),
                         between={2: ["2. Insert the battery"]})

        assert "2. Insert the battery" in text and "# 2. Insert" not in text

    def test_an_item_beside_its_neighbour_is_no_title(self):
        """'1.' and '2.' in a section of a document whose chapters are numbered too."""
        text = _sections(("1. Parts", _BOLD), ("1.1. Battery", _BOLD), ("1.2. Lid", _BOLD), ("2.1. Radio", _BOLD), ("2.2. Clock", _BOLD),
                         ("3. Care", _BOLD), between={2: ["1. Open the lid", "2. Insert the battery"]})

        assert "2. Insert the battery" in text and "# 2. Insert" not in text

    def test_nothing_is_found_over_another_heading(self):
        text = _sections(*_BEFORE, ("2.2. Devices", _PLAIN), ("Acknowledgements of the Authors", _BOLD), ("2.3. Statistics", _BOLD),
                         ("3. Results", _BOLD))

        assert "# Acknowledgements" in text and "# 2.2." not in text

    def test_a_small_letter_opens_no_title(self):
        for item in ("2.2. rinse the samples", "2.2. \u00eatre \u00e0 l'heure"):
            text = _sections(*_BEFORE, (item, _PLAIN), ("2.3. Statistics", _BOLD), ("3. Results", _BOLD))
            assert item in text and "# 2.2." not in text

    def test_a_sentence_is_no_title(self):
        text = _sections(("1. Introduction", _BOLD), ("2. Methods", _BOLD), ("2.1. Patients", _BOLD),
                         ("2.2. We used two devices of one maker.", _PLAIN), ("2.3. Statistics", _BOLD), ("3. Results", _BOLD))

        assert "2.2. We used" in text and "# 2.2." not in text

    def test_a_gap_that_is_not_filled_stays(self):
        """'2.2' alone does not lead from '2.1' to '2.4'."""
        text = _sections(("1. Introduction", _BOLD), ("2. Methods", _BOLD), ("2.1. Patients", _BOLD), ("2.2. Devices", _PLAIN),
                         ("2.4. Statistics", _BOLD), ("3. Results", _BOLD))

        assert "# 2.2." not in text

    def test_headings_that_do_not_count_sections_skip_nothing(self):
        """The steps of a recipe have one depth: no numbers of sections."""
        text = _sections(("1. Flour and Water", _BOLD), ("2. Salt", _PLAIN), ("3. Yeast", _BOLD), ("4. Oven", _BOLD))

        assert "# 2. Salt" not in text


def _paragraph(text: str, size: float = 10.0) -> _Paragraph:
    return _Paragraph([_Line(0.0, size, 0.0, 100.0, line, size) for line in text.split("\n")])


class TestTheTextReadsAsATitle:
    @pytest.mark.parametrize("text", ["2.2. Devices", "3 'Small' Groups", "2.1 3D Models", "2.2. \uce21\uc815 \ubc29\ubc95",
                                      "2.2. \u6d4b\u91cf\u65b9\u6cd5", "4.3 Minimization of I(X, S) and I(G, S)"])
    def test_a_title(self, text):
        assert _reads_as_a_title(_paragraph(text), 10.0, _ends_like_a_sentence)

    @pytest.mark.parametrize("text", [
        "2.2. " + "A Long Row of " * 6,                                       # 24 words
        "2.2. " + "Representationlearning " * 6,                              # 143 characters
        "2.2. " + "\u6d4b\u91cf\u65b9\u6cd5" * 11,                            # 44 letters that count three
        "2.2. \u6d4b\u91cf\uff0c\u65b9\u6cd5", "2.2. \u6d4b\u91cf\u3002\u65b9\u6cd5",   # clauses
        "2.2. \u6d4b\u91cf\u65b9\u6cd5\u3002", "2.2. Devices;", "2.2. Devices,", "2.2. \u6d4b\u91cf\u3001",
        "2.2. 14.5", "2.2. mixing", "2.2. A\nB\nC\nDevices",
    ])
    def test_no_title(self, text):
        assert not _reads_as_a_title(_paragraph(text), 10.0, _ends_like_a_sentence)

    def test_a_note_smaller_than_the_text_is_no_title(self):
        assert not _reads_as_a_title(_paragraph("2.2. Devices", 8.0), 10.0, _ends_like_a_sentence)


class TestTheGap:
    """`_skipped_sections` on headings (`=`: named by the outline) and texts, one a line."""

    @staticmethod
    def _found(rows: str) -> dict[str, int]:
        page = _Page(number=1, width=595, height=842, lines=[], tables=[], has_images=False, view=(0, 0, 595, 842))
        numbered = []
        for row in rows.split("\n"):
            mark, text = row.strip().split(" ", 1)
            level = mark.count("#") + mark.count("=")
            text, *inner = text.split("|")
            number = _section_number(text)
            numbered.append(_Numbered(page, _paragraph(text), number, level, may_be_a_title=bool(number) and not level,
                                      outlined="=" in mark, inside=frozenset(map(_section_number, inner))))
        return {entry.line.text: level for entry, level in _skipped_sections(numbered)}

    def test_the_level_is_that_of_the_depth(self):
        assert self._found("# 1 One\n# 2 Two\n## 2.1 A\n- 2.2 B\n## 2.3 C\n- 3 Three\n## 3.1 D") == {"2.2 B": 2, "3 Three": 1}

    def test_a_depth_no_heading_has_is_not_found(self):
        assert self._found("## 1.1 A\n## 1.2 B\n- 2 Battery\n## 2.1 C\n## 2.2 D") == {}

    def test_the_outline_would_name_it(self):
        assert self._found("= 2 Two\n== 2.1 A\n- 2.2 B\n== 2.3 C") == {}
        assert self._found("= 2 Two\n== 2.1 A\n- 2.2 B\n## 2.3 C") == {"2.2 B": 2}

    def test_a_list_that_begins_inside_a_paragraph(self):
        """'1.' is the last line of the text that leads to the list."""
        assert self._found("# 1 One\n## 1.1 A\n- 2 Battery\n## 2.1 B\n# 3 Three") == {"2 Battery": 1}
        assert self._found("# 1 One\n## 1.1 A\n- Do this:|1 Open\n- 2 Battery\n## 2.1 B\n# 3 Three") == {}

    def test_a_heading_without_a_number_before_it_or_after_it(self):
        assert self._found("# 2 Two\n## 2.1 A\n### Aims\n- 2.2 B\n## 2.3 C") == {"2.2 B": 2}
        assert self._found("# 2 Two\n## 2.1 A\n- 2.2 B\n### Aims\n## 2.3 C") == {}
