"""Check boxes ticked with a letter (`_pdf_typed_ticks`)."""

from io import BytesIO
import re

import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert
from tests.builder import pdf_of_glyphs
from tests.test_pdf import _raw_pdf
from tests.timing import fastest


def _convert(draw) -> str:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(500, 400))
    pdf.setFont("Helvetica", 10)
    pdf.drawString(40, 370, "Application for a permit to keep bees in the garden of a house")
    draw(pdf)
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


def _tick(pdf, x: float, y: float) -> None:
    pdf.setFont("ZapfDingbats", 9)
    pdf.drawString(x, y, "\u2714")
    pdf.setFont("Helvetica", 10)


def test_the_circles_of_a_question_say_which_was_ticked():
    def draw(pdf):
        for x, label in ((40, "Yes"), (90, "No")):
            pdf.circle(x + 5, 303.5, 5)
            pdf.drawString(x + 14, 300, label)
        _tick(pdf, 91, 300)

    text = _convert(draw)
    assert "☐ Yes" in text and "☑ No" in text and "✔" not in text


@pytest.mark.parametrize("size", [8, 14])
def test_a_cross_is_no_empty_box_however_tall_it_is(size):
    """A letter taller than its box did not lie in it, and the box was written as an empty one."""
    def draw(pdf):
        pdf.rect(40, 299, 9, 9)
        pdf.setFont("Helvetica", size)
        pdf.drawCentredString(44.5, 303.5 - size * 0.36, "X")
        pdf.setFont("Helvetica", 10)
        pdf.drawString(56, 300, "By post")
        pdf.rect(40, 269, 9, 9)
        pdf.drawString(56, 270, "By mail")

    lines = _convert(draw).splitlines()
    assert "☒ By post" in lines and "☐ By mail" in lines


def _box(pdf, x: float, y: float, sign: str = "", side: float = 10) -> None:
    pdf.rect(x, y - 1, side, side)
    if sign:
        pdf.drawCentredString(x + side / 2, y - 1 + side / 2 - 3.6, sign)


def _pair(label, gap: float = 6):
    """A ticked box and an empty one, `label` drawing the words beside each."""
    def draw(pdf):
        for y, sign, word in ((300, "X", "Married"), (270, "", "Single")):
            _box(pdf, 40, y, sign)
            label(pdf, 50 + gap, y, word)
    return draw


def test_a_mark_that_stands_apart_goes_to_its_label():
    lines = _convert(_pair(lambda pdf, x, y, word: pdf.drawString(x, y, word), gap=16)).splitlines()
    assert "☒ Married" in lines and "☐ Single" in lines and not {"X", "☒"} & set(lines)


@pytest.mark.parametrize("gap", [4, 16])
def test_a_label_read_from_its_characters_keeps_its_mark(gap):
    """Letters set apart, in fake bold or with a raised number are read again from the characters of the line, where a mark put into
    pdfminer's line was missing: the tick was gone, and the label in fake bold was written twice."""
    def spaced(pdf, x, y, word):
        pdf.drawString(x, y, word.upper(), charSpace=5)

    def fake_bold(pdf, x, y, word):
        pdf.drawString(x, y, word)
        pdf.drawString(x + 0.3, y, word)

    def raised(pdf, x, y, word):
        pdf.drawString(x, y, word)
        pdf.setFont("Helvetica", 6)
        pdf.drawString(x + pdf.stringWidth(word, "Helvetica", 10), y + 4, "2")
        pdf.setFont("Helvetica", 10)

    text = _convert(_pair(spaced, gap))
    assert re.search("☒ ?MARRIED", text) and "☐ SINGLE" in text
    text = _convert(_pair(fake_bold, gap))
    assert "☒ Married" in text and "☐ Single" in text and text.count("Married") == text.count("Single") == 1
    text = _convert(_pair(raised, gap))
    assert re.search(r"☒ Married ?\^2", text) and re.search(r"☐ Single ?\^2", text)


def test_a_label_that_begins_with_blanks_in_its_box_has_its_mark():
    def draw(pdf):
        for y, sign in ((300, "X"), (270, "")):
            _box(pdf, 97, y, sign)
            pdf.drawString(104, y, "    Oui")

    text = _convert(draw)
    assert "☒ Oui" in text and "☐ Oui" in text


def test_an_empty_box_between_two_words_of_a_line():
    def draw(pdf):
        pdf.drawString(40, 300, "Yes     No     Unknown")
        _box(pdf, 59, 300)
        _box(pdf, 87, 300, "X")

    assert "Yes ☐ No ☒ Unknown" in _convert(draw)


def test_the_boxes_in_the_cells_of_a_table():
    rows = (("Hives", 1), ("Fence", 0), ("Water", 1))

    def draw(pdf):
        for y in (330, 310, 290, 270):
            pdf.line(40, y, 300, y)
        for x in (40, 200, 300):
            pdf.line(x, 330, x, 270)
        for at, (name, ticked) in enumerate(rows):
            y = 316 - at * 20
            pdf.drawString(46, y, name)
            pdf.rect(245, y - 1, 10, 10)
            if ticked:
                pdf.drawString(246.7, y + 0.5, "X")

    text = _convert(draw)
    assert "| Hives | ☒ |" in text and "| Fence | ☐ |" in text and "| Water | ☒ |" in text


def test_a_label_across_the_side_of_a_table_is_kept():
    """A line is in the table its middle lies in, and one cut by the side of a cell is dropped there: with the box counted as a part
    of the line, the middle of 'Other' moved into the table and the word was gone."""
    def draw(pdf):
        for y in (330, 310, 290):
            pdf.line(40, y, 300, y)
        for x in (40, 160, 300):
            pdf.line(x, 330, x, 290)
        pdf.drawString(46, 316, "Status")
        pdf.drawString(46, 296, "Citizen")
        pdf.rect(170, 295, 9, 9)
        pdf.drawString(171.2, 296, "X")
        pdf.drawString(184, 296, "Yes")
        pdf.rect(276, 295, 9, 9)
        pdf.drawString(296, 296, "Other")

    text = _convert(draw)
    assert "Other" in text and "☒ Yes" in text


def _without_ticks(draw) -> str:
    text = _convert(draw)
    assert not {"☐", "☑", "☒"} & set(text), text
    return text


def test_a_name_written_letter_by_letter_keeps_its_letters():
    def draw(pdf):
        pdf.drawString(40, 300, "Name")
        for at, letter in enumerate("MAX"):
            pdf.rect(80 + at * 12, 298, 12, 12)
            pdf.drawCentredString(86 + at * 12, 300.5, letter)

    assert "X" in _without_ticks(draw)


@pytest.mark.parametrize("signs", ["FELIX", "7X42", "CX"])
def test_letters_in_boxes_that_stand_apart_keep_the_x(signs):
    """A name, a serial number and keys: no boxes to tick when others drawn alike hold a letter, or the one beside it a number."""
    def draw(pdf):
        for at, sign in enumerate(signs):
            _box(pdf, 80 + at * 14, 300, sign.strip())

    assert "X" in _without_ticks(draw)


def test_a_letter_in_a_box_elsewhere_speaks_against_the_x():
    """The keys of a list, one under the other."""
    def draw(pdf):
        for at, (key, use) in enumerate((("X", "Close"), ("", "Not used"), ("C", "Copy"))):
            _box(pdf, 40, 300 - at * 30, key)
            pdf.drawString(56, 300 - at * 30, use)

    text = _convert(draw)
    assert "X" in text and "☒" not in text


def test_boxes_that_all_hold_an_x_are_no_boxes_to_tick():
    """'Press X' in two sentences, or a product 'A x B x C' with its signs in circles."""
    def draw(pdf):
        for y in (300, 270):
            pdf.drawString(40, y, "Press")
            _box(pdf, 70, y, "X")
            pdf.drawString(84, y, "to close the window")

    assert _without_ticks(draw).count("X") == 2


@pytest.mark.parametrize("sign", ["X", "\u2714"])
def test_boxes_far_from_words_say_together_which_is_ticked(sign):
    """The columns 'Yes' and 'No' of a list of questions, and a scale: alone, '☒' did not say which of the boxes it was."""
    def draw(pdf):
        for row, ticked in enumerate((0, 2, 1)):
            y = 300 - row * 30
            pdf.drawString(40, y, f"Question {row} of the list")
            for at in range(3):
                pdf.setFont("ZapfDingbats" if sign != "X" else "Helvetica", 9)
                _box(pdf, 300 + at * 24, y, sign if at == ticked else "")
                pdf.setFont("Helvetica", 10)

    text, tick = _convert(draw), "☒" if sign == "X" else "☑"
    for row in (f"{tick} ☐ ☐", f"☐ ☐ {tick}", f"☐ {tick} ☐"):
        assert row in text.splitlines(), text


@pytest.mark.parametrize("at_start", [False, True])
def test_a_box_next_to_one_that_has_the_label_joins_it(at_start):
    def draw(pdf):
        for y, signs in ((300, "X "), (270, " X")):
            for at, sign in enumerate(signs):
                _box(pdf, 100 + at * 24, y, sign.strip())
            if at_start:
                pdf.drawString(142, y, "Owner")
            else:
                pdf.drawRightString(92, y, "Owner")

    text = _convert(draw)
    assert ("☒ ☐ Owner" if at_start else "Owner ☒ ☐") in text
    assert ("☐ ☒ Owner" if at_start else "Owner ☐ ☒") in text


def test_a_label_between_two_ticks_is_kept():
    """Its blanks reach into the second box: once it had the first tick, it was taken for the line of the second and left out."""
    def draw(pdf):
        _box(pdf, 40, 300, "X")
        pdf.drawString(62, 300, "  Owner      ")
        _box(pdf, 112, 300, "X")
        pdf.drawString(136, 300, "Tenant")
        _box(pdf, 40, 270)
        pdf.drawString(56, 270, "Company")

    text = _convert(draw)
    assert "☒ Owner ☒" in text and "Tenant" in text and text.count("☒") == 2 and "☐ Company" in text


@pytest.mark.parametrize("shift", [-3, 3])
def test_a_small_tick_near_the_edge_of_its_box_is_written_once(shift):
    def draw(pdf):
        _box(pdf, 40, 300)
        pdf.setFont("Helvetica", 5)
        pdf.drawCentredString(45, 302.2 + shift, "X")
        pdf.setFont("Helvetica", 10)
        pdf.drawString(68, 300, "Owner")
        _box(pdf, 40, 270)
        pdf.drawString(56, 270, "Company")

    text = _convert(draw)
    assert "☒ Owner" in text and text.count("☒") == 1 and "☐ Company" in text


def test_a_box_in_the_blanks_at_the_end_of_a_line_is_written_once():
    def draw(pdf):
        pdf.drawString(40, 200, "RED     ", charSpace=5)
        _box(pdf, 90, 200)
        pdf.drawString(112, 200, "BLUE", charSpace=5)

    assert _beside_a_pair(draw).count("☐") == 2


def test_a_label_between_two_empty_boxes_has_both():
    def draw(pdf):
        _box(pdf, 200, 200)
        pdf.drawString(222, 200, "  Owner          ")
        _box(pdf, 272, 200)

    assert _beside_a_pair(draw).count("☐") == 3


def test_a_label_in_fake_bold_with_blanks_about_an_empty_box_is_written_once():
    def draw(pdf):
        for x in (200, 200.3):
            pdf.drawString(x, 200, "Owner" + " " * 8)
        _box(pdf, 234, 200)

    text = _beside_a_pair(draw)
    assert text.count("Owner") == 1 and text.count("☐") == 2


def test_a_page_crowded_with_shapes_is_no_form():
    def draw(pdf):
        for at in range(400):
            _box(pdf, 200 + at % 20 * 0.5, 200 + at // 20 * 0.5)
        _box(pdf, 40, 100, "X")
        _box(pdf, 40, 70)

    assert "☒" not in _convert(draw)


def test_a_box_alone_on_the_page_ticks_nothing_by_a_letter():
    """That of an initial, a key or a button. A check mark says what it is."""
    def draw(sign):
        def on(pdf):
            pdf.setFont("ZapfDingbats" if sign != "X" else "Helvetica", 9)
            _box(pdf, 120, 300, sign)
            pdf.setFont("Helvetica", 10)
            pdf.drawString(40, 300, "Middle initial")
        return on

    assert "X" in _without_ticks(draw("X"))
    assert "☑" in _convert(draw("\u2714"))


def test_numbers_in_boxes_before_the_questions_do_not_speak_against_a_tick():
    def draw(pdf):
        for at, sign in enumerate(("X", "", "X")):
            y = 300 - at * 30
            _box(pdf, 40, y, str(at + 6))
            pdf.drawString(56, y, "Owner")
            _box(pdf, 200, y, sign)
            pdf.drawString(216, y, f"Answer {at}")

    text = _convert(draw)
    assert "☒ Answer 0" in text and "☐ Answer 1" in text and "☒ Answer 2" in text and "7" in text


def test_the_empty_boxes_are_of_no_marked_content():
    """With the number of the ticked letter they all went into its cell of a tagged table."""
    from opendockit.extractors._pdf_typed_ticks import _empty_mark

    class Letter:
        mcid, height = 7, 9.0
        bbox = None

        def set_bbox(self, bbox):
            self.bbox = bbox

    class Box:
        x0, y0, x1, y1 = 40.0, 300.0, 50.0, 310.0

    mark = _empty_mark(Letter(), Box())
    assert mark.mcid is None and mark._text == "☐" and mark.bbox == (40.0, 300.5, 50.0, 309.5)


def test_a_multiplication_sign_in_a_shaded_cell_stays():
    """'25 m x 22 cm' of a list of prices, each part in a cell of its own."""
    def draw(pdf):
        for at in range(4):
            y = 300 - at * 16
            pdf.setFillGray(0.85)
            for x, width in ((40, 50), (90, 13), (103, 50)):
                pdf.rect(x, y - 3, width, 12, stroke=0, fill=1)
            pdf.setFillGray(0)
            pdf.drawString(50, y, "25 m")
            if at != 2:
                pdf.drawCentredString(96.5, y, "x")
            pdf.drawString(110, y, f"{22 + at * 4} cm")

    assert "x" in _without_ticks(draw)


def _beside_a_pair(draw) -> str:
    """The text of a page with one box ticked and one empty, and what `draw` draws: only the rule at hand can keep that from being read as
    a box of the same kind."""
    def page(pdf):
        _pair(lambda pdf, x, y, word: pdf.drawString(x, y, word))(pdf)
        draw(pdf)

    text = _convert(page)
    assert "☒ Married" in text and "☐ Single" in text, text
    return text


def _path(pdf, *points, close: bool = False) -> None:
    path = pdf.beginPath()
    path.moveTo(*points[0])
    for point in points[1:]:
        path.lineTo(*point)
    if close:
        path.close()
    pdf.drawPath(path)


def test_cells_that_touch_are_for_letters():
    def draw(signs):
        def on(pdf):
            for at, sign in enumerate(signs):
                _box(pdf, 200 + at * 10, 200, sign)
        return on

    text = _beside_a_pair(draw(["X", "X", "X"]))
    assert text.count("☒") == 1 and text.count("X") == 3
    assert _beside_a_pair(draw(["", "", ""])).count("☐") == 1


def test_a_letter_that_shares_its_box_or_begins_a_word_ticks_nothing():
    def two(pdf):
        pdf.rect(200, 199, 10, 10)
        pdf.setFont("Helvetica", 5)
        pdf.drawString(201, 202, "X")
        pdf.drawString(206.5, 202, "*")
        pdf.setFont("Helvetica", 10)

    def word(pdf):
        pdf.rect(200, 199, 10, 10)
        pdf.drawString(201.7, 200.5, "Xylophone")

    assert _beside_a_pair(two).count("☒") == 1
    assert "Xylophone" in _beside_a_pair(word)


def test_a_letter_turned_on_its_side_ticks_nothing():
    def draw(pdf):
        pdf.rect(200, 199, 10, 10)
        pdf.saveState()
        pdf.translate(208.5, 200.7)
        pdf.rotate(90)
        pdf.drawString(0, 0, "X")
        pdf.restoreState()

    text = _beside_a_pair(draw)
    assert text.count("☒") == 1 and "X" in text


def test_a_box_that_holds_a_sign_or_is_drawn_otherwise_is_not_empty():
    def sign(pdf):
        _box(pdf, 200, 200, "*")
        pdf.drawString(216, 200, "Widowed")

    def white(pdf):
        pdf.setFillGray(1)
        pdf.rect(200, 199, 10, 10, stroke=0, fill=1)
        pdf.setFillGray(0)
        pdf.drawString(216, 200, "Widowed")

    assert _beside_a_pair(sign).count("☐") == 1
    assert _beside_a_pair(white).count("☐") == 1


def test_a_box_ticked_by_lines_is_left_to_the_shapes():
    def draw(pdf):
        _box(pdf, 200, 200)
        pdf.line(202, 201, 208, 207)
        pdf.line(202, 207, 208, 201)
        pdf.drawString(216, 200, "Widowed")

    text = _beside_a_pair(draw)
    assert "☑ Widowed" in text and text.count("☐") == 1


def test_the_smallest_box_about_a_letter_is_its_box():
    def draw(pdf):
        pdf.rect(195.5, 194.5, 19, 19)
        _box(pdf, 200, 200, "X")

    assert _beside_a_pair(draw).count("☒") == 2


def test_an_open_shape_and_a_triangle_are_no_boxes():
    def check(*points, close):
        def on(pdf):
            _path(pdf, *points, close=close)
            _tick(pdf, 201, 201)
        return on

    assert _convert(check((198, 212), (198, 198), (212, 198), (212, 212), close=True)).count("☑") == 1
    assert "☑" not in _convert(check((198, 212), (198, 198), (212, 198), (212, 212), close=False))
    assert "☑" not in _convert(check((197, 197), (214, 197), (205, 212), close=True))


def test_a_box_in_a_cell_is_not_written_beside_the_table_again():
    def draw(pdf):
        for y in (230, 210, 190):
            pdf.line(200, y, 320, y)
        for x in (200, 260, 320):
            pdf.line(x, 230, x, 190)
        for y, name in ((216, "Hives"), (196, "Fence")):
            pdf.drawString(206, y, name)
            _box(pdf, 306, y)
            pdf.drawString(326, y, "see page two")

    text = _beside_a_pair(draw)
    assert "| Hives | ☐ |" in text and text.count("☐") == 3


def test_a_tall_letter_between_two_labels_writes_one_mark():
    """A letter taller than its box does not lie in it for `_mark_checkboxes`, which found the box empty and gave it the other label."""
    def draw(pdf):
        pdf.drawRightString(184.5, 200, "By post ?")
        pdf.rect(204, 199, 10, 10)
        pdf.setFont("Helvetica", 14)
        pdf.drawCentredString(209, 199, "X")
        pdf.setFont("Helvetica", 10)
        pdf.drawString(233, 200, "Oui")

    text = _beside_a_pair(draw)
    assert text.count("☒") == 2 and text.count("☐") == 1


@pytest.mark.parametrize(("letter", "after"), [("\u00d7", ""), ("X", "ylophone"), ("7", "")])
def test_what_ticks_nothing(letter, after):
    """A multiplication sign, the first letter of a word, a number."""
    def draw(pdf):
        pdf.setLineWidth(0.5)
        pdf.rect(40, 298, 10, 11)
        pdf.drawString(41.6, 300, letter + after)

    assert letter in _convert(draw) and "☒" not in _convert(draw)


def test_a_grey_square_beside_a_ticked_box_is_no_empty_one():
    def draw(pdf):
        _box(pdf, 40, 300, "X")
        pdf.drawString(56, 300, "Married")
        _box(pdf, 140, 300)
        pdf.drawString(156, 300, "Single")
        pdf.setFillGray(0.8)
        pdf.rect(40, 259, 10, 10, stroke=0, fill=1)
        pdf.setFillGray(0)
        pdf.drawString(56, 260, "Josef")

    text = _convert(draw)
    assert "☒ Married" in text and "☐ Single" in text and "Josef" in text and text.count("☐") == 1


def test_crosses_and_ticks_are_told_apart():
    """Beside what is allowed and what is not: as one sign they would say the same."""
    def draw(pdf):
        for at, (sign, name) in enumerate((("\u2714", "Dogs"), ("\u2718", "Cars"))):
            y = 300 - at * 24
            pdf.rect(40, y - 1, 11, 11)
            pdf.setFont("ZapfDingbats", 9)
            pdf.drawCentredString(45.5, y + 1, sign)
            pdf.setFont("Helvetica", 10)
            pdf.drawString(58, y, name)

    text = _convert(draw)
    assert "☑ Dogs" in text and "☒ Cars" in text


@pytest.mark.timing
def test_many_boxes_in_one_row_take_linear_time():
    def seconds(count: int) -> float:
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(count * 14 + 60, 200))
        pdf.setFont("Helvetica", 8)
        for at in range(count):
            _box(pdf, 20 + at * 14, 100, "X" if at < 2 else "")
        pdf.save()
        return fastest(lambda: convert(buffer.getvalue(), "a.pdf"))

    assert seconds(4000) < seconds(1000) * 9


@pytest.mark.timing
def test_many_ticked_boxes_take_linear_time():
    def seconds(rows: int) -> float:
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(1000, rows * 14 + 40))
        pdf.setFont("Helvetica", 8)
        for row in range(rows):
            for column in range(20):
                pdf.rect(20 + column * 48, 20 + row * 14, 9, 9)
                pdf.drawString(21.8 + column * 48, 21.8 + row * 14, "X")
                pdf.drawString(34 + column * 48, 22 + row * 14, "No")
        pdf.save()

        return fastest(lambda: convert(buffer.getvalue(), "a.pdf"))

    assert seconds(60) < seconds(15) * 9


def _grid(pdf, columns, rows) -> None:
    for x in columns:
        pdf.line(x, rows[0], x, rows[-1])
    for y in rows:
        pdf.line(columns[0], y, columns[-1], y)


def _question_in_a_table(square):
    """A table whose second column asks yes or no, `square` drawing the box before each word."""
    def draw(pdf):
        _grid(pdf, (40, 200, 420), (340, 315, 290, 265))
        for y, words in ((323, "Is the hive new"), (298, "Is the queen marked"), (273, "Is there a fence")):
            pdf.drawString(46, y, words)
            for x, answer in ((210, "Yes"), (300, "No")):
                square(pdf, x, y - 1, y == 298 and answer == "No")
                pdf.drawString(x + 14, y, answer)
    return draw


def _square(pdf, x, y, ticked) -> None:
    pdf.rect(x, y, 9, 9)


def test_empty_boxes_in_the_cells_of_a_table_without_any_tick():
    """Only a page with a tick typed into a box had the boxes in its cells written: a form nobody had filled in said 'Yes No'."""
    assert _convert(_question_in_a_table(_square)).count("☐ Yes ☐ No") == 3


def test_a_box_in_a_cell_ticked_by_lines_from_corner_to_corner():
    """The lines are as large as the box, as the outline of one drawn twice is."""
    def square(pdf, x, y, ticked):
        pdf.rect(x, y, 9, 9)
        if ticked:
            pdf.line(x, y, x + 9, y + 9)
            pdf.line(x, y + 9, x + 9, y)

    text = _convert(_question_in_a_table(square))
    assert text.count("☐ Yes ☑ No") == 1 and text.count("☐ Yes ☐ No") == 2


def test_the_ground_of_a_cell_painted_around_a_box_ticks_nothing():
    """The grey pieces reached 3pt out of the box, no more than a tick drawn by hand does."""
    def square(pdf, x, y, ticked):
        pdf.setFillGray(0.75)
        pdf.rect(x - 1, y - 2.5, 11, 6, stroke=0, fill=1)
        pdf.rect(x - 1.5, y + 3.5, 12, 0.5, stroke=0, fill=1)
        pdf.rect(x + 3, y + 3, 3, 8, stroke=0, fill=1)
        pdf.setFillGray(0)
        pdf.rect(x, y, 9, 9)

    text = _convert(_question_in_a_table(square))
    assert text.count("☐ Yes ☐ No") == 3 and "☑" not in text


def test_the_raised_edge_of_a_box_ticks_nothing():
    def square(pdf, x, y, ticked):
        pdf.rect(x, y, 12, 12)
        pdf.setFillGray(0.8)
        pdf.rect(x + 0.2, y + 0.2, 11.6, 1.5, stroke=0, fill=1)
        pdf.setFillGray(0)

    text = _convert(_question_in_a_table(square))
    assert "☐ Yes" in text and "☑" not in text


@pytest.mark.parametrize("kind", ["colour", "circle", "number", "bullet", "large", "ground", "far"])
def test_what_is_no_box_to_tick_in_a_cell(kind):
    """The squares of a legend, the lamps of a panel and the marks of a chart have the size of a check box."""
    def square(pdf, x, y, ticked):
        if kind == "circle":
            pdf.circle(x + 4.5, y + 4.5, 4.5)
            return
        if kind == "ground":  # white and without an outline: nobody sees it
            pdf.setFillGray(1)
            pdf.rect(x, y, 9, 9, stroke=0, fill=1)
            pdf.setFillGray(0)
            return
        if kind in ("bullet", "large", "far"):
            side = {"bullet": 3, "large": 18, "far": 5}[kind]
            pdf.rect(x + (-14 if kind == "far" else 12 - side), y - side / 2 + 4, side, side)
            return
        if kind == "colour":
            pdf.setFillColorRGB(0.2, 0.4, 0.8)
            pdf.rect(x, y, 9, 9, stroke=0, fill=1)
            pdf.setFillGray(0)
        pdf.rect(x, y, 9, 9)
        if kind == "number":
            pdf.drawCentredString(x + 4.5, y + 1, "7")

    text = _convert(_question_in_a_table(square))
    assert "Yes" in text and "☐" not in text and "☑" not in text


def test_a_box_drawn_with_two_outlines_is_one():
    def square(pdf, x, y, ticked):
        pdf.rect(x - 2, y - 2, 13, 13)
        pdf.rect(x, y, 9, 9)

    text = _convert(_question_in_a_table(square))
    assert "☐ Yes ☐ No" in text and "☐ ☐" not in text


def test_a_single_square_in_a_table_is_no_form():
    def draw(pdf):
        _question_in_a_table(lambda *_: None)(pdf)
        pdf.rect(210, 322, 9, 9)

    assert "☐" not in _convert(draw)


def test_the_boxes_between_the_words_of_a_line_and_the_one_after_them():
    """The box after the last word was taken for one of those between the words, and left out."""
    def draw(pdf):
        for y, prices in ((300, (12, 36, 144)), (280, (24, 73, 292))):
            x = 40.0
            for period, price in zip(("Monthly", "Quarterly", "Annually"), prices, strict=True):
                words = f"{period} ({price})  "
                pdf.drawString(x, y, words + "     ")
                x += pdf.stringWidth(words, "Helvetica", 10)
                pdf.rect(x, y - 1, 8, 8)
                x += 14

    text = _convert(draw)
    assert "Monthly (12) ☐ Quarterly (36) ☐ Annually (144) ☐" in re.sub(" +", " ", text)
    assert "Monthly (24) ☐ Quarterly (73) ☐ Annually (292) ☐" in re.sub(" +", " ", text)


def test_a_frame_with_only_boxes_beside_its_words_is_no_table():
    """The words are in one column and the boxes in the other: without the boxes it is a frame of the layout, and its text stays text."""
    def draw(pdf):
        _grid(pdf, (40, 60, 420), (340, 315, 290))
        for y, words in ((323, "By invoice, for a year of more than three million"), (298, "By cash, for a year of three million at most")):
            pdf.rect(48, y - 1, 9, 9)
            pdf.drawString(64, y, words)

    text = _convert(draw)
    assert "☐ By invoice" in text and "☐ By cash" in text and "|" not in text and "<table" not in text


def test_the_white_ground_inside_the_outline_of_a_box_in_a_cell_ticks_nothing():
    def square(pdf, x, y, ticked):
        pdf.setFillGray(1)
        pdf.rect(x + 1.8, y + 1.8, 7.4, 7.4, stroke=0, fill=1)
        pdf.setFillGray(0)
        pdf.rect(x, y, 11, 11)

    text = _convert(_question_in_a_table(square))
    assert text.count("☐ Yes ☐ No") == 3 and "☑" not in text


def _stroke(pdf, points, close=False, **paint) -> None:
    path = pdf.beginPath()
    path.moveTo(*points[0])
    for point in points[1:]:
        path.lineTo(*point)
    if close:
        path.close()
    pdf.drawPath(path, **paint)


_STROKES = {
    "check as large as the box": ([(0, 4), (4, 0), (9, 9)], False, 0),
    "cross in one path": ([(0, 0), (9, 9), (4.5, 4.5), (0, 9), (9, 0)], False, 0),
    "cross as a bow tie": ([(1, 1), (8, 8), (1, 8), (8, 1)], True, 0),
    "outline of a cross": ([(0, 1), (1, 0), (4.5, 3.5), (8, 0), (9, 1), (5.5, 4.5), (9, 8), (8, 9), (4.5, 5.5), (1, 9), (0, 8), (3.5, 4.5)], True, 0),
    "filled check beyond a corner": ([(3, 5.5), (5, 4), (11, 11.5), (5, 5.5)], True, 1),
}


@pytest.mark.parametrize("place", ["cell", "label"])
@pytest.mark.parametrize("stroke", _STROKES)
def test_a_tick_drawn_as_one_path_is_a_tick(stroke, place):
    """It is as large as its box, or leaves it at a corner: taken for the box drawn twice, a ticked box was written as an empty one."""
    points, close, fill = _STROKES[stroke]

    def square(pdf, x, y, ticked):
        pdf.rect(x, y, 9, 9)
        if ticked:
            _stroke(pdf, [(x + across, y + up) for across, up in points], close, stroke=1 - fill, fill=fill)

    def labels(pdf):
        for y, words, ticked in ((300, "Married", True), (270, "Single", False)):
            square(pdf, 40, y - 1, ticked)
            pdf.drawString(54, y, words)

    if place == "label":
        lines = _convert(labels).splitlines()
        assert "☑ Married" in lines and "☐ Single" in lines
    else:
        text = _convert(_question_in_a_table(square))
        assert text.count("☐ Yes ☑ No") == 1 and text.count("☐ Yes ☐ No") == 2


def test_strokes_too_small_for_a_tick_are_not_an_empty_box():
    def square(pdf, x, y, ticked):
        pdf.rect(x, y, 9, 9)
        if ticked:
            for step in range(6):
                pdf.line(x + 1 + step, y + 1 + step, x + 2 + step, y + 2 + step)

    text = _convert(_question_in_a_table(square))
    assert text.count("☐ Yes No") == 1 and text.count("☐ Yes ☐ No") == 2


def test_a_box_filled_with_black_among_empty_ones_is_ticked():
    def square(pdf, x, y, ticked):
        pdf.rect(x, y, 9, 9, fill=int(ticked))

    text = _convert(_question_in_a_table(square))
    assert text.count("☐ Yes ☑ No") == 1 and text.count("☐ Yes ☐ No") == 2


def test_empty_circles_with_a_grey_ground_on_a_page_with_a_typed_tick():
    """The ground is as large as the outline, which is drawn apart: it is no tick."""
    def draw(pdf):
        words, places = "I am the", []
        for label in ("mother", "guardian", "teacher"):
            places.append(40 + pdf.stringWidth(words + "   ", "Helvetica", 10))
            words += " " * 9 + label
        pdf.drawString(40, 300, words)
        for x in places:
            pdf.setFillGray(0.9)
            pdf.circle(x + 5, 303.5, 5, stroke=0, fill=1)
            pdf.setFillGray(0)
            pdf.circle(x + 5, 303.5, 5)
        _tick(pdf, places[0] + 1, 300)

    assert "I am the ☑ mother ☐ guardian ☐ teacher" in re.sub(" +", " ", _convert(draw))


@pytest.mark.parametrize("place", ["cell", "label"])
@pytest.mark.parametrize("inset", [1.2, 1.5, 2.5])
def test_a_black_square_in_a_box_is_a_tick(inset, place):
    """One a little smaller than its box was neither a tick nor the ground of the box."""
    def square(pdf, x, y, ticked):
        pdf.rect(x, y, 10, 10)
        if ticked:
            pdf.rect(x + inset, y + inset, 10 - 2 * inset, 10 - 2 * inset, stroke=0, fill=1)

    def labels(pdf):
        for y, words in ((300, "Married"), (270, "Single")):
            square(pdf, 40, y - 1, words == "Married")
            pdf.drawString(56, y, words)

    text = _convert(labels if place == "label" else _question_in_a_table(square))
    if place == "label":
        assert "☑ Married" in text and "☐ Single" in text
    else:
        assert text.count("☐ Yes ☑ No") == 1 and text.count("☐ Yes ☐ No") == 2


def test_the_dark_squares_of_a_legend_are_no_ticks():
    def square(pdf, x, y, ticked):
        pdf.rect(x, y, 9, 9, fill=int(not ticked))

    text = _convert(_question_in_a_table(square))
    assert "Yes" in text and "☑" not in text


def test_a_large_red_cross_is_a_tick_and_no_ground():
    def square(pdf, x, y, ticked):
        pdf.rect(x, y, 9, 9)
        if ticked:
            pdf.setFillColorRGB(0.9, 0, 0)
            _stroke(pdf, [(x + across, y + up) for across, up in _STROKES["outline of a cross"][0]], True, stroke=0, fill=1)
            pdf.setFillGray(0)

    text = _convert(_question_in_a_table(square))
    assert text.count("☐ Yes ☑ No") == 1 and text.count("☐ Yes ☐ No") == 2


def test_a_stroke_that_goes_far_out_of_a_box_is_not_an_empty_box():
    """It may be a tick drawn by hand or a line of the page: neither sign is written."""
    def square(pdf, x, y, ticked):
        pdf.rect(x, y, 9, 9)
        if ticked:
            pdf.line(x, y, x + 13, y + 13)

    text = _convert(_question_in_a_table(square))
    assert text.count("☐ Yes No") == 1 and text.count("☐ Yes ☐ No") == 2


def test_a_box_filled_with_a_light_grey_is_not_written():
    """It is one that is not to be used."""
    def square(pdf, x, y, ticked):
        pdf.setFillGray(0.75 if ticked else 1)
        pdf.rect(x, y, 9, 9, fill=1)
        pdf.setFillGray(0)

    text = _convert(_question_in_a_table(square))
    assert text.count("☐ Yes No") == 1 and text.count("☐ Yes ☐ No") == 2 and "☑" not in text


def test_a_rule_along_the_side_of_a_box_ticks_nothing():
    def square(pdf, x, y, ticked):
        pdf.rect(x, y, 9, 9)
        pdf.line(x, y, x + 9, y)

    assert "☑" not in _convert(_question_in_a_table(square))


def test_the_boxes_of_a_scale_are_all_written():
    """Those in the middle have no words beside them, and the ticked one was among them."""
    def draw(pdf):
        _grid(pdf, (40, 140, 420), (330, 310, 290))
        for row, words in enumerate(("Service", "Price")):
            y = 316 - row * 20
            pdf.drawString(46, y, words)
            pdf.drawString(146, y, "poor")
            for step in range(5):
                pdf.rect(172 + step * 20, y - 1, 9, 9)
                if step == 2 + row:
                    pdf.line(174 + step * 20, y + 1, 179 + step * 20, y + 6)
            pdf.drawString(272, y, "good")

    text = _convert(draw)
    assert "poor ☐ ☐ ☑ ☐ ☐ good" in text and "poor ☐ ☐ ☐ ☑ ☐ good" in text


@pytest.mark.parametrize(("origin", "hidden"), [(0, False), (30, False), (0, True)])
@pytest.mark.parametrize("stated", ["/AS", "/V alone"])
def test_a_box_whose_tick_is_in_the_form_field_over_it(origin, hidden, stated):
    """The page draws the empty boxes, and which of them is ticked is said by the fields alone."""
    content, widgets = b"", {10: b"<< /Type /Annot /Subtype /Widget /FT /Btn /T (broken) /AS /Yes /Rect [1 (a) 2 3] >>"}
    for x in (40, 200, 420):
        content += b"%d 330 m %d 290 l S " % (x, x)
    for y in (330, 310, 290):
        content += b"40 %d m 420 %d l S " % (y, y)
    for row, y in enumerate((315, 295)):
        content += b"BT /F1 10 Tf 46 %d Td (Question %d) Tj ET " % (y + 1, row)
        for column, (x, answer) in enumerate(((206, b"Yes"), (300, b"No"))):
            content += b"%d %d 9 9 re S BT /F1 10 Tf %d %d Td (%s) Tj ET " % (x, y, x + 13, y + 1, answer)
            state = b"Yes" if row == column else b"Off"
            widgets[5 + 2 * row + column] = (b"<< /Type /Annot /Subtype /Widget /FT /Btn /T (f%d%d) /V /%s %s /Rect [%d %d %d %d] /F %d >>"
                                             % (row, column, state, b"/AS /" + state if stated == "/AS" else b"", x, y, x + 9, y + 9, 2 if hidden else 4))
    kids = b" ".join(b"%d 0 R" % number for number in widgets)
    page = (b"<< /Type /Page /Parent 2 0 R /MediaBox [%d %d 500 400] /Contents 4 0 R /Annots [%s] "
            b"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>" % (origin, origin, kids))
    data = _raw_pdf({1: b"<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [%s] >> >>" % kids,
                     2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", 3: page,
                     4: b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream", **widgets})

    text = convert(data, "a.pdf", ConvertOptions(page_markers=False)).text
    if hidden:
        assert text.count("☐ Yes ☐ No") == 2
    else:
        assert "| Question 0 | ☑ Yes ☐ No |" in text and "| Question 1 | ☐ Yes ☑ No |" in text


def _hebrew_rows(rows) -> str:
    """Lines read from right to left, each one string whose blanks leave room for the boxes. A row is what it says in reading order: a word,
    'x' (a box ticked by lines), 'X' (one with that letter) or 'o' (an empty one); its height comes first."""
    size, wide, drawn = 10, 5.8, b""
    typed = []
    runs = [(60, 780, size, "\u05d0\u05d1\u05d2 \u05d3\u05d4\u05d5", False)]
    for y, *items in rows:
        text = ""
        for item in items:
            if item in ("x", "o", "X"):
                left = 400 - (len(text) + 2.5) * wide - 4.5
                drawn += b"%g %g 9 9 re S " % (left, y - 1)
                if item == "x":
                    drawn += b"%g %g m %g %g l S %g %g m %g %g l S " % (left + 1, y, left + 8, y + 7, left + 1, y + 7, left + 8, y)
                elif item == "X":
                    typed.append((left + 1.9, y + 0.6, size - 1, "X", False))
                text += " " * 5
            else:
                text += item
        runs.append((400 - len(text) * wide, y, size, text[::-1], False))
    return convert(pdf_of_glyphs(runs + typed, around=(drawn, b"")), "a.pdf", ConvertOptions(page_markers=False)).text


def test_boxes_in_the_blanks_of_lines_from_right_to_left():
    """The line is read again from its characters, with the marks between its words in it: they do not speak for the box at its end, nor do
    those of the line above, nor one with another sign."""
    first, second, third, fourth = "\u05d0\u05d1\u05d2", "\u05d3\u05d4\u05d5", "\u05d6\u05d7\u05d8", "\u05d9\u05db\u05dc"
    text = _hebrew_rows([(700, first, "x", second, "o"), (686, third, "o", fourth, "o"), (672, "x", second, "x", first), (658, "o", fourth, "x", third)])
    lines = [" ".join(line.split()) for line in text.splitlines() if "\u2610" in line or "\u2611" in line]
    assert lines == [f"{first} \u2611 {second} \u2610", f"{third} \u2610 {fourth} \u2610", f"\u2611 {second} \u2611 {first}",
                     f"\u2610 {fourth} \u2611 {third}"]


def test_a_box_between_words_from_right_to_left_is_not_written_at_the_end_too():
    first, second, third, fourth = "\u05d0\u05d1\u05d2", "\u05d3\u05d4\u05d5", "\u05d6\u05d7\u05d8", "\u05d9\u05db\u05dc"
    text = _hebrew_rows([(700, "o", first, "o", second), (686, "X", third, "o", fourth), (672, "X", second, "o", third), (658, "X", first, "X", fourth)])
    lines = [" ".join(line.split()) for line in text.splitlines() if "\u2610" in line or "\u2612" in line]
    assert lines == [f"\u2610 {first} \u2610 {second}", f"\u2612 {third} \u2610 {fourth}", f"\u2612 {second} \u2610 {third}",
                     f"\u2612 {first} \u2612 {fourth}"]
