"""Check boxes ticked with a letter (`_pdf_typed_ticks`)."""

from io import BytesIO
import re

import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert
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
