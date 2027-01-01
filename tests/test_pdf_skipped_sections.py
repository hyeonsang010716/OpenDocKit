"""The title of a section whose number the headings of the document skip."""

from tests.test_pdf_headings import _body, _text


_Row = tuple[float, str, float, str]


def _sections(*titles: tuple[str, str], between: dict[int, list[str]] | None = None) -> str:
    """A page with each (title, font) over two lines of text, at the size and the line gap of the text. `between`: lines
    of text set after the section with that place."""
    lines: list[_Row] = []
    top = 60.0
    for place, (title, font) in enumerate(titles):
        for part in title.split("\n"):
            lines.append((top, part, 10, font))
            top += 12.5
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
