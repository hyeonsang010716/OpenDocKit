"""Questions of a form whose answers are boxes under the heads 'Yes' and 'No', on a page without a grid."""

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_answer_columns import _extract_answer_columns
from opendockit.extractors._pdf_model import _Line, _Page
from tests.test_pdf import _FONT, _korean_pdf


_QUESTIONS = ("Planned Unit Development", "Condominium", "Cooperative", "New Construction")
_ANSWERS = "□■", "■□", "□■", "■□"


def _answers(pdf, x, y, marks, *, step=16):
    for number, mark in enumerate(marks):
        pdf.drawString(x + number * step, y, mark)


def _heads(pdf, x, y, heads=("Yes", "No"), *, step=16):
    pdf.setFont("Helvetica", 7)
    for number, head in enumerate(heads):
        pdf.drawCentredString(x + 5 + number * step, y, head)
    pdf.setFont(_FONT, 10)


def _form(pdf, left=60, x=250, top=700, *, step=16, skip=None):
    _heads(pdf, x, top + 13, step=step)
    for row, (question, marks) in enumerate(zip(_QUESTIONS, _ANSWERS, strict=True)):
        if row != skip:
            pdf.drawString(left, top - row * 14, question)
        _answers(pdf, x, top - row * 14, marks, step=step)


def _text(draw):
    return convert(_korean_pdf(lambda pdf, index: draw(pdf)), "form.pdf", ConvertOptions(page_markers=False)).text


_TABLE = """\
| | Yes | No |
| --- | --- | --- |
| Planned Unit Development | □ | ■ |
| Condominium | ■ | □ |
| Cooperative | □ | ■ |
| New Construction | ■ | □ |"""


class TestAnswersUnderHeads:
    def test_each_question_has_its_answer(self):
        """The page of an appraisal report: the questions came first, then a line '☐ ☑' for each of them."""
        assert _text(_form) == _TABLE

    def test_boxes_far_apart_are_lines_of_their_own(self):
        assert _text(lambda pdf: _form(pdf, step=60)) == _TABLE

    def test_a_form_in_one_half_of_the_page(self):
        def draw(pdf):
            _form(pdf)
            for row, (name, value) in enumerate((("Attachment Type", "Detached"), ("Units", "4"), ("Special Tax", "No"))):
                pdf.drawString(330, 700 - row * 14, name)
                pdf.drawString(460, 700 - row * 14, value)

        text = _text(draw)

        assert _TABLE in text and "Special Tax" in text.replace(_TABLE, "")

    def test_a_question_on_two_lines(self):
        def draw(pdf):
            _heads(pdf, 330, 713)
            pdf.drawString(60, 700, "Homeowner responsible for all exterior and interior")
            pdf.drawString(60, 689, "maintenance of the dwelling")
            _answers(pdf, 330, 700, "■□")
            pdf.drawString(60, 670, "Is it a new construction?")
            _answers(pdf, 330, 670, "□■")
            pdf.drawString(60, 640, "Ownership Rights")

        text = _text(draw)

        assert ("| Homeowner responsible for all exterior and interior maintenance of the dwelling | ■ | □ |\n| Is it a new construction? | □ | ■ |" in text)
        assert text.endswith("Ownership Rights")

    def test_a_single_question(self):
        def draw(pdf):
            pdf.drawString(60, 740, "Appraisal")
            _heads(pdf, 330, 713)
            pdf.drawString(60, 700, "Was a report used in lieu of an inspection?")
            _answers(pdf, 330, 700, "□■")

        assert "| | Yes | No |\n| --- | --- | --- |\n| Was a report used in lieu of an inspection? | □ | ■ |" in _text(draw)

    def test_three_heads(self):
        def draw(pdf):
            _heads(pdf, 230, 713, ("Yes", "No", "N/A"), step=40)
            pdf.drawString(60, 700, "Was the contract analysed?")
            _answers(pdf, 230, 700, "□□■", step=40)

        assert "| | Yes | No | N/A |\n| --- | --- | --- | --- |\n| Was the contract analysed? | □ | □ | ■ |" in _text(draw)

    def test_two_forms_one_under_the_other_keep_their_heads(self):
        def draw(pdf):
            _form(pdf)
            _heads(pdf, 254, 633)
            pdf.drawString(60, 620, "Is the present use the best one?")
            _answers(pdf, 254, 620, "■□")

        text = _text(draw)

        assert text.count("| | Yes | No |") == 2 and _TABLE in text and "| Is the present use the best one? | ■ | □ |" in text


def _line(text, x0, x1, top):
    return _Line(top=top, bottom=top + 10, x0=x0, x1=x1, text=text, size=10.0)


def _rows(boxes, x0, x1, *, questions=True):
    return [line for row, question in enumerate(_QUESTIONS)
            for line in ([_line(question, 60, 180, 103 + row * 14)] * questions + [_line(boxes, x0, x1, 103 + row * 14)])]


def _tables(lines):
    page = _Page(number=1, width=595.0, height=842.0, lines=lines, tables=[], has_images=False, view=(0.0, 0.0, 595.0, 842.0), figures=[])
    _extract_answer_columns(page)
    return page.tables


class TestWhatIsLeftAlone:
    """An answer written beside another question is worse than one that stands alone."""

    @pytest.mark.parametrize("skip", [0, 2, 3])
    def test_a_row_without_a_question(self, skip):
        assert "| □ |" not in _text(lambda pdf: _form(pdf, skip=skip))

    def test_lines_between_the_rows_that_could_belong_to_either_question(self):
        def draw(pdf):
            _heads(pdf, 330, 713)
            for row in range(5):
                pdf.drawString(60, 700 - row * 12, f"Line {row} of the questions")
            for row in (0, 2, 4):
                _answers(pdf, 330, 700 - row * 12, "□■")

        text = _text(draw)

        assert "Line 0 of the questions Line 1" not in text and "Line 1 of the questions Line 2" not in text

    @pytest.mark.parametrize("heads", [("Yes",), ("Yes", "Yes"), ("1", "2")])
    def test_heads_that_do_not_fit_the_boxes(self, heads):
        def draw(pdf):
            _heads(pdf, 330, 713, heads, step=40)
            pdf.drawString(60, 700, "Was the contract analysed?")
            _answers(pdf, 330, 700, "□■", step=40)

        assert "| □ |" not in _text(draw)

    def test_boxes_before_their_questions(self):
        def draw(pdf):
            _heads(pdf, 200, 713)
            for row, question in enumerate(_QUESTIONS):
                pdf.drawString(60, 700 - row * 14, f"No. {row}")
                _answers(pdf, 200, 700 - row * 14, "□■")
                pdf.drawString(253, 700 - row * 14, question)

        text = _text(draw)

        assert "No. 1 | □ | ■ | Condominium |" in text and "| No. 1 | □ | ■ |\n" not in text

    @pytest.mark.parametrize("remarked", [(0, 1, 2, 3), (1, 3)])
    def test_a_column_behind_the_boxes_stays_in_the_table(self, remarked):
        """A checklist with comments was read whole before; made here first, its table lost them."""
        def draw(pdf):
            _form(pdf)
            pdf.setFont("Helvetica", 7)
            pdf.drawString(330, 713, "Comments")
            pdf.setFont(_FONT, 10)
            for row in remarked:
                pdf.drawString(330, 700 - row * 14, f"Remark number {row}")

        text = _text(draw)

        assert "| Condominium | ■ | □ | Remark number 1 |" in text and ("| Yes | No | Comments |" in text or len(remarked) < 4)

    @pytest.mark.parametrize("top", [73, 114])
    def test_text_of_the_other_half_of_the_page(self, top):
        """The address stands at the height of the boxes, and their question over the heads or under the boxes."""
        lines = [_line("Property address: 12 Elm Street, Springfield", 60, 280, 103), _line("Is the owner a resident?", 330, 450, top)]

        assert not _tables([*lines, _line("Yes No", 340, 366, 90), _line("□ ■", 340, 366, 103)])

    def test_a_value_behind_its_name(self):
        def draw(pdf):
            pdf.drawString(60, 700, "Building permit number")
            pdf.drawString(200, 700, "A-1182")
            _heads(pdf, 260, 713)
            _answers(pdf, 260, 700, "□■")

        assert "| A-1182 | □" not in _text(draw)

    @pytest.mark.parametrize("below", ["2. HEATING", "b) Heating"])
    def test_text_right_under_a_question_is_not_part_of_it(self, below):
        def draw(pdf):
            _form(pdf)
            pdf.drawString(60, 700 - 3 * 14 - 12, below)

        text = _text(draw)

        assert "| New Construction | ■ | □ |" in text and text.endswith(below)

    @pytest.mark.parametrize("over", ["", "Not"])
    def test_heads_on_two_lines(self, over):
        """'Not' over 'met': the lower word alone says the opposite."""
        heads = [_line("Met", 250, 262, 90), _line("met", 290, 302, 90)] + [_line(over, 290, 302, 79)] * bool(over)

        assert bool(_tables([*heads, *_rows("□", 251, 261), *_rows("■", 291, 301, questions=False)])) is not bool(over)

    @pytest.mark.parametrize(("question", "found"), [("Is it a new one?", True), ("Is it one of the new", False)])
    def test_a_line_that_may_be_more_of_the_question(self, question, found):
        """After '?' it is a sentence of its own. Else the question broke early, or it has ended: nothing says which."""
        lines = [_line("Yes No", 250, 276, 90), *_rows("□ ■", 250, 276), _line(question, 60, 150, 159), _line("□ ■", 250, 276, 159)]

        tables = _tables([*lines, _line("If yes, describe it below", 60, 170, 170.5)])

        assert bool(tables) is found and (not found or tables[0].rows[-1] == [question, "□", "■"])

    @pytest.mark.parametrize("heads", ["Yes No", "\u05db\u05df \u05dc\u05d0"])
    def test_heads_that_run_from_the_right(self, heads):
        """The words of such a line are in the order they are read, not in that of the page."""
        assert bool(_tables([_line(heads, 250, 276, 90), *_rows("□ ■", 250, 276)])) is heads.isascii()

    def test_a_line_across_the_columns(self):
        def draw(pdf):
            _heads(pdf, 330, 713)
            for row in (0, 2):
                pdf.drawString(60, 700 - row * 14, f"Question {row}")
                _answers(pdf, 330, 700 - row * 14, "□■")
            pdf.drawString(200, 686, "If yes, describe the condition of the building in detail")

        assert "| Question 0 | □ | ■ |" not in _text(draw)

    def test_a_column_of_values_between_the_question_and_its_boxes(self):
        def draw(pdf):
            _form(pdf, left=180, x=330)
            for row in range(4):
                pdf.drawString(60, 700 - row * 14, f"Building {row}")

        assert "| Condominium | ■ | □ |\n| Cooperative" not in _text(draw)
