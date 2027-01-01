"""Boxes drawn on a page that the table search finds and that are no tables."""

import pytest

from opendockit import convert
from opendockit.extractors._pdf_ruled_tables import _runs_over_the_outside
from tests.test_pdf import _korean_pdf


_SENTENCES = [
    "The harbour authority counted every berth along the northern quay in the spring of the year.",
    "Its clerks wrote the name of each vessel into the register and the sum that its master paid.",
    "A storm in the autumn broke the outer mole and the works went on until the following summer.",
    "The council voted the money for the repair after a long debate about who should bear the cost.",
    "Since then the register has been kept in the same hand and the same ink on the same paper.",
    "Visitors may read it in the hall of the authority on the mornings of the first week of a month.",
    "No page has been lost, and the oldest entry is that of a brig from the far side of the sound.",
    "The last entry of every year is signed by the master of the harbour and by two of the clerks.",
]


class TestBorderThroughRunningText:
    """A coloured band down the side of a page with a white box for the text laid over most of it: the side of the band
    under the white box is seen by nobody, and with the frame around the text it made the page a table of two columns."""

    @staticmethod
    def _framed_page(pdf, lines: list[str], *, hidden_edge: bool = True) -> None:
        if hidden_edge:
            pdf.setFillColorRGB(0.6, 0.76, 0.84)
            pdf.rect(437, 40, 122, 760, stroke=0, fill=1)  # the band, whose left side lies under the white box
        pdf.setFillColorRGB(1, 1, 1)
        pdf.rect(36, 55, 506, 730, stroke=0, fill=1)
        pdf.setFillColorRGB(0, 0.4, 0.6)
        for x, y, width, height in ((36, 55, 2, 730), (540, 55, 2, 730), (36, 55, 506, 2), (36, 783, 506, 2), (36, 765, 506, 2)):
            pdf.rect(x, y, width, height, stroke=0, fill=1)
        pdf.setFillColorRGB(0, 0, 0)
        pdf.drawString(44, 771, "Bulletin of the harbour")
        for index, line in enumerate(lines):
            pdf.drawString(44, 740 - index * 16, line)

    def test_lines_that_read_on_over_a_hidden_edge_are_not_cut_into_two_cells(self):
        text = convert(_korean_pdf(lambda pdf, index: self._framed_page(pdf, _SENTENCES)), "a.pdf").text

        assert "| --- |" not in text and "<table" not in text
        assert all(sentence in " ".join(text.split()) for sentence in _SENTENCES)

    def test_table_whose_cells_keep_their_padding_stays_a_table(self):
        """The same frame with a real border: a name in the left column and a sum in the right one on every row."""
        rows = [(f"Berth {index + 1} of the northern quay", f"{index + 3},450") for index in range(8)]

        def draw(pdf, index):
            pdf.grid([36, 437, 542], [740 - row * 16 + 12 for row in range(9)])
            for row, (name, amount) in enumerate(rows):
                pdf.drawString(44, 740 - row * 16, name)
                pdf.drawString(445, 740 - row * 16, amount)

        text = convert(_korean_pdf(draw), "a.pdf").text

        assert "| Berth 1 of the northern quay | 3,450 |" in text and "| Berth 8 of the northern quay | 10,450 |" in text

    def test_two_bars_that_cross_between_paragraphs_are_no_table(self):
        """With the white ground under them the bars are a table of four cells, whose outer sides cut the lines of the paragraphs."""
        def draw(pdf, index):
            pdf.setFillColorRGB(1, 1, 1)
            pdf.rect(160, 480, 272, 240, stroke=0, fill=1)
            pdf.setFillColorRGB(0.9, 0.6, 0.3)
            pdf.rect(290, 480, 12, 240, stroke=0, fill=1)
            pdf.rect(160, 594, 272, 12, stroke=0, fill=1)
            pdf.setFillColorRGB(0, 0, 0)
            for x in (50, 330):
                for top in (705, 580):
                    for number in range(6):
                        pdf.drawString(x, top - 14 * number, "m" * 19)

        text = convert(_korean_pdf(draw), "a.pdf").text

        assert "| --- |" not in text and "<table" not in text
        assert text.count("m" * 19) == 24

    @pytest.mark.parametrize(("left", "lines", "upright", "found"), [
        (95, 5, True, True), (195, 5, True, True), (95, 4, True, False), (150, 5, True, False), (95, 8, False, False)])
    def test_lines_over_the_left_or_the_right_side(self, left, lines, upright, found):
        def letter(x0: float, line: int, stands: bool = True) -> dict:
            return {"x0": x0, "x1": x0 + 6, "top": 12.0 * line, "bottom": 12.0 * line + 8, "upright": stands}

        chars = [letter(120, line) for line in range(8)]
        chars += [letter(left + 6 * step, line, upright) for line in range(lines) for step in range(-1, 3)]

        assert _runs_over_the_outside(chars, [(100, -1), (200, 1)], 100, 200) is found
        within = [char for char in chars if not (char["x1"] <= 100 or char["x0"] >= 200)]
        assert not _runs_over_the_outside(within, [(100, -1), (200, 1)], 100, 200)
        beside = [letter(x0, line) for line in range(8) for x0 in (70, 230)]  # the text of the columns beside the table
        assert not _runs_over_the_outside(within + beside, [(100, -1), (200, 1)], 100, 200)

    def test_lines_that_run_over_either_side_are_counted_together(self):
        chars = [{"x0": x0, "x1": x0 + 6, "top": 12.0 * line, "bottom": 12.0 * line + 8, "upright": True}
                 for line in range(8) for x0 in (120, *((89, 97) if line < 3 else (197, 205) if line < 6 else ()))]

        assert _runs_over_the_outside(chars, [(100, -1), (200, 1)], 100, 200)
        assert not _runs_over_the_outside([char for char in chars if char["x0"] < 190], [(100, -1), (200, 1)], 100, 200)

    @pytest.mark.parametrize(("ground", "is_ground"), [((0, 370, 595, 842), True), ((20, 370, 540, 800), False)])
    def test_the_ground_of_a_slide_around_such_bars_is_no_table(self, ground, is_ground):
        """A ground as large as the page, with a foot of two rows, takes the text of the slide into one cell; a form with a
        drawing in its largest cell stays a table."""
        left, bottom, right, top = ground

        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            pdf.grid([left, right], [410, top])
            pdf.grid([left, 400, right], [bottom - (370 if is_ground else 0), bottom, 410])
            pdf.drawString(30, bottom + 2, "Foot")
            pdf.drawString(410, bottom + 2, "10")
            pdf.setFillColorRGB(1, 1, 1)
            pdf.rect(160, 480, 272, 240, stroke=0, fill=1)
            pdf.setFillColorRGB(0.9, 0.6, 0.3)
            pdf.rect(290, 480, 12, 240, stroke=0, fill=1)
            pdf.rect(160, 594, 272, 12, stroke=0, fill=1)
            pdf.setFillColorRGB(0, 0, 0)
            for x in (50, 330):
                for start in (705, 580):
                    for number in range(6):
                        pdf.drawString(x, start - 14 * number, "m" * 19)

        text = convert(_korean_pdf(draw), "a.pdf").text

        assert text.count("m" * 19) == 24
        assert ("| --- |" not in text and "<table" not in text) is is_ground

    def test_a_table_with_a_note_in_a_box_in_its_largest_cell_stays_a_table(self):
        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            pdf.grid([40, 120, 500], [600, 620, 760])
            pdf.grid([200, 400], [660, 690, 720])
            for x, y, text in ((45, 740, "Remarks"), (205, 700, "Seen by the clerk"), (45, 605, "Date"), (125, 605, "4 May")):
                pdf.drawString(x, y, text)

        assert "| Date | 4 May |" in convert(_korean_pdf(draw), "a.pdf").text

    @pytest.mark.parametrize("rows", [1, 9])
    def test_a_first_cell_that_is_a_hair_too_full_does_not_lose_the_table(self, rows):
        """One row of labels and values, or a header over blank rows: all the text there is stands in one line."""
        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            pdf.grid([40, 41 + pdf.stringWidth("Invoice number", "Helvetica", 10), 200, 260, 400], [752 - 16 * row for row in range(rows + 1)])
            for x, text in ((42, "Invoice number"), (112, "A-1009"), (202, "Date"), (262, "2025-10-09")):
                pdf.drawString(x, 740, text)

        assert "| Invoice number | A-1009 | Date | 2025-10-09 |" in convert(_korean_pdf(draw), "a.pdf").text

    def test_a_first_letter_on_the_outer_rule_does_not_lose_the_table(self):
        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            pdf.grid([44, 140, 300], [752 - 16 * row for row in range(9)])
            for row in range(8):
                pdf.drawString(42, 740 - 16 * row, f"Mole {row}")
                pdf.drawString(150, 740 - 16 * row, f"{row}.5")

        assert "| Mole 3 | 3.5 |" in convert(_korean_pdf(draw), "a.pdf").text

    @pytest.mark.parametrize("ruled", [True, False])
    def test_a_side_drawn_as_a_line_is_the_side_of_a_table(self, ruled):
        """A table of long addresses runs over its last side on every row; the same boxes without a line are a ground."""
        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            for row in range(8):
                pdf.setFillColorRGB(*((0.9, 0.9, 0.9) if row % 2 else (0.8, 0.8, 0.8)))
                for x, width in ((40, 100), (140, 60)):
                    pdf.rect(x, 736 - 16 * row, width, 16, stroke=ruled, fill=1)
                pdf.setFillColorRGB(0, 0, 0)
                pdf.drawString(44, 740 - 16 * row, f"Mole {row}")
                pdf.drawString(144, 740 - 16 * row, "m" * 12)

        assert ("| Mole 3 | mmm" in convert(_korean_pdf(draw), "a.pdf").text) is ruled

    @pytest.mark.parametrize("sides", ["open", "curved", "slanting", "panel"])
    def test_other_ways_to_draw_a_side(self, sides):
        """Lines between the rows that end at the open side of a table, or a frame with round corners, say so too; a slanting line or a
        panel with round corners behind the cells does not."""
        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            if sides == "panel":
                pdf.setFillColorRGB(0.7, 0.8, 0.9)
                pdf.roundRect(40, 624, 160, 128, 6, stroke=0, fill=1)
            for row in range(8):
                pdf.setFillColorRGB(*((0.9, 0.9, 0.9) if row % 2 else (0.8, 0.8, 0.8)))
                for x, width in ((40, 100), (140, 60)):
                    pdf.rect(x, 736 - 16 * row, width, 16, stroke=0, fill=1)
                pdf.setFillColorRGB(0, 0, 0)
                pdf.drawString(44, 740 - 16 * row, f"Mole {row}")
                pdf.drawString(144, 740 - 16 * row, "m" * 12)
                if sides == "open":
                    pdf.line(40, 736 - 16 * row, 200, 736 - 16 * row)
            if sides == "curved":
                pdf.roundRect(40, 624, 160, 128, 6)
            if sides == "slanting":
                pdf.line(200, 624, 300, 752)

        assert ("| Mole 3 | mmm" in convert(_korean_pdf(draw), "a.pdf").text) is (sides in ("open", "curved"))

    def test_marks_beside_a_table_are_not_the_rest_of_its_lines(self):
        chars = [{"x0": x0, "x1": x0 + 6, "top": 12.0 * line, "bottom": 12.0 * line + 8, "upright": True}
                 for line in range(8) for x0 in (120, 196)]
        near, far = ([*chars, *({**char, "x0": x0, "x1": x0 + 4} for char in chars[::2])] for x0 in (204, 205))

        assert _runs_over_the_outside(near, [(200, 1)], 100, 200)
        assert not _runs_over_the_outside(far, [(200, 1)], 100, 200)

    def test_a_form_as_large_as_the_page_with_a_plan_in_its_largest_cell_stays_a_form(self):
        """The wall of the plan cuts its labels, but no text goes over the sides of the plan."""
        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            pdf.grid([12, 150, 583], [770, 800, 830])
            pdf.grid([12, 583], [70, 770])
            pdf.grid([12, 150, 583], [12, 41, 70])
            for y, name, value in ((810, "Applicant", "Kim"), (780, "Berth", "Seven"), (50, "Signed", "Lee"), (20, "Office", "Quay")):
                pdf.drawString(20, y, name)
                pdf.drawString(160, y, value)
            pdf.grid([120, 260, 460], [420, 640])
            for row in range(6):
                pdf.drawCentredString(262, 620 - 34 * row, "Room for the clerks of the harbour")

        text = convert(_korean_pdf(draw), "a.pdf").text

        assert "<td>Applicant</td>" in text or "| Applicant | Kim |" in text or "<th>Applicant</th>" in text

    @pytest.mark.parametrize(("over", "space", "is_title"), [(1, 1.5, False), (4, 1.5, True), (4, 40, False)])
    def test_shaded_cells_a_hair_too_full_are_no_title(self, over, space, is_title):
        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            border = 42 + pdf.stringWidth("Name of a room", "Helvetica", 10) - over
            for row in range(3):
                for x0, x1, grey in ((40, border, 0.8), (border, 260, 0.9)):
                    pdf.setFillColorRGB(grey, grey, grey)
                    pdf.rect(x0, 736 - 16 * row, x1 - x0, 16, stroke=0, fill=1)
                pdf.setFillColorRGB(0, 0, 0)
                pdf.drawString(42, 740 - 16 * row, "Name of a room")
                pdf.drawString(border + over + space, 740 - 16 * row, "Hall")

        assert ("| Name of a room | Hall |" in convert(_korean_pdf(draw), "a.pdf").text) is not is_title

    def test_a_blank_form_with_tight_names_of_columns_is_a_table(self):
        """The only line of text is the names, each a hair wider than its cell and next to the one after it."""
        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            wide = pdf.stringWidth("Monday", "Helvetica", 10)
            pdf.grid([40 + (wide - 1) * column for column in range(4)], [752 - 16 * row for row in range(5)])
            for column, name in enumerate(("Monday", "Tues.", "Wed.")):
                pdf.drawString(40.5 + (wide - 1) * column, 740, name)

        assert "| Monday | Tues. | Wed. |" in convert(_korean_pdf(draw), "a.pdf").text

    def test_a_table_whose_last_cell_is_too_full_on_a_few_rows_stays_a_table(self):
        def draw(pdf, index):
            pdf.grid([36, 140, 300], [740 - row * 16 + 12 for row in range(13)])
            for row in range(12):
                pdf.drawString(44, 740 - row * 16, f"Berth {row + 1}")
                pdf.drawString(148, 740 - row * 16, "m" * 24 if row < 5 else "let")

        assert "| Berth 9 | let |" in convert(_korean_pdf(draw), "a.pdf").text

    @pytest.mark.parametrize(("second", "is_title"), [("", True), ("Harbour", False)])
    def test_a_title_on_a_ground_of_several_boxes_is_no_table(self, second, is_title):
        """A slide program draws a coloured band as boxes beside each other, whose sides go through the title."""
        def draw(pdf, index):
            pdf.setFillColorRGB(0.98, 0.81, 0.49)
            for x0, x1 in ((0, 82), (82, 300), (300, 526)):
                pdf.rect(x0, 700, x1 - x0, 100, stroke=0, fill=1)
            pdf.setFillColorRGB(0, 0, 0)
            pdf.setFont("Helvetica", 20)
            pdf.drawString(50, 750, "mmmmmmmmmmmm")
            pdf.drawString(310, 720, second)

        assert ("| --- |" not in convert(_korean_pdf(draw), "a.pdf").text) is is_title

    def test_table_with_a_cell_filled_to_its_border_on_a_few_rows_stays_a_table(self):
        """Text that runs over the border on fewer than half of the rows is a cell too full, not running text."""
        rows = [(f"Berth {index + 1}", "let") for index in range(10)]

        def draw(pdf, index):
            pdf.grid([36, 140, 542], [740 - row * 16 + 12 for row in range(11)])
            for row, (name, state) in enumerate(rows):
                pdf.drawString(44, 740 - row * 16, name if row > 2 else "Berth of the northern quay")
                pdf.drawString(141, 740 - row * 16, state)

        text = convert(_korean_pdf(draw), "a.pdf").text

        assert "| Berth 4 | let |" in text and "| Berth 10 | let |" in text


class TestColumnsOfTextInAFrame:
    """A box of a report with a title and two columns of text: its largest cell is no cell, but a part of the page."""

    _LEFT = ["The society met in the spring to", "speak about the bridge over the", "river. Most members wanted the", "old stones to stay where they",
             "are, while the railings were to", "be replaced by lighter ones.", "the work began in June and was", "done before the first frost. The",
             "children of the school came to", "see it on the last of the days."]
    _RIGHT = ["A second group looked after the", "garden behind the hall. There", "children plant beans and peas", "and flowers. They asked for a",
              "new fence because the deer come", "down from the hill at night. The", "money for it was given by shops", "of the village and by a family",
              "that did not want to be named", "here or in the minutes of it."]
    _ARTICLES = ["Steel bracket for shelves", "Oak board, planed twice", "Screws in a box of fifty", "Wall plugs of grey nylon", "Paint for the metal parts",
                 "Brush with a long handle", "Sandpaper of a fine grain", "Spirit level of aluminium", "Pencil for all the marks", "Gloves made of leather"]
    _REMARKS = ["Holds up to forty kilograms", "Two metres long, untreated", "For wood and for plaster", "Fits the screws of this kit", "Dries within three hours",
                "Washes out with water only", "Use it before the painting", "Turn it once to check it", "Comes without a sharpener", "One size for every hand"]

    @staticmethod
    def _text(left: list[str], right: list[str], *, step: float = 0) -> str:
        def draw(pdf, index):
            for x, y, width, height in ((50, 700, 250, 20), (300, 700, 250, 20), (50, 530, 500, 170)):
                pdf.rect(x, y, width, height)
            pdf.drawString(56, 706, "First")
            pdf.drawString(306, 706, "Second")
            for number, (one, other) in enumerate(zip(left, right, strict=True)):
                pdf.drawString(56, 684 - 15 * number, one)
                pdf.drawString(306, 684 - step - 15 * number, other)

        return convert(_korean_pdf(draw), "box.pdf").text

    @pytest.mark.parametrize("step", [0, 6])
    def test_each_column_is_read_to_its_end(self, step):
        text = self._text(self._LEFT, self._RIGHT, step=step)

        assert "|" not in text and "<td" not in text
        assert "speak about the bridge over the\nriver. Most members" in text and "garden behind the hall. There\nchildren plant" in text

    @pytest.mark.parametrize(("left", "right"), [
        (_ARTICLES, _REMARKS),
        ([text.lower() for text in _ARTICLES], [text.lower() for text in _REMARKS]),
        (_ARTICLES, _RIGHT),
        (_LEFT, _REMARKS),
    ])
    def test_a_table_ruled_around_its_body_alone_keeps_its_lines_together(self, left, right):
        assert f"{left[2]} {right[2]}" in self._text(left, right)

    def test_a_few_lines_are_no_columns(self):
        assert f"{self._LEFT[2]} {self._RIGHT[2]}" in self._text(self._LEFT[:7], self._RIGHT[:7])
